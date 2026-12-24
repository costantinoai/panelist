"""What the plotting code set comes back exactly when a layout stops changing it, on the same live
figure (the editor's route), for state beyond plain properties: scales and their parameters, the
layout engine, legend entries, dash patterns, a tick label's own colour; and what the layout draws
does not depend on the order of earlier applies.
"""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from matplotlib import ticker  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402


def _doc(targets=None, **extra):
    return {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {n: {"type": k} for n, k in (targets or {"a": "Axes"}).items()},
        **extra,
    }


def _fig(**kw):
    fig, ax = plt.subplots(figsize=(6, 4), **kw)
    ax.plot([1, 10, 100], [1, 10, 100], label="left", color="blue")
    ax.plot([1, 10, 100], [100, 10, 1], label="right", color="green")
    ax.set(xlim=(1, 100), ylim=(1, 100), title="Source title")
    return fig, {"a": ax, "leg": ax.legend(title="Source legend")}


def _apply(doc, fig, t):
    load_module(compile_document(doc)).apply_layout(fig, {k: t[k] for k in doc["targets"]})


@pytest.fixture(autouse=True)
def _close():
    yield
    plt.close("all")


def test_a_new_scale_keeps_its_own_locator():
    fig, t = _fig()
    _apply(_doc(ticks={"a": {"x": {"scale": "log"}}}), fig, t)
    assert isinstance(t["a"].xaxis.get_major_locator(), ticker.LogLocator)


def test_the_scripts_symlog_parameters_come_back():
    fig, t = _fig()
    t["a"].set_xscale("symlog", linthresh=17, base=2)
    _apply(_doc(ticks={"a": {"x": {"scale": "linear"}}}), fig, t)
    _apply(_doc(), fig, t)
    tr = t["a"].xaxis.get_transform()
    assert (tr.linthresh, tr.base) == (17, 2)


def test_keep_gives_the_scripts_layout_engine_back():
    fig, t = _fig(layout="constrained")
    engine = fig.get_layout_engine()
    _apply(_doc(), fig, t)
    _apply(_doc(layout_engine="keep"), fig, t)
    assert fig.get_layout_engine() is engine and t["a"].get_in_layout()


def test_legend_columns_keep_entry_and_title_styles():
    fig, t = _fig()
    t["leg"].get_texts()[0].set_color("red")
    t["leg"].get_title().set_fontsize(20)
    _apply(_doc({"a": "Axes", "leg": "Legend"}, legends={"leg": {"ncols": 2}}), fig, t)
    assert (t["leg"].get_texts()[0].get_color(), t["leg"].get_title().get_fontsize()) == ("red", 20)


def test_a_rebuilt_legend_stays_in_its_corner():
    fig, t = _fig()
    fig.canvas.draw()
    before = t["leg"].get_window_extent()
    _apply(_doc({"a": "Axes", "leg": "Legend"}, legends={"leg": {"ncols": 2}}), fig, t)
    fig.canvas.draw()
    after = t["leg"].get_window_extent()
    ax = t["a"].get_window_extent()
    assert ax.x0 <= after.x0 and after.y1 <= ax.y1 + 1 and abs(after.y1 - before.y1) < 30


def test_reapplying_columns_and_series_remembers_no_more():
    fig, t = _fig()
    doc = _doc(
        {"a": "Axes", "leg": "Legend"},
        legends={"leg": {"ncols": 2}},
        series={"a": {"left": {"color": "#ffaa00"}}},
    )
    _apply(doc, fig, t)
    n = len(fig._panelist_look)
    for _ in range(4):
        _apply(doc, fig, t)
    assert len(fig._panelist_look) == n


def test_columns_back_to_the_scripts_draw_the_scripts_legend():
    live, lt = _fig()
    fresh, ft = _fig()
    _apply(_doc({"a": "Axes", "leg": "Legend"}, legends={"leg": {"ncols": 2}}), live, lt)
    _apply(_doc({"a": "Axes", "leg": "Legend"}, legends={"leg": {"ncols": 1}}), live, lt)
    _apply(_doc({"a": "Axes", "leg": "Legend"}, legends={"leg": {"ncols": 1}}), fresh, ft)
    for f in (live, fresh):
        f.canvas.draw()
    assert np.array_equal(
        np.asarray(live.canvas.buffer_rgba()), np.asarray(fresh.canvas.buffer_rgba())
    )


def test_a_custom_dash_comes_back():
    fig, t = _fig()
    line = t["a"].lines[0]
    line.set_linestyle((1, (1, 5)))
    own = line._unscaled_dash_pattern
    _apply(_doc(series={"a": {"left": {"linestyle": "dotted"}}}), fig, t)
    _apply(_doc(), fig, t)
    assert line._unscaled_dash_pattern == own


