"""Ticks through the layout: where they go, their number format, labels per side and minor ticks,
per plot axis; the script's own come back when the layout no longer sets them."""

import subprocess
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.diff import changed_targets  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402


def _doc(ticks=None):
    d = {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {"a": {"type": "Axes"}},
    }
    if ticks:
        d["ticks"] = ticks
    return d


def _fig():
    fig = plt.figure(figsize=(6, 4))
    a = fig.add_axes([0.15, 0.15, 0.7, 0.7])
    a.plot([0, 0.5, 1], [0, 2500, 5000])
    a.set_xlim(0, 1)
    a.set_ylim(0, 5000)
    return fig, {"a": a}


def _labels(axis):
    """The tick labels drawn inside the axis's limits (a locator may also return ticks just outside
    them)."""
    axis.figure.canvas.draw()
    lo, hi = sorted(axis.get_view_interval())
    return [
        t.get_text()
        for v, t in zip(axis.get_majorticklocs(), axis.get_ticklabels())
        if t.get_visible() and t.get_text() and lo - 1e-9 <= v <= hi + 1e-9
    ]


def _apply(ticks, fig=None, t=None):
    if fig is None:
        fig, t = _fig()
    load_module(compile_document(_doc(ticks))).apply_layout(fig, t)
    return fig, t


def test_values_and_decimals():
    fig, t = _apply({"a": {"x": {"at": [0, 0.25, 1], "decimals": 2}}})
    assert list(t["a"].get_xticks()) == [0, 0.25, 1]
    assert _labels(t["a"].xaxis) == ["0.00", "0.25", "1.00"]
    plt.close(fig)


def test_step_percent_and_at_most_n():
    fig, t = _apply(
        {"a": {"x": {"step": 0.5, "format": "fraction_percent", "decimals": 0}, "y": {"max_n": 3}}}
    )
    assert _labels(t["a"].xaxis) == ["0%", "50%", "100%"]  # fractions: 0.5 -> 50%
    assert len([v for v in t["a"].get_yticks() if 0 <= v <= 5000]) <= 3
    plt.close(fig)


def test_percent_of_data_already_in_percent():
    fig, t = _apply({"a": {"y": {"at": [0, 2500, 5000], "format": "percent", "decimals": 0}}})
    assert _labels(t["a"].yaxis) == ["0%", "2500%", "5000%"]  # values are percents: 2500 -> 2500%
    plt.close(fig)


def test_thousands_and_scientific():
    fig, t = _apply({"a": {"y": {"at": [0, 2500, 5000], "format": "thousands"}}})
    assert _labels(t["a"].yaxis) == ["0", "2,500", "5,000"]
    _apply({"a": {"y": {"at": [0, 2500, 5000], "format": "sci"}}}, fig, t)
    fig.canvas.draw()
    assert t["a"].yaxis.get_offset_text().get_text() != ""  # the exponent moves to the offset text
    plt.close(fig)


def test_labels_per_side_and_minor_ticks():
    fig, t = _apply({"a": {"x": {"labels": {"bottom": False, "top": True}, "minor": True}}})
    kw = t["a"].xaxis.get_tick_params(which="major")
    assert kw["labelbottom"] is False and kw["labeltop"] is True
    assert isinstance(t["a"].xaxis.get_minor_locator(), matplotlib.ticker.AutoMinorLocator)
    plt.close(fig)


def test_idempotent_and_a_removed_setting_gives_the_script_back():
    fig, t = _fig()
    own = (
        type(t["a"].xaxis.get_major_locator()),
        type(t["a"].xaxis.get_major_formatter()),
        _labels(t["a"].xaxis),
    )
    ticks = {"a": {"x": {"at": [0, 1], "decimals": 1, "labels": {"bottom": False}}}}
    _apply(ticks, fig, t)
    first = (list(t["a"].get_xticks()), t["a"].xaxis.get_tick_params(which="major")["labelbottom"])
    _apply(ticks, fig, t)
    assert (
        list(t["a"].get_xticks()),
        t["a"].xaxis.get_tick_params(which="major")["labelbottom"],
    ) == first
    _apply(None, fig, t)  # the layout no longer sets ticks
    assert (
        type(t["a"].xaxis.get_major_locator()),
        type(t["a"].xaxis.get_major_formatter()),
        _labels(t["a"].xaxis),
    ) == own
    assert t["a"].xaxis.get_tick_params(which="major")["labelbottom"] is True
    plt.close(fig)


