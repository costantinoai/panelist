"""Edit ops: pure, validated, and consistent with what the compiler places on the page."""

import copy
import matplotlib

matplotlib.use("Agg")
import pytest  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.units import rect_mm_to_fraction  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402
from test_engine import make_doc, make_fig  # noqa: E402


def test_translate_adds_and_leaves_input_unchanged():
    d = make_doc()
    new = apply_edit(d, {"op": "translate_group", "group": "b", "dx_mm": 1.234, "dy_mm": -2})
    assert new["groups"]["b"]["translate_mm"] == [10.23, -2.0]
    assert d["groups"]["b"]["translate_mm"] == [9, 0]


def test_set_group_translate():
    new = apply_edit(make_doc(), {"op": "set_group_translate", "group": "b", "x_mm": 0, "y_mm": 3})
    assert new["groups"]["b"]["translate_mm"] == [0.0, 3.0]


def test_place_axes_replaces_or_adds():
    d = make_doc()
    new = apply_edit(d, {"op": "place_axes", "target": "left", "rect_mm": [10, 10, 50, 40]})
    assert [p for p in new["place"] if p["target"] == "left"] == [
        {"target": "left", "rect_mm": [10, 10, 50, 40]}
    ]
    del d["place"]
    new = apply_edit(d, {"op": "place_axes", "target": "right", "rect_mm": [1, 2, 3, 4]})
    assert new["place"] == [{"target": "right", "rect_mm": [1.0, 2.0, 3.0, 4.0]}]


def test_place_axes_in_translated_group_lands_where_asked():
    # an Axes inside a group translated by (9, 0) mm: the final page rect must equal the requested
    # one
    d = make_doc()
    d["groups"]["b"]["members"].append("right")
    new = apply_edit(d, {"op": "place_axes", "target": "right", "rect_mm": [100, 20, 60, 50]})
    fig, t = make_fig()
    apply_document(new, fig, t)
    # the allocated rect (an image keeps its aspect, so the drawn frame may be smaller inside it)
    assert t["right"].get_position(original=True).bounds == pytest.approx(
        rect_mm_to_fraction((100, 20, 60, 50), 180, 90)
    )


@pytest.mark.parametrize(
    "edit, msg",
    [
        ({"op": "nope"}, "unknown edit"),
        ({"op": "translate_group", "group": "zz", "dx_mm": 1, "dy_mm": 1}, "no group 'zz'"),
        ({"op": "translate_group", "group": "b"}, "missing"),
        ({"op": "place_axes", "target": "note", "rect_mm": [0, 0, 1, 1]}, "not an Axes"),
        ({"op": "place_axes", "target": "left", "rect_mm": [0, 0, 0, 1]}, "positive width"),
    ],
)
def test_bad_edits_are_refused(edit, msg):
    with pytest.raises(ValueError, match=msg):
        apply_edit(make_doc(), edit)


def test_fixed_aspect_axes_reported_and_fill_a_proportional_rect():
    # the canvas resizes an image/RDM Axes proportionally from its drawn frame; placing that rect
    # must leave no slack
    from panelist.render import render_figure

    fig, t = make_fig()  # "right" shows a 2x2 image: aspect fixed (square)
    doc = make_doc()
    apply_document(doc, fig, t)
    info = render_figure(fig, doc, t, width_px=900)["targets"]["right"]
    assert info["fixed_aspect"] is True
    assert (
        info["drawn_mm"][2] < info["rect_mm"][2]
    )  # 70 x 60 mm frame, the square image is drawn 60 x 60
    new = apply_edit(doc, {"op": "place_axes", "target": "right", "rect_mm": [105, 10, 45, 45]})
    apply_document(new, fig, t)
    info = render_figure(fig, new, t, width_px=900)["targets"]["right"]
    assert info["drawn_mm"] == pytest.approx(
        info["rect_mm"], abs=0.05
    )  # the picture fills its new frame
    assert render_figure(fig, new, t, width_px=900)["targets"]["left"]["fixed_aspect"] is False


