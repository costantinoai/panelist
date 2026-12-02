"""Text styles: the set_styles edit, style presets, and live restyling that matches a fresh run."""

import copy
import json
import subprocess
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from panelist import document, styles  # noqa: E402
from panelist.apply import apply_document  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import LayoutDocumentError, styled_targets  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def make_doc():
    return {
        "panelist": 1,
        "page": {"width_mm": 120, "height_mm": 60},
        "targets": {
            "a": {"type": "Axes"},
            "a.legend": {"type": "Legend"},
            "note": {"type": "Text", "role": "annotation"},
            "free": {"type": "Text"},
        },
        "texts": [
            {
                "id": "letter_a",
                "text": "a",
                "role": "panel_letter",
                "anchor": {"target": "a", "point": [0, 1], "offset_mm": [-8, -2]},
            }
        ],
    }


def make_fig():
    fig, ax = plt.subplots(figsize=(4, 2))
    ax.plot([0, 1], [0, 1], label="line")
    ax.set_title("Title")
    ax.set_xlabel("time (s)")
    leg = ax.legend()
    note = fig.text(0.1, 0.1, "note")
    free = fig.text(0.9, 0.1, "free")
    return fig, {"a": ax, "a.legend": leg, "note": note, "free": free}


# --- the edit -------------------------------------------------------------------------------------------------------
def test_styled_targets_are_axes_legends_and_texts_with_a_role():
    assert styled_targets(make_doc()) == ["a", "a.legend", "note"]


def test_set_styles_replaces_given_roles_and_keeps_the_others():
    doc = make_doc()
    doc["styles"] = {"roles": {"title": {"size": 7}, "legend": {"size": 6}}, "apply_to": ["a"]}
    before = copy.deepcopy(doc)
    new = apply_edit(doc, {"op": "set_styles", "roles": {"title": {"size": 8, "weight": "bold"}}})
    assert new["styles"] == {
        "roles": {"title": {"size": 8, "weight": "bold"}, "legend": {"size": 6}},
        "apply_to": ["a"],
    }
    assert doc == before  # the input is never changed


def test_set_styles_null_removes_a_role_and_empty_styles_disappear():
    doc = make_doc()
    doc["styles"] = {"roles": {"title": {"size": 7}}}
    assert "styles" not in apply_edit(doc, {"op": "set_styles", "roles": {"title": None}})


def test_set_styles_replace_is_a_whole_preset_and_all_means_every_styled_target():
    doc = make_doc()
    doc["styles"] = {"roles": {"title": {"size": 7}, "legend": {"size": 6}}, "apply_to": ["a"]}
    new = apply_edit(
        doc,
        {
            "op": "set_styles",
            "roles": {"axis_label": {"size": 6}},
            "replace": True,
            "apply_to": "all",
        },
    )
    assert new["styles"] == {
        "roles": {"axis_label": {"size": 6}},
        "apply_to": ["a", "a.legend", "note"],
        "all_text": True,
    }


@pytest.mark.parametrize(
    "edit, expect",
    [
        ({"roles": {"title": {"size": -1}}}, "must be > 0"),
        ({"roles": {"title": {"weight": "heavy"}}}, "expected 'normal' or 'bold'"),
        ({"roles": {"headline": {"size": 7}}}, "unknown key 'headline'"),
        ({"apply_to": ["free"]}, "needs a 'role'"),
        ({"apply_to": "everything"}, "'all' or a list"),
    ],
)
def test_set_styles_refuses_bad_styles(edit, expect):
    with pytest.raises((LayoutDocumentError, ValueError), match=expect):
        apply_edit(make_doc(), {"op": "set_styles", **edit})


# --- live restyling ---------------------------------------------------------------------------------------------------
def _sizes(fig, t):
    ax = t["a"]
    fig.canvas.draw()
    return {
        "title": ax.title.get_fontsize(),
        "xlabel": ax.xaxis.label.get_fontsize(),
        "tick": ax.get_xticklabels()[0].get_fontsize(),
        "legend": t["a.legend"].get_texts()[0].get_fontsize(),
        "note": t["note"].get_fontsize(),
        "title_weight": ax.title.get_fontweight(),
        "family": tuple(ax.xaxis.label.get_fontfamily()),
    }


