"""Annotations the layout owns: shapes (line, arrow, box, ellipse) and text boxes, following a panel
or the page."""

import copy

import matplotlib

matplotlib.use("Agg")
import pytest  # noqa: E402

from panelist.document import LayoutDocumentError, validate  # noqa: E402
from test_engine import make_doc  # noqa: E402

ARROW = {
    "id": "arrow1",
    "kind": "arrow",
    "points_mm": [[20, 20], [40, 30]],
    "style": {"color": "#d62728", "width_pt": 1, "heads": "end"},
    "follow": "b",
}
BOX = {
    "id": "box1",
    "kind": "rect",
    "rect_mm": [100, 10, 30, 20],
    "style": {"color": "#000000", "fill": "none", "dash": "dashed"},
}


def doc_with(*shapes, texts=None):
    d = make_doc()
    d["shapes"] = list(shapes)
    if texts is not None:
        d["texts"] = texts
    return d


# --- schema ------------------------------------------------------------------------------------------------------------
def test_shapes_and_text_boxes_validate():
    validate(
        doc_with(
            ARROW,
            BOX,
            {"id": "e", "kind": "ellipse", "rect_mm": [5, 5, 10, 8]},
            {
                "id": "l",
                "kind": "line",
                "points_mm": [[0, 0], [10, 0]],
                "style": {"dash": "dotted", "width_pt": 0.5},
            },
        )
    )
    d = make_doc()
    d["texts"].append(
        {
            "id": "note",
            "text": "n = 12",
            "at_mm": [60, 40],
            "box": {"fill": "#ffffff", "edge": "#000000", "pad_mm": 1},
            "follow": "b",
        }
    )
    validate(d)


@pytest.mark.parametrize(
    "shape, expect",
    [
        ({**ARROW, "kind": "star"}, r"\$\.shapes\[0\]\.kind"),
        ({**ARROW, "points_mm": [[0, 0]]}, r"\$\.shapes\[0\]\.points_mm"),
        ({k: v for k, v in BOX.items() if k != "rect_mm"}, r"missing key 'rect_mm'"),
        ({**BOX, "rect_mm": [0, 0, -1, 2]}, r"must be > 0"),
        ({**ARROW, "style": {"color": "red"}}, r"#rrggbb"),
        ({**ARROW, "style": {"width_pt": 0}}, r"must be > 0"),
        ({**ARROW, "style": {"heads": "many"}}, r"heads"),
        ({**BOX, "style": {"heads": "end"}}, r"only arrows have heads"),
        ({**ARROW, "follow": "nobody"}, r"\$\.shapes\[0\]\.follow"),
        # a follower of an Axes did not move when the Axes was placed
        # elsewhere; only panels (groups) are followed, which is what the editor makes
        ({**ARROW, "follow": "left"}, r"\$\.shapes\[0\]\.follow: expected a group"),
    ],
)
def test_bad_shapes_are_reported_by_path(shape, expect):
    with pytest.raises(LayoutDocumentError, match=expect):
        validate(doc_with(shape))


def test_ids_are_unique_across_shapes_and_texts():
    d = doc_with({**BOX, "id": "letter-a"})
    with pytest.raises(LayoutDocumentError, match="letter-a"):
        validate(d)


def test_a_text_follows_only_when_placed_on_the_page():
    d = make_doc()
    d["texts"][0]["follow"] = "b"  # letter-a is anchored: it already follows its plot
    with pytest.raises(LayoutDocumentError, match="follow"):
        validate(d)


def test_the_input_document_is_never_changed_by_validation():
    d = doc_with(ARROW)
    before = copy.deepcopy(d)
    validate(d)
    assert d == before


# --- edits --------------------------------------------------------------------------------------------------------------
from panelist.edits import apply_edit  # noqa: E402


def test_set_shape_creates_then_replaces_and_never_changes_its_input():
    d = make_doc()
    before = copy.deepcopy(d)
    one = apply_edit(d, {"op": "set_shape", "shape": ARROW})
    assert one["shapes"] == [ARROW] and d == before
    moved = {**ARROW, "points_mm": [[25, 20], [45, 30]]}
    two = apply_edit(one, {"op": "set_shape", "shape": moved})
    assert two["shapes"] == [moved]


def test_set_text_creates_and_replaces_an_owned_text():
    note = {"id": "note", "text": "n = 12", "at_mm": [60, 40], "box": {"fill": "#ffffff"}}
    d = apply_edit(make_doc(), {"op": "set_text", "text": note})
    assert d["texts"][-1] == note
    d = apply_edit(d, {"op": "set_text", "text": {**note, "text": "n = 13"}})
    assert [t["text"] for t in d["texts"] if t["id"] == "note"] == ["n = 13"]


def test_delete_owned_removes_a_shape_or_a_text_and_refuses_unknown_ids():
    d = apply_edit(make_doc(), {"op": "set_shape", "shape": BOX})
    assert "shapes" not in apply_edit(d, {"op": "delete_owned", "id": "box1"})
    assert [t["id"] for t in apply_edit(d, {"op": "delete_owned", "id": "letter-a"})["texts"]] == [
        "letter-b"
    ]
    with pytest.raises(ValueError, match="no shape or text 'ghost'"):
        apply_edit(d, {"op": "delete_owned", "id": "ghost"})


