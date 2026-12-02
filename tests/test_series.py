"""A plot's lines one by one through the layout: colour beats the palette, the legend key follows,
the script's back."""

import subprocess
import sys
import warnings

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402
from matplotlib.colors import to_hex  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402


def _doc(**extra):
    return {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {"a": {"type": "Axes"}},
        **extra,
    }


def _fig():
    fig, a = plt.subplots(figsize=(6, 4))
    a.plot([0, 1], [0, 1], label="slow")
    a.plot([0, 1], [1, 0], label="fast")
    a.plot([0, 1], [0.5, 0.5])  # no label: "#2"
    a.legend()
    return fig, {"a": a}


def _apply(doc, fig, t):
    load_module(compile_document(doc)).apply_layout(fig, t)


def _state(line):
    return (
        to_hex(line.get_color()),
        line.get_linestyle(),
        line.get_linewidth(),
        line.get_marker(),
        line.get_markersize(),
    )


def test_lines_by_label_and_number_legend_follows_and_back():
    fig, t = _fig()
    a = t["a"]
    own = [_state(ln) for ln in a.lines]
    own_key = to_hex(a.get_legend().legend_handles[0].get_color())
    series = {
        "a": {
            "slow": {
                "color": "#cc0000",
                "linestyle": "dashed",
                "linewidth_pt": 2.5,
                "marker": "o",
                "markersize_pt": 4,
            },
            "#2": {"linestyle": "dotted"},
        }
    }
    _apply(_doc(series=series), fig, t)
    assert _state(a.lines[0]) == ("#cc0000", "--", 2.5, "o", 4)
    assert a.lines[2].get_linestyle() == ":" and _state(a.lines[1]) == own[1]
    assert to_hex(a.get_legend().legend_handles[0].get_color()) == "#cc0000"
    _apply(_doc(series=series), fig, t)  # idempotent
    assert _state(a.lines[0]) == ("#cc0000", "--", 2.5, "o", 4)
    _apply(_doc(), fig, t)
    assert [_state(ln) for ln in a.lines] == own
    assert to_hex(a.get_legend().legend_handles[0].get_color()) == own_key
    plt.close(fig)


def test_a_series_colour_beats_the_palette():
    fig, t = _fig()
    look = {"figure": {"palette": {"name": "g", "colors": ["#111111", "#555555", "#999999"]}}}
    _apply(_doc(look=look, series={"a": {"fast": {"color": "#00aa00"}}}), fig, t)
    assert to_hex(t["a"].lines[1].get_color()) == "#00aa00"
    assert (
        to_hex(t["a"].lines[0].get_color()) != "#1f77b4"
    )  # the palette still recolours the others
    plt.close(fig)


def test_an_unknown_line_warns():
    fig, t = _fig()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _apply(_doc(series={"a": {"medium": {"color": "#000000"}}}), fig, t)
    assert any("medium" in str(w.message) for w in caught)
    plt.close(fig)


@pytest.mark.parametrize(
    "st, msg",
    [
        ({"linestyle": "wavy"}, "linestyle"),
        ({"marker": "star"}, "marker"),
        ({"color": "red"}, "color"),
        ({"linewidth_pt": -1}, "linewidth_pt"),
        ({"alpha": 1}, "unknown key"),
    ],
)
def test_bad_series(st, msg):
    with pytest.raises(LayoutDocumentError, match=msg):
        validate(_doc(series={"a": {"slow": st}}))


def test_set_series_edit():
    doc = apply_edit(
        _doc(),
        {
            "op": "set_series",
            "target": "a",
            "key": "slow",
            "change": {"color": "#112233", "marker": "s"},
        },
    )
    assert doc["series"] == {"a": {"slow": {"color": "#112233", "marker": "s"}}}
    doc = apply_edit(
        doc, {"op": "set_series", "target": "a", "key": "slow", "change": {"marker": None}}
    )
    assert doc["series"] == {"a": {"slow": {"color": "#112233"}}}
    assert "series" not in apply_edit(
        doc, {"op": "set_series", "target": "a", "key": "slow", "change": None}
    )


def test_series_run_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(
        compile_document(_doc(series={"a": {"#0": {"color": "#0000ff", "linestyle": "dashdot"}}}))
    )
    probe = (
        "import sys; sys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "from fig_layout import apply_layout\nfig, a = plt.subplots(); a.plot([0, 1])\n"
        "apply_layout(fig, {'a': a}); print(a.lines[0].get_linestyle())\n"
    )
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "-."
