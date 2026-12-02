"""Grid input failures found in live canvas edit sequences."""

import pytest

import copy

from panelist.document import LayoutDocumentError, validate
from panelist.edits import apply_edit
from test_edits import _grid_doc


@pytest.mark.parametrize("cell", [[9, 0], [-1, 0], [0.5, 0], [True, 0]])
def test_nested_cell_needs_integer_indices_inside_its_parent(cell):
    doc = _grid_doc()
    doc["grids"]["nested"] = {"in": {"grid": "g", "cell": cell}, "rows": [1], "cols": [1]}
    with pytest.raises(LayoutDocumentError, match=r"\$\.grids\.nested\.in.cell"):
        validate(doc)


@pytest.mark.parametrize("source", ["anchor", "in"])
def test_grid_parent_type_reports_its_json_path(source):
    doc = _grid_doc()
    parent = (
        {"to": [], "side": "below", "size_mm": 10}
        if source == "anchor"
        else {"grid": [], "cell": [0, 0]}
    )
    doc["grids"]["nested"] = {source: parent, "rows": [1], "cols": [1]}
    with pytest.raises(LayoutDocumentError, match=r"\$\.grids\.nested"):
        validate(doc)


def test_regrouping_individual_members_clears_a_disappearing_groups_cell():
    doc = _grid_doc()
    # a and b leave top for a new top-level group with c (their parents differ), so top empties and
    # goes (grouping a and b alone now nests a group inside top instead)
    new = apply_edit(doc, {"op": "group", "items": ["a", "b", "c"]})
    assert "top" not in new["groups"]
    assert "top" not in new["grids"]["g"]["cells"]
    assert doc["grids"]["g"]["cells"] == {"top": [0, 0, 1, 2]}


def test_a_group_child_cannot_also_have_its_own_grid_cell():
    doc = _grid_doc()
    doc["grids"]["row"]["cells"]["a"] = [0, 0, 1, 1]
    with pytest.raises(LayoutDocumentError, match="assign the top-level group"):
        validate(doc)


@pytest.mark.parametrize("other", ["top", "nested_again"])
def test_nested_grid_cannot_share_its_cell_with_a_panel_or_another_grid(other):
    doc = _grid_doc()
    cell = [0, 0] if other == "top" else [1, 0]
    doc["grids"]["nested"] = {"in": {"grid": "g", "cell": cell}, "rows": [1], "cols": [1]}
    if other == "nested_again":
        doc["grids"][other] = {"in": {"grid": "g", "cell": cell}, "rows": [1], "cols": [1]}
    with pytest.raises(LayoutDocumentError, match="occupied"):
        validate(doc)


@pytest.mark.parametrize("source", ["anchor", "in"])
def test_indirect_grid_parent_cycles_are_rejected(source):
    doc = _grid_doc()
    parent = (
        {"to": "row", "side": "below", "size_mm": 10}
        if source == "anchor"
        else {"grid": "row", "cell": [0, 0]}
    )
    doc["grids"]["g"].pop("rect_mm")
    doc["grids"]["g"][source] = parent
    with pytest.raises(LayoutDocumentError, match="cycle"):
        validate(doc)


def test_invalid_relationship_batch_leaves_the_input_unchanged():
    doc = _grid_doc()
    before = copy.deepcopy(doc)
    spec = {"rect_mm": [0, 0, 10, 10], "rows": [1], "cols": [1], "cells": {"a": [0, 0, 1, 1]}}
    with pytest.raises(LayoutDocumentError, match="assign the top-level group"):
        apply_edit(
            doc,
            {
                "op": "batch",
                "edits": [
                    {"op": "translate_group", "group": "top", "dx_mm": 5, "dy_mm": 2},
                    {"op": "set_grid", "grid": "new", "spec": spec},
                ],
            },
        )
    assert doc == before


def test_taking_a_member_out_of_a_gridded_group_keeps_its_place_and_the_rest_in_the_cell():
    from panelist.document import total_offset

    doc = apply_edit(_grid_doc(), {"op": "translate_group", "group": "top", "dx_mm": 5, "dy_mm": 2})
    before = {t: total_offset(doc, t) for t in ("a", "b", "c")}
    new = apply_edit(doc, {"op": "group", "items": ["a", "c"], "name": "pair"})
    assert {t: total_offset(new, t) for t in ("a", "b", "c")} == before  # world positions unchanged
    assert new["groups"]["top"]["members"] == ["b"] and new["grids"]["g"]["cells"] == {
        "top": [0, 0, 1, 2]
    }
    assert "c" not in new["grids"]["row"]["cells"] and "pair" not in str(
        new["grids"]
    )  # the new group has no cell yet


# --- a panel's place in its cell (grids.<name>.place) ------------------------------------------------------------------
def test_a_cell_place_is_two_fractions_for_an_item_in_a_cell():
    doc = _grid_doc()
    doc["grids"]["g"]["place"] = {"top": [0, 0.5]}
    validate(doc)


@pytest.mark.parametrize(
    "place, expect",
    [
        ({"top": [0.5]}, r"\$\.grids\.g\.place\.top"),
        ({"top": [0.5, 1.2]}, r"between 0 and 1"),
        ({"top": ["x", 0]}, r"\$\.grids\.g\.place\.top"),
        ({"c": [0.5, 0.5]}, r"not in a cell of this grid"),
        ([0.5, 0.5], r"\$\.grids\.g\.place"),
    ],
)
def test_a_bad_cell_place_is_reported_by_path(place, expect):
    doc = _grid_doc()
    doc["grids"]["g"]["place"] = place
    with pytest.raises(LayoutDocumentError, match=expect):
        validate(doc)


def test_leaving_a_cell_also_forgets_its_place():
    doc = _grid_doc()
    doc["grids"]["g"]["place"] = {"top": [0, 1]}
    new = apply_edit(
        doc, {"op": "group", "items": ["a", "b", "c"]}
    )  # top disappears, and with it its cell
    assert "place" not in new["grids"]["g"]
