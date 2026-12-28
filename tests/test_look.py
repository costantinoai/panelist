"""Figure look: palette, line and spine widths, despine, ticks, bar edges, show and hide;
figure-wide and per panel."""

import pytest

from panelist import palettes
from panelist.document import LayoutDocumentError, validate
from panelist.edits import apply_edit


def make_doc(**extra):
    doc = {
        "panelist": 1,
        "page": {"width_mm": 120, "height_mm": 60},
        "targets": {"a": {"type": "Axes"}, "b": {"type": "Axes"}, "note": {"type": "Text"}},
        "groups": {"left": {"members": ["a"]}},
    }
    doc.update(extra)
    return doc


# --- schema ---------------------------------------------------------------------------------------------------------
def test_a_full_look_validates():
    spec = {
        "palette": {"name": "tab10", "colors": ["#1f77b4", "#ff7f0e"]},
        "line_width_pt": 1.5,
        "spine_width_pt": 0.8,
        "spines": {"top": False, "right": False},
        "tick_length_pt": 3,
        "tick_width_pt": 0.8,
        "tick_direction": "out",
        "bar_edge_color": "none",
        "bar_edge_width_pt": 0,
        "show": {
            "title": True,
            "axis_labels": True,
            "tick_labels": False,
            "legend": False,
            "grid": True,
            "colorbar": False,
        },
    }
    validate(
        make_doc(
            look={
                "figure": spec,
                "panels": {"left": {"line_width_pt": 2}, "b": {"spines": {"left": False}}},
            }
        )
    )


@pytest.mark.parametrize(
    "look, path",
    [
        ({"figure": {"line_width_pt": 0}}, "$.look.figure.line_width_pt"),
        ({"figure": {"spines": {"middle": False}}}, "$.look.figure.spines"),
        ({"figure": {"spines": {"top": "no"}}}, "$.look.figure.spines.top"),
        ({"figure": {"tick_direction": "up"}}, "$.look.figure.tick_direction"),
        ({"figure": {"bar_edge_color": "red"}}, "$.look.figure.bar_edge_color"),
        ({"figure": {"palette": {"name": "x", "colors": []}}}, "$.look.figure.palette.colors"),
        ({"figure": {"palette": {"colors": ["#000000"]}}}, "$.look.figure.palette"),
        ({"figure": {"show": {"ticks": False}}}, "$.look.figure.show"),
        ({"figure": {"shadow": True}}, "$.look.figure"),
        ({"panels": {"note": {"line_width_pt": 1}}}, "$.look.panels.note"),
        ({"panels": {"nosuch": {"line_width_pt": 1}}}, "$.look.panels.nosuch"),
        ({"other": {}}, "$.look"),
    ],
)
def test_bad_looks_are_reported_with_their_path(look, path):
    with pytest.raises(LayoutDocumentError) as e:
        validate(make_doc(look=look))
    assert path in str(e.value)


# --- the set_look edit ----------------------------------------------------------------------------------------------
def test_set_look_sets_and_removes_keys():
    d = apply_edit(
        make_doc(),
        {
            "op": "set_look",
            "scope": "figure",
            "change": {"line_width_pt": 1.2, "spines": {"top": False, "right": False}},
        },
    )
    assert d["look"] == {"figure": {"line_width_pt": 1.2, "spines": {"top": False, "right": False}}}
    d = apply_edit(d, {"op": "set_look", "scope": "figure", "change": {"spines": {"top": None}}})
    assert d["look"]["figure"]["spines"] == {"right": False}
    d = apply_edit(
        d,
        {
            "op": "set_look",
            "scope": "figure",
            "change": {"spines": {"right": None}, "line_width_pt": None},
        },
    )
    assert "look" not in d  # nothing left: no empty objects in the layout


def test_set_look_per_panel_and_clear_a_scope():
    d = apply_edit(
        make_doc(), {"op": "set_look", "scope": "left", "change": {"show": {"legend": False}}}
    )
    d = apply_edit(d, {"op": "set_look", "scope": "b", "change": {"tick_direction": "in"}})
    assert d["look"]["panels"] == {
        "left": {"show": {"legend": False}},
        "b": {"tick_direction": "in"},
    }
    d = apply_edit(d, {"op": "set_look", "scope": "left", "change": None})
    assert d["look"]["panels"] == {"b": {"tick_direction": "in"}}