def test_removing_a_style_on_a_live_figure_gives_what_a_fresh_run_gives():
    # The editor applies every new layout to the same live figure. A style it no longer sets must
    # come back to what the plotting code drew, exactly as in a fresh run of the script.
    styled = make_doc()
    styled["styles"] = {
        "roles": {
            "title": {"size": 11, "weight": "bold"},
            "axis_label": {"size": 9, "family": ["DejaVu Serif"]},
            "tick_label": {"size": 5},
            "legend": {"size": 4},
            "annotation": {"size": 13},
        },
        "apply_to": ["a", "a.legend", "note"],
    }
    fig, t = make_fig()
    fresh = _sizes(fig, t)
    apply_document(styled, fig, t)
    assert _sizes(fig, t)["title"] == 11 and _sizes(fig, t)["tick"] == 5
    apply_document(make_doc(), fig, t)  # every style removed (undo, or a JSON edit)
    assert _sizes(fig, t) == fresh


def test_restyling_twice_is_idempotent():
    doc = make_doc()
    doc["styles"] = {"roles": {"title": {"size": 11}, "tick_label": {"size": 5}}, "apply_to": ["a"]}
    fig, t = make_fig()
    apply_document(doc, fig, t)
    once = _sizes(fig, t)
    apply_document(doc, fig, t)
    assert _sizes(fig, t) == once


# --- presets ----------------------------------------------------------------------------------------------------------
def test_builtin_presets_are_valid_and_cite_their_source():
    found = styles.load_presets(user_dirs=[])
    assert found["errors"] == []
    by_id = {p["id"]: p for p in found["presets"]}
    assert {"panelist", "nature"} <= set(by_id)
    nature = by_id["nature"]["roles"]
    assert nature["panel_letter"] == {
        "size": 8,
        "weight": "bold",
        "style": "normal",
        "family": ["Arial", "DejaVu Sans"],
    }
    assert all(5 <= st["size"] <= 7 for r, st in nature.items() if r != "panel_letter")
    assert by_id["nature"]["source"].startswith("https://research-figure-guide.nature.com/")


def test_user_presets_are_added_and_bad_files_are_reported_with_their_path(tmp_path):
    (tmp_path / "lab.json").write_text(json.dumps({"name": "Lab", "roles": {"title": {"size": 9}}}))
    (tmp_path / "broken.json").write_text("{not json")
    (tmp_path / "wrong.json").write_text(
        json.dumps({"name": "Wrong", "roles": {"title": {"size": "big"}}})
    )
    (tmp_path / "nature.json").write_text(json.dumps({"name": "Mine", "roles": {}}))
    found = styles.load_presets(user_dirs=[tmp_path])
    ids = [p["id"] for p in found["presets"]]
    assert "lab" in ids and ids.count("nature") == 1
    errs = "\n".join(found["errors"])
    for name in ("broken.json", "wrong.json", "nature.json"):
        assert str(tmp_path / name) in errs
    assert "same name as a built-in" in errs


def test_user_dirs_come_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("PANELIST_STYLES", str(tmp_path))
    assert styles.user_dirs() == [tmp_path]
    monkeypatch.delenv("PANELIST_STYLES")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert styles.user_dirs() == [tmp_path / "panelist" / "styles"]


# --- the published figure -----------------------------------------------------------------------------------------------
def test_a_preset_on_the_demo_reaches_every_text_through_the_compiled_module(tmp_path):
    nature = {p["id"]: p for p in styles.load_presets(user_dirs=[])["presets"]}["nature"]["roles"]
    doc = json.loads((ROOT / "examples/demo/panelist-layouts/demo.layout.json").read_text())
    doc = apply_edit(doc, {"op": "set_styles", "roles": nature, "replace": True, "apply_to": "all"})
    (tmp_path / "demo_layout.py").write_text(compile_document(doc, "demo.layout.json"))
    script = tmp_path / "public.py"
    script.write_text(
        "import sys, json\n"
        "sys.modules['panelist'] = None  # any import of panelist now fails\n"
        f"sys.path.append({str(ROOT / 'examples/demo')!r})  # after the compiled module's folder\n"
        "import matplotlib; matplotlib.use('Agg')\n"
        "from demo_figure import build\n"
        "from demo_layout import apply_layout\n"
        "fig, t = build()\n"
        "apply_layout(fig, t)\n"
        "fig.canvas.draw()\n"
        "a = t['a']\n"
        "letter = next(x for x in fig.artists if (x.get_gid() or '').endswith('letter_a'))\n"
        "print(json.dumps({'title': [a.title.get_fontsize(), a.title.get_fontweight()],\n"
        "  'xlabel': a.xaxis.label.get_fontsize(), 'tick': a.get_xticklabels()[0].get_fontsize(),\n"
        "  'legend': t['a.legend'].get_texts()[0].get_fontsize(),\n"
        "  'letter': [letter.get_fontsize(), letter.get_fontweight()], 'family': a.xaxis.label.get_fontfamily()}))\n"
    )
    r = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got["title"] == [nature["title"]["size"], nature["title"].get("weight", "normal")]
    assert got["xlabel"] == nature["axis_label"]["size"]
    assert got["tick"] == nature["tick_label"]["size"]
    assert got["legend"] == nature["legend"]["size"]
    assert got["letter"] == [8, "bold"]
    assert got["family"] == nature["axis_label"]["family"]