def test_a_bad_shape_edit_is_refused():
    with pytest.raises(LayoutDocumentError, match="kind"):
        apply_edit(make_doc(), {"op": "set_shape", "shape": {**ARROW, "kind": "star"}})


# --- the compiled figure ------------------------------------------------------------------------------------------------
import subprocess  # noqa: E402
import sys  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from test_engine import make_fig  # noqa: E402


def owned(fig):
    return {
        a.get_gid()[len("panelist:") :]: a
        for a in [*fig.artists, *fig.texts]
        if (a.get_gid() or "").startswith("panelist:")
    }


def test_shapes_compile_to_matplotlib_artists_at_their_mm_following_their_panel():
    d = doc_with(
        ARROW, BOX, {"id": "e", "kind": "ellipse", "rect_mm": [10, 10, 20, 10]}
    )  # page 180 x 90; group b moves +9 x
    fig, t = make_fig()
    apply_document(d, fig, t)
    o = owned(fig)
    assert {"arrow1", "box1", "e"} <= set(o)
    (x0, y0), (x1, y1) = o["arrow1"]._posA_posB  # figure fractions, y up
    assert (
        round(x0 * 180, 6),
        round((1 - y0) * 90, 6),
        round(x1 * 180, 6),
        round((1 - y1) * 90, 6),
    ) == (29, 20, 49, 30)
    assert o["arrow1"].get_edgecolor()[:3] == pytest.approx((214 / 255, 39 / 255, 40 / 255))
    r = o["box1"]
    assert (round(r.get_x() * 180, 6), round((1 - r.get_y() - r.get_height()) * 90, 6)) == (100, 10)
    assert r.get_facecolor()[3] == 0 and r.get_linestyle() == "--"
    e = o["e"]
    assert (
        round(e.center[0] * 180, 6),
        round((1 - e.center[1]) * 90, 6),
        round(e.width * 180, 6),
    ) == (20, 15, 20)


def test_a_text_box_gets_its_fill_and_edge_and_follows_its_panel():
    d = make_doc()
    d["texts"].append(
        {
            "id": "note",
            "text": "n = 12",
            "at_mm": [60, 40],
            "box": {"fill": "#ffffff", "edge": "#333333", "pad_mm": 1},
            "follow": "b",
        }
    )
    fig, t = make_fig()
    apply_document(d, fig, t)
    note = owned(fig)["note"]
    x, y = note.get_position()
    assert (round(x * 180, 6), round((1 - y) * 90, 6)) == (69, 40)  # + group b's 9 mm
    patch = note.get_bbox_patch()
    assert patch.get_facecolor()[:3] == (1, 1, 1) and patch.get_edgecolor()[:3] == pytest.approx(
        (0.2, 0.2, 0.2)
    )


def test_shapes_are_redrawn_not_stacked_and_go_when_removed():
    fig, t = make_fig()
    from collections import Counter

    def per_gid():  # every artist counted: a dict keyed by gid would hide a duplicate
        return Counter(
            a.get_gid()
            for a in [*fig.texts, *fig.artists]
            if (a.get_gid() or "").startswith("panelist:")
        )

    apply_document(doc_with(ARROW, BOX), fig, t)
    apply_document(doc_with(ARROW, BOX), fig, t)
    counts = per_gid()
    assert counts["panelist:arrow1"] == 1 and counts["panelist:box1"] == 1
    assert set(counts.values()) == {1}
    extra = matplotlib.lines.Line2D(
        [0, 1], [0, 1], gid="panelist:arrow1"
    )  # negative control: a stacked copy is seen
    fig.add_artist(extra)
    assert per_gid()["panelist:arrow1"] == 2
    extra.remove()
    apply_document(make_doc(), fig, t)
    assert not {"arrow1", "box1"} & set(owned(fig))