def test_set_look_resolves_a_named_palette_for_n_series():
    d = apply_edit(
        make_doc(),
        {"op": "set_look", "scope": "figure", "change": {"palette": {"name": "viridis", "n": 3}}},
    )
    assert d["look"]["figure"]["palette"] == {
        "name": "viridis",
        "colors": palettes.resolve("viridis", 3),
    }
    own = {"name": "Mine", "colors": ["#112233", "#445566"]}
    d = apply_edit(d, {"op": "set_look", "scope": "figure", "change": {"palette": own}})
    assert d["look"]["figure"]["palette"] == own
    with pytest.raises(ValueError, match="unknown palette"):
        apply_edit(
            d,
            {
                "op": "set_look",
                "scope": "figure",
                "change": {"palette": {"name": "nosuch", "n": 2}},
            },
        )


def test_set_look_rejects_a_bad_value_and_leaves_the_input():
    doc = make_doc()
    with pytest.raises(LayoutDocumentError):
        apply_edit(doc, {"op": "set_look", "scope": "figure", "change": {"tick_direction": "up"}})
    with pytest.raises(LayoutDocumentError):
        apply_edit(doc, {"op": "set_look", "scope": "note", "change": {"line_width_pt": 1}})
    assert "look" not in doc


def test_a_dissolved_group_hands_its_look_to_its_members():
    d = make_doc(
        look={
            "panels": {
                "left": {"line_width_pt": 2, "spines": {"top": False}},
                "a": {"spines": {"right": False}},
            }
        }
    )
    d = apply_edit(d, {"op": "ungroup", "group": "left"})
    assert d["look"]["panels"] == {
        "a": {"line_width_pt": 2, "spines": {"top": False, "right": False}}
    }  # a's own keys win
    d2 = make_doc(look={"panels": {"left": {"line_width_pt": 2}}})
    d2["groups"]["left"]["members"] = ["a", "note"]
    d2 = apply_edit(d2, {"op": "ungroup", "group": "left"})
    assert d2["look"]["panels"] == {"a": {"line_width_pt": 2}}  # texts have no look


# --- the compiled look: applied, restored, idempotent ---------------------------------------------------------------
import subprocess  # noqa: E402
import sys  # noqa: E402
import warnings  # noqa: E402

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import to_hex  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402

FIG_SPEC = {
    "line_width_pt": 2.5,
    "spine_width_pt": 1.5,
    "spines": {"top": False, "right": False},
    "tick_length_pt": 6,
    "tick_width_pt": 1.25,
    "tick_direction": "in",
    "bar_edge_color": "#000000",
    "bar_edge_width_pt": 0.75,
}


def build():
    """Two plots: a has two series (a line with a band of its colour, a dashed line), a grey
    reference line and a legend; b has bars, error bars, a colormapped image with a colorbar, a
    title and a grid."""
    fig, (a, b) = plt.subplots(1, 2, figsize=(6, 3))
    a.plot([0, 1, 2], [0, 1, 0], label="one")
    a.fill_between([0, 1, 2], [-0.1, 0.9, -0.1], [0.1, 1.1, 0.1], alpha=0.3)  # C0, like its line
    a.plot([0, 1, 2], [1, 0, 1], "--", label="two")
    a.axhline(0.5, color="0.5")  # grey: not a series
    a.legend()
    a.set_title("A")
    b.bar([0, 1], [1, 2], color="C2")
    b.errorbar([0, 1], [1, 2], yerr=[0.1, 0.2], color="C3", capsize=2)
    im = b.imshow([[0, 1], [1, 0]], extent=(2, 3, 0, 1))
    fig.colorbar(im, ax=b)
    b.set_title("B")
    b.set_xlabel("x")
    b.grid(True)
    b.set_xlim(-1, 4)
    return fig, {"a": a, "b": b}


def look_doc(look=None):
    d = {
        "panelist": 1,
        "page": {"width_mm": 150, "height_mm": 75},
        "targets": {"a": {"type": "Axes"}, "b": {"type": "Axes"}},
        "groups": {"left": {"members": ["a"]}},
    }
    if look:
        d["look"] = look
    return d


