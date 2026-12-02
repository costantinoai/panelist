"""A plot's view (its axis limits) set by the layout: crops, kept reversible."""

import copy
import subprocess
import sys

import matplotlib

matplotlib.use("Agg")
import pytest  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402
from test_engine import make_doc, make_fig  # noqa: E402


def with_views(views):
    d = make_doc()
    d["views"] = views
    return d


def test_views_validate():
    validate(
        with_views({"left": {"xlim": [0.2, 0.8], "ylim": [0, 1]}, "right": {"ylim": [1.5, -0.5]}})
    )


@pytest.mark.parametrize(
    "views, expect",
    [
        ({"note": {"xlim": [0, 1]}}, "only an Axes"),
        ({"nope": {"xlim": [0, 1]}}, "unknown target"),
        ({"left": {"xlim": [1, 1]}}, "two different values"),
        ({"left": {"xlim": [0]}}, r"\$\.views\.left\.xlim"),
        ({"left": {"zlim": [0, 1]}}, "unknown key 'zlim'"),
    ],
)
def test_bad_views_are_reported_by_path(views, expect):
    with pytest.raises(LayoutDocumentError, match=expect):
        validate(with_views(views))


def test_a_view_sets_the_limits_and_removing_it_gives_back_the_script_s_own():
    fig, t = make_fig()
    fresh = (t["left"].get_xlim(), t["left"].get_ylim(), t["left"].get_autoscalex_on())
    apply_document(with_views({"left": {"xlim": [0.2, 0.8], "ylim": [0.1, 0.5]}}), fig, t)
    assert t["left"].get_xlim() == pytest.approx((0.2, 0.8)) and t[
        "left"
    ].get_ylim() == pytest.approx((0.1, 0.5))
    apply_document(
        with_views({"left": {"xlim": [0.2, 0.8], "ylim": [0.1, 0.5]}}), fig, t
    )  # twice: the same
    assert t["left"].get_xlim() == pytest.approx((0.2, 0.8))
    apply_document(make_doc(), fig, t)  # the crop removed
    assert (t["left"].get_xlim(), t["left"].get_ylim(), t["left"].get_autoscalex_on()) == fresh


def test_views_run_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(
        compile_document(with_views({"left": {"xlim": [0.25, 0.75]}}), "fig.json")
    )
    script = tmp_path / "public.py"
    script.write_text(
        "import sys\nsys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg')\n"
        "import matplotlib.pyplot as plt\nfrom fig_layout import apply_layout\n"
        "fig, (a1, a2) = plt.subplots(1, 2)\nnote = fig.text(0.5, 0.95, 'H')\n"
        "apply_layout(fig, {'left': a1, 'right': a2, 'note': note})\nprint(a1.get_xlim())\n"
    )
    r = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert (
        r.stdout.strip() == "(np.float64(0.25), np.float64(0.75))"
        or r.stdout.strip() == "(0.25, 0.75)"
    )


def test_set_view_sets_clears_one_axis_and_removes_an_empty_view():
    d = make_doc()
    before = copy.deepcopy(d)
    one = apply_edit(d, {"op": "set_view", "target": "left", "xlim": [0.2, 0.8]})
    assert one["views"] == {"left": {"xlim": [0.2, 0.8]}} and d == before
    two = apply_edit(one, {"op": "set_view", "target": "left", "ylim": [0, 0.5]})
    assert two["views"] == {"left": {"xlim": [0.2, 0.8], "ylim": [0, 0.5]}}
    three = apply_edit(two, {"op": "set_view", "target": "left", "xlim": None})
    assert three["views"] == {"left": {"ylim": [0, 0.5]}}
    assert "views" not in apply_edit(three, {"op": "set_view", "target": "left", "ylim": None})


def test_the_render_reports_each_plot_s_limits_and_scales():
    from panelist.render import Renderer

    fig, t = make_fig()
    t["left"].set_yscale("log")
    t["left"].set_ylim(1, 100)
    out = Renderer(fig, t).render(make_doc(), 600)
    info = out["targets"]["left"]
    assert info["xlim"] == pytest.approx(list(t["left"].get_xlim())) and info["yscale"] == "log"
    assert info["ylim"] == pytest.approx([1, 100])


def test_the_render_reports_the_script_s_own_limits_under_a_crop():
    from panelist.render import Renderer

    fig, t = make_fig()
    own = list(t["left"].get_xlim())
    doc = with_views({"left": {"xlim": [0.2, 0.8]}})
    apply_document(doc, fig, t)
    info = Renderer(fig, t).render(doc, 600)["targets"]["left"]
    assert info["xlim"] == pytest.approx([0.2, 0.8]) and info["own_xlim"] == pytest.approx(own)


def test_crops_of_shared_axes_give_back_the_script_s_own_limits():
    # cropping a sharex plot changes its sibling before the sibling's
    # limits were kept
    import matplotlib.pyplot as plt

    fig, (a, b) = plt.subplots(2, 1, sharex=True)
    a.set_xlim(0, 10)
    a.set_ylim(-1, 1)
    b.set_ylim(5, 6)
    doc = {
        "panelist": 1,
        "page": {"width_mm": 100, "height_mm": 100},
        "targets": {"a": {"type": "Axes"}, "b": {"type": "Axes"}},
    }
    cropped = {**doc, "views": {"a": {"xlim": [2, 8]}, "b": {"xlim": [3, 7]}}}
    apply_document(cropped, fig, {"a": a, "b": b})
    assert b.get_xlim() == (3, 7) and a.get_xlim() == (3, 7)  # one shared view: the later crop wins
    apply_document(doc, fig, {"a": a, "b": b})
    assert [a.get_xlim(), b.get_xlim()] == [(0, 10), (0, 10)]
    assert [a.get_ylim(), b.get_ylim()] == [(-1, 1), (5, 6)]
    # cropping only b also reaches a (shared), and a gets its own back too
    apply_document({**doc, "views": {"b": {"xlim": [4, 6]}}}, fig, {"a": a, "b": b})
    apply_document(doc, fig, {"a": a, "b": b})
    assert [a.get_xlim(), b.get_xlim()] == [(0, 10), (0, 10)]
    plt.close(fig)
