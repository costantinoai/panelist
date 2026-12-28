"""Which targets does a layout change affect? The one place that decides no redraw, fast (partial)
or full redraw.

`same_module(old_source, new_source)` says that two compiled layouts do the same to a figure, so the
picture already shown is still right and nothing is applied or drawn (grouping, ungrouping, a plot
level, a grid drawn around panels that stay where they are).

`changed_targets(old, new)` returns what may have moved: the names of the targets whose position may
have changed, counting what a moved Axes carries, and the texts and shapes the layout owns that
moved with them (a text anchored to a moved plot, anything following a group whose translation
changed), each as its artist's gid (`OWNED_GID` + id; a target's name never holds a colon). It
returns None when the change is wider than positions (page size, styles, overrides, owned texts,
hidden targets, group membership, the target list, the layout engine) or moves a plot of an inset
shape. None always means "redraw everything": the fast path is only an optimisation and must never
show a layout that a full draw would not.

`carried_owned(doc, names)` is the other side of that rule: the owned texts and shapes that move
whenever the targets `names` move together, so the renderer can keep them out of its background with
the selection.

`redraw(...)` puts the three together: "none", "partial" or "full". The renderer only adds what the
picture itself needs (another size, a canvas that missed a render, an exact picture).
"""

from __future__ import annotations

from .compiler import module_body
from .document import OWNED_GID, descendants, follow_translation

# keys whose change can only be shown correctly by a full draw
WIDE_KEYS = (
    "page",
    "layout_engine",
    "targets",
    "styles",
    "overrides",
    "texts",
    "shapes",
    "views",
    "ticks",
    "zorder",
    "preset",
    "legends",
    "series",
    "look",
    "hidden",
    "content",
    "frame",
)


def same_module(old_source: str | None, new_source: str) -> bool:
    """True when the compiled module `new_source` does to a figure exactly what `old_source` (the
    one last applied, None: none yet) did: they differ at most in the recorded document hash.
    apply_layout is idempotent, so applying the new one would change nothing."""
    return old_source is not None and module_body(old_source) == module_body(new_source)


def redraw(unchanged: bool, changed: set[str] | None, prepared, carried, carried_now) -> str:
    """What a layout change asks of the picture shown: "none" when the compiled module is
    `unchanged` (same_module); "partial" when everything that moved (`changed`, from
    changed_targets) is among the `prepared` targets or what they carry, and they carry now
    (`carried_now`) what they carried when their background was made (`carried`); else "full". The
    renderer only adds what the picture itself needs (another size, an exact one).
    """
    # The same module as the one applied: the picture is still right.
    if unchanged:
        return "none"
    # Only prepared targets (and what they carry) moved, and they carry the same things as when the
    # background was drawn: redraw just those.
    if (
        changed is not None
        and prepared
        and changed <= prepared | carried
        and carried_now == carried
    ):
        return "partial"
    return "full"


def _placed(doc: dict) -> dict:
    """Each placed Axes' stored rect, by target name, for comparing two documents' `place` lists."""
    return {p["target"]: p["rect_mm"] for p in doc.get("place", [])}


def changed_targets(
    old: dict, new: dict, carries: dict[str, set[str]] | None = None
) -> set[str] | None:
    """The targets, and the owned texts and shapes (as gids), whose position may differ between
    `old` and `new`; None when the change needs a full draw (see the module docstring).

    `carries`: what each Axes carries on the live figure (its legends and texts, the Axes kept
    beside or inside it, render._dependents): ownership, not layout, so a moved Axes moves them too,
    and the Axes' drawn extent changes with what it carries. Axes no target names are in it under
    one name that is never prepared, so moving their plot is always a full draw.
    """
    if any(old.get(k) != new.get(k) for k in WIDE_KEYS):
        return None
    # The script's layout engine, when the layout keeps it, lays the other plots out anew around a
    # moved one.
    if new.get("layout_engine") == "keep":
        return None
    # A group made, removed or with other members changes what moves with what: a full draw.
    og, ng = old.get("groups", {}), new.get("groups", {})
    if og.keys() != ng.keys() or any(og[g]["members"] != ng[g]["members"] for g in og):
        return None
    changed: set[str] = set()
    for g in ng:  # a moved group moves every target inside it, at any depth
        if og[g].get("translate_mm", [0, 0]) != ng[g].get("translate_mm", [0, 0]):
            changed.update(descendants(new, g))
    oo, no = old.get("offsets", {}), new.get("offsets", {})
    for t in oo.keys() | no.keys():  # a target's own offset
        if oo.get(t, [0, 0]) != no.get(t, [0, 0]):
            changed.add(t)
    op, np_ = _placed(old), _placed(new)
    for t in op.keys() | np_.keys():  # a placed (moved or resized) Axes
        if op.get(t) != np_.get(t):
            changed.add(t)
    # What a moved Axes carries moved with it; and a carried item that moved changes the extent of
    # its Axes.
    if carries:
        # (twinned Axes both carry what either draws, so an item can have more than one carrier)
        carried = {d for c in changed for d in carries.get(c, ())}
        carriers = {a for a, ds in carries.items() if ds & changed}
        changed |= carried | carriers
    # an inset shape is drawn in its two plots' coordinates: either one moving moves it, and only a
    # full draw shows it in the right place
    if any(
        s["kind"] == "inset" and {s["inset"], s["parent"]} & changed for s in new.get("shapes", [])
    ):
        return None
    # texts the layout owns follow their anchor target, and shapes and texts that follow a group
    # move by its translation (its own plus its enclosing groups'): they moved too
    owned = _anchored(new, changed)
    owned |= {
        OWNED_GID + x["id"]
        for x in _owned_items(new)
        if "follow" in x
        and follow_translation(old, x["follow"]) != follow_translation(new, x["follow"])
    }
    return changed | owned


def _owned_items(doc: dict) -> list[dict]:
    """Every text and shape the layout owns."""
    return [*doc.get("texts", []), *doc.get("shapes", [])]


def _anchored(doc: dict, names) -> set[str]:
    """The owned texts (as gids) anchored to one of the targets `names`: they move whenever it
    does."""
    return {
        OWNED_GID + tx["id"]
        for tx in doc.get("texts", [])
        if tx.get("anchor", {}).get("target") in names
    }


def carried_owned(doc: dict, names) -> set[str]:
    """The texts and shapes the layout owns (as gids) that move whenever the targets `names` move
    together: a text anchored to one of them, and what follows a group that lies wholly among
    them."""
    names = set(names)
    # Groups (at any depth) every one of whose targets is among `names`; an empty group counts as
    # none.
    whole = {
        g for g in doc.get("groups", {}) if (inside := set(descendants(doc, g))) and inside <= names
    }
    return _anchored(doc, names) | {
        OWNED_GID + x["id"] for x in _owned_items(doc) if x.get("follow") in whole
    }