def test_shapes_run_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(compile_document(doc_with(ARROW, BOX), "fig.json"))
    script = tmp_path / "public.py"
    script.write_text(
        "import sys\nsys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg')\n"
        "import matplotlib.pyplot as plt\nfrom fig_layout import apply_layout\n"
        "fig, (a1, a2) = plt.subplots(1, 2)\nnote = fig.text(0.5, 0.95, 'H')\n"
        "apply_layout(fig, {'left': a1, 'right': a2, 'note': note})\nfig.savefig(sys.argv[1])\n"
        "print(sorted(a.get_gid() for a in fig.artists if a.get_gid()))\n"
    )
    r = subprocess.run(
        [sys.executable, str(script), str(tmp_path / "f.pdf")],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    assert "panelist:arrow1" in r.stdout and "panelist:box1" in r.stdout


def test_moving_a_followed_panel_names_its_shapes_as_moved_so_they_are_drawn_again():
    from panelist.diff import changed_targets

    old = doc_with(ARROW)  # ARROW follows group b (which holds 'note')
    new = copy.deepcopy(old)
    new["groups"]["b"]["translate_mm"] = [12, 0]
    assert changed_targets(old, new) == {"note", "panelist:" + ARROW["id"]}
    unrelated = copy.deepcopy(old)
    unrelated["place"][1]["rect_mm"] = [
        106,
        10,
        70,
        60,
    ]  # 'right' moves; nothing follows it or is anchored to it
    assert changed_targets(old, unrelated) == {"right"}


def test_a_boxed_text_is_measured_with_its_box():
    # the editor's box for a text in a box (selection, cell room, trim)
    # holds the padding
    from panelist.render import Renderer
    import matplotlib.pyplot as plt

    d = {
        "panelist": 1,
        "page": {"width_mm": 100, "height_mm": 100},
        "targets": {"a": {"type": "Axes"}},
        "texts": [
            {
                "id": "t",
                "text": "Hello",
                "at_mm": [20, 20],
                "box": {"fill": "#ffffff", "edge": "#000000", "pad_mm": 5},
            }
        ],
    }
    fig, ax = plt.subplots()
    apply_document(d, fig, {"a": ax})
    out = Renderer(fig, {"a": ax}).render(d, 1000)
    tx = next(x for x in fig.texts if x.get_gid() == "panelist:t")
    patch = tx.get_bbox_patch().get_window_extent(fig.canvas.get_renderer())
    k = out["px_per_mm"] / (fig.dpi / 25.4)  # render px per figure px
    box = out["owned"][0]["box"]
    assert box[2] == pytest.approx(patch.width * k, abs=1.0) and box[3] == pytest.approx(
        patch.height * k, abs=1.0
    )
    assert box[2] > 10 * out["px_per_mm"]  # at least the 2 x 5 mm of padding
    plt.close(fig)


# --- what the editor is told --------------------------------------------------------------------------------------------
def test_the_render_lists_owned_items_and_a_followed_panel_box_holds_them(tmp_path):
    import json as _json
    from pathlib import Path as _Path
    from panelist.render import Renderer

    root = _Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "examples/demo"))
    from demo_figure import build

    doc = _json.loads((root / "examples/demo/panelist-layouts/demo.layout.json").read_text())
    doc["shapes"] = [
        {"id": "arrow1", "kind": "arrow", "points_mm": [[175, 2], [178, 6]], "follow": "panel_b"}
    ]
    fig, t = build()
    apply_document(doc, fig, t)
    out = Renderer(fig, t).render(doc, 900)
    items = {o["id"]: o for o in out["owned"]}
    assert (
        items["arrow1"]["kind"] == "arrow"
        and items["arrow1"]["follows"] == "panel_b"
        and items["arrow1"]["box"]
    )
    assert items["letter_a"]["kind"] == "text" and items["letter_a"]["follows"] == "a"
    bx, by, bw, bh = next(g for g in out["groups"] if g["name"] == "panel_b")["box"]
    ax, ay, aw, ah = items["arrow1"]["box"]
    assert (
        bx <= ax and ax + aw <= bx + bw + 0.1 and by <= ay
    )  # the arrow, near the page corner, is inside b's box


def test_ungroup_hands_followers_to_the_parent_or_the_page_without_moving_them():
    # ungrouping a group that shapes or texts follow was refused
    # (dangling follow)
    from panelist.document import follow_translation

    d = {
        "panelist": 1,
        "page": {"width_mm": 100, "height_mm": 100},
        "targets": {"a": {"type": "Axes"}, "b": {"type": "Axes"}},
        "groups": {
            "outer": {"members": ["p", "b"], "translate_mm": [1, 2]},
            "p": {"members": ["a"], "translate_mm": [5, 3]},
        },
        "shapes": [
            {"id": "arrow1", "kind": "arrow", "points_mm": [[10, 10], [20, 20]], "follow": "p"},
            {"id": "box1", "kind": "rect", "rect_mm": [30, 30, 5, 5], "follow": "outer"},
        ],
        "texts": [{"id": "n", "text": "n = 3", "at_mm": [40, 40], "follow": "p"}],
    }

    def drawn(doc):  # where each follower is on the page
        out = {}
        for s in doc.get("shapes", []):
            fx, fy = follow_translation(doc, s["follow"]) if "follow" in s else (0, 0)
            out[s["id"]] = (
                [[x + fx, y + fy] for x, y in s["points_mm"]]
                if "points_mm" in s
                else [s["rect_mm"][0] + fx, s["rect_mm"][1] + fy]
            )
        for t in doc.get("texts", []):
            fx, fy = follow_translation(doc, t["follow"]) if "follow" in t else (0, 0)
            out[t["id"]] = [t["at_mm"][0] + fx, t["at_mm"][1] + fy]
        return out

    once = apply_edit(d, {"op": "ungroup", "group": "p"})
    assert once["shapes"][0]["follow"] == "outer" and once["texts"][0]["follow"] == "outer"
    assert drawn(once) == drawn(d)
    twice = apply_edit(once, {"op": "ungroup", "group": "outer"})
    assert all("follow" not in x for x in (*twice["shapes"], *twice["texts"]))  # on the page now
    assert drawn(twice) == drawn(d)
