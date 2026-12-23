"""What applying a layout costs: the work that is the same for every layout, or already done by
the apply before, is not done again. The figure is the same either way (the other tests say so);
these say that the short way is the one taken, and that it finds what the long way found."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402
from matplotlib.figure import FigureBase  # noqa: E402

from panelist.apply import load_module, runtime  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402


def _doc(**extra):
    """A layout for one plot, `a`."""
    return {
        "panelist": 1,
        "page": {"width_mm": 120, "height_mm": 80},
        "targets": {"a": {"type": "Axes"}},
        **extra,
    }


def _fig():
    """One plot with ticks on both axes, drawn once so its ticks exist."""
    fig, ax = plt.subplots(figsize=(4, 3))
    ax.plot([0, 1, 2], [0, 1, 0])
    fig.canvas.draw()
    return fig, {"a": ax}


# --- only the figures and Axes are walked -------------------------------------------------------------
def _nested():
    """A figure with a plot of its own, two subfigures, a nested subfigure and an inset plot."""
    fig = plt.figure(figsize=(6, 4))
    left, right = fig.subfigures(1, 2)
    a = left.subplots()
    inset = a.inset_axes([0.5, 0.5, 0.4, 0.4])
    inner = right.subfigures(1, 1)
    b, c = inner.subplots(2)
    top = fig.add_axes([0.4, 0.9, 0.2, 0.08])
    return fig, (left, right, inner), (top, inset, a, b, c)


def test_axes_are_found_in_the_order_findobj_gives():
    fig, _, (top, inset, a, b, c) = _nested()
    rt = runtime()
    # The figure's own plot, then each subfigure's; an inset before the plot that holds it.
    assert rt._axes_in(fig) == [top, inset, a, b, c] == fig.findobj(Axes)
    assert rt._plots(fig, exclude=[b]) == [top, inset, a, c]


def test_figures_are_found_in_the_order_findobj_gives():
    fig, (left, right, inner), _ = _nested()
    # A subfigure's own subfigures before it, the figure last.
    assert runtime()._figures_in(fig) == [left, inner, right, fig] == fig.findobj(FigureBase)


def test_an_owned_shape_gets_its_z_order_and_a_script_artist_with_its_name_does_not():
    fig, t = _fig()
    theirs = t["a"].text(0.5, 0.5, "script", gid="panelist:box")  # in the plot: not the layout's
    doc = _doc(
        shapes=[{"id": "box", "kind": "rect", "rect_mm": [10, 10, 20, 20]}], zorder={"box": 7}
    )
    load_module(compile_document(doc)).apply_layout(fig, t)
    owned = [x for x in fig.artists if x.get_gid() == "panelist:box"]
    assert [x.get_zorder() for x in owned] == [7] and theirs.get_zorder() == 3
