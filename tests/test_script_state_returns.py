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
