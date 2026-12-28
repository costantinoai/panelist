"""Partial redraw: a patch composited onto the last image must equal a full draw when nothing
overlaps."""

import base64
import io

import matplotlib
import pytest

matplotlib.use("Agg")
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.diff import changed_targets  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402
from panelist.render import Renderer  # noqa: E402
from test_engine import make_doc, make_fig  # noqa: E402


def decode(b64: str) -> np.ndarray:
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(b64)))).copy()


def composite(base: np.ndarray, r: dict) -> np.ndarray:
    """What the canvas does with a partial render: paste the patch at its offset."""
    p = r["patch"]
    out = base.copy()
    out[p["y"] : p["y"] + p["h"], p["x"] : p["x"] + p["w"]] = decode(p["png"])
    return out


def setup(edit, prepare=None):
    """Render, select (`prepare`, background cached while idle), then edit: the order the editor
    uses."""
    fig, t = make_fig()
    doc = make_doc()
    doc["texts"] = []  # no owned texts: these tests move the targets alone
    apply_document(doc, fig, t)
    rend = Renderer(fig, t)
    first = rend.render(doc, 900)
    if prepare:
        rend.prepare(prepare)
        rend.idle()
    new = apply_edit(doc, edit)
    apply_document(new, fig, t)
    return doc, new, rend, decode(first["png"])


def test_patch_composited_equals_a_full_draw_and_is_exact():
    doc, new, rend, before = setup(
        {"op": "place_axes", "target": "left", "rect_mm": [16, 11, 66, 58]}, {"left"}
    )
    fast = rend.render(new, 900, changed_targets(doc, new, rend.dependents))
    assert fast["partial"] and "png" not in fast and fast["patch"]["w"] < 900
    assert fast["exact"] is True  # the left axes overlaps nothing else
    full = rend.render(new, 900, exact=True)
    assert np.array_equal(composite(before, fast), decode(full["png"]))


def test_a_panel_moves_with_its_letter_and_shape_in_a_partial_redraw():
    # a panel with a letter anchored to its plot and a shape that follows it: the move is a partial
    # redraw (it was a full draw), and the patch pasted on the last picture is the picture a full
    # draw gives
    fig, t = make_fig()
    doc = make_doc()
    doc["groups"] = {"panel": {"members": ["left"]}}
    doc["shapes"] = [
        {
            "id": "ring",
            "kind": "ellipse",
            "rect_mm": [30, 20, 12, 8],
            "follow": "panel",
            "style": {"color": "#cc0000"},
        }
    ]
    apply_document(doc, fig, t)
    rend = Renderer(fig, t)
    before = decode(rend.render(doc, 900)["png"])
    rend.prepare({"left"}, doc)
    assert rend.carried == {"panelist:letter-a", "panelist:ring"}
    rend.idle()
    new = apply_edit(doc, {"op": "translate_group", "group": "panel", "dx_mm": 3, "dy_mm": 2})
    apply_document(new, fig, t)
    fast = rend.render(new, 900, changed_targets(doc, new, rend.dependents))
    assert fast["partial"] and fast["exact"] and "png" not in fast
    moved = {o["id"]: o["box"] for o in fast["owned"]}
    full = rend.render(new, 900, exact=True)
    assert np.array_equal(composite(before, fast), decode(full["png"]))
    assert moved == {
        o["id"]: o["box"] for o in full["owned"]
    }  # and the letter and ring are where it has them
    # again from there: the background made after a full draw leaves the new letter and ring out too
    rend.idle()
    again = apply_edit(new, {"op": "translate_group", "group": "panel", "dx_mm": -1, "dy_mm": 1})
    apply_document(again, fig, t)
    fast2 = rend.render(again, 900, changed_targets(new, again, rend.dependents))
    assert fast2["partial"] and np.array_equal(
        composite(decode(full["png"]), fast2), decode(rend.render(again, 900, exact=True)["png"])
    )


