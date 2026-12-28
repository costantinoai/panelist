"""Axes that a locator of their own places at draw time, whatever position is set on them: the plots
of an ImageGrid, a colorbar that make_axes_locatable keeps beside its plot, insets, and what a
library draws inside the plot it is given (nilearn's slices, here a small stand-in)."""

import json
import warnings

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from matplotlib.transforms import Bbox  # noqa: E402
from mpl_toolkits.axes_grid1 import ImageGrid, make_axes_locatable  # noqa: E402
from mpl_toolkits.axes_grid1.inset_locator import inset_axes  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.inventory import inventory  # noqa: E402
from panelist.render import Renderer  # noqa: E402
from panelist.serve import Session  # noqa: E402

W, H = 152.4, 101.6  # the script's page in mm (6 x 4 in)
IMAGE = np.arange(12).reshape(3, 4)


# --- the figures ----------------------------------------------------------------------------------------------------
def image_grid(rect=(0.1, 0.1, 0.8, 0.8)):
    """Four images and their common colorbar, laid out by ImageGrid."""
    fig = plt.figure(figsize=(6, 4))
    grid = ImageGrid(fig, rect, (2, 2), axes_pad=0.1, cbar_mode="single")
    for ax in grid:
        im = ax.imshow(IMAGE)
    grid.cbar_axes[0].colorbar(im)
    return fig, {**{f"g{i}": ax for i, ax in enumerate(grid)}, "cbar": grid.cbar_axes[0]}


def subplot_grid():
    """ImageGrid in a subplot's place."""
    return image_grid(111)


def inset_on_a_grid():
    """An inset on one plot of an ImageGrid: it follows an Axes whose own locator follows nothing."""
    fig, t = image_grid()
    return fig, {**t, "inset": inset_axes(t["g0"], width="30%", height="30%")}


def beside():
    """An image with a colorbar that make_axes_locatable keeps beside it."""
    fig, ax = plt.subplots(figsize=(6, 4))
    cax = make_axes_locatable(ax).append_axes("right", size="5%", pad=0.1)
    fig.colorbar(ax.imshow(IMAGE), cax=cax)
    return fig, {"a": ax, "cbar": cax}


class Slices:
    """What nilearn's plot_stat_map(axes=ax) does: three slices and a colorbar drawn as Axes of the
    figure inside the frame of the Axes given, which is read once. The slices share that frame by
    the width of their data, through a locator; the colorbar is a plain Axes."""

    def __init__(self, ax):
        x0, y0, x1, y1 = ax.get_position().extents
        self.rect, fig = (x0, y0, x0 + 0.9 * (x1 - x0), y1), ax.get_figure()
        ax.axis("off")
        self.axes = [fig.add_axes((x0, y0, 0.1, y1 - y0), aspect="equal") for _ in range(3)]
        for ax, width in zip(self.axes, (4, 3, 3)):
            ax.imshow(np.ones((3, width)))
            ax.axis("off")
            ax.set_axes_locator(self.locator)
        bar = fig.add_axes((x1 - 0.05 * (x1 - x0), y0, 0.02 * (x1 - x0), y1 - y0))
        fig.colorbar(self.axes[0].images[0], cax=bar)

    def locator(self, ax, renderer):
        x0, y0, x1, y1 = self.rect
        widths = [np.ptp(a.get_xlim()) for a in self.axes]
        edges = x0 + (x1 - x0) * np.cumsum([0, *widths]) / sum(widths)
        i = self.axes.index(ax)
        return Bbox([[edges[i], y0], [edges[i + 1], y1]])


def library_plot():
    """A plot next to one that a library filled with Axes of its own; only the two are named."""
    fig, (ax, other) = plt.subplots(1, 2, figsize=(6, 4))
    Slices(ax)
    return fig, {"brain": ax, "other": other}


def insets():
    """A plot with both kinds of inset matplotlib offers."""
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot([0, 1])
    anchored = inset_axes(ax, width="30%", height="30%")
    return fig, {"a": ax, "anchored": anchored, "child": ax.inset_axes([0.1, 0.6, 0.2, 0.3])}


FIGURES = [image_grid, subplot_grid, inset_on_a_grid, beside, library_plot, insets]


# --- helpers --------------------------------------------------------------------------------------------------------
def doc(targets, page=(W, H), **extra):
    """A layout of these targets on `page`, plus `extra`."""
    size = {"width_mm": page[0], "height_mm": page[1]}
    return {"panelist": 1, "page": size, "targets": {n: {"type": "Axes"} for n in targets}, **extra}


def pixels(fig):
    fig.canvas.draw()
    return np.asarray(fig.canvas.buffer_rgba()).copy()


