"""Legend controls through the layout: columns, frame, title, corner; the script's come back when
removed."""

import subprocess
import sys
import warnings

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import apply_document, load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402


def _doc(legends=None):
    d = {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {"a": {"type": "Axes"}, "a.legend": {"type": "Legend"}},
    }
    if legends:
        d["legends"] = legends
    return d


def _fig():
    fig, a = plt.subplots(figsize=(6, 4))
    for k in range(4):
        a.plot([0, 1], [k, k + 1], label=f"s{k}")
    leg = a.legend(loc="upper left")
    return fig, {"a": a, "a.legend": leg}


def _apply(doc, fig, t):
    load_module(compile_document(doc)).apply_layout(fig, t)
    fig.canvas.draw()


def _state(leg):
    return (
        leg._ncols,
        leg.get_frame_on(),
        leg.get_title().get_text(),
        leg._loc,
        round(leg.get_window_extent().width, 1),
    )


def test_columns_frame_title_corner_and_back():
    fig, t = _fig()
    fig.canvas.draw()
    own = _state(t["a.legend"])
    _apply(
        _doc({"a.legend": {"ncols": 2, "frame": False, "title": "Series", "loc": "lower right"}}),
        fig,
        t,
    )
    leg = t["a.legend"]
    assert (leg._ncols, leg.get_frame_on(), leg.get_title().get_text(), leg._loc) == (
        2,
        False,
        "Series",
        4,
    )
    assert leg.get_window_extent().width > own[4]  # really laid out in two columns
    first = _state(leg)
    _apply(
        _doc({"a.legend": {"ncols": 2, "frame": False, "title": "Series", "loc": "lower right"}}),
        fig,
        t,
    )
    assert _state(leg) == first  # idempotent
    _apply(_doc(), fig, t)
    assert _state(leg) == own  # the script's legend again
    plt.close(fig)


@pytest.mark.parametrize(
    "spec, msg",
    [
        ({"ncols": 0}, "ncols"),
        ({"frame": "no"}, "frame"),
        ({"loc": "top"}, "loc"),
        ({"title": 3}, "title"),
        ({"size": 3}, "unknown key"),
    ],
)
def test_bad_legend_settings(spec, msg):
    with pytest.raises(LayoutDocumentError, match=msg):
        validate(_doc({"a.legend": spec}))


def test_only_a_legend_takes_them():
    with pytest.raises(LayoutDocumentError, match="only a Legend"):
        validate(_doc({"a": {"frame": False}}))


def test_set_legend_edit():
    doc = apply_edit(
        _doc(), {"op": "set_legend", "target": "a.legend", "change": {"ncols": 3, "frame": False}}
    )
    assert doc["legends"] == {"a.legend": {"ncols": 3, "frame": False}}
    doc = apply_edit(doc, {"op": "set_legend", "target": "a.legend", "change": {"ncols": None}})
    assert doc["legends"] == {"a.legend": {"frame": False}}
    assert "legends" not in apply_edit(
        doc, {"op": "set_legend", "target": "a.legend", "change": None}
    )


def test_legends_run_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(
        compile_document(_doc({"a.legend": {"ncols": 2, "title": "T"}}))
    )
    probe = (
        "import sys; sys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "from fig_layout import apply_layout\nfig, a = plt.subplots()\n"
        "[a.plot([0, 1], label=str(k)) for k in range(4)]; leg = a.legend()\n"
        "apply_layout(fig, {'a': a, 'a.legend': leg}); print(leg._ncols, leg.get_title().get_text())\n"
    )
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["2", "T"]


def test_columns_with_a_palette_give_the_script_colours_back_when_both_go():
    fig, t = _fig()
    fig.canvas.draw()
    own = [matplotlib.colors.to_hex(h.get_color()) for h in t["a.legend"].legend_handles]
    look = {
        "figure": {
            "palette": {"name": "grey", "colors": ["#111111", "#555555", "#999999", "#cccccc"]}
        }
    }
    doc = _doc({"a.legend": {"ncols": 2}})
    _apply({**doc, "look": look}, fig, t)
    assert [matplotlib.colors.to_hex(h.get_color()) for h in t["a.legend"].legend_handles] != own
    _apply(_doc({"a.legend": {"ncols": 3}}), fig, t)  # palette gone, columns changed
    assert [matplotlib.colors.to_hex(h.get_color()) for h in t["a.legend"].legend_handles] == own
    _apply(_doc(), fig, t)
    assert [matplotlib.colors.to_hex(h.get_color()) for h in t["a.legend"].legend_handles] == own
    plt.close(fig)