def test_a_partial_redraw_keeps_the_boxes_of_the_shapes_it_did_not_draw():
    # an arrow elsewhere on the page is made anew by every apply; after a partial redraw of another
    # panel it is an artist that was never drawn (its head is sized at draw), so its box is the one
    # of its last draw, unchanged
    fig, t = make_fig()
    doc = make_doc()
    doc["texts"] = []
    doc["shapes"] = [
        {
            "id": "arrow",
            "kind": "arrow",
            "points_mm": [[110, 80], [140, 84]],
            "style": {"width_pt": 2},
        }
    ]
    apply_document(doc, fig, t)
    rend = Renderer(fig, t)
    drawn = rend.render(doc, 900)["owned"][0]["box"]
    rend.prepare({"left"}, doc)
    rend.idle()
    new = apply_edit(doc, {"op": "place_axes", "target": "left", "rect_mm": [16, 11, 66, 58]})
    apply_document(new, fig, t)
    fast = rend.render(new, 900, changed_targets(doc, new, rend.dependents))
    assert fast["partial"] and fast["owned"][0]["box"] == drawn
    assert rend.render(new, 900, exact=True)["owned"][0]["box"] == drawn


def test_an_owned_item_moving_outside_the_selection_takes_the_full_path():
    # the selection is prepared without the layout (nothing carried): its letter moving is then a
    # full draw
    doc, new, rend, _ = setup(
        {"op": "place_axes", "target": "left", "rect_mm": [16, 11, 66, 58]}, {"left"}
    )
    with_letter = {**new, "texts": make_doc()["texts"]}
    apply_document(with_letter, rend.fig, rend.targets)
    rend.render(with_letter, 900)
    rend.prepare({"left"})
    rend.idle()
    moved = apply_edit(
        with_letter, {"op": "place_axes", "target": "left", "rect_mm": [18, 12, 66, 58]}
    )
    apply_document(moved, rend.fig, rend.targets)
    assert (
        rend.render(moved, 900, changed_targets(with_letter, moved, rend.dependents))["partial"]
        is False
    )


def test_overlap_makes_a_partial_render_inexact():
    doc, new, rend, _ = setup(
        {"op": "place_axes", "target": "left", "rect_mm": [100, 10, 70, 60]}, {"left"}
    )  # onto "right"
    fast = rend.render(new, 900, changed_targets(doc, new, rend.dependents))
    assert fast["partial"] and fast["exact"] is False


def test_changes_outside_the_prepared_set_take_the_full_path():
    doc, new, rend, _ = setup({"op": "place_axes", "target": "left", "rect_mm": [20, 12, 60, 55]})
    rend.prepare({"right"})
    assert rend.render(new, 900, changed_targets(doc, new, rend.dependents))["partial"] is False
    assert rend.render(new, 900, None)["partial"] is False  # wide change: always full
    rend.prepare({"left"})
    assert rend.render(new, 1000, {"left"})["partial"] is False  # new width: full draw


def test_full_draw_invalidates_the_background():
    doc, new, rend, _ = setup({"op": "translate_group", "group": "b", "dx_mm": 2, "dy_mm": 0})
    rend.prepare({"note"})
    rend.idle()
    rend.render(new, 900, exact=True)
    assert rend.background is None and rend.has_idle_work()


# what the editor asks for a moment after an inexact partial redraw: the same layout, drawn exactly
REFRESH = {"changed": set(), "unchanged": True, "exact": True}


def test_a_change_beyond_the_selection_drops_the_background():
    # moving the selection: the background without it is still right, also after an exact redraw
    doc, new, rend, _ = setup(
        {"op": "translate_target", "target": "note", "dx_mm": 3, "dy_mm": 2}, {"note"}
    )
    rend.render(new, 900, changed_targets(doc, new, rend.dependents))
    rend.render(new, 900, **REFRESH)
    assert rend.background is not None and not rend.has_idle_work()
    # another plot moved, or another size: what the background holds changed
    moved = apply_edit(new, {"op": "place_axes", "target": "right", "rect_mm": [100, 10, 70, 60]})
    apply_document(moved, rend.fig, rend.targets)
    rend.render(moved, 900, changed_targets(new, moved, rend.dependents))
    assert rend.background is None and rend.has_idle_work()
    rend.idle()
    rend.render(moved, 700, set())
    assert rend.background is None


