"""The testbed (examples/testbed/): one figure with every kind of plot panelist lays out, and
layouts that use every layout key. Changes are tested on it; this file keeps it complete and runs it
through the published route, the editor's live route and the renderer."""

import json
import subprocess
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import (
    LAYOUT_OPTIONAL,
    LAYOUT_REQUIRED,
    SHAPE_KINDS,
    TARGET_TYPES,
    validate,
)  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HOME = ROOT / "examples/testbed"
LAYOUTS = HOME / "panelist-layouts"
NAMES = ("testbed", "testbed.full", "testbed.keep")


def _build():
    sys.path.insert(0, str(HOME))
    try:
        import testbed_figure

        return testbed_figure.build()
    finally:
        sys.path.remove(str(HOME))


def _layout(name: str) -> dict:
    return json.loads((LAYOUTS / f"{name}.layout.json").read_text())


def _module(name: str):
    p = LAYOUTS / f"{name}.layout.json"
    return load_module(compile_document(_layout(name), p.name, layout=p))


def _pixels(fig):
    fig.canvas.draw()
    return np.asarray(fig.canvas.buffer_rgba()).copy()


@pytest.fixture(autouse=True)
def _close():
    yield
    plt.close("all")


def test_the_full_layout_uses_every_layout_key_and_shape_kind():
    full = _layout("testbed.full")
    validate(full)
    assert set(LAYOUT_REQUIRED + LAYOUT_OPTIONAL) <= set(
        full
    ), "add the new key to testbed.full.layout.json"
    assert {s["kind"] for s in full["shapes"]} == set(SHAPE_KINDS)
    assert {t["type"] for t in full["targets"].values()} == set(TARGET_TYPES)
    assert {"anchor", "at_mm"} <= {k for tx in full["texts"] for k in tx}
    assert any("nested" for g in full["groups"].values() if set(g["members"]) & set(full["groups"]))


def test_the_figure_has_every_kind_of_plot():
    fig, t = _build()
    axes = [a for a in fig.get_axes()]
    assert any(a.name == "3d" for a in axes)
    assert {a.get_xscale() for a in axes} >= {"linear", "log", "symlog", "logit"}
    assert any(a.images for a in axes) and fig.subfigs and fig.legends
    assert t["e.twin"].get_position().bounds == pytest.approx(
        t["e"].get_position().bounds
    )  # a twin: one frame
    assert (
        t["f.inset"].get_axes_locator() is not None or t["f.inset"] in t["f"].child_axes
    )  # an inset of f
    assert fig.get_layout_engine() is not None  # for "keep"


@pytest.mark.parametrize("name", NAMES)
def test_each_layout_applies_and_a_second_apply_changes_nothing(name):
    fig, t = _build()
    mod = _module(name)
    mod.apply_layout(fig, t)
    first = _pixels(fig)
    mod.apply_layout(fig, t)
    assert np.array_equal(first, _pixels(fig))


@pytest.mark.parametrize(
    "before, after",
    [
        ("testbed.full", "testbed"),
        ("testbed", "testbed.full"),
        ("testbed.full", "testbed.keep"),
        ("testbed.keep", "testbed.full"),
    ],
)
def test_a_layout_after_another_draws_as_a_fresh_run(before, after):
    live, lt = _build()
    _module(before).apply_layout(live, lt)
    _module(after).apply_layout(live, lt)
    fresh, ft = _build()
    _module(after).apply_layout(fresh, ft)
    differ = np.any(_pixels(live) != _pixels(fresh), axis=2)
    assert (
        differ.mean() < 1e-4
    ), f"{before} -> {after}: {differ.sum()} pixels differ from a fresh run"


def test_the_full_layout_runs_with_panelist_blocked(tmp_path):
    p = LAYOUTS / "testbed.full.layout.json"
    (tmp_path / "testbed_layout.py").write_text(
        compile_document(_layout("testbed.full"), p.name, layout=p)
    )
    probe = (
        f"import sys; sys.modules['panelist'] = None; sys.path.insert(0, {str(HOME)!r})\n"
        "import matplotlib; matplotlib.use('Agg')\nfrom testbed_figure import build\n"
        "from testbed_layout import apply_layout\nfig, t = build(); apply_layout(fig, t); fig.savefig('out.png')\n"
    )
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "out.png").stat().st_size > 10000


def test_the_editor_renders_the_full_layout():
    from panelist.render import Renderer

    fig, t = _build()
    full = _layout("testbed.full")
    _module("testbed.full").apply_layout(fig, t)
    r = Renderer(fig, t).render(full, 900)
    assert set(r["targets"]) == set(full["targets"])
    assert r["targets"]["h.symlog"]["xscale_params"]["linthresh"] == 10.0
    assert r["targets"]["g"].get("three_d")


def test_text_styles_reach_a_3d_plot():
    """all_text styles a 3D plot's z ticks too (matplotlib has no ztick.* settings: z ticks are
    x-type)."""
    fig, t = _build()
    doc = {
        "panelist": 1,
        "page": {"width_mm": 182.9, "height_mm": 259.1},
        "targets": {"g": {"type": "Axes"}},
        "styles": {"roles": {"tick_label": {"size": 5}}, "all_text": True},
    }
    load_module(compile_document(doc)).apply_layout(fig, {"g": t["g"]})
    fig.canvas.draw()
    assert {lab.get_fontsize() for lab in t["g"].zaxis.get_ticklabels()} == {5}


def test_a_kept_layout_engine_draws_the_script_s_own_picture():
    """testbed.keep moves one letter on a page 0.02 mm larger than the script's: its engine still
    puts every plot, the subfigure's too, where it puts them for the script alone."""

    def drawn(fig, t):
        """Every plot's place in its figure or subfigure, in mm of the page."""
        fig.canvas.draw()
        w, h = fig.get_size_inches() * 25.4
        plots = {n: a for n, a in t.items() if hasattr(a, "get_subplotspec")}
        return {n: np.multiply(a.get_position().bounds, [w, h, w, h]) for n, a in plots.items()}

    script = drawn(*_build())
    fig, t = _build()
    _module("testbed.keep").apply_layout(fig, t)
    for name, place in drawn(fig, t).items():
        assert np.allclose(place, script[name], atol=0.05), name
