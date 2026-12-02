"""Axes drawn in a matplotlib SubFigure: their positions are fractions of the SubFigure, while the
layout is in mm on the root page. A move or a placement must be the requested physical distance or
rect, and the editor must be told where the Axes really is."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402
from panelist.render import Renderer  # noqa: E402

MM = 25.4


def make():
    fig = plt.figure(figsize=(180 / MM, 90 / MM))
    left, right = fig.subfigures(1, 2, wspace=0)
    a, b = left.add_subplot(), right.add_subplot()
    a.plot([0, 1], [0, 1])
    b.plot([0, 1], [1, 0])
    doc = {
        "panelist": 1,
        "page": {"width_mm": 180, "height_mm": 90},
        "targets": {"a": {"type": "Axes"}, "b": {"type": "Axes"}},
        "groups": {"p": {"members": ["b"]}},
    }
    return fig, {"a": a, "b": b}, doc


def extent_mm(fig, ax):
    """Where the Axes frame is on the page, in mm from the top-left: its display box, measured on
    the root."""
    fig.canvas.draw()
    k = fig.dpi / MM
    bb = ax.get_position(original=True).transformed(ax.get_figure(root=False).transSubfigure)
    return [bb.x0 / k, (fig.bbox.height - bb.y1) / k, bb.width / k, bb.height / k]


def close(u, v, tol=0.01):
    return all(abs(x - y) < tol for x, y in zip(u, v))


def test_a_group_move_moves_a_subfigure_axes_by_the_requested_distance():
    fig, t, doc = make()
    apply_document(doc, fig, t)
    before = extent_mm(fig, t["b"])
    moved = apply_edit(doc, {"op": "translate_group", "group": "p", "dx_mm": 10, "dy_mm": 4})
    for _ in range(2):  # applying twice changes nothing
        apply_document(moved, fig, t)
        after = extent_mm(fig, t["b"])
        assert close(after, [before[0] + 10, before[1] + 4, before[2], before[3]]), (before, after)
    apply_document(doc, fig, t)  # undo
    assert close(extent_mm(fig, t["b"]), before)


def test_placing_a_subfigure_axes_puts_it_at_the_page_rect_and_the_editor_sees_it_there():
    fig, t, doc = make()
    placed = apply_edit(doc, {"op": "place_axes", "target": "b", "rect_mm": [100, 10, 50, 40]})
    apply_document(placed, fig, t)
    assert close(extent_mm(fig, t["b"]), [100, 10, 50, 40])
    r = Renderer(fig, t).render(placed, 900)
    assert close(r["targets"]["b"]["rect_mm"], [100, 10, 50, 40], 0.02), r["targets"]["b"][
        "rect_mm"
    ]
    a = r["targets"]["a"]["rect_mm"]  # unplaced, in the left half: reported on the page
    assert close(a, extent_mm(fig, t["a"]), 0.02)