def draws(rend) -> list:
    """Counts the draws of the whole page from now on (one entry each)."""
    seen = []
    rend.fig.canvas.mpl_connect("draw_event", seen.append)
    return seen


def test_moves_after_an_exact_redraw_draw_the_selection_only_and_the_same_picture():
    """Move, exact redraw, move again: the second move needs no new background (on a figure with
    large scatters each whole draw takes seconds), and shows what a full draw shows."""
    one = {"op": "place_axes", "target": "left", "rect_mm": [30, 10, 80, 60]}  # over the other plot
    doc, new, rend, _ = setup(one, {"left"})
    whole = draws(rend)
    fast = rend.render(new, 900, changed_targets(doc, new, rend.dependents))
    assert fast["partial"] and not fast["exact"] and len(whole) == 0
    page = decode(rend.render(new, 900, **REFRESH)["png"])
    assert len(whole) == 1 and not rend.has_idle_work()
    # away from the other plot again
    back = apply_edit(new, {**one, "rect_mm": [15, 10, 60, 60]})
    apply_document(back, rend.fig, rend.targets)
    fast = rend.render(back, 900, changed_targets(new, back, rend.dependents))
    assert fast["partial"] and len(whole) == 1
    # it overlaps nothing where it is now, so the picture is exact although it left an overlap: the
    # editor asks for no whole draw after it
    assert fast["exact"]
    assert np.array_equal(composite(page, fast), decode(rend.render(back, 900, exact=True)["png"]))


def test_render_scale_is_exact_when_the_figure_width_has_round_off():
    """A compiled layout sets the figure to e.g. 176.9999999998 mm; Agg sizes its buffer with int(),
    so a naive dpi gives a buffer one pixel short and a px_per_mm that disagrees with the renderer's
    own scale: texts (renderer pixels) then drift from Axes frames (figure fractions) by 1/width."""
    fig, t = make_fig()
    doc = make_doc()
    apply_document(doc, fig, t)
    w_mm = doc["page"]["width_mm"] - 2e-10
    fig.set_size_inches(w_mm / 25.4, fig.get_size_inches()[1])
    naive = [
        w
        for w in range(400, 4001)
        if int(w_mm / 25.4 * (w / (doc["page"]["width_mm"] / 25.4))) != w
    ]
    assert naive, "the round-off case must exist for this test to mean anything"
    rend = Renderer(fig, t)
    for w in naive[:3]:
        r = rend.render(doc, w)
        assert r["size_px"][0] == w  # the buffer is the width asked for
        assert abs(r["px_per_mm"] - fig.dpi / 25.4) < 1e-9  # one scale for boxes and frames
        assert r["targets"]["left"]["rect_mm"] == [
            15.0,
            10.0,
            70.0,
            60.0,
        ]  # the placed rect, exactly


def test_an_axes_legend_moves_once_with_its_axes_in_a_group():
    """Ownership contract 2: a legend drawn by an Axes follows that Axes; a group holding both must
    not move the legend a second time (it moved 20 mm for a 10 mm group move).
    """
    from panelist.compiler import compile_document
    from panelist.serve import load_module

    fig, t = make_fig()
    t["leg"] = fig.axes[0].get_legend()
    doc = make_doc()
    doc["texts"] = []
    doc["targets"]["leg"] = {"type": "Legend"}
    doc["groups"] = {"p": {"members": ["left", "leg"]}}
    mod = load_module(compile_document(doc))
    mod.apply_layout(fig, t)
    fig.canvas.draw()
    x_ax, x_leg = fig.axes[0].get_window_extent().x0, t["leg"].get_window_extent().x0
    moved = load_module(
        compile_document(
            apply_edit(doc, {"op": "translate_group", "group": "p", "dx_mm": 10, "dy_mm": 0})
        )
    )
    moved.apply_layout(fig, t)
    fig.canvas.draw()
    px_per_mm = fig.dpi / 25.4
    assert abs((fig.axes[0].get_window_extent().x0 - x_ax) / px_per_mm - 10) < 0.01
    assert abs((t["leg"].get_window_extent().x0 - x_leg) / px_per_mm - 10) < 0.01