def state(fig, t):
    """Everything the look can change, as plain values."""
    a, b = t["a"], t["b"]
    cb = fig.axes[-1]

    def tick(ax):
        first = ax.xaxis.get_major_ticks()[0]
        return [
            (
                first.tick1line.get_markersize(),
                first.tick1line.get_markeredgewidth(),
                first._tickdir,
                first.label1.get_visible(),
                first.gridline.get_visible(),
            )
        ]

    return {
        "lines": [(to_hex(ln.get_color()), ln.get_linewidth()) for ax in (a, b) for ln in ax.lines],
        "band": to_hex(a.collections[0].get_facecolor()[0]),
        "band_alpha": round(float(a.collections[0].get_facecolor()[0][3]), 3),
        "bars": [
            (to_hex(p.get_facecolor()), to_hex(p.get_edgecolor()), p.get_linewidth())
            for p in b.containers[0].patches
        ],
        "errbars": (
            to_hex(b.collections[0].get_colors()[0])
            if len(b.collections) and b.collections[0].get_array() is None
            else None
        ),
        "spines": [
            (s.get_visible(), s.get_linewidth()) for ax in (a, b) for s in ax.spines.values()
        ],
        "ticks": tick(a) + tick(b),
        "show": [
            a.title.get_visible(),
            b.title.get_visible(),
            b.xaxis.label.get_visible(),
            a.get_legend().get_visible(),
            cb.get_visible(),
        ],
        "legend": [to_hex(h.get_color()) for h in a.get_legend().legend_handles],
        "image": b.images[0].get_cmap().name,
    }


def run(look_or_none, fig=None, t=None):
    if fig is None:
        fig, t = build()
    apply_document(look_doc(look_or_none), fig, t)
    fig.canvas.draw()
    return fig, t, state(fig, t)


def test_the_figure_look_reaches_every_plot():
    fig, t, s = run({"figure": FIG_SPEC})
    assert {w for _, w in s["lines"][:3]} == {2.5}
    assert {h.get_linewidth() for h in t["a"].get_legend().legend_handles} == {
        2.5
    }  # the legend keys match
    assert all(
        sp.get_visible() == (side in ("left", "bottom"))
        for ax in t.values()
        for side, sp in ax.spines.items()
    )
    assert {w for _, w in s["spines"]} == {1.5}
    assert all(x[0] == 6 and x[1] == 1.25 and x[2] == "in" for x in s["ticks"])
    assert all(e == "#000000" and w == 0.75 for _, e, w in s["bars"])
    plt.close(fig)


def test_removing_the_look_gives_back_what_the_script_drew_and_applying_twice_changes_nothing():
    fig, t, before = run(None)
    full = {
        "figure": {
            **FIG_SPEC,
            "palette": {"name": "Mine", "colors": ["#112233", "#445566", "#778899", "#aabbcc"]},
            "show": {
                "title": False,
                "axis_labels": False,
                "tick_labels": False,
                "legend": False,
                "grid": False,
                "colorbar": False,
            },
        }
    }
    _, _, once = run(full, fig, t)
    _, _, twice = run(full, fig, t)
    assert once == twice
    assert once != before
    _, _, after = run(None, fig, t)
    assert after == before
    plt.close(fig)


def test_show_and_hide():
    fig, t, s = run(
        {
            "figure": {
                "show": {
                    "title": False,
                    "axis_labels": False,
                    "tick_labels": False,
                    "legend": False,
                    "grid": False,
                    "colorbar": False,
                }
            }
        }
    )
    assert s["show"] == [False, False, False, False, False]
    assert all(not x[3] and not x[4] for x in s["ticks"])
    _, _, s2 = run({"figure": {"show": {"grid": True}}}, fig, t)
    assert all(x[4] for x in s2["ticks"]) and s2["show"] == [True, True, True, True, True]
    plt.close(fig)


def test_a_panel_overrides_the_figure_for_its_plots_only():
    fig, t, s = run(
        {
            "figure": {"line_width_pt": 1},
            "panels": {"left": {"line_width_pt": 3}, "b": {"spines": {"left": False}}},
        }
    )
    a_lines = [ln.get_linewidth() for ln in t["a"].lines]
    b_lines = [ln.get_linewidth() for ln in t["b"].lines]
    assert set(a_lines) == {3} and set(b_lines) == {1}
    assert not t["b"].spines["left"].get_visible() and t["a"].spines["left"].get_visible()
    plt.close(fig)