def drawn(ax):
    """An Axes' frame as drawn: x, y, w, h in mm from the page's top-left corner."""
    fig = ax.get_figure(root=True)
    fig.canvas.draw()
    w, h = fig.get_size_inches() * 25.4
    b = ax.get_position()
    return np.array([b.x0 * w, (1 - b.y1) * h, b.width * w, b.height * h])


def place(**rects):
    return {"place": [{"target": n, "rect_mm": r} for n, r in rects.items()]}


@pytest.fixture
def no_warning():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


# --- the script's own picture ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("keep", ["none", "keep"])
@pytest.mark.parametrize("make", FIGURES)
def test_a_layout_that_places_nothing_draws_the_script_s_own_picture(make, keep, no_warning):
    script = pixels(make()[0])
    fig, t = make()
    for _ in range(2):
        apply_document(doc(t, layout_engine=keep), fig, t)
        assert np.array_equal(pixels(fig), script)


@pytest.mark.parametrize("make", FIGURES)
def test_a_larger_page_keeps_every_plot_at_its_mm(make, no_warning):
    fig, t = make()
    before = [drawn(ax) for ax in fig.axes]
    apply_document(doc(t, page=(200, 150)), fig, t)
    for ax, rect in zip(fig.axes, before):
        assert drawn(ax) == pytest.approx(rect, abs=1e-6)


# --- ImageGrid ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("keep", ["none", "keep"])
def test_one_plot_of_an_image_grid_goes_where_it_is_placed_and_back(keep, no_warning):
    fig, t = image_grid()
    before = {n: drawn(ax) for n, ax in t.items()}
    # 40 x 30 mm: exactly the image's 4:3, so the frame fills the rect
    layout = doc(t, layout_engine=keep, **place(g0=[30, 20, 40, 30]))
    for _ in range(2):
        apply_document(layout, fig, t)
        assert drawn(t["g0"]) == pytest.approx([30, 20, 40, 30])
        # what the layout does not name stays
        for name in ("g1", "g2", "g3", "cbar"):
            assert drawn(t[name]) == pytest.approx(before[name])
    # 5 mm to the right of where the script has it
    apply_document(doc(t, layout_engine=keep, offsets={"g0": [5, 0]}), fig, t)
    assert drawn(t["g0"]) == pytest.approx(before["g0"] + [5, 0, 0, 0])
    apply_document(doc(t, layout_engine=keep), fig, t)
    assert drawn(t["g0"]) == pytest.approx(before["g0"])


def test_an_inset_on_a_grid_s_plot_goes_with_it(no_warning):
    fig, t = inset_on_a_grid()
    apply_document(doc(t, **place(g0=[30, 20, 40, 30])), fig, t)
    x, y, w, h = drawn(t["inset"])
    assert (w, h) == pytest.approx((12, 9))  # 30 % of its plot
    assert 30 < x < x + w < 70 and 20 < y < y + h < 50


# --- what a library draws inside the plot it is given -----------------------------------------------------------------
def test_a_placed_plot_takes_along_what_a_library_drew_in_it(no_warning):
    fig, t = library_plot()
    held = [ax for ax in fig.axes if ax not in t.values()]
    assert len(held) == 4  # three slices and a colorbar
    home, before = drawn(t["brain"]), [drawn(ax) for ax in held]
    # half the size, elsewhere: every frame keeps its place in the plot's
    x, y, w, h = 30, 40, home[2] / 2, home[3] / 2
    for _ in range(2):
        apply_document(doc(t, **place(brain=[x, y, w, h])), fig, t)
        assert drawn(t["brain"]) == pytest.approx([x, y, w, h])
        for ax, r in zip(held, before):
            at = (x + (r[0] - home[0]) / 2, y + (r[1] - home[1]) / 2, r[2] / 2, r[3] / 2)
            assert drawn(ax) == pytest.approx(at)
    # an offset moves them as much as the plot
    apply_document(doc(t, offsets={"brain": [5, -3]}), fig, t)
    for ax, r in zip(held, before):
        assert drawn(ax) == pytest.approx(r + [5, -3, 0, 0])
    # the other plot moves alone; and without any move the script's picture is back
    apply_document(doc(t, offsets={"other": [5, 0]}), fig, t)
    for ax, r in zip(held, before):
        assert drawn(ax) == pytest.approx(r)
    apply_document(doc(t), fig, t)
    assert np.array_equal(pixels(fig), pixels(library_plot()[0]))


