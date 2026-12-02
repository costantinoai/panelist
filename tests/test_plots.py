"""The plot level of a panel: which plots it splits into (plots.plot_units, sent by the render), and
the edits that change it (move_to, plot_level)."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from panelist.document import LayoutDocumentError, validate  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402
from panelist.render import render_figure  # noqa: E402

MM = 1 / 25.4


def _fig():
    return plt.figure(figsize=(160 * MM, 80 * MM))


def _units(fig, targets, members=None):
    doc = {
        "panelist": 1,
        "page": {"width_mm": 160, "height_mm": 80},
        "targets": {
            n: {
                "type": (
                    "Axes"
                    if hasattr(a, "get_xlim")
                    else "Legend" if hasattr(a, "get_bbox_to_anchor") else "Text"
                )
            }
            for n, a in targets.items()
        },
        "groups": {"panel": {"members": members or list(targets)}},
    }
    r = render_figure(fig, doc, targets)
    plt.close(fig)
    return {g["name"]: g["plots"] for g in r["groups"]}["panel"]


def _mm_ax(fig, x, y, w, h):
    """An Axes at (x, y, w, h) mm from the page's top-left."""
    return fig.add_axes((x / 160, 1 - (y + h) / 80, w / 160, h / 80))


def test_a_colorbar_and_a_title_go_with_their_plot_a_spanning_title_and_the_letter_stay():
    fig = _fig()
    a, b = _mm_ax(fig, 15, 20, 50, 45), _mm_ax(fig, 90, 20, 50, 45)
    im = a.imshow(np.eye(3))
    cb = fig.colorbar(im, ax=a)
    ta = fig.text(
        40 / 160, 1 - 18.5 / 80, "Left", ha="center", va="bottom", fontsize=7
    )  # just above a
    tb = fig.text(
        115 / 160, 1 - 18.5 / 80, "Right", ha="center", va="bottom", fontsize=7
    )  # just above b
    span = fig.text(80 / 160, 1 - 8 / 80, "Over both plots", ha="center", fontsize=7)
    letter = fig.text(2 / 160, 1 - 3 / 80, "d", fontsize=9, va="top")
    t = {"a": a, "cb": cb.ax, "b": b, "ta": ta, "tb": tb, "span": span, "letter": letter}
    units = _units(fig, t)
    assert units == [["a", "cb", "ta"], ["b", "tb"]]


def test_an_inset_and_a_twin_go_with_their_host():
    fig = _fig()
    a, b = _mm_ax(fig, 15, 20, 50, 45), _mm_ax(fig, 90, 20, 50, 45)
    inset = _mm_ax(fig, 20, 25, 15, 12)
    twin = b.twinx()
    assert _units(fig, {"a": a, "inset": inset, "b": b, "twin": twin}) == [
        ["a", "inset"],
        ["b", "twin"],
    ]


def test_texts_and_legends_an_axes_draws_go_with_it():
    fig = _fig()
    a, b = _mm_ax(fig, 15, 20, 50, 45), _mm_ax(fig, 90, 20, 50, 45)
    b.plot([0, 1], label="x")
    note = a.text(0.5, 0.5, "inside a")
    leg = b.legend()
    assert _units(fig, {"a": a, "b": b, "note": note, "leg": leg}) == [["a", "note"], ["b", "leg"]]


def test_a_colorbar_shared_by_a_row_stays_with_the_panel():
    fig = _fig()
    a, b = _mm_ax(fig, 10, 20, 50, 45), _mm_ax(fig, 70, 20, 50, 45)
    im = a.imshow(np.eye(3))
    cax = _mm_ax(fig, 125, 5, 3, 70)  # drawn for a's image, but reaches far past a
    cb = fig.colorbar(im, cax=cax)
    assert _units(fig, {"a": a, "b": b, "cb": cb.ax}) == [["a"], ["b"]]