def test_frames_are_measured_from_the_page_top_when_the_buffer_height_is_fractional():
    """Agg cuts the buffer height to whole pixels, so measuring rows from the buffer's bottom put a
    180 x 90 mm page at 401 px (200.5 px tall) half a pixel (0.22 mm) off; re-placing an Axes at its
    reported rect then moved it. Geometry must be in mm from the page top, whatever the buffer
    height.
    """
    fig, t = make_fig()
    doc = make_doc()
    apply_document(doc, fig, t)
    r = Renderer(fig, t).render(doc, 401)
    assert (
        r["size_px"] == [401, 200] and abs(r["top_px"] - 0.5) < 0.01
    )  # 0.5 px, plus the 1e-3 px dpi nudge
    assert r["targets"]["left"]["rect_mm"] == [15.0, 10.0, 70.0, 60.0]  # exactly the placed rect


def test_a_legend_anchored_in_figure_coordinates_still_moves_with_its_group():
    """A legend drawn by an Axes but anchored in figure coordinates is not carried by
    the Axes, so a group move must move it itself (it stayed put after the first legend fix)."""
    from panelist.compiler import compile_document
    from panelist.serve import load_module

    fig, t = make_fig()
    t["leg"] = fig.axes[0].legend(
        loc="upper left", bbox_to_anchor=(0.1, 0.9), bbox_transform=fig.transFigure
    )
    doc = make_doc()
    doc["texts"] = []
    doc["targets"]["leg"] = {"type": "Legend"}
    doc["groups"] = {"p": {"members": ["left", "leg"]}}
    load_module(compile_document(doc)).apply_layout(fig, t)
    fig.canvas.draw()
    x_leg = t["leg"].get_window_extent().x0
    moved = apply_edit(doc, {"op": "translate_group", "group": "p", "dx_mm": 10, "dy_mm": 0})
    load_module(compile_document(moved)).apply_layout(fig, t)
    fig.canvas.draw()
    assert abs((t["leg"].get_window_extent().x0 - x_leg) / (fig.dpi / 25.4) - 10) < 0.01


def test_moving_an_axes_remeasures_the_legend_it_carries():
    """A legend drawn by an Axes moves with it; when only the Axes changed, the legend's reported
    box must still follow (it stayed at its old place, wrong for hit-testing and group boxes).
    """
    fig, t = make_fig()
    t["leg"] = fig.axes[0].get_legend()
    doc = make_doc()
    doc["texts"] = []
    doc["targets"]["leg"] = {"type": "Legend"}
    apply_document(doc, fig, t)
    rend = Renderer(fig, t)
    first = rend.render(doc, 900)
    x0 = first["targets"]["leg"]["box"][0]
    new = apply_edit(
        doc, {"op": "place_axes", "target": "left", "rect_mm": [25, 10, 70, 60]}
    )  # 10 mm right
    apply_document(new, fig, t)
    r = rend.render(new, 900, changed_targets(doc, new, rend.dependents))
    assert changed_targets(doc, new) == {"left"}
    assert abs((r["targets"]["leg"]["box"][0] - x0) / r["px_per_mm"] - 10) < 0.1


def test_moving_a_carried_legend_remeasures_its_axes():
    """A legend outside its Axes is part of that Axes' drawn extent; moving only the legend
    must re-measure the Axes box too (it kept its old width)."""
    fig, t = make_fig()
    t["leg"] = fig.axes[0].legend(
        loc="upper left", bbox_to_anchor=(1.02, 1.0)
    )  # outside, carried by the Axes
    doc = make_doc()
    doc["texts"] = []
    doc["targets"]["leg"] = {"type": "Legend"}
    apply_document(doc, fig, t)
    rend = Renderer(fig, t)
    w0 = rend.render(doc, 900)["targets"]["left"]["box"][2]
    new = apply_edit(doc, {"op": "translate_target", "target": "leg", "dx_mm": 10, "dy_mm": 0})
    apply_document(new, fig, t)
    r = rend.render(new, 900, changed_targets(doc, new, rend.dependents))
    fig.canvas.draw()
    true_w = fig.axes[0].get_tightbbox(fig.canvas.get_renderer()).width
    assert (
        abs(r["targets"]["left"]["box"][2] - true_w) < 0.2
        and abs(r["targets"]["left"]["box"][2] - w0) > 5
    )


