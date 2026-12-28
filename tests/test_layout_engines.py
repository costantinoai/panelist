"""A script's own layout engine (constrained, compressed, tight) on a figure that was never drawn: a
layout that switches it off starts from where the script shows its plots, not from matplotlib's
default positions; a layout that keeps it leaves it alone."""

import warnings

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.inventory import inventory  # noqa: E402

W, H = 152.4, 101.6  # the script's page in mm (6 x 4 in)
ENGINES = ("constrained", "compressed", "tight")


def build(engine):
    """Four plots with labels wide enough for the engine to move them, a colorbar and a suptitle;
    not drawn yet, as a plotting script leaves it before savefig."""
    fig, axs = plt.subplots(2, 2, layout=engine, figsize=(6, 4))
    for ax in axs.flat:
        ax.plot([0, 1])
        ax.set(ylabel="long\nlabel", title="t")
    fig.colorbar(axs[0, 1].scatter([0, 1], [0, 1], c=[0, 1]), ax=axs[0, 1])
    fig.suptitle("S")
    return fig, {"a": axs[0, 0]}


def doc(**extra):
    """The starter layout of that figure (its page and one target), plus `extra`."""
    page = {"width_mm": W, "height_mm": H}
    return {"panelist": 1, "page": page, "targets": {"a": {"type": "Axes"}}, **extra}


def pixels(fig):
    fig.canvas.draw()
    return np.asarray(fig.canvas.buffer_rgba()).copy()


def mm(fig):
    """Every plot's position as drawn, as (left, bottom, width, height) in mm of the script's
    page."""
    fig.canvas.draw()
    return np.array([ax.get_position().bounds for ax in fig.axes]) * [W, H, W, H]


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("keep", ["none", "keep"])
def test_a_layout_that_places_nothing_draws_the_script_s_own_picture(engine, keep):
    script = pixels(build(engine)[0])
    fig, t = build(engine)
    apply_document(doc(layout_engine=keep), fig, t)
    assert np.array_equal(pixels(fig), script)


@pytest.mark.parametrize("engine", ENGINES)
def test_applying_twice_changes_nothing(engine):
    fig, t = build(engine)
    apply_document(doc(offsets={"a": [5, 0]}), fig, t)
    once = pixels(fig)
    apply_document(doc(offsets={"a": [5, 0]}), fig, t)
    assert np.array_equal(pixels(fig), once)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_move_starts_from_where_the_script_shows_the_plot(engine):
    script, _ = build(engine)
    fig, t = build(engine)
    # 5 mm to the right: that plot only, by exactly that much
    apply_document(doc(offsets={"a": [5, 0]}), fig, t)
    drawn = mm(script)
    moved = mm(fig) - drawn
    assert moved[0] == pytest.approx([5, 0, 0, 0]) and moved[1:] == pytest.approx(0)
    # placed, then the placement removed: back where the script shows it
    apply_document(doc(place=[{"target": "a", "rect_mm": [20, 20, 30, 30]}]), fig, t)
    assert mm(fig)[0] == pytest.approx([20, H - 50, 30, 30])
    apply_document(doc(), fig, t)
    assert mm(fig) == pytest.approx(drawn)


def test_plots_in_subfigures_start_from_where_the_script_shows_them():
    def subfigures():
        fig = plt.figure(figsize=(6, 4), layout="constrained")
        left, right = fig.subfigures(1, 2, width_ratios=[1, 2])
        left.subplots(2, 1)[0].set_ylabel("long\nlabel")
        right.suptitle("Right")
        ax = right.add_subplot()
        return fig, {"a": ax}

    script = pixels(subfigures()[0])
    fig, t = subfigures()
    apply_document(doc(), fig, t)
    assert np.array_equal(pixels(fig), script)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_figure_the_script_has_drawn_keeps_the_positions_it_has(engine):
    # an engine that runs a second time moves the plots again (matplotlib's own behaviour)
    fig, t = build(engine)
    fig.draw_without_rendering()
    before = np.array([ax.get_position(original=True).bounds for ax in fig.axes])
    fig.text(0.5, 0.5, "added after the draw")
    apply_document(doc(), fig, t)
    after = np.array([ax.get_position(original=True).bounds for ax in fig.axes])
    assert after == pytest.approx(before, abs=1e-9)