def test_a_text_between_two_plots_or_far_from_both_stays_with_the_panel():
    fig = _fig()
    a, b = _mm_ax(fig, 15, 20, 50, 45), _mm_ax(fig, 90, 20, 50, 45)
    between = fig.text(77.5 / 160, 1 - 40 / 80, "vs", ha="center", fontsize=7)  # 12 mm from either
    row_label = fig.text(1 / 160, 1 - 40 / 80, "Row", rotation=90, fontsize=7)  # 13 mm left of a
    assert _units(fig, {"a": a, "b": b, "between": between, "row": row_label}) == [["a"], ["b"]]


def test_a_title_further_above_counts_only_with_nothing_in_between():
    fig = _fig()
    a, b = _mm_ax(fig, 15, 25, 50, 45), _mm_ax(fig, 90, 25, 50, 45)
    ta = fig.text(
        40 / 160, 1 - 20 / 80, "Title a", ha="center", va="bottom", fontsize=7
    )  # 5 mm above a
    tb = fig.text(
        115 / 160, 1 - 16 / 80, "Title b", ha="center", va="bottom", fontsize=7
    )  # 9 mm: too far
    assert _units(fig, {"a": a, "b": b, "ta": ta, "tb": tb}) == [["a", "ta"], ["b"]]
    fig = _fig()
    a, b = _mm_ax(fig, 15, 25, 50, 45), _mm_ax(fig, 90, 25, 50, 45)
    ta = fig.text(40 / 160, 1 - 20 / 80, "Title a", ha="center", va="bottom", fontsize=7)
    sub = fig.text(
        40 / 160, 1 - 23 / 80, "sub", ha="center", va="bottom", fontsize=5
    )  # between ta and a
    units = _units(fig, {"a": a, "b": b, "ta": ta, "sub": sub})
    assert units == [["a", "sub"], ["b"]]  # sub is next to a; ta has sub in between


def test_stacked_companions_of_the_same_width_or_sharing_an_axis_are_one_plot():
    fig = _fig()
    heat, bars = _mm_ax(fig, 15, 10, 40, 30), _mm_ax(
        fig, 15, 42.5, 40, 12
    )  # 2.5 mm under it, same width
    other = _mm_ax(fig, 90, 10, 40, 30)
    assert _units(fig, {"heat": heat, "bars": bars, "other": other}) == [
        ["heat", "bars"],
        ["other"],
    ]
    fig = _fig()
    a, b = _mm_ax(fig, 15, 10, 40, 40), _mm_ax(fig, 57, 10, 20, 40)  # side by side, 2 mm, sharing y
    b.sharey(a)
    c = _mm_ax(fig, 100, 10, 40, 40)  # 23 mm away: its own plot
    assert _units(fig, {"a": a, "b": b, "c": c}) == [["a", "b"], ["c"]]


def test_stacked_plots_further_apart_or_with_something_between_stay_apart():
    fig = _fig()
    top, low = _mm_ax(fig, 15, 10, 40, 30), _mm_ax(fig, 15, 44, 40, 12)  # 4 mm apart
    assert _units(fig, {"top": top, "low": low}) == [["top"], ["low"]]
    fig = _fig()
    top, low = _mm_ax(fig, 15, 10, 40, 30), _mm_ax(fig, 15, 42.5, 40, 12)
    label = fig.text(35 / 160, 1 - 41.8 / 80, "between", ha="center", va="center", fontsize=4)
    units = _units(fig, {"top": top, "low": low, "label": label})
    assert [u[0] for u in units] == ["top", "low"]  # the text in the gap keeps them apart
    fig = _fig()
    a, b = _mm_ax(fig, 15, 10, 40, 40), _mm_ax(
        fig, 57, 10, 20, 40
    )  # side by side without a shared axis
    assert _units(fig, {"a": a, "b": b}) == [["a"], ["b"]]