def positions(fig, t):
    """Every target's drawn position (figure fraction), to check that an edit moved nothing
    visible."""
    fig.canvas.draw()
    out = {}
    for n, a in t.items():
        out[n] = (
            tuple(a.get_position(original=True).bounds)
            if hasattr(a, "get_subplotspec")
            else tuple(a.get_position())
        )
    return out


def test_translate_target_moves_one_object():
    d = make_doc()
    new = apply_edit(d, {"op": "translate_target", "target": "note", "dx_mm": 0, "dy_mm": 4.5})
    assert new["offsets"] == {"note": [0.0, 4.5]}
    back = apply_edit(new, {"op": "translate_target", "target": "note", "dx_mm": 0, "dy_mm": -4.5})
    assert "offsets" not in back  # a zero offset is removed


@pytest.mark.parametrize(
    "edit",
    [
        {
            "op": "group",
            "items": ["left", "note"],
        },  # a target out of a translated group, plus a loose one
        {"op": "group", "items": ["b", "right"], "name": "pair"},  # a whole group and a target
        {"op": "ungroup", "group": "b"},
    ],
)
def test_group_and_ungroup_move_nothing(edit):
    d = make_doc()
    d["groups"]["b"]["translate_mm"] = [7, -3]
    fig, t = make_fig()
    apply_document(d, fig, t)
    before = positions(fig, t)
    new = apply_edit(d, edit)
    apply_document(new, fig, t)
    after = positions(fig, t)
    assert all(after[n] == pytest.approx(before[n]) for n in before)


def test_group_names_and_ungroup_result():
    d = make_doc()
    new = apply_edit(d, {"op": "group", "items": ["left", "right"]})
    assert new["groups"]["group_1"] == {"members": ["left", "right"]}
    assert apply_edit(new, {"op": "ungroup", "group": "group_1"})["groups"] == {
        "b": {"members": ["note"], "translate_mm": [9, 0]}
    }


def test_batch_is_one_edit_and_validates_at_the_end():
    d = make_doc()
    new = apply_edit(
        d,
        {
            "op": "batch",
            "edits": [
                {"op": "translate_group", "group": "b", "dx_mm": 1, "dy_mm": 0},
                {"op": "translate_target", "target": "left", "dx_mm": 0, "dy_mm": 2},
            ],
        },
    )
    assert new["groups"]["b"]["translate_mm"] == [10.0, 0.0] and new["offsets"]["left"] == [
        0.0,
        2.0,
    ]
    with pytest.raises(ValueError, match="no group"):
        apply_edit(
            d,
            {
                "op": "batch",
                "edits": [{"op": "translate_group", "group": "zz", "dx_mm": 1, "dy_mm": 0}],
            },
        )


from panelist.document import LayoutDocumentError  # noqa: E402


# --- layout grids -------------------------------------------------------------------------------------------------
def _grid_doc():
    doc = {
        "panelist": 1,
        "page": {"width_mm": 180, "height_mm": 120},
        "targets": {"a": {"type": "Axes"}, "b": {"type": "Axes"}, "c": {"type": "Axes"}},
        "groups": {"top": {"members": ["a", "b"]}},
    }
    doc = apply_edit(
        doc,
        {
            "op": "set_grid",
            "grid": "g",
            "spec": {
                "rect_mm": [0, 0, 180, 80],
                "rows": [1, 1],
                "cols": [1, 1],
                "gap_mm": [3, 3],
                "cells": {"top": [0, 0, 1, 2]},
            },
        },
    )
    return apply_edit(
        doc,
        {
            "op": "set_grid",
            "grid": "row",
            "spec": {
                "anchor": {"to": "g", "side": "below", "size_mm": 30, "gap_mm": 4},
                "rows": [1],
                "cols": [1, 1, 1],
                "cells": {"c": [0, 1, 1, 1]},
            },
        },
    )


def test_grids_validate_and_stack():
    doc = _grid_doc()
    assert doc["grids"]["row"]["anchor"]["to"] == "g"
    assert doc["grids"]["g"]["cells"] == {"top": [0, 0, 1, 2]}