def test_every_line_has_its_own_key():
    from panelist.apply import runtime

    fig, t = _fig()
    t["a"].lines[0].set_label("#1")  # looks like the second line's place key: not a usable label
    t["a"].lines[1].set_label("_private")
    keys = runtime()._lines_by_key(t["a"])
    assert sorted(keys) == ["#0", "#1"] and keys["#1"] is t["a"].lines[1]


def test_a_figure_legend_key_follows_its_line():
    fig, t = _fig()
    legend = fig.legend(handles=[t["a"].lines[0]])
    _apply(_doc(series={"a": {"left": {"color": "#ffaa00"}}}), fig, t)
    assert legend.legend_handles[0].get_color() == "#ffaa00"


def test_a_tick_labels_own_colour_comes_back():
    fig, t = _fig()
    fig.canvas.draw()
    label = t["a"].xaxis.get_major_ticks()[1].label1
    label.set_color("magenta")
    _apply(_doc(overrides=[{"target": "a", "role": "tick_label", "color": "#00aa00"}]), fig, t)
    assert label.get_color() == "#00aa00"
    _apply(_doc(), fig, t)
    assert label.get_color() == "magenta"


def test_an_anchored_text_has_its_box():
    fig, t = _fig()
    _apply(
        _doc(
            texts=[
                {
                    "id": "n",
                    "text": "note",
                    "anchor": {"target": "a", "point": [0, 1]},
                    "box": {"fill": "#ff0000"},
                }
            ]
        ),
        fig,
        t,
    )
    note = next(a for a in fig.get_children() if a.get_gid() == "panelist:n")
    assert note.get_bbox_patch() is not None


def test_unknown_keys_of_any_type_are_a_binding_error():
    fig, t = _fig()
    mod = load_module(compile_document(_doc()))
    with pytest.raises(mod.LayoutBindingError, match="unknown target"):
        mod.apply_layout(fig, {"a": t["a"], 3: t["leg"], "oops": t["leg"]})


def test_a_text_in_plot_coordinates_survives_a_page_of_another_size():
    """A page a hair off the script's own size (rounded mm) must not make a text in plot coordinates
    movable: the second apply refused it before."""
    fig, t = _fig()
    note = t["a"].text(0.1, 0.1, "n = 3", transform=t["a"].transAxes)
    doc = _doc({"a": "Axes", "note": "Text"})
    doc["page"] = {"width_mm": 152.5, "height_mm": 101.6}
    for _ in range(2):
        _apply(doc, fig, {**t, "note": note})
    assert note.get_position() == (0.1, 0.1)


def test_twinned_axes_moved_together_come_back_exactly():
    """matplotlib moves twinned axes together: both must keep the position from before the first
    move."""
    fig, t = _fig()
    twin = t["a"].twinx()
    own = (t["a"].get_position().bounds, twin.get_position().bounds)
    targets = {"a": t["a"], "twin": twin}
    moved = _doc(
        {"a": "Axes", "twin": "Axes"},
        groups={"p": {"members": ["a", "twin"], "translate_mm": [3.0, 2.0]}},
    )
    _apply(moved, fig, targets)
    _apply(_doc({"a": "Axes", "twin": "Axes"}), fig, targets)
    assert (t["a"].get_position().bounds, twin.get_position().bounds) == own


def _marker_fig():
    """Two lines with markers the script did not colour: each marker follows its line's colour."""
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot([0, 1], [0, 1], marker="o", label="one", color="#1f77b4")
    ax.plot([0, 1], [1, 0], marker="s", label="two", color="#ff7f0e")
    ax.legend()
    return fig, {"a": ax}


def _line_colours(line):
    """A line's colour, marker face colour and marker edge colour, as hex."""
    hexed = matplotlib.colors.to_hex
    return (
        hexed(line.get_color()),
        hexed(line.get_markerfacecolor()),
        hexed(line.get_markeredgecolor()),
    )


def test_a_series_colour_gives_the_marker_colours_back():
    fig, t = _marker_fig()
    _apply(_doc(series={"a": {"one": {"color": "#cc0000"}}}), fig, t)
    assert _line_colours(t["a"].lines[0]) == ("#cc0000",) * 3
    # the layout drops the colour: line and markers are the script's again, in the plot and its
    # legend key
    _apply(_doc(), fig, t)
    assert _line_colours(t["a"].lines[0]) == ("#1f77b4",) * 3
    assert _line_colours(t["a"].get_legend().legend_handles[0]) == ("#1f77b4",) * 3


def test_a_palette_of_the_scripts_colours_in_another_order_keeps_markers_with_their_lines():
    fig, t = _marker_fig()
    swapped = {"figure": {"palette": {"name": "swapped", "colors": ["#ff7f0e", "#1f77b4"]}}}
    _apply(_doc(look=swapped), fig, t)
    # each line takes the other's colour, and its markers and legend key go with it
    for i, want in enumerate(["#ff7f0e", "#1f77b4"]):
        assert _line_colours(t["a"].lines[i]) == (want,) * 3
        assert _line_colours(t["a"].get_legend().legend_handles[i]) == (want,) * 3
    # without the palette the script's colours are back
    _apply(_doc(), fig, t)
    for i, want in enumerate(["#1f77b4", "#ff7f0e"]):
        assert _line_colours(t["a"].lines[i]) == (want,) * 3