def test_one_plot_or_groups_inside_mean_no_proposal_and_off_is_reported():
    fig = _fig()
    a = _mm_ax(fig, 15, 20, 50, 45)
    assert _units(fig, {"a": a, "t": fig.text(0.5, 0.95, "x")}) == []
    fig = _fig()
    a, b = _mm_ax(fig, 15, 20, 50, 45), _mm_ax(fig, 90, 20, 50, 45)
    doc = {
        "panelist": 1,
        "page": {"width_mm": 160, "height_mm": 80},
        "targets": {"a": {"type": "Axes"}, "b": {"type": "Axes"}},
        "groups": {"panel": {"members": ["a", "b"], "plots": False}},
    }
    assert render_figure(fig, doc, {"a": a, "b": b})["groups"][0]["plots"] is False
    doc["groups"] = {"p1": {"members": ["a"]}, "panel": {"members": ["p1", "b"]}}
    assert {g["name"]: g["plots"] for g in render_figure(fig, doc, {"a": a, "b": b})["groups"]}[
        "panel"
    ] == []
    plt.close(fig)


# --- edits ----------------------------------------------------------------------------------------------------------
def _doc():
    return {
        "panelist": 1,
        "page": {"width_mm": 160, "height_mm": 80},
        "targets": {
            "a": {"type": "Axes"},
            "cb": {"type": "Axes"},
            "b": {"type": "Axes"},
            "t": {"type": "Text"},
        },
        "groups": {"panel": {"members": ["a", "cb", "b", "t"], "translate_mm": [0, 4]}},
    }


def _made():
    d = apply_edit(
        _doc(),
        {
            "op": "batch",
            "edits": [
                {"op": "group", "items": ["a", "cb", "t"], "name": "panel.plot1"},
                {"op": "group", "items": ["b"], "name": "panel.plot2"},
            ],
        },
    )
    assert d["groups"]["panel"]["members"] == ["panel.plot1", "panel.plot2"]
    return d


def test_move_to_puts_an_element_into_another_plot_or_back_to_the_panel_without_moving_it():
    d = apply_edit(_made(), {"op": "move_to", "item": "t", "group": "panel.plot2"})
    assert (
        d["groups"]["panel.plot2"]["members"] == ["b", "t"]
        and "t" not in d["groups"]["panel.plot1"]["members"]
    )
    d = apply_edit(d, {"op": "translate_group", "group": "panel.plot2", "dx_mm": 3, "dy_mm": 0})
    d = apply_edit(
        d, {"op": "move_to", "item": "t", "group": "panel"}
    )  # keeps the 3 mm it moved with plot2
    assert d["groups"]["panel"]["members"][-1] == "t" and d["offsets"]["t"] == [3, 0]
    d = apply_edit(
        d, {"op": "move_to", "item": "b", "group": "panel"}
    )  # plot2 emptied: it goes away
    assert "panel.plot2" not in d["groups"] and d["offsets"]["b"] == [3, 0]


def test_move_to_refuses_unknown_names_and_cycles():
    for e in (
        {"item": "nosuch", "group": "panel"},
        {"item": "t", "group": "nosuch"},
        {"item": "panel", "group": "panel.plot1"},
    ):
        with pytest.raises(ValueError):
            apply_edit(_made(), {"op": "move_to", **e})


def test_plot_level_off_dissolves_the_plots_and_marks_the_panel_on_clears_it():
    d = apply_edit(_made(), {"op": "plot_level", "group": "panel", "on": False})
    assert d["groups"] == {
        "panel": {"members": ["a", "cb", "t", "b"], "translate_mm": [0, 4], "plots": False}
    }
    assert "offsets" not in d  # nothing moved
    d = apply_edit(d, {"op": "plot_level", "group": "panel", "on": True})
    assert "plots" not in d["groups"]["panel"]


def test_the_plots_mark_validates_only_as_false():
    d = _doc()
    d["groups"]["panel"]["plots"] = True
    with pytest.raises(LayoutDocumentError, match="plots"):
        validate(d)
    d["groups"]["panel"]["plots"] = False
    validate(d)