def test_a_script_without_an_active_engine_is_not_drawn_by_the_layout():
    # tight_layout() has placed the plots already and leaves a placeholder: nothing to run again
    fig, t = build("none")
    fig.tight_layout()
    drawn = []
    fig.canvas.mpl_connect("draw_event", drawn.append)
    apply_document(doc(), fig, t)
    assert not drawn


def test_inspect_lists_the_positions_a_layout_starts_from():
    script, _ = build("constrained")
    left, bottom, width, height = mm(script)[0]
    listed = inventory(build("constrained")[0])["axes"][0]["rect_mm"]
    assert listed == pytest.approx((left, H - bottom - height, width, height), abs=0.01)


# --- a layout that keeps the script's engine ----------------------------------------------------------------------------
def keep(**extra):
    """A layout that keeps the engine."""
    return doc(layout_engine="keep", **extra)


@pytest.mark.parametrize("engine", ["constrained", "compressed"])
@pytest.mark.parametrize("page", [(W, H), (200, 140)])
def test_a_nudge_under_a_kept_engine_starts_from_where_the_engine_has_the_plot(engine, page):
    size = {"page": {"width_mm": page[0], "height_mm": page[1]}}
    # small text, which the engine gives less room: the plot starts from where it is with that text
    small = {"styles": {"roles": {"axis_label": {"size": 5}}, "all_text": True}}
    still, ts = build(engine)
    apply_document(keep(**size, **small), still, ts)
    fig, t = build(engine)
    for _ in range(2):
        apply_document(keep(**size, **small, offsets={"a": [5, 0]}), fig, t)
        fig.canvas.draw()
        still.canvas.draw()
        moved = np.array(t["a"].get_position().bounds) - ts["a"].get_position().bounds
        assert moved * [*page, *page] == pytest.approx([5, 0, 0, 0], abs=1e-6)
        # the same picture on every apply
        apply_document(keep(**size, **small), still, ts)


@pytest.mark.parametrize("engine", ENGINES)
def test_without_its_move_a_plot_goes_back_to_the_kept_engine(engine):
    """Also from a layout that had switched the engine off: exactly the script's own picture."""
    script = pixels(build(engine)[0])
    fig, t = build(engine)
    for before in (keep(offsets={"a": [5, 0]}), doc(offsets={"a": [5, 0]}), doc()):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            apply_document(before, fig, t)
        fig.canvas.draw()
        apply_document(keep(), fig, t)
        assert np.array_equal(pixels(fig), script)
    # and a layout without the engine starts from the script's places, whatever was applied before
    apply_document(doc(), fig, t)
    assert np.array_equal(pixels(fig), script)


@pytest.mark.parametrize("change", [{"offsets": {"a": [5, 0]}}, "place"])
def test_tight_layout_keeps_its_plots_and_says_so(change):
    if change == "place":
        change = {"place": [{"target": "a", "rect_mm": [20, 20, 30, 30]}]}
    script = pixels(build("tight")[0])
    fig, t = build("tight")
    with pytest.warns(UserWarning, match="'a': not applied.*tight layout.*layout_engine"):
        apply_document(keep(**change), fig, t)
    assert np.array_equal(pixels(fig), script)


def test_a_kept_engine_leaves_a_moved_plot_s_colorbar_and_twin_with_it():
    def figure():
        fig, axs = plt.subplots(1, 2, figsize=(6, 4), layout="constrained")
        bar = fig.colorbar(axs[0].scatter([0, 1], [0, 1], c=[0, 1]), ax=axs[0])
        axs[1].plot([0, 1])
        return fig, {"a": axs[0], "b": axs[1], "b.twin": axs[1].twinx(), "a.cbar": bar.ax}

    names = {n: {"type": "Axes"} for n in ("a", "b", "b.twin", "a.cbar")}
    script, ts = figure()
    script.canvas.draw()
    fig, t = figure()
    apply_document({**keep(offsets={"b": [0, 6]}), "targets": names}, fig, t)
    fig.canvas.draw()
    for name in ("b", "b.twin"):
        moved = np.array(t[name].get_position().bounds) - ts[name].get_position().bounds
        assert moved * [W, H, W, H] == pytest.approx([0, -6, 0, 0], abs=1e-6)
    # a plot moved on its own leaves its colorbar where the engine had it, as without an engine
    apply_document({**keep(offsets={"a": [0, 6]}), "targets": names}, fig, t)
    fig.canvas.draw()
    want = ts["a.cbar"].get_position().bounds
    assert t["a.cbar"].get_position().bounds == pytest.approx(want, abs=1e-6)
    # the engine puts a colorbar beside its plot at every draw: moving it alone is not possible
    with pytest.warns(UserWarning, match="'a.cbar': not applied"):
        apply_document({**keep(offsets={"a.cbar": [0, 6]}), "targets": names}, fig, t)


