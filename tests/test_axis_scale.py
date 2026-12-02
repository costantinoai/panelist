"""Axis scale through the layout (ticks.<axis>.scale): the script's scale, locators, formatter and
limits come back."""

import subprocess
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402


def _doc(ticks=None, views=None):
    d = {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {"a": {"type": "Axes"}},
    }
    if ticks:
        d["ticks"] = ticks
    if views:
        d["views"] = views
    return d


def _fig():
    fig, a = plt.subplots(figsize=(6, 4))
    a.plot([1, 10, 100, 1000], [1, 2, 3, 4])
    a.set_xlim(1, 1000)
    a.xaxis.set_major_locator(matplotlib.ticker.FixedLocator([1, 500, 1000]))
    return fig, {"a": a}


def _apply(doc, fig, t):
    load_module(compile_document(doc)).apply_layout(fig, t)
    fig.canvas.draw()


def test_log_and_back_to_the_scripts_scale_locators_and_limits():
    fig, t = _fig()
    a = t["a"]
    own = (a.get_xscale(), a.get_xlim(), list(a.get_xticks()))
    _apply(_doc({"a": {"x": {"scale": "log"}}}), fig, t)
    assert a.get_xscale() == "log" and a.get_xlim() == own[1]
    _apply(_doc({"a": {"x": {"scale": "log"}}}), fig, t)  # idempotent
    assert a.get_xscale() == "log"
    _apply(_doc(), fig, t)
    assert (a.get_xscale(), a.get_xlim(), list(a.get_xticks())) == own
    plt.close(fig)


def test_scale_with_ticks_and_a_typed_view():
    fig, t = _fig()
    a = t["a"]
    own = (a.get_xscale(), a.get_xlim(), list(a.get_xticks()))
    _apply(
        _doc(
            {"a": {"x": {"scale": "log", "at": [1, 10, 100, 1000]}}},
            {"a": {"xlim": [10, 1000], "typed": True}},
        ),
        fig,
        t,
    )
    assert (
        a.get_xscale() == "log"
        and a.get_xlim() == (10, 1000)
        and list(a.get_xticks()) == [1, 10, 100, 1000]
    )
    _apply(_doc(), fig, t)
    assert (a.get_xscale(), a.get_xlim(), list(a.get_xticks())) == own
    plt.close(fig)


def test_bad_scale():
    with pytest.raises(LayoutDocumentError, match="scale"):
        validate(_doc({"a": {"y": {"scale": "exp"}}}))


def test_scale_runs_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(
        compile_document(_doc({"a": {"y": {"scale": "symlog"}}}))
    )
    probe = (
        "import sys; sys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "from fig_layout import apply_layout\nfig, a = plt.subplots(); a.plot([-10, 0, 10])\n"
        "apply_layout(fig, {'a': a}); print(a.get_yscale())\n"
    )
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "symlog"


def test_the_render_sends_what_the_canvas_needs_to_invert_symlog():
    from panelist.render import Renderer

    fig, t = _fig()
    t["a"].set_xscale("symlog", linthresh=17, base=2, linscale=0.5)
    info = Renderer(fig, t).render(_doc(), 600)["targets"]["a"]
    assert info["xscale"] == "symlog" and info["xscale_params"] == {
        "linthresh": 17.0,
        "linscale": 0.5,
        "base": 2.0,
    }
    assert info["yscale_params"] == {}
    plt.close(fig)