# --- the editor backend -----------------------------------------------------------------------------------------------
def test_open_carries_presets_fonts_and_styles_and_a_style_edit_rerenders(tmp_path):
    from panelist import serve

    (tmp_path / "panelist-layouts").mkdir()
    for f in ("panelist-layouts/demo.layout.json", "demo_figure.py"):
        (tmp_path / f).write_text((ROOT / "examples/demo" / f).read_text())
    path = tmp_path / "panelist-layouts/demo.layout.json"
    session = serve.Session()
    out = session.open(str(path), path.read_text(), 600)
    assert {"nature", "panelist"} <= {p["id"] for p in out["presets"]["presets"]}
    assert "DejaVu Sans" in out["fonts"]
    assert {"tab10", "viridis"} <= {p["name"] for p in out["palettes"]}  # the Look panel's palettes
    assert out["look"]["series"]["figure"] >= 1
    assert out["styles"]["reachable"] == ["a", "b", "c", "d", "a.legend"]
    assert out["styles"]["roles"]["title"] == {"size": 7, "weight": "bold"}
    text = session.edit(path.read_text(), {"op": "set_styles", "roles": {"title": {"size": 9}}})[
        "text"
    ]
    again = session.update(text, 600)
    assert again["partial"] is False and again["styles"]["roles"]["title"] == {"size": 9}
    assert session.renderer.targets["a"].title.get_fontsize() == 9


# --- every text: notes, colorbars, figure titles, unnamed Axes ---------------------------------------------------------
ROLES = {
    "title": {"size": 11, "weight": "bold"},
    "axis_label": {"size": 9},
    "tick_label": {"size": 5},
    "legend": {"size": 4},
    "annotation": {"size": 13, "style": "italic"},
}


def rich_fig():
    """A named Axes with notes and a colorbar, an unnamed Axes, figure titles, a figure legend and a
    loose figure text."""
    fig, (ax, other) = plt.subplots(1, 2, figsize=(6, 3))
    im = ax.imshow([[0, 1], [1, 0]])
    cb = fig.colorbar(im, ax=ax, label="value")
    note = ax.text(0.5, 0.5, "note")
    arrow = ax.annotate("peak", xy=(0, 0), xytext=(1, 1))
    other.plot([0, 1], label="line")
    other.set_title("unnamed")
    sup, supx = fig.suptitle("Figure title"), fig.supxlabel("shared x")
    figleg = fig.legend()
    loose = fig.text(0.01, 0.01, "loose")
    named = fig.text(0.9, 0.95, "named")
    parts = {
        "note": note,
        "arrow": arrow,
        "cb_label": cb.ax.yaxis.label,
        "cb_ax": cb.ax,
        "other": other,
        "sup": sup,
        "supx": supx,
        "figleg": figleg,
        "loose": loose,
    }
    return fig, {"a": ax, "named": named}, parts


def rich_doc(**styles):
    return {
        "panelist": 1,
        "page": {"width_mm": 150, "height_mm": 80},
        "targets": {"a": {"type": "Axes"}, "named": {"type": "Text", "role": "legend"}},
        "styles": {"roles": ROLES, **styles},
    }


