"""The editor applies every new layout to the same live figure, so it must look like a fresh run of
the script: for pairs of layouts using every feature, layout A then layout B on one figure draws the
same pixels as B on a fresh one.
"""

import copy
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEMO = json.loads((ROOT / "examples/demo/panelist-layouts/demo.layout.json").read_text())


def _build():
    import importlib
    import sys

    sys.path.insert(0, str(ROOT / "examples/demo"))
    mod = importlib.import_module("demo_figure")
    sys.path.pop(0)
    fig, t = mod.build()
    fig.suptitle("Script title")
    return fig, t


def _with(**changes):
    d = copy.deepcopy(DEMO)
    for k, v in changes.items():
        d[k] = v
    return d


LAYOUTS = {
    "demo": DEMO,
    "ticks": _with(
        ticks={
            "a": {
                "x": {"rotation": 45, "decimals": 1, "labels": {"top": True}},
                "y": {"max_n": 3, "minor": True},
            },
            "d": {"y": {"at": [0, 25, 50], "format": "thousands"}},
        }
    ),
    "look": _with(
        look={
            "figure": {
                "line_width_pt": 2.5,
                "tick_direction": "in",
                "spines": {"top": False, "right": False},
                "palette": {"name": "x", "colors": ["#111111", "#777777"]},
            }
        }
    ),
    "legend": _with(
        legends={"a.legend": {"ncols": 2, "frame": False, "title": "T", "loc": "lower left"}}
    ),
    "text": _with(
        overrides=[
            {"target": "a", "role": "title", "color": "#cc0000"},
            {"target": "a", "role": "tick_label", "color": "#00aa00"},
        ],
        content={"fig:suptitle": "New title", "a": {"title": "Changed"}},
    ),
    "scale": _with(
        ticks={"d": {"y": {"scale": "symlog"}}, "b": {"x": {"scale": "linear", "step": 1}}},
        views={"d": {"ylim": [1, 60], "typed": True}},
    ),
    "series": _with(
        series={
            "a": {
                "slow": {"color": "#cc0000", "linestyle": "dashed", "marker": "o"},
                "fast": {"linewidth_pt": 3},
            }
        },
        look={"figure": {"palette": {"name": "g", "colors": ["#111111", "#555555"]}}},
    ),
    "zorder_views": _with(
        zorder={"a": 3}, views={"a": {"xlim": [2, 8], "typed": True}}, hidden=["c"]
    ),
}


def _pixels(fig):
    fig.canvas.draw()
    return np.asarray(fig.canvas.buffer_rgba()).copy()


@pytest.mark.parametrize("before", sorted(LAYOUTS))
@pytest.mark.parametrize("after", sorted(LAYOUTS))
def test_a_layout_after_another_draws_as_a_fresh_run(before, after):
    """Also a layout after itself (an unchanged edit, a second apply): then exactly the same pixels,
    no tolerance."""
    fig, t = _build()
    load_module(compile_document(LAYOUTS[before])).apply_layout(fig, t)
    load_module(compile_document(LAYOUTS[after])).apply_layout(fig, t)
    live = _pixels(fig)
    fresh_fig, ft = _build()
    load_module(compile_document(LAYOUTS[after])).apply_layout(fresh_fig, ft)
    fresh = _pixels(fresh_fig)
    plt.close(fig)
    plt.close(fresh_fig)
    assert live.shape == fresh.shape
    differ = np.any(live != fresh, axis=2)
    if before == after:
        assert (
            not differ.any()
        ), f"{after} applied twice: {differ.sum()} pixels differ from a fresh run"
    assert (
        differ.mean() < 1e-4
    ), f"{before} -> {after}: {differ.sum()} pixels differ from a fresh run"