def _carried_legend(kind):
    import matplotlib.transforms as mtrans

    fig, t = make_fig()
    ax = fig.axes[0]
    anchors = {
        "offset_copy": ((1.0, 1.0), mtrans.offset_copy(ax.transAxes, fig=fig, x=5, units="points")),
        "default_transform": ((1.02, 1.0), None),
        "data_coords": ((0.5, 0.5), ax.transData),
    }
    where, transform = anchors[kind]
    t["leg"] = ax.legend(loc="upper left", bbox_to_anchor=where, bbox_transform=transform)
    doc = make_doc()
    doc["texts"] = []
    doc["targets"]["leg"] = {"type": "Legend"}
    doc["groups"] = {"p": {"members": ["left", "leg"]}}
    return fig, t, doc


@pytest.mark.parametrize("kind", ["offset_copy", "default_transform", "data_coords"])
def test_a_legend_anchored_on_its_axes_moves_once_and_keeps_its_anchor_transform(kind):
    """Only an anchor transform that *was* ax.transAxes counted as carried, so the legend of
    bbox_to_anchor=(1.02, 1) (default transform), offset_copy(ax.transAxes, ...) or transData moved
    twice with its group (20 mm for 10 mm). It must move once, its own offset must still apply, and
    undo must restore the original anchor and transform (the 5 pt offset of offset_copy is not baked
    into Axes fractions).
    """
    fig, t, doc = _carried_legend(kind)
    leg, ax = t["leg"], fig.axes[0]
    original = (tuple(leg._bbox_to_anchor._bbox.bounds), leg._bbox_to_anchor._transform)
    apply_document(doc, fig, t)
    fig.canvas.draw()
    k = fig.dpi / 25.4
    x_ax, x_leg = ax.get_window_extent().x0, leg.get_window_extent().x0
    moved = apply_edit(doc, {"op": "translate_group", "group": "p", "dx_mm": 10, "dy_mm": 0})
    for _ in range(2):  # applying twice changes nothing
        apply_document(moved, fig, t)
        fig.canvas.draw()
        assert abs((ax.get_window_extent().x0 - x_ax) / k - 10) < 0.01
        assert abs((leg.get_window_extent().x0 - x_leg) / k - 10) < 0.01
    own = apply_edit(moved, {"op": "translate_target", "target": "leg", "dx_mm": 5, "dy_mm": -3})
    apply_document(own, fig, t)
    fig.canvas.draw()
    assert abs((leg.get_window_extent().x0 - x_leg) / k - 15) < 0.01
    assert leg._bbox_to_anchor._transform is original[1]
    apply_document(doc, fig, t)  # undo to the start
    fig.canvas.draw()
    assert abs(leg.get_window_extent().x0 - x_leg) < 0.01
    assert (
        np.allclose(leg._bbox_to_anchor._bbox.bounds, original[0])
        and leg._bbox_to_anchor._transform is original[1]
    )