def test_a_palette_maps_each_series_colour_and_keeps_bands_legends_greys_and_colormaps():
    pal = ["#112233", "#445566", "#778899", "#aabbcc"]
    fig, t, s = run({"figure": {"palette": {"name": "Mine", "colors": pal}}})
    # drawing order across the figure: C0 (a line + band), C1 (a dashed), C2 (b bars), C3 (b error
    # bars)
    assert [c for c, _ in s["lines"][:2]] == pal[:2]
    assert s["lines"][2][0] == "#808080"  # the grey reference line is not a series
    assert (
        s["band"] == pal[0] and s["band_alpha"] == 0.3
    )  # the band keeps its line's colour and alpha
    assert {f for f, _, _ in s["bars"]} == {pal[2]}
    assert s["legend"] == pal[:2]  # legend keys follow
    assert s["image"] == "viridis"
    plt.close(fig)


def errorbar_figure():
    """One plot with two error-bar series and a stem plot: legend keys made of several artists."""
    fig, ax = plt.subplots()
    ax.errorbar([0, 1], [0, 1], yerr=0.2, fmt="o-", capsize=3, color="#1f77b4", label="one")
    ax.errorbar([0, 1], [1, 0], yerr=0.2, fmt="s--", capsize=3, color="#d62728", label="two")
    ax.stem([0, 1], [2, 3], linefmt="#2ca02c", markerfmt="D", basefmt="k", label="stem")
    ax.legend()
    return fig, {"a": ax}


def key_lines(ax):
    """The lines drawn in each legend key, by label: (colour, marker colour, width), markers and
    caps included."""
    boxes = [
        row.get_children()
        for column in ax.get_legend()._legend_handle_box.get_children()
        for row in column.get_children()
    ]
    return {
        label.get_children()[0].get_text(): [
            (to_hex(a.get_color()), to_hex(a.get_markerfacecolor()), a.get_linewidth())
            for a in key.get_children()
            if isinstance(a, matplotlib.lines.Line2D)
        ]
        for key, label in boxes
    }


def test_a_palette_and_a_line_width_reach_every_part_of_an_error_bar_s_legend_key():
    # an error bar's key is a line, a marker, two caps and the bar: Legend.legend_handles names one
    fig, t = errorbar_figure()
    before = key_lines(t["a"])
    assert [len(before[k]) for k in ("one", "two")] == [4, 4]
    pal = ["#112233", "#664455", "#227788"]
    doc = {
        "panelist": 1,
        "page": {"width_mm": 150, "height_mm": 75},
        "targets": {"a": {"type": "Axes"}},
    }
    look = {"figure": {"palette": {"name": "P", "colors": pal}, "line_width_pt": 2.5}}
    apply_document({**doc, "look": look}, fig, t)
    # the first two series colours are the error bars'; every line, marker and cap has its new colour
    after = key_lines(t["a"])
    assert set(after["one"]) == {(pal[0], pal[0], 2.5)}
    assert set(after["two"]) == {(pal[1], pal[1], 2.5)}
    # the stem's stems and marker too (its base line is black: not a series)
    assert {c for c, _, _ in after["stem"]} == {pal[2], "#000000"}
    # the bars in the keys follow, and so do the curves themselves
    bars = t["a"].get_legend().findobj(matplotlib.collections.LineCollection)
    assert [to_hex(c.get_color()[0]) for c in bars] == pal[:2]
    assert to_hex(t["a"].containers[0][0].get_color()) == pal[0]
    # without the look, the script's keys again
    apply_document(doc, fig, t)
    assert key_lines(t["a"]) == before
    plt.close(fig)


def test_a_panel_palette_is_its_own_scope():
    fig, t, s = run(
        {
            "figure": {"palette": {"name": "F", "colors": ["#111111", "#222222"]}},
            "panels": {"b": {"palette": {"name": "B", "colors": ["#ff0000", "#00ff00"]}}},
        }
    )
    assert [c for c, _ in s["lines"][:2]] == ["#111111", "#222222"]
    assert {f for f, _, _ in s["bars"]} == {"#ff0000"}
    plt.close(fig)