@pytest.mark.parametrize(
    "spec, msg",
    [
        ({"rows": [1], "cols": [1]}, "exactly one of"),
        ({"rect_mm": [0, 0, 10, 10], "rows": [1], "cols": [0]}, "must be > 0"),
        (
            {"rect_mm": [0, 0, 10, 10], "rows": [1], "cols": [1], "cells": {"a": [0, 1, 1, 1]}},
            "outside",
        ),
        (
            {
                "rect_mm": [0, 0, 10, 10],
                "rows": [1],
                "cols": [1, 1],
                "cells": {"a": [0, 0, 1, 2], "c": [0, 1, 1, 1]},
            },
            "overlaps",
        ),
        (
            {"rect_mm": [0, 0, 10, 10], "rows": [1], "cols": [1], "cells": {"nope": [0, 0, 1, 1]}},
            "unknown target or group",
        ),
        (
            {"anchor": {"to": "x", "side": "below", "size_mm": 5}, "rows": [1], "cols": [1]},
            "anchor to each other in a cycle",
        ),
    ],
)
def test_bad_grids_are_refused(spec, msg):
    doc = {
        "panelist": 1,
        "page": {"width_mm": 180, "height_mm": 120},
        "targets": {"a": {"type": "Axes"}, "c": {"type": "Axes"}},
    }
    with pytest.raises(LayoutDocumentError, match=msg):
        apply_edit(doc, {"op": "set_grid", "grid": "x", "spec": spec})


def test_item_in_two_grids_is_refused():
    doc = _grid_doc()
    with pytest.raises(LayoutDocumentError, match="already in grid"):
        apply_edit(
            doc,
            {
                "op": "set_grid",
                "grid": "h",
                "spec": {
                    "rect_mm": [0, 0, 9, 9],
                    "rows": [1],
                    "cols": [1],
                    "cells": {"c": [0, 0, 1, 1]},
                },
            },
        )


def test_delete_grid_keeps_children_safe():
    doc = _grid_doc()
    with pytest.raises(ValueError, match="carries row"):
        apply_edit(doc, {"op": "delete_grid", "grid": "g"})
    doc = apply_edit(doc, {"op": "delete_grid", "grid": "row"})
    assert set(doc["grids"]) == {"g"}


def test_grouping_and_ungrouping_leave_cells_consistent():
    doc = _grid_doc()
    ungrouped = apply_edit(doc, {"op": "ungroup", "group": "top"})
    assert "top" not in ungrouped["grids"]["g"]["cells"]
    regrouped = apply_edit(doc, {"op": "group", "items": ["top", "c"]})
    assert regrouped["grids"]["g"]["cells"] == {} and regrouped["grids"]["row"]["cells"] == {}


def test_compiled_figure_needs_no_grid_code():
    from panelist.compiler import compile_document
    import ast

    tree = ast.parse(compile_document(_grid_doc()))
    # the code alone: comments and docstrings may speak of grids (unparse drops comments and quotes
    # with ')
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef))
            and ast.get_docstring(node) is not None
        ):
            node.body = node.body[1:] or [ast.Pass()]
    body = ast.unparse(tree).lower()
    for mpl_word in (
        "gridspec",
        "gridon",
        "axes.grid",
        "'grid'",
    ):  # matplotlib's own grid lines (the look's show.grid)
        body = body.replace(mpl_word, "")
    assert "grid" not in body  # no layout grid: plain numbers only


# --- page size ----------------------------------------------------------------------------------------------------------
def test_set_page_changes_only_the_page_and_never_its_input():
    doc = _grid_doc()
    before = copy.deepcopy(doc)
    new = apply_edit(doc, {"op": "set_page", "width_mm": 89})
    assert new["page"] == {**before["page"], "width_mm": 89}
    assert {k: v for k, v in new.items() if k != "page"} == {
        k: v for k, v in before.items() if k != "page"
    }
    assert doc == before
    assert (
        apply_edit(doc, {"op": "set_page", "width_mm": 89, "height_mm": 120})["page"]["height_mm"]
        == 120
    )


@pytest.mark.parametrize(
    "edit, expect", [({"width_mm": -5}, "must be > 0"), ({}, "width_mm or height_mm")]
)
def test_set_page_refuses_bad_sizes(edit, expect):
    with pytest.raises((LayoutDocumentError, ValueError), match=expect):
        apply_edit(_grid_doc(), {"op": "set_page", **edit})
