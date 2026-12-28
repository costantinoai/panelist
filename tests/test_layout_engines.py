"""A script's own layout engine (constrained, compressed, tight) on a figure that was never drawn: a
layout that switches it off starts from where the script shows its plots, not from matplotlib's
default positions; a layout that keeps it leaves it alone."""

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
