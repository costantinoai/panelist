"""Nested groups: a group may contain groups; translations compose along the chain; grouping and
ungrouping nest one level at a time and never move anything on the page."""

import copy

import pytest

from panelist.apply import apply_document
from panelist.compiler import compile_document
from panelist.diff import changed_targets
from panelist.document import (
    LayoutDocumentError,
    ancestors,
    descendants,
    group_translation,
    validate,
)
from panelist.edits import apply_edit
from test_edits import make_doc, make_fig, positions


def nested():
    """left and note in an inner group, inside an outer group with right."""
    d = make_doc()
    d["groups"] = {
        "inner": {"members": ["left", "note"], "translate_mm": [2, 1]},
        "outer": {"members": ["inner", "right"], "translate_mm": [5, 0]},
    }
    return d


def test_nested_groups_validate_and_compose():
    d = nested()
    validate(d)
    assert ancestors(d, "left") == ["inner", "outer"] and ancestors(d, "right") == ["outer"]
    assert descendants(d, "outer") == ["left", "note", "right"]
    assert group_translation(d, "left") == (7.0, 1.0) and group_translation(d, "right") == (
        5.0,
        0.0,
    )


@pytest.mark.parametrize(
    "groups, msg",
    [
        ({"g1": {"members": ["g2"]}, "g2": {"members": ["g1"]}}, "cycle"),
        ({"g1": {"members": ["g1"]}}, "itself"),
        (
            {"g1": {"members": ["left"]}, "g2": {"members": ["g1"]}, "g3": {"members": ["g1"]}},
            "already a member",
        ),
        ({"g1": {"members": ["nope"]}}, "unknown target or group"),
    ],
)
def test_bad_nesting_is_refused(groups, msg):
    d = make_doc()
    d["groups"] = groups
    with pytest.raises(LayoutDocumentError, match=msg):
        validate(d)


def test_nested_translation_reaches_the_figure_and_the_compiled_module():
    d = nested()
    fig, t = make_fig()
    flat = make_doc()
    flat["groups"] = {}
    flat["offsets"] = {
        "left": [7, 1],
        "note": [7, 1],
        "right": [5, 0],
    }  # the same layout, written flat
    apply_document(flat, fig, t)
    want = positions(fig, t)
    fig2, t2 = make_fig()
    apply_document(d, fig2, t2)
    assert all(positions(fig2, t2)[n] == pytest.approx(want[n]) for n in want)
    body = compile_document(d).split("def apply_layout", 1)[1]
    assert (
        "inner" not in body and "outer" not in body
    )  # the module carries plain numbers, no group tree


@pytest.mark.parametrize(
    "edit",
    [
        {
            "op": "group",
            "items": ["inner", "right"],
            "name": "both",
        },  # a group and a target, same parent: nest inside
        {
            "op": "group",
            "items": ["left", "right"],
            "name": "mixed",
        },  # different parents: a new top-level group
        {"op": "ungroup", "group": "inner"},  # members go up one level
        {"op": "ungroup", "group": "outer"},
    ],
)
def test_grouping_and_ungrouping_nested_groups_move_nothing(edit):
    d = nested()
    fig, t = make_fig()
    apply_document(d, fig, t)
    before = positions(fig, t)
    new = apply_edit(d, edit)
    fig2, t2 = make_fig()
    apply_document(new, fig2, t2)
    after = positions(fig2, t2)
    assert all(after[n] == pytest.approx(before[n]) for n in before)


def test_grouping_nests_under_the_common_parent_and_ungrouping_goes_up_one_level():
    d = nested()
    both = apply_edit(d, {"op": "group", "items": ["inner", "right"], "name": "both"})
    assert both["groups"]["outer"]["members"] == ["both"] and both["groups"]["both"]["members"] == [
        "inner",
        "right",
    ]
    up = apply_edit(d, {"op": "ungroup", "group": "inner"})
    assert "inner" not in up["groups"] and up["groups"]["outer"]["members"] == [
        "right",
        "left",
        "note",
    ]
    mixed = apply_edit(d, {"op": "group", "items": ["left", "right"], "name": "mixed"})
    assert "mixed" not in str(mixed["groups"]["outer"]["members"]) and mixed["groups"]["mixed"][
        "members"
    ] == ["left", "right"]


def test_moving_an_outer_group_changes_every_target_inside_it():
    d = nested()
    d["texts"] = []  # a text anchored to a moved target always asks for a full draw (test_diff)
    moved = apply_edit(d, {"op": "translate_group", "group": "outer", "dx_mm": 1, "dy_mm": 0})
    assert changed_targets(d, moved) == {"left", "note", "right"}
    moved_inner = apply_edit(d, {"op": "translate_group", "group": "inner", "dx_mm": 1, "dy_mm": 0})
    assert changed_targets(d, moved_inner) == {"left", "note"}


def test_render_reports_each_groups_parent_and_targets():
    from panelist.render import Renderer

    d = nested()
    d["texts"] = []
    fig, t = make_fig()
    apply_document(d, fig, t)
    groups = {g["name"]: g for g in Renderer(fig, t).render(d, 600)["groups"]}
    assert groups["inner"]["group"] == "outer" and groups["outer"]["group"] is None
    assert groups["outer"]["targets"] == ["left", "note", "right"] and groups["outer"][
        "members"
    ] == ["inner", "right"]


def test_flat_layouts_are_unchanged():
    d = make_doc()
    assert (
        apply_edit(
            copy.deepcopy(d), {"op": "translate_group", "group": "b", "dx_mm": 0, "dy_mm": 0}
        )["groups"]
        == d["groups"]
    )


def test_only_top_level_items_hold_grid_cells():
    d = nested()
    d["grids"] = {
        "g": {
            "rect_mm": [0, 0, 100, 50],
            "rows": [1],
            "cols": [1, 1],
            "cells": {"inner": [0, 0, 1, 1]},
        }
    }
    with pytest.raises(LayoutDocumentError, match="assign the top-level group"):
        validate(d)
    d["grids"]["g"]["cells"] = {"outer": [0, 0, 1, 1]}
    validate(d)


def test_an_unnamed_group_skips_names_taken_by_grids():
    """The automatic name skipped targets and groups but not grids, so grouping next to a
    grid called group_1 picked group_1 and was refused as a name clash."""
    doc = make_doc()
    doc["texts"] = []
    doc["grids"] = {"group_1": {"rect_mm": [0, 0, 50, 50], "rows": [1], "cols": [1]}}
    new = apply_edit(doc, {"op": "group", "items": ["left", "right"]})
    added = set(new["groups"]) - set(doc.get("groups", {}))
    assert len(added) == 1 and added.isdisjoint(doc["grids"])