@pytest.mark.parametrize(
    "spec, where",
    [
        ({"at": [0], "step": 1}, "at most one of"),
        ({"at": []}, "x.at"),
        ({"step": 0}, "x.step"),
        ({"max_n": 1}, "x.max_n"),
        ({"format": "money"}, "x.format"),
        ({"decimals": 9}, "x.decimals"),
        ({"labels": {"left": True}}, "x.labels"),
        ({"minor": "yes"}, "x.minor"),
    ],
)
def test_bad_tick_specs_are_reported_by_path(spec, where):
    with pytest.raises(LayoutDocumentError, match=where.replace(".", r"\.")):
        validate(_doc({"a": {"x": spec}}))


def test_set_ticks_edit():
    doc = apply_edit(
        _doc(),
        {"op": "set_ticks", "target": "a", "axis": "x", "change": {"at": [0, 1], "decimals": 1}},
    )
    assert doc["ticks"] == {"a": {"x": {"at": [0, 1], "decimals": 1}}}
    doc = apply_edit(doc, {"op": "set_ticks", "target": "a", "axis": "x", "change": {"step": 0.5}})
    assert doc["ticks"]["a"]["x"] == {
        "decimals": 1,
        "step": 0.5,
    }  # one way of placing ticks at a time
    doc = apply_edit(
        doc, {"op": "set_ticks", "target": "a", "axis": "x", "change": {"labels": {"top": True}}}
    )
    doc = apply_edit(
        doc,
        {
            "op": "set_ticks",
            "target": "a",
            "axis": "x",
            "change": {"labels": {"top": None}, "decimals": None},
        },
    )
    assert doc["ticks"]["a"]["x"] == {"step": 0.5}
    assert "ticks" not in apply_edit(
        doc, {"op": "set_ticks", "target": "a", "axis": "x", "change": None}
    )
    assert changed_targets(_doc(), doc) is None  # ticks redraw the whole figure


def test_ticks_run_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(
        compile_document(_doc({"a": {"x": {"at": [0, 0.5, 1], "format": "fraction_percent"}}}))
    )
    probe = (
        "import sys; sys.modules['panelist'] = None\n"
        "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "from fig_layout import apply_layout\n"
        "fig = plt.figure(); a = fig.add_axes([0.1, 0.1, 0.8, 0.8]); a.set_xlim(0, 1)\n"
        "apply_layout(fig, {'a': a}); fig.canvas.draw()\n"
        "print([t.get_text() for t in a.get_xticklabels()])\n"
    )
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "['0%', '50%', '100%']"


def test_a_3d_plot_takes_z_ticks_and_a_2d_plot_warns():
    import warnings

    fig = plt.figure()
    ax = fig.add_subplot(projection="3d")
    ax.plot([0, 1], [0, 1], [0, 1000])
    load_module(
        compile_document(_doc({"a": {"z": {"at": [0, 500, 1000], "format": "thousands"}}}))
    ).apply_layout(fig, {"a": ax})
    assert list(ax.get_zticks()) == [0, 500, 1000]
    assert ax.zaxis.get_major_formatter()(1000) == "1,000"
    plt.close(fig)
    fig, t = _fig()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _apply({"a": {"z": {"minor": True}}}, fig, t)
    assert any("no z axis" in str(w.message) for w in caught)
    plt.close(fig)


def test_z_has_no_labels_per_side():
    with pytest.raises(LayoutDocumentError, match="z: unknown key"):
        validate(_doc({"a": {"z": {"labels": {"top": True}}}}))


def test_a_step_too_small_for_the_axis_gives_automatic_ticks_and_a_warning():
    """A tick every 2 on an axis from 0 to 5000 is 2500 ticks, more than matplotlib allows on one
    axis: the figure is drawn with automatic ticks and the module warns. (matplotlib's own locator
    only logs and makes them all; with a step a thousand times smaller the draw does not end.)"""
    fig, t = _fig()
    with pytest.warns(UserWarning, match=r"a tick every 2 would be 2,500 ticks between 0 and 5000"):
        load_module(compile_document(_doc({"a": {"y": {"step": 2}}}))).apply_layout(fig, t)
        fig.canvas.draw()
        assert 3 <= len(t["a"].get_yticks()) <= 12
    # a step that fits the axis is still a tick at every step, without a warning
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        load_module(compile_document(_doc({"a": {"y": {"step": 1250}}}))).apply_layout(fig, t)
        fig.canvas.draw()
        on_axis = [float(v) for v in t["a"].get_yticks() if 0 <= v <= 5000]
    assert on_axis == [0, 1250, 2500, 3750, 5000]