def _read(fig, p):
    fig.canvas.draw()
    return {
        "note": (p["note"].get_fontsize(), p["note"].get_fontstyle()),
        "arrow": p["arrow"].get_fontsize(),
        "cb_label": p["cb_label"].get_fontsize(),
        "cb_tick": p["cb_ax"].get_yticklabels()[0].get_fontsize(),
        "other_title": p["other"].title.get_fontsize(),
        "other_tick": p["other"].get_xticklabels()[0].get_fontsize(),
        "sup": (p["sup"].get_fontsize(), p["sup"].get_fontweight()),
        "supx": p["supx"].get_fontsize(),
        "figleg": p["figleg"].get_texts()[0].get_fontsize(),
        "loose": p["loose"].get_fontsize(),
    }


def test_a_named_axes_styles_its_notes_and_its_colorbar():
    fig, t, p = rich_fig()
    fresh = _read(fig, p)
    apply_document(rich_doc(apply_to=["a"]), fig, t)
    got = _read(fig, p)
    assert got["note"] == (13, "italic") and got["arrow"] == 13
    assert got["cb_label"] == 9 and got["cb_tick"] == 5
    for k in (
        "other_title",
        "other_tick",
        "sup",
        "supx",
        "figleg",
        "loose",
    ):  # not named, not all_text
        assert got[k] == fresh[k], k


def test_all_text_reaches_every_text_and_named_targets_keep_their_role():
    fig, t, p = rich_fig()
    apply_document(rich_doc(apply_to=["a", "named"], all_text=True), fig, t)
    got = _read(fig, p)
    assert got["other_title"] == 11 and got["other_tick"] == 5
    assert got["sup"] == (11, "bold") and got["supx"] == 9
    assert got["figleg"] == 4 and got["loose"] == 13
    assert t["named"].get_fontsize() == 4  # its own role (legend), not the annotation of all_text


def test_removing_all_text_returns_every_text_to_the_script():
    fig, t, p = rich_fig()
    fresh = _read(fig, p)
    apply_document(rich_doc(apply_to=["a", "named"], all_text=True), fig, t)
    doc = rich_doc()
    del doc["styles"]
    apply_document(doc, fig, t)
    assert _read(fig, p) == fresh


def test_set_styles_all_means_all_text_and_a_list_means_only_those():
    doc = apply_edit(
        make_doc(), {"op": "set_styles", "roles": {"title": {"size": 8}}, "apply_to": "all"}
    )
    assert doc["styles"]["all_text"] is True
    doc = apply_edit(doc, {"op": "set_styles", "apply_to": ["a"]})
    assert "all_text" not in doc["styles"] and doc["styles"]["apply_to"] == ["a"]
    bad = make_doc()
    bad["styles"] = {"all_text": "yes"}
    with pytest.raises(LayoutDocumentError, match="all_text"):
        apply_edit(bad, {"op": "set_styles"})


def test_all_text_runs_with_panelist_blocked(tmp_path):
    (tmp_path / "rich_layout.py").write_text(
        compile_document(rich_doc(apply_to=["a", "named"], all_text=True), "rich.json")
    )
    script = tmp_path / "public.py"
    script.write_text(
        "import sys, json\nsys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg')\n"
        "import matplotlib.pyplot as plt\nfrom rich_layout import apply_layout\n"
        "fig, (ax, other) = plt.subplots(1, 2)\ncb = fig.colorbar(ax.imshow([[0, 1], [1, 0]]), ax=ax, label='v')\n"
        "ax.text(0.5, 0.5, 'note'); sup = fig.suptitle('T'); named = fig.text(0.9, 0.9, 'n')\n"
        "apply_layout(fig, {'a': ax, 'named': named})\nfig.canvas.draw()\n"
        "print(json.dumps([cb.ax.yaxis.label.get_fontsize(), ax.texts[0].get_fontsize(), sup.get_fontsize(), other.title.get_fontsize()]))\n"
    )
    r = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout.strip().splitlines()[-1]) == [9, 13, 11, 11]


# --- page widths in presets (journal sizes) -----------------------------------------------------------------------------
def test_journal_presets_carry_the_widths_read_from_their_guides():
    by_id = {p["id"]: p for p in styles.load_presets(user_dirs=[])["presets"]}
    assert by_id["nature"]["page"]["widths_mm"] == {
        "Single column": 89,
        "1.5 column": 120,
        "Double column": 183,
    }
    assert by_id["nature"]["page"]["max_height_mm"] == 247
    assert by_id["elsevier"]["page"]["widths_mm"] == {
        "Single column": 90,
        "1.5 column": 140,
        "Double column": 190,
    }
    assert by_id["plos-one"]["page"]["widths_mm"] == {"Text column": 132, "Full page": 190.5}
    for p in by_id.values():
        if "page" in p:
            assert p["page"]["source"].startswith("https://")


