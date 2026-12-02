"""A colour map in the look: colour-mapped plots (images, value-coloured collections) take it, their
colorbars follow, a categorical palette leaves them alone, and the script's own map comes back when
it is removed.
"""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import look_spec_errors  # noqa: E402
from panelist.edits import set_look  # noqa: E402
from panelist.palettes import COLORMAP_STOPS, colormap_stops  # noqa: E402

RED_BLUE = {"name": "redblue", "colors": ["#ff0000", "#0000ff"]}


def _fig():
    fig, (a, b) = plt.subplots(1, 2, figsize=(6, 3))
    im = a.imshow(np.arange(16.0).reshape(4, 4), cmap="viridis")
    cb = fig.colorbar(im, ax=a)
    b.plot([0, 1], [0, 1], color="C0")
    return fig, {"a": a, "b": b}, im, cb


def _doc(look=None):
    d = {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 76.2},
        "targets": {"a": {"type": "Axes"}, "b": {"type": "Axes"}},
    }
    return {**d, "look": look} if look else d


def _apply(doc, fig, t):
    load_module(compile_document(doc)).apply_layout(fig, t)


@pytest.fixture(autouse=True)
def _close():
    yield
    plt.close("all")


def test_a_panels_colour_map_reaches_its_image_and_colorbar_and_comes_back():
    fig, t, im, cb = _fig()
    _apply(_doc({"panels": {"a": {"colormap": RED_BLUE}}}), fig, t)
    assert im.get_cmap()(0.0)[:3] == (1.0, 0.0, 0.0) and im.get_cmap()(1.0)[:3] == (0.0, 0.0, 1.0)
    assert cb.cmap(0.0)[:3] == (1.0, 0.0, 0.0)  # the colorbar follows its image
    _apply(_doc(), fig, t)
    assert im.get_cmap().name == "viridis" and cb.cmap.name == "viridis"


def test_a_palette_leaves_colour_maps_alone_and_a_colour_map_leaves_lines_alone():
    fig, t, im, _ = _fig()
    _apply(_doc({"figure": {"palette": {"name": "x", "colors": ["#ff0000"]}}}), fig, t)
    assert im.get_cmap().name == "viridis"
    _apply(_doc({"figure": {"colormap": RED_BLUE}}), fig, t)
    assert t["b"].lines[0].get_color() == "C0"


def test_applying_twice_draws_the_same():
    fig, t, *_ = _fig()
    doc = _doc({"panels": {"a": {"colormap": RED_BLUE}}})
    _apply(doc, fig, t)
    fig.canvas.draw()
    first = np.asarray(fig.canvas.buffer_rgba()).copy()
    _apply(doc, fig, t)
    fig.canvas.draw()
    assert np.array_equal(first, np.asarray(fig.canvas.buffer_rgba()))


def test_set_look_stores_a_colour_maps_stops():
    doc = set_look(_doc(), "a", {"colormap": {"name": "cividis_r"}})
    stops = doc["look"]["panels"]["a"]["colormap"]["colors"]
    assert len(stops) == COLORMAP_STOPS and stops == colormap_stops("cividis")[::-1]
    with pytest.raises(ValueError, match="categorical"):
        colormap_stops("tab10")


def test_a_colour_map_needs_two_colours():
    assert look_spec_errors({"colormap": {"name": "x", "colors": ["#ff0000"]}})
    assert not look_spec_errors({"colormap": RED_BLUE})