@pytest.mark.parametrize(
    "start, dx, dy",
    [((1.5, 0.5), 1, 0), ((-0.3, 0.5), -1, 0), ((0.5, 1.3), 0, -1), ((0.5, -0.3), 0, 1)],
)
def test_a_partial_redraw_of_a_text_wholly_off_the_page_sends_no_patch(start, dx, dy):
    """A figure text entirely outside the page, prepared and moved further out, made the partial
    redraw encode an empty image (ValueError: cannot write empty image). Nothing visible changed:
    the render succeeds without a patch, and moving the text back onto the page redraws it."""
    fig, t = make_fig()
    ow, oh = (
        v * 25.4 for v in fig.get_size_inches()
    )  # the script's own figure: kept in mm on the page
    t["far"] = fig.text(*start, "far away")
    doc = make_doc()
    doc["texts"] = []
    doc["targets"]["far"] = {"type": "Text"}
    apply_document(doc, fig, t)
    rend = Renderer(fig, t)
    rend.render(doc, 600)
    rend.prepare({"far"})
    rend.idle()
    new = apply_edit(doc, {"op": "translate_target", "target": "far", "dx_mm": dx, "dy_mm": dy})
    apply_document(new, fig, t)
    r = rend.render(new, 600, changed_targets(doc, new))
    assert r["partial"] and "patch" not in r and "png" not in r
    W, H = doc["page"]["width_mm"], doc["page"]["height_mm"]
    back = apply_edit(
        new,
        {
            "op": "translate_target",
            "target": "far",
            "dx_mm": W / 2 - start[0] * ow - dx,
            "dy_mm": H / 2 - (1 - start[1]) * oh - dy,
        },
    )  # to the page centre; page y runs down
    apply_document(back, fig, t)
    r = rend.render(back, 600, changed_targets(new, back))
    assert r["patch"]["w"] > 0 and r["patch"]["h"] > 0 and r["targets"]["far"]["box"]


def test_deciding_whether_a_legend_is_carried_leaves_its_axes_as_it_was():
    """The carried check nudges the Axes and puts it back: its stored positions (original and
    active, read raw so nothing recomputes them) and its layout flag are exactly as before."""
    from panelist.compiler import compile_document
    from panelist.serve import load_module

    fig, t, doc = _carried_legend("default_transform")
    ax = fig.axes[0]
    ax.set_aspect(0.5)
    fig.canvas.draw()  # the active position now differs from the original

    def raw():
        return (ax._originalPosition.bounds, ax._position.bounds, ax.get_in_layout())

    before = raw()
    assert before[0] != before[1] and before[2] is True
    assert load_module(compile_document(doc))._carried_by_axes(t["leg"]) is True
    assert raw() == before


def test_a_full_draw_sends_only_the_pixels_that_changed_to_a_caller_that_says_what_it_shows():
    # nothing is prepared, so moving the right plot a little is a full draw; a canvas in step gets
    # the rectangle around the changed pixels, and pasting it on its picture gives the page a full
    # draw gives
    fig, t = make_fig()
    doc = make_doc()
    apply_document(doc, fig, t)
    rend = Renderer(fig, t)
    first = rend.render(doc, 900)
    new = apply_edit(doc, {"op": "place_axes", "target": "right", "rect_mm": [107, 12, 66, 56]})
    apply_document(new, fig, t)
    r = rend.render(new, 900, changed_targets(doc, new, rend.dependents), have=first["picture"])
    assert not r["partial"] and r["exact"] and "png" not in r
    assert 400 < r["patch"]["x"] and r["patch"]["w"] < 500  # the right half of the page only
    shown = composite(decode(first["png"]), r)
    fresh_fig, fresh_t = make_fig()
    apply_document(new, fresh_fig, fresh_t)
    assert np.array_equal(shown, decode(Renderer(fresh_fig, fresh_t).render(new, 900)["png"]))
    # the same page drawn again in full (an exact refresh): no pixel differs, no image
    again = rend.render(new, 900, exact=True, have=r["picture"])
    assert "png" not in again and "patch" not in again
    # a caller that does not say what it shows gets the whole page, as before
    assert np.array_equal(decode(rend.render(new, 900, exact=True)["png"]), shown)


def test_a_full_draw_that_changes_most_of_the_page_is_sent_whole():
    fig, t = make_fig()
    doc = make_doc()
    apply_document(doc, fig, t)
    rend = Renderer(fig, t)
    first = rend.render(doc, 900)
    new = {
        **doc,
        "frame": {"offset_mm": [0, 0], "scale": [1, 1]},
        "styles": {**doc["styles"], "all_text": True},
        "place": [
            {"target": "left", "rect_mm": [12, 14, 60, 50]},
            {"target": "right", "rect_mm": [100, 20, 70, 60]},
        ],
    }
    apply_document(new, fig, t)
    r = rend.render(new, 900, None, have=first["picture"])
    assert "png" in r and "patch" not in r