@pytest.mark.parametrize("side", ["left", "right"])
def test_the_offset_text_comes_back_with_the_tick_labels(side):
    # an axis with an offset text ('1e6'), its labels on either side
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot([0, 1], [1e6, 2e6])
    if side == "right":
        ax.yaxis.tick_right()
    offset = ax.yaxis.get_offset_text()
    _apply(_doc(look={"figure": {"show": {"tick_labels": False}}}), fig, {"a": ax})
    assert not offset.get_visible()
    _apply(_doc(), fig, {"a": ax})
    assert offset.get_visible()


def test_the_offset_text_colour_comes_back_with_the_tick_labels():
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot([0, 1], [1e6, 2e6])
    offset = ax.yaxis.get_offset_text()
    own = offset.get_color(), offset.get_fontsize()
    styled = {"roles": {"tick_label": {"size": 6, "color": "#00aa00"}}, "apply_to": ["a"]}
    _apply(_doc(styles=styled), fig, {"a": ax})
    assert (offset.get_color(), offset.get_fontsize()) == ("#00aa00", 6)
    _apply(_doc(), fig, {"a": ax})
    assert (offset.get_color(), offset.get_fontsize()) == own


def test_a_view_kept_under_a_new_scale_does_not_keep_that_scales_limits():
    # data below zero: a log scale moves the y limits
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot([1, 2, 3, 4], [-1.0, 0.5, 2.0, 3.0])
    fig.canvas.draw()
    own = ax.get_ylim()
    cropped = {"a": {"xlim": [1.5, 3.5], "typed": True}}
    # the first layout this figure sees crops x and puts y on a log scale
    _apply(_doc(views=cropped, ticks={"a": {"y": {"scale": "log"}}}), fig, {"a": ax})
    fig.canvas.draw()
    assert ax.get_ylim() != own
    # without the scale, y shows the script's own limits again; the crop stays
    _apply(_doc(views=cropped), fig, {"a": ax})
    fig.canvas.draw()
    assert ax.get_yscale() == "linear"
    assert ax.get_ylim() == pytest.approx(own)
    assert ax.get_xlim() == (1.5, 3.5)
    # and without the crop, x too
    _apply(_doc(), fig, {"a": ax})
    fig.canvas.draw()
    assert ax.get_xlim() == pytest.approx((0.85, 4.15)) and ax.get_ylim() == pytest.approx(own)


def _shared_fig():
    """Two plots sharing their x axis: one scale, one pair of limits, one set of locators."""
    fig, (top, bottom) = plt.subplots(2, 1, sharex=True, figsize=(6, 4))
    top.plot([0, 10], [0, 1])
    bottom.plot([0, 10], [1, 0])
    fig.canvas.draw()
    return fig, {"a": top, "b": bottom}


def _x_state(ax):
    """What a shared x axis shows: its scale, its limits and where its ticks are."""
    ax.figure.canvas.draw()
    return ax.get_xscale(), tuple(ax.get_xlim()), list(ax.get_xticks())


def test_ticks_set_through_two_plots_sharing_an_axis_come_back_as_the_scripts():
    fig, t = _shared_fig()
    targets = {"a": "Axes", "b": "Axes"}
    own = _x_state(t["a"])
    # the layout sets the shared axis's ticks through one plot, then through both
    _apply(_doc(targets, ticks={"a": {"x": {"step": 5}}}), fig, t)
    _apply(_doc(targets, ticks={"a": {"x": {"step": 5}}, "b": {"x": {"step": 2.5}}}), fig, t)
    assert _x_state(t["a"])[2] != own[2]
    # without them both plots show the script's ticks again, not the first plot's
    _apply(_doc(targets), fig, t)
    assert _x_state(t["a"]) == own and _x_state(t["b"]) == own
    assert isinstance(t["a"].xaxis.get_major_locator(), ticker.AutoLocator)


def test_scales_set_through_two_plots_sharing_an_axis_come_back_as_the_scripts():
    fig, t = _shared_fig()
    targets = {"a": "Axes", "b": "Axes"}
    own = _x_state(t["a"])
    both = {"a": {"x": {"scale": "symlog"}}, "b": {"x": {"scale": "log"}}}
    _apply(_doc(targets, ticks=both), fig, t)
    assert t["a"].get_xscale() == "log"  # the later one wins: the plots have one scale
    _apply(_doc(targets), fig, t)
    assert _x_state(t["a"]) == own and _x_state(t["b"]) == own