def test_a_legend_in_new_columns_has_no_empty_title_row():
    """Four entries in four columns are one row: the frame is as tall as one row after the first
    apply (a fresh run, the published figure), and a second apply changes nothing. (The entries
    were laid out again with a new, shown title row, so the frame was one row too tall until a
    second apply hid it.)"""
    fig, t = _fig()
    leg = t["a.legend"]
    fig.canvas.draw()
    four_rows = leg.get_window_extent().height
    _apply(_doc({"a.legend": {"ncols": 4}}), fig, t)
    once = leg.get_window_extent().height
    # one row of the script's four, without a title row
    assert not leg._legend_title_box.get_visible()
    assert once < four_rows / 2
    # idempotent: the same layout again draws the same legend
    _apply(_doc({"a.legend": {"ncols": 4}}), fig, t)
    assert leg.get_window_extent().height == pytest.approx(once)


def test_a_legend_in_new_columns_keeps_its_title():
    """The script's title, or the layout's, is still shown above the new columns."""
    fig, t = _fig()
    leg = t["a.legend"]
    leg.set_title("Series")
    _apply(_doc({"a.legend": {"ncols": 2}}), fig, t)
    assert leg.get_title().get_text() == "Series" and leg._legend_title_box.get_visible()
    _apply(_doc({"a.legend": {"ncols": 4, "title": "Runs"}}), fig, t)
    assert leg.get_title().get_text() == "Runs" and leg._legend_title_box.get_visible()


# --- columns: the script's own entries, dealt again -------------------------------------------------------------------
def many_keys(**legend):
    """A plot whose legend holds every key made of several artists: error bars, a stem plot, two
    lines under one label; next to plain lines, bars and a band."""
    fig, ax = plt.subplots(figsize=(6, 4))
    x = [0, 1, 2]
    ax.errorbar(x, x, yerr=0.2, fmt="o-", capsize=3, label="circles")
    ax.errorbar(x, [2, 1, 0], xerr=0.1, yerr=0.2, fmt="s--", capsize=3, label="squares")
    ax.stem(x, [3, 3, 3], markerfmt="D", label="stem")
    ax.bar(x, 0.5, label="bars")
    ax.fill_between(x, 3, 4, label="band")
    pair = (ax.plot(x, "r-")[0], ax.plot([0, 2, 0], "b^")[0])
    handles, labels = ax.get_legend_handles_labels()
    ax.legend([*handles, pair], [*labels, "pair"], loc="center", **legend)
    return fig, {"a": ax, "a.legend": ax.get_legend()}


def with_columns(ncols=None):
    """The layout of that figure, its legend in `ncols` columns (None: as the script has it)."""
    return _doc({"a.legend": {"ncols": ncols}} if ncols else None)


def pixels(fig):
    fig.canvas.draw()
    return np.asarray(fig.canvas.buffer_rgba()).copy()


@pytest.mark.parametrize("ncols", [2, 3, 4, 6, 9])
@pytest.mark.parametrize(
    "legend", [{}, {"title": "Keys", "markerfirst": False}, {"mode": "expand"}]
)
def test_columns_draw_the_legend_the_script_would_make_with_them(ncols, legend):
    fig, t = many_keys(**legend)
    apply_document(with_columns(ncols), fig, t)
    assert np.array_equal(pixels(fig), pixels(many_keys(ncols=ncols, **legend)[0]))
    # and without the setting, the script's own legend
    apply_document(with_columns(), fig, t)
    assert np.array_equal(pixels(fig), pixels(many_keys(**legend)[0]))


def test_columns_and_a_palette_reach_the_same_keys():
    # the palette recolours the keys that are drawn, also after the columns changed and changed back
    look = {"figure": {"palette": {"name": "P", "colors": ["#112233", "#664455", "#227788"]}}}
    fig, t = many_keys()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # more colours than the palette has: they repeat
        for ncols in (3, 2, None):
            apply_document({**with_columns(ncols), "look": look}, fig, t)
            fresh, ft = many_keys(ncols=ncols or 1)
            apply_document({**with_columns(), "look": look}, fresh, ft)
            assert np.array_equal(pixels(fig), pixels(fresh))
