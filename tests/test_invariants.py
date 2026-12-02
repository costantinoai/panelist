"""Seeded random edit sequences: whatever order edits come in, every result validates, structural
edits (group, ungroup, grids) never move anything, a translation moves exactly what is inside, and a
refused edit leaves its input untouched. Seeds are fixed, so a failure always reproduces."""

import copy
import random

import pytest

from panelist.document import LayoutDocumentError, descendants, group_owners, validate
from panelist.document import total_offset
from panelist.edits import apply_edit

N_TARGETS, STEPS = 12, 250


def start_doc() -> dict:
    targets = {f"ax{i}": {"type": "Axes"} for i in range(N_TARGETS // 2)}
    targets |= {f"tx{i}": {"type": "Text"} for i in range(N_TARGETS // 2)}
    place = [
        {"target": f"ax{i}", "rect_mm": [5 + 20 * i, 10, 15, 12]} for i in range(N_TARGETS // 2)
    ]
    return {
        "panelist": 1,
        "page": {"width_mm": 180, "height_mm": 120},
        "targets": targets,
        "place": place,
    }


def world(doc: dict) -> dict:
    """Where each target ends up: its total offset, plus its placed rect for placed Axes (what the
    compiler draws)."""
    placed = {p["target"]: p["rect_mm"] for p in doc.get("place", [])}
    out = {}
    for t in doc["targets"]:
        dx, dy = total_offset(doc, t)
        r = placed.get(t)
        out[t] = (round(r[0] + dx, 6), round(r[1] + dy, 6)) if r else (round(dx, 6), round(dy, 6))
    return out


def random_edit(rng: random.Random, doc: dict) -> dict:
    groups, owners = list(doc.get("groups", {})), group_owners(doc)
    names = list(doc["targets"]) + groups
    kind = rng.choice(
        [
            "group",
            "group",
            "ungroup",
            "translate_group",
            "translate_target",
            "set_grid",
            "delete_grid",
            "bad",
        ]
    )
    if kind == "group":
        level = rng.choice([None] + groups)  # items at one level, or across levels
        pool = [n for n in names if owners.get(n) == level] if rng.random() < 0.7 else names
        return (
            {"op": "group", "items": rng.sample(pool, k=min(len(pool), rng.randint(1, 3)))}
            if pool
            else {"op": "noop"}
        )
    if kind == "ungroup" and groups:
        return {"op": "ungroup", "group": rng.choice(groups)}
    if kind == "translate_group" and groups:
        return {
            "op": "translate_group",
            "group": rng.choice(groups),
            "dx_mm": rng.uniform(-5, 5),
            "dy_mm": rng.uniform(-5, 5),
        }
    if kind == "translate_target":
        return {
            "op": "translate_target",
            "target": rng.choice(list(doc["targets"])),
            "dx_mm": rng.uniform(-3, 3),
            "dy_mm": 0,
        }
    if kind == "set_grid":
        items = rng.sample(
            names, k=min(len(names), rng.randint(1, 3))
        )  # may include grouped children: refused
        cells = {it: [0, j, 1, 1] for j, it in enumerate(items)}
        return {
            "op": "set_grid",
            "grid": f"g{rng.randint(0, 2)}",
            "spec": {
                "rect_mm": [0, 0, 100, 50],
                "rows": [1],
                "cols": [1] * len(items),
                "cells": cells,
            },
        }
    if kind == "delete_grid" and doc.get("grids"):
        return {"op": "delete_grid", "grid": rng.choice(list(doc["grids"]))}
    return {"op": "group", "items": ["nope"]}  # always refused


@pytest.mark.parametrize("seed", range(6))
def test_random_edit_sequences_keep_every_invariant(seed):
    rng, doc, refused = random.Random(seed), start_doc(), 0
    for step in range(STEPS):
        edit = random_edit(rng, doc)
        if edit["op"] == "noop":
            continue
        before, snapshot = world(doc), copy.deepcopy(doc)
        try:
            new = apply_edit(doc, edit)
        except (ValueError, LayoutDocumentError):
            refused += 1
            assert (
                doc == snapshot
            ), f"seed {seed} step {step}: a refused {edit['op']} changed its input"
            continue
        validate(new)
        after = world(new)
        if edit["op"] in ("group", "ungroup", "set_grid", "delete_grid"):
            assert after == before, f"seed {seed} step {step}: {edit} moved something"
        elif edit["op"] == "translate_group":
            inside = set(descendants(doc, edit["group"]))
            for t in doc["targets"]:
                want = (
                    (before[t][0] + edit["dx_mm"], before[t][1] + edit["dy_mm"])
                    if t in inside
                    else before[t]
                )
                assert after[t] == pytest.approx(want, abs=0.011), f"seed {seed} step {step}: {t}"
        doc = new
    assert refused > 0 and doc.get("groups")  # the run exercised refusals and nesting
