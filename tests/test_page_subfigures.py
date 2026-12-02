"""A page size never moves what the script drew in subfigures, and a layout engine the layout keeps
keeps its plots."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402

MM = 25.4


def _doc(width_mm, height_mm=101.6, engine="none"):
    return {
        "panelist": 1,
        "page": {"width_mm": width_mm, "height_mm": height_mm},
        "layout_engine": engine,
        "targets": {"a": {"type": "Axes"}},
        "place": [{"target": "a", "rect_mm": [5, 5, 30, 30]}],
    }


def _left_mm(fig, artist):
    """The artist's anchor in mm from the page's left edge."""
    fig.canvas.draw()
    return artist.get_window_extent().x0 / fig.dpi * MM


def test_a_narrower_page_keeps_a_subfigure_title_where_it_was():
    fig = plt.figure(figsize=(6, 4))
    a = fig.add_axes([0.05, 0.6, 0.2, 0.3])
    sub = fig.subfigures(1, 2)[1]
    sub.subplots()
    title = sub.suptitle("right half")
    before = _left_mm(fig, title)
    apply = load_module(compile_document(_doc(127.0))).apply_layout
    apply(fig, {"a": a})
    assert abs(_left_mm(fig, title) - before) < 0.05  # 127 mm instead of 152.4: the title stays put
    apply(fig, {"a": a})
    assert abs(_left_mm(fig, title) - before) < 0.05  # idempotent
    plt.close(fig)


def test_a_kept_layout_engine_keeps_the_plots_no_target_names():
    fig, (a, b) = plt.subplots(1, 2, figsize=(6, 4), layout="constrained")
    load_module(compile_document(_doc(152.4, engine="keep"))).apply_layout(fig, {"a": a})
    assert b.get_in_layout()  # still placed by constrained layout
    plt.close(fig)
