"""changed_targets decides fast vs full redraw: positions only -> names, anything wider -> None."""

import copy

import pytest

from panelist.compiler import compile_document
from panelist.diff import carried_owned, changed_targets, same_module
from panelist.edits import apply_edit
from test_engine import make_doc


def test_no_change_is_empty():
    assert changed_targets(make_doc(), make_doc()) == set()


def test_group_translation_changes_its_members():
    d = make_doc()
    new = apply_edit(d, {"op": "translate_group", "group": "b", "dx_mm": 1, "dy_mm": 0})
    assert changed_targets(d, new) == {"note"}


def test_place_changes_only_that_axes():
    d = make_doc()
    new = apply_edit(d, {"op": "place_axes", "target": "right", "rect_mm": [100, 10, 60, 60]})
    assert changed_targets(d, new) == {"right"}


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d["page"].update(width_mm=181),
        lambda d: d["styles"]["roles"]["title"].update(size=8),
        lambda d: d.update(overrides=[{"target": "note", "size": 5}]),
        lambda d: d["texts"][0].update(text="A"),
        lambda d: d["groups"]["b"]["members"].append("left"),
        lambda d: d["targets"].update(extra={"type": "Axes"}),
        lambda d: d.update(layout_engine="keep"),
    ],
)
def test_wider_changes_need_a_full_draw(mutate):
    d = make_doc()
    new = copy.deepcopy(d)
    mutate(new)
    assert changed_targets(d, new) is None


def test_moving_the_anchor_of_an_owned_text_moves_the_text_too():
    # letter-a is anchored to "left": moving "left" moves the letter too, named by its artist's gid
    # so a partial redraw draws it again; letter-b, placed on the page, stays
    d = make_doc()
    new = apply_edit(d, {"op": "place_axes", "target": "left", "rect_mm": [16, 11, 66, 58]})
    assert changed_targets(d, new) == {"left", "panelist:letter-a"}
    d["texts"] = []
    new = apply_edit(d, {"op": "place_axes", "target": "left", "rect_mm": [16, 11, 66, 58]})
    assert changed_targets(d, new) == {"left"}


def _panel():
    """left and note in one panel, with a shape that follows the panel and a letter placed on the
    page."""
    d = make_doc()
    d["groups"] = {"panel": {"members": ["left", "note"]}}
    d["texts"] = [{"id": "letter-b", "text": "b", "role": "panel_letter", "at_mm": [98, 6]}]
    d["shapes"] = [
        {"id": "ring", "kind": "ellipse", "rect_mm": [20, 20, 10, 10], "follow": "panel"}
    ]
    return d


def test_what_follows_a_moved_group_moved_and_a_member_moving_alone_leaves_it():
    d = _panel()
    moved = apply_edit(d, {"op": "translate_group", "group": "panel", "dx_mm": 2, "dy_mm": 0})
    assert changed_targets(d, moved) == {"left", "note", "panelist:ring"}
    alone = apply_edit(d, {"op": "translate_target", "target": "note", "dx_mm": 2, "dy_mm": 0})
    assert changed_targets(d, alone) == {
        "note"
    }  # the ring follows the panel's translation, not its members


def test_owned_items_carried_by_a_selection():
    d = _panel()
    d["texts"].append(
        {"id": "letter-a", "text": "a", "anchor": {"target": "left", "point": [0, 1]}}
    )
    assert carried_owned(d, {"left", "note"}) == {
        "panelist:ring",
        "panelist:letter-a",
    }  # the whole panel
    assert carried_owned(d, {"left"}) == {
        "panelist:letter-a"
    }  # one plot: its letter, not the panel's ring
    assert carried_owned(d, {"right"}) == set()


def test_own_offsets_mark_only_that_target_changed():
    old = {"page": {}, "targets": {"a": {}, "b": {}}, "offsets": {"a": [1, 0]}}
    assert changed_targets(old, {**old, "offsets": {"a": [1, 2]}}) == {"a"}
    assert changed_targets(old, {**old, "offsets": {"b": [0, 3]}}) == {
        "a",
        "b",
    }  # a back to zero, b moved


def test_grouping_changes_nothing_that_is_drawn_and_a_move_does():
    # a group made of things that stay where they are compiles to the same module (only the recorded
    # document hash differs): nothing to apply, nothing to redraw. A moved target, a grid aside, is
    # a different module.
    d = make_doc()
    grouped = apply_edit(d, {"op": "group", "items": ["left", "right"], "name": "pair"})
    assert grouped != d and compile_document(grouped) != compile_document(d)
    assert same_module(compile_document(d), compile_document(grouped))
    assert same_module(
        compile_document(grouped),
        compile_document(apply_edit(grouped, {"op": "ungroup", "group": "pair"})),
    )
    moved = apply_edit(d, {"op": "translate_target", "target": "right", "dx_mm": 1, "dy_mm": 0})
    assert not same_module(compile_document(d), compile_document(moved))
    assert not same_module(None, compile_document(d))  # nothing applied yet


def test_redraw_is_none_for_the_same_module_partial_inside_the_selection_and_full_otherwise():
    from panelist.diff import redraw

    sel, letter = frozenset({"a"}), frozenset({"panelist:letter_a"})
    assert redraw(True, {"a"}, sel, letter, letter) == "none"  # the module applied already
    assert redraw(False, {"a", "panelist:letter_a"}, sel, letter, letter) == "partial"
    assert (
        redraw(False, {"a", "b"}, sel, letter, letter) == "full"
    )  # something outside the selection moved
    assert redraw(False, None, sel, letter, letter) == "full"  # a change wider than positions
    assert (
        redraw(False, {"a"}, frozenset(), frozenset(), frozenset()) == "full"
    )  # nothing selected: no background
    assert (
        redraw(False, {"a"}, sel, letter, frozenset()) == "full"
    )  # the selection carries something else now


def test_a_move_beside_a_kept_layout_engine_needs_a_full_draw():
    # the engine lays the other plots out anew around the moved one
    d = {**make_doc(), "layout_engine": "keep"}
    new = apply_edit(d, {"op": "place_axes", "target": "right", "rect_mm": [100, 10, 60, 60]})
    assert changed_targets(d, new) is None