# --- a colorbar beside its plot, insets ------------------------------------------------------------------------------
def test_a_colorbar_beside_its_plot_moves_and_scales_with_it(no_warning):
    fig, t = beside()
    before = {n: drawn(ax) for n, ax in t.items()}
    # as a group, and as two moves of the same size: once, not twice
    group = {"groups": {"g": {"members": ["a", "cbar"], "translate_mm": [5, 0]}}}
    for moved in (group, {"offsets": {"a": [5, 0], "cbar": [5, 0]}}, {"offsets": {"a": [5, 0]}}):
        apply_document(doc(t, **moved), fig, t)
        for name, ax in t.items():
            assert drawn(ax) == pytest.approx(before[name] + [5, 0, 0, 0])
    # the plot in half its room: the colorbar still sits 0.1 in from it, 5 % of its width
    apply_document(doc(t, **place(a=[20, 20, 60, 30])), fig, t)
    plot, bar = drawn(t["a"]), drawn(t["cbar"])
    assert bar[1] == pytest.approx(plot[1]) and bar[3] == pytest.approx(plot[3])
    assert bar[0] - (plot[0] + plot[2]) == pytest.approx(2.54)
    assert bar[2] == pytest.approx(0.05 * plot[2])


@pytest.mark.parametrize("make, name", [(beside, "cbar"), (insets, "anchored"), (insets, "child")])
@pytest.mark.parametrize("ask", ["place", "offsets"])
def test_a_plot_kept_at_another_one_cannot_be_moved_alone_and_says_so(make, name, ask):
    fig, t = make()
    before = drawn(t[name])
    change = place(**{name: [5, 5, 20, 20]}) if ask == "place" else {"offsets": {name: [5, 0]}}
    with pytest.warns(UserWarning, match=f"{ask} '{name}': not applied.*beside or inside another"):
        apply_document(doc(t, **change), fig, t)
    assert drawn(t[name]) == pytest.approx(before)


# --- the editor -------------------------------------------------------------------------------------------------------
def test_the_editor_and_inspect_get_the_rect_each_plot_is_given():
    listed = [a["rect_mm"] for a in inventory(image_grid()[0])["axes"]]
    fig, t = image_grid()
    before = {n: drawn(ax) for n, ax in t.items()}
    apply_document(doc(t), fig, t)
    out = Renderer(fig, t).render(doc(t), 600)
    for i, name in enumerate(t):
        assert out["targets"][name]["rect_mm"] == pytest.approx(before[name], abs=0.01)
        assert listed[i] == pytest.approx(before[name], abs=0.01)


def open_session(tmp_path, make, names):
    """The editor's backend with one of the figures open, only `names` named; and the layout."""
    adapter = tmp_path / "adapter.py"
    adapter.write_text(
        f"from test_axes_locators import {make.__name__}\n"
        f"def build():\n    fig, t = {make.__name__}()\n    return fig, {{n: t[n] for n in {names!r}}}\n"
    )
    session, layout = Session(), doc(names, source={"adapter": "adapter.py"})
    session.open(str(tmp_path / "fig.layout.json"), json.dumps(layout), 600)
    return session, layout


@pytest.mark.parametrize("make, name", [(library_plot, "brain"), (beside, "a")])
def test_a_move_is_drawn_with_everything_that_goes_along(tmp_path, make, name):
    """The selected plot alone would be redrawn fast; what moves with it and has no name must not be
    left behind in the picture."""
    session, layout = open_session(tmp_path, make, [name])
    session.prepare([name])
    session.idle()
    layout["offsets"] = {name: [8, 0]}
    out = session.update(json.dumps(layout), 600, have=session.renderer.picture)
    assert not out["partial"] and out["exact"]
    shown = np.asarray(session.renderer.fig.canvas.buffer_rgba()).copy()
    fresh, _ = open_session(tmp_path, make, [name])
    fresh.update(json.dumps(layout), 600, exact=True)
    assert np.array_equal(shown, np.asarray(fresh.renderer.fig.canvas.buffer_rgba()))


def test_an_edit_gives_a_kept_plot_no_place(tmp_path):
    session, layout = open_session(tmp_path, beside, ["a", "cbar"])
    text = json.dumps(layout)

    def step(target, rect):
        return {"op": "place_axes", "target": target, "rect_mm": rect}

    # moving the colorbar alone is refused, with what to do instead
    with pytest.raises(ValueError, match="cannot move or resize 'cbar'.*that one"):
        session.edit(text, step("cbar", [100, 20, 4, 40]))
    # a page change places every plot: the colorbar follows, so it gets no place
    both = [step("a", [10, 10, 80, 60]), step("cbar", [95, 10, 4, 60])]
    new = json.loads(session.edit(text, {"op": "batch", "edits": both})["text"])
    assert [p["target"] for p in new["place"]] == ["a"]
    # a crop of it keeps its limits, still without a place
    limits = {"op": "set_view", "target": "cbar", "ylim": [2, 8]}
    crop = {"op": "batch", "edits": [step("cbar", [95, 10, 4, 60]), limits]}
    new = json.loads(session.edit(text, crop)["text"])
    assert "place" not in new and new["views"]["cbar"]["ylim"] == [2, 8]