def test_a_partial_patch_is_part_of_the_picture_the_next_full_draw_is_compared_with():
    # after a partial redraw the canvas shows the patch on the old picture: a full draw of the same
    # layout (the exact refresh) then differs in no pixel when the patch was exact
    doc, new, rend, before = setup(
        {"op": "place_axes", "target": "left", "rect_mm": [16, 11, 66, 58]}, {"left"}
    )
    fast = rend.render(new, 900, changed_targets(doc, new, rend.dependents), have=rend.picture)
    assert fast["partial"] and fast["exact"]
    refresh = rend.render(new, 900, exact=True, have=fast["picture"])
    assert "png" not in refresh and "patch" not in refresh


def same_boxes(a, b) -> bool:
    """Whether two lists of boxes ([x, y, w, h] in pixels, or None for a text not shown) are the
    same to a hundredth of a pixel."""
    return len(a) == len(b) and all(
        (p is None and q is None)
        or (p is not None and q is not None and np.allclose(p, q, atol=0.01))
        for p, q in zip(a, b)
    )


def subfigure_fig():
    """A plot in a subfigure and a figure text, both named: moving either changes a box the
    render reports for something no target names (the subfigure) or lists among the figure's
    texts."""
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(5, 3))
    left, right = fig.subfigures(1, 2)
    free = left.subplots()
    free.plot([0, 1], [0, 1])
    inner = right.subplots()
    inner.plot([0, 1], [1, 0])
    right.suptitle("In a subfigure")
    note = fig.text(0.5, 0.02, "A note", ha="center")
    return fig, {"free": free, "inner": inner, "note": note}


SUBFIGURE_DOC = {
    "panelist": 1,
    "page": {"width_mm": 127, "height_mm": 76.2},
    "targets": {"free": {"type": "Axes"}, "inner": {"type": "Axes"}, "note": {"type": "Text"}},
}


@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize(
    "edit, names",
    [
        ({"op": "place_axes", "target": "inner", "rect_mm": [70, 6, 40, 30]}, ["inner"]),
        ({"op": "translate_target", "target": "note", "dx_mm": 12, "dy_mm": -8}, ["note"]),
    ],
)
def test_boxes_of_unnamed_artists_and_figure_texts_follow_a_moved_target(edit, names, partial):
    """After one target moved (a full draw of the changed targets, or a partial redraw of the
    selection), the report's boxes for what no target names and for the figure's texts are those
    a fresh figure reports: they were only measured again after a whole-page change."""
    fig, t = subfigure_fig()
    apply_document(SUBFIGURE_DOC, fig, t)
    rend = Renderer(fig, t)
    first = rend.render(SUBFIGURE_DOC, 600)
    # the selection is prepared for a partial redraw, or nothing is (a full draw)
    if partial:
        rend.prepare(names)
        rend.idle()
    new = apply_edit(SUBFIGURE_DOC, edit)
    apply_document(new, fig, t)
    out = rend.render(new, 600, changed_targets(SUBFIGURE_DOC, new, rend.dependents))
    assert out["partial"] == partial
    # a fresh figure with the same layout
    fresh_fig, fresh_t = subfigure_fig()
    apply_document(new, fresh_fig, fresh_t)
    fresh = Renderer(fresh_fig, fresh_t).render(new, 600)
    texts = lambda r: [ft["box"] for ft in r["figure_texts"]]  # noqa: E731
    assert same_boxes(out["unbound"], fresh["unbound"])
    assert same_boxes(texts(out), texts(fresh))
    # and they did change with the move, so the comparison above means something
    assert not (
        same_boxes(first["unbound"], fresh["unbound"]) and same_boxes(texts(first), texts(fresh))
    )