def test_more_series_than_colours_repeat_with_a_warning():
    fig, t = build()
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        apply_document(
            look_doc({"figure": {"palette": {"name": "Two", "colors": ["#111111", "#222222"]}}}),
            fig,
            t,
        )
    assert any("4 colour groups" in str(x.message) and "2 colours" in str(x.message) for x in w)
    assert {to_hex(p.get_facecolor()) for p in t["b"].containers[0].patches} == {
        "#111111"
    }  # the third group: colour 1
    plt.close(fig)


def test_look_compiles_deterministically_and_runs_with_panelist_blocked(tmp_path):
    doc = look_doc(
        {
            "figure": {**FIG_SPEC, "palette": {"name": "Mine", "colors": ["#112233", "#445566"]}},
            "panels": {"left": {"show": {"legend": False}}},
        }
    )
    src = compile_document(doc, "fig.json")
    assert src == compile_document(doc, "fig.json")
    (tmp_path / "fig_layout.py").write_text(src)
    script = tmp_path / "public.py"
    script.write_text(
        "import sys\nsys.modules['panelist'] = None\nsys.modules['seaborn'] = None\n"
        "import matplotlib; matplotlib.use('Agg')\nimport matplotlib.pyplot as plt\nfrom fig_layout import apply_layout\n"
        "fig, (a, b) = plt.subplots(1, 2)\na.plot([0, 1]); a.legend(['x']); b.plot([1, 0])\n"
        "apply_layout(fig, {'a': a, 'b': b})\nfig.savefig(sys.argv[1])\n"
        "print(a.lines[0].get_linewidth(), a.get_legend().get_visible(), a.spines['top'].get_visible())\n"
    )
    r = subprocess.run(
        [sys.executable, str(script), str(tmp_path / "f.pdf")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["2.5", "False", "False"]


def test_a_desaturated_copy_of_a_series_colour_is_the_same_series_and_light_dark_pairs_stay_apart():
    # seaborn draws bars with saturation 0.75: the same hue groups as the lines, in duller colours
    import colorsys
    from matplotlib.colors import to_rgb

    def dull(c):
        h, li, s = colorsys.rgb_to_hls(*to_rgb(c))
        return to_hex(colorsys.hls_to_rgb(h, li, s * 0.75))

    fig, (a, b) = plt.subplots(1, 2)
    a.plot([0, 1], color="C0")
    a.plot([1, 0], color="C1")
    b.bar([0, 1], [1, 2], color=[dull("C0"), dull("C1")])
    b.plot([0, 1], color="#cab2d6")  # Paired: a light purple and its dark partner are two series
    b.plot([1, 0], color="#6a3d9a")
    pal = ["#111111", "#222222", "#333333", "#444444"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        apply_document(
            look_doc({"figure": {"palette": {"name": "P", "colors": pal}}}), fig, {"a": a, "b": b}
        )
    assert [to_hex(p.get_facecolor()) for p in b.patches] == pal[:2]
    assert [to_hex(ln.get_color()) for ln in b.lines] == pal[2:4]
    plt.close(fig)


def test_the_render_reports_the_look_and_each_scope_s_series_count():
    from panelist.render import Renderer

    fig, t = build()
    doc = look_doc(
        {"figure": {"line_width_pt": 2, "palette": {"name": "P", "colors": ["#111111", "#222222"]}}}
    )
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        apply_document(doc, fig, t)
    out = Renderer(fig, t).render(doc, 600)
    assert out["look"]["look"] == doc["look"]
    assert out["look"]["series"] == {
        "figure": 4,
        "a": 2,
        "b": 2,
        "left": 2,
    }  # the script's own colours, before the palette
    assert (
        out["look"]["effective"]["a"]["line_width_pt"] == 2
        and out["look"]["effective"]["figure"] == doc["look"]["figure"]
    )
    plt.close(fig)


def test_a_look_change_redraws_everything():
    from panelist.diff import changed_targets

    assert changed_targets(look_doc(), look_doc({"figure": {"line_width_pt": 2}})) is None