@pytest.mark.parametrize(
    "spec, expect",
    [
        ({"name": "X"}, "needs 'roles', 'look', 'page' or 'rules'"),
        ({"name": "X", "page": {"widths_mm": {}}}, "page.widths_mm"),
        ({"name": "X", "page": {"widths_mm": {"Single": -3}}}, "must be > 0"),
        (
            {"name": "X", "page": {"widths_mm": {"Single": 80}, "max_height_mm": "tall"}},
            "page.max_height_mm",
        ),
        ({"name": "X", "page": {"widths_mm": {"Single": 80}, "bleed": 3}}, "unknown key 'bleed'"),
    ],
)
def test_bad_page_presets_are_reported_with_their_path(tmp_path, spec, expect):
    (tmp_path / "x.json").write_text(json.dumps(spec))
    errs = "\n".join(styles.load_presets(user_dirs=[tmp_path])["errors"])
    assert str(tmp_path / "x.json") in errs and expect in errs


# --- a panel's box holds the texts the layout anchors to it (its letter) --------------------------------------------------
def test_a_panel_box_includes_its_anchored_letter(tmp_path):
    from panelist.render import Renderer

    sys.path.insert(0, str(ROOT / "examples/demo"))
    from demo_figure import build

    doc = json.loads((ROOT / "examples/demo/panelist-layouts/demo.layout.json").read_text())
    fig, t = build()
    apply_document(doc, fig, t)
    out = Renderer(fig, t).render(doc, 900)
    box = next(g for g in out["groups"] if g["name"] == "panel_a")["box"]
    axes_box = out["targets"]["a"]["box"]
    letter = next(a for a in fig.artists if (a.get_gid() or "") == "panelist:letter_a")
    lb = letter.get_window_extent(fig.canvas.get_renderer())
    assert (
        box[0] <= round(lb.x0, 1) < axes_box[0]
    )  # the letter sits left of the plot and inside the box


def test_the_renderer_finds_owned_texts_by_the_gid_the_generated_code_gives_them():
    from panelist import compiler, render

    assert f'_GID = "{render.OWNED_GID}"' in compiler._RUNTIME


def test_removing_a_tick_style_gives_back_tick_labels_styled_one_by_one():
    # the script styles its tick labels one by one; removing a tick
    # style must restore them
    fig, ax = plt.subplots(figsize=(4, 4))
    fig.canvas.draw()
    for i, t in enumerate(ax.get_xticklabels()):
        t.set_fontsize(15 + i)
        t.set_fontfamily("DejaVu Serif")

    def mine():
        return [(t.get_fontsize(), t.get_fontfamily()) for t in ax.get_xticklabels()]

    before = mine()
    doc = {
        "panelist": 1,
        "page": {"width_mm": 100, "height_mm": 100},
        "targets": {"a": {"type": "Axes"}},
    }
    styled = {
        **doc,
        "styles": {
            "roles": {"tick_label": {"size": 5, "family": ["DejaVu Sans"]}},
            "all_text": True,
        },
    }
    apply_document(styled, fig, {"a": ax})
    fig.canvas.draw()
    assert {s for s, _ in mine()} == {5}
    apply_document(doc, fig, {"a": ax})
    fig.canvas.draw()
    assert mine() == before
    plt.close(fig)


def test_elsevier_and_plos_one_text_follows_their_guides():
    # Elsevier: "7 pt for normal text and no smaller than 6 pt"; PLOS ONE: "Arial, Times, or Symbol
    # font in 8-12 point"
    by_id = {p["id"]: p for p in styles.load_presets(user_dirs=[])["presets"]}
    for pid, lo, hi in (("elsevier", 7, 7), ("plos-one", 8, 12)):
        p = by_id[pid]
        assert set(p["roles"]) == set(document.ROLES)
        assert all(
            lo <= st["size"] <= hi and st["family"][0] == "Arial" for st in p["roles"].values()
        )
        assert p["source"].startswith("https://") and p["checked"] == "2026-11-26"