def test_a_suptitle_moved_under_a_kept_engine_stays_moved():
    script, _ = build("constrained")
    script.canvas.draw()
    fig, t = build("constrained")
    named = {"a": {"type": "Axes"}, "suptitle": {"type": "Text"}}
    t["suptitle"] = fig._suptitle
    apply_document({**keep(offsets={"suptitle": [10, 2]}), "targets": named}, fig, t)
    fig.canvas.draw()
    moved = np.array(fig._suptitle.get_position()) - script._suptitle.get_position()
    assert moved * [W, H] == pytest.approx([10, -2], abs=1e-6)
    # and without the move the engine places it again
    apply_document({**keep(), "targets": named}, fig, t)
    assert np.array_equal(pixels(fig), pixels(build("constrained")[0]))


def with_outside_legend(named=True):
    """The constrained figure with a figure legend below the plots, in room the engine reserves for
    it (matplotlib's `outside` places); its layout names that legend, or leaves it unnamed."""
    fig, t = build("constrained")
    fig.axes[0].get_lines()[0].set_label("line")
    leg = fig.legend(loc="outside lower center")
    return fig, leg, {**t, "leg": leg} if named else t


def outside_doc(named=True, **extra):
    """The layout of that figure under its kept engine, plus `extra`."""
    d = doc(layout_engine="keep", **extra)
    if named:
        d["targets"]["leg"] = {"type": "Legend"}
    return d


def corner_mm(leg):
    """A drawn legend's bottom-left corner in mm of the page."""
    return np.array(leg.get_window_extent().min) / leg.get_figure().dpi * 25.4


@pytest.mark.parametrize("named", [True, False])
@pytest.mark.parametrize("page", [(W, H), (160, 120)])
def test_a_kept_engine_reserves_room_for_an_outside_legend_on_any_page(named, page):
    script, own, _ = with_outside_legend()
    script.set_size_inches(page[0] / 25.4, page[1] / 25.4)
    fig, leg, t = with_outside_legend(named)
    size = {"width_mm": page[0], "height_mm": page[1]}
    apply_document(outside_doc(named, page=size), fig, t)
    assert np.allclose(mm(fig), mm(script))
    assert np.allclose(corner_mm(leg), corner_mm(own))


def test_an_outside_legend_moved_under_a_kept_engine_keeps_its_room():
    script, own, _ = with_outside_legend()
    fig, leg, t = with_outside_legend()
    d = outside_doc(offsets={"leg": [5, 2]})  # 5 mm right, 2 mm down
    apply_document(d, fig, t)
    once = pixels(fig)
    plots, at = mm(script), corner_mm(own)
    # the same after a second apply, and the plots stay where the script has them
    apply_document(d, fig, t)
    assert np.array_equal(pixels(fig), once)
    apply_document(d, fig, t)
    assert np.allclose(mm(fig), plots)
    assert np.allclose(corner_mm(leg) - at, [5, -2], atol=1e-6)
    # without its move it is the script's again, also after a layout that switched the engine off
    apply_document({**d, "layout_engine": "none"}, fig, t)
    apply_document(outside_doc(), fig, t)
    assert np.array_equal(pixels(fig), pixels(with_outside_legend()[0]))


def test_an_outside_legend_restyled_under_a_kept_engine_keeps_its_room():
    script, own, _ = with_outside_legend()
    own.set_frame_on(False)
    want = pixels(script)
    fig, _, t = with_outside_legend()
    for _ in range(2):
        apply_document(outside_doc(legends={"leg": {"frame": False}}), fig, t)
        assert np.array_equal(pixels(fig), want)
