"""Inset connectors: a shape the layout owns (kind "inset") drawing a region box on a parent plot
and two lines to the inset, corners facing each other, in the plots' own coordinates."""

import subprocess
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402


def _doc(inset_rect, **shape):
    return {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {"main": {"type": "Axes"}, "zoom": {"type": "Axes"}},
        "shapes": [{"id": "conn", "kind": "inset", "inset": "zoom", "parent": "main", **shape}],
    }


def _fig(inset_pos):
    fig = plt.figure(figsize=(6, 4))
    main = fig.add_axes([0.35, 0.35, 0.3, 0.3])
    main.plot([0, 10], [0, 10])
    main.set_xlim(0, 10)
    main.set_ylim(0, 10)
    zoom = fig.add_axes(inset_pos)
    zoom.set_xlim(4, 6)
    zoom.set_ylim(4, 6)
    return fig, {"main": main, "zoom": zoom}


def _pieces(fig):
    return fig.findobj(lambda o: o.get_gid() == "panelist:conn")


def _ends(fig, t):
    """For each line: where it starts on the region (data) and the inset corner it ends at (axes
    fraction)."""
    lines = [p for p in _pieces(fig) if isinstance(p, matplotlib.patches.ConnectionPatch)]
    return sorted((tuple(map(float, ln.xy1)), tuple(map(float, ln.xy2))) for ln in lines)


@pytest.mark.parametrize(
    "pos, expect",
    [
        (
            [0.75, 0.4, 0.2, 0.2],
            [((6.0, 4.0), (0.0, 0.0)), ((6.0, 6.0), (0.0, 1.0))],
        ),  # right: region's right side -> inset's left
        ([0.05, 0.4, 0.2, 0.2], [((4.0, 4.0), (1.0, 0.0)), ((4.0, 6.0), (1.0, 1.0))]),  # left
        (
            [0.4, 0.75, 0.2, 0.2],
            [((4.0, 6.0), (0.0, 0.0)), ((6.0, 6.0), (1.0, 0.0))],
        ),  # above: region's top -> inset's bottom
        ([0.4, 0.02, 0.2, 0.2], [((4.0, 4.0), (0.0, 1.0)), ((6.0, 4.0), (1.0, 1.0))]),  # below
    ],
)
def test_corners_face_each_other(pos, expect):
    fig, t = _fig(pos)
    load_module(compile_document(_doc(pos))).apply_layout(fig, t)
    assert _ends(fig, t) == expect
    box = next(p for p in _pieces(fig) if isinstance(p, matplotlib.patches.Rectangle))
    assert (box.get_x(), box.get_y(), box.get_width(), box.get_height()) == (4, 4, 2, 2)
    plt.close(fig)


def test_region_follows_a_crop_of_the_inset_and_the_shape_goes_with_the_layout():
    pos = [0.75, 0.4, 0.2, 0.2]
    fig, t = _fig(pos)
    doc = _doc(pos)
    doc["views"] = {"zoom": {"xlim": [3, 7], "ylim": [3, 7]}}
    load_module(compile_document(doc)).apply_layout(fig, t)
    box = next(p for p in _pieces(fig) if isinstance(p, matplotlib.patches.Rectangle))
    assert (box.get_x(), box.get_width()) == (3, 4)
    assert len(_pieces(fig)) == 3  # box + 2 lines, not doubled by a second apply
    load_module(compile_document(doc)).apply_layout(fig, t)
    assert len(_pieces(fig)) == 3
    doc.pop("shapes")
    load_module(compile_document(doc)).apply_layout(fig, t)
    assert _pieces(fig) == []
    plt.close(fig)


def test_a_given_region_and_style():
    pos = [0.75, 0.4, 0.2, 0.2]
    fig, t = _fig(pos)
    load_module(
        compile_document(
            _doc(
                pos,
                region=[1, 1, 3, 2],
                style={"color": "#ff0000", "width_pt": 1.5, "dash": "dashed"},
            )
        )
    ).apply_layout(fig, t)
    box = next(p for p in _pieces(fig) if isinstance(p, matplotlib.patches.Rectangle))
    assert (box.get_x(), box.get_y(), box.get_width(), box.get_height()) == (1, 1, 2, 1)
    assert np.allclose(box.get_edgecolor()[:3], (1, 0, 0)) and box.get_linewidth() == 1.5
    plt.close(fig)


@pytest.mark.parametrize(
    "shape, msg",
    [
        ({"inset": "nope"}, "unknown target"),
        ({"inset": "main"}, "two different plots"),
        ({"region": [1, 1, 1, 2]}, "region"),
        ({"follow": "x"}, "unknown key"),
    ],
)
def test_bad_inset_shapes(shape, msg):
    doc = _doc(None)
    doc["shapes"][0].update(shape)
    with pytest.raises(LayoutDocumentError, match=msg):
        validate(doc)


def test_inset_runs_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(compile_document(_doc(None)))
    probe = (
        "import sys; sys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "from fig_layout import apply_layout\nfig = plt.figure(); m = fig.add_axes([0.1, 0.1, 0.4, 0.4]); z = fig.add_axes([0.6, 0.6, 0.3, 0.3])\n"
        "z.set_xlim(0.2, 0.4); z.set_ylim(0.2, 0.4); apply_layout(fig, {'main': m, 'zoom': z})\n"
        "print(len(fig.findobj(lambda o: o.get_gid() == 'panelist:conn')))\n"
    )
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "3"
