"""Targets the layout hides (the editor's Delete of what the script draws): hidden, reversible,
never removed."""

import copy
import subprocess
import sys

import matplotlib

matplotlib.use("Agg")
import pytest  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.diff import changed_targets  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402
from test_engine import make_doc, make_fig  # noqa: E402


def with_hidden(names):
    d = make_doc()
    d["hidden"] = names
    return d


@pytest.mark.parametrize(
    "hidden, expect",
    [
        (["nope"], "unknown target"),
        (["note", "note"], "listed twice"),
        ("note", "expected a list"),
    ],
)
def test_bad_hidden_lists_are_reported_by_path(hidden, expect):
    with pytest.raises(LayoutDocumentError, match=expect):
        validate(with_hidden(hidden))


def test_hiding_and_showing_again_gives_back_the_script_s_visibility():
    fig, t = make_fig()
    t["left"].get_legend().set_visible(
        False
    )  # the script's own choice stays when it is shown again
    apply_document(with_hidden(["note", "left"]), fig, t)
    assert not t["note"].get_visible() and not t["left"].get_visible()
    apply_document(with_hidden(["note", "left"]), fig, t)  # twice: the same
    assert not t["note"].get_visible()
    apply_document(make_doc(), fig, t)
    assert (
        t["note"].get_visible()
        and t["left"].get_visible()
        and not t["left"].get_legend().get_visible()
    )


def test_set_hidden_keeps_target_order_and_drops_an_empty_list():
    d = make_doc()
    before = copy.deepcopy(d)
    one = apply_edit(d, {"op": "set_hidden", "names": ["note", "left"], "hidden": True})
    assert one["hidden"] == ["left", "note"] and d == before
    two = apply_edit(one, {"op": "set_hidden", "names": ["left"], "hidden": False})
    assert two["hidden"] == ["note"]
    assert "hidden" not in apply_edit(two, {"op": "set_hidden", "names": ["note"], "hidden": False})
    with pytest.raises(ValueError, match="no target 'x'"):
        apply_edit(d, {"op": "set_hidden", "names": ["x"], "hidden": True})


def test_hiding_redraws_everything():
    assert changed_targets(make_doc(), with_hidden(["note"])) is None


def test_the_render_lists_a_hidden_target_where_it_would_be():
    from panelist.render import Renderer

    fig, t = make_fig()
    shown = Renderer(fig, t).render(make_doc(), 600)["targets"]["note"]
    fig2, t2 = make_fig()
    out = Renderer(fig2, t2).render(with_hidden(["note"]), 600)["targets"]["note"]
    assert out["hidden"] and not shown["hidden"] and out["box"] == shown["box"]
    assert not t2["note"].get_visible()  # measured, then hidden again


def test_hidden_runs_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(compile_document(with_hidden(["note"]), "fig.json"))
    script = tmp_path / "public.py"
    script.write_text(
        "import sys\nsys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg')\n"
        "import matplotlib.pyplot as plt\nfrom fig_layout import apply_layout\n"
        "fig, (a1, a2) = plt.subplots(1, 2)\nnote = fig.text(0.5, 0.95, 'H')\n"
        "apply_layout(fig, {'left': a1, 'right': a2, 'note': note})\nprint(note.get_visible())\n"
    )
    r = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "False"


def test_a_hidden_target_gives_its_room_back_to_its_panel():
    from panelist.render import Renderer

    doc = make_doc()
    doc["groups"] = {"p": {"members": ["left", "right"]}}
    doc["styles"]["apply_to"] = ["left", "right"]
    fig, t = make_fig()
    out = Renderer(fig, t).render({**doc, "hidden": ["right"]}, 600)
    box = {g["name"]: g["box"] for g in out["groups"]}["p"]
    assert box == out["targets"]["left"]["box"]  # only what is still drawn
    fig2, t2 = make_fig()
    gone = Renderer(fig2, t2).render({**doc, "hidden": ["left", "right"]}, 600)
    assert {g["name"] for g in gone["groups"]} == {"p"}  # still listed, to show it again


# --- text the layout writes over the script's (content) ------------------------------------------------------------------
def with_content(content):
    d = make_doc()
    d["content"] = content
    return d


def test_content_rewrites_texts_and_removing_it_gives_back_the_script_s_own():
    fig, t = make_fig()
    doc = with_content({"note": "New heading", "left": {"title": "Decay", "xlabel": "t (ms)"}})
    apply_document(doc, fig, t)
    apply_document(doc, fig, t)  # twice: the same
    assert t["note"].get_text() == "New heading" and t["left"].get_title() == "Decay"
    assert t["left"].get_xlabel() == "t (ms)"
    apply_document(make_doc(), fig, t)
    assert (
        t["note"].get_text() == "Heading"
        and t["left"].get_title() == ""
        and t["left"].get_xlabel() == "time (s)"
    )


@pytest.mark.parametrize(
    "content, expect",
    [
        ({"note": 3}, "a Text target's content is a string"),
        ({"left": {"zlabel": "x"}}, "unknown key 'zlabel'"),
        ({"nope": "x"}, "unknown target"),
    ],
)
def test_bad_content_is_reported_by_path(content, expect):
    with pytest.raises(LayoutDocumentError, match=expect):
        validate(with_content(content))


def test_set_content_sets_and_clears_and_the_render_reports_own_texts():
    from panelist.render import Renderer

    d = apply_edit(
        make_doc(), {"op": "set_content", "target": "left", "key": "ylabel", "text": "Rate"}
    )
    d = apply_edit(d, {"op": "set_content", "target": "note", "text": "Hi"})
    assert d["content"] == {"left": {"ylabel": "Rate"}, "note": "Hi"}
    fig, t = make_fig()
    apply_document(d, fig, t)  # as the editor's session does before each render
    out = Renderer(fig, t).render(d, 600)["targets"]
    assert out["note"]["text"] == "Hi" and out["note"]["own_text"] == "Heading"
    assert out["left"]["labels"]["ylabel"] == "Rate" and out["left"]["own_labels"]["ylabel"] == ""
    d = apply_edit(d, {"op": "set_content", "target": "left", "key": "ylabel", "text": None})
    assert "content" not in apply_edit(d, {"op": "set_content", "target": "note", "text": None})
    assert changed_targets(make_doc(), d) is None  # new text: a full redraw


def test_content_runs_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(
        compile_document(with_content({"note": "Hi", "left": {"title": "T"}}), "fig.json")
    )
    script = tmp_path / "public.py"
    script.write_text(
        "import sys\nsys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg')\n"
        "import matplotlib.pyplot as plt\nfrom fig_layout import apply_layout\n"
        "fig, (a1, a2) = plt.subplots(1, 2)\nnote = fig.text(0.5, 0.95, 'H')\n"
        "apply_layout(fig, {'left': a1, 'right': a2, 'note': note})\nprint(note.get_text(), a1.get_title())\n"
    )
    r = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "Hi T"


# --- a page size never moves or stretches what the script drew -------------------------------------------------------------
def test_a_smaller_page_keeps_every_unplaced_artist_at_its_mm_from_the_top_left():
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(100 / 25.4, 80 / 25.4))
    cax = fig.add_axes((0.85, 0.2, 0.05, 0.6))  # a colorbar-like plot the layout does not bind
    sup = fig.suptitle("S")  # an unbound figure text
    doc = {
        "panelist": 1,
        "page": {"width_mm": 100, "height_mm": 60},
        "targets": {"a": {"type": "Axes"}},
    }

    def mm(a):  # left, top, width, height in mm from the top-left
        w, h = fig.get_size_inches() * 25.4
        x, y, bw, bh = (
            a.get_position().bounds if isinstance(a, plt.Axes) else (*a.get_position(), 0.0, 0.0)
        )
        return [x * w, (1 - y - bh) * h, bw * w, bh * h]

    before = mm(cax) + mm(sup) + mm(ax)
    apply_document(doc, fig, {"a": ax})  # 20 mm off the bottom
    assert mm(cax) + mm(sup) + mm(ax) == pytest.approx(before)
    apply_document(
        {**doc, "page": {"width_mm": 100, "height_mm": 80}}, fig, {"a": ax}
    )  # the script's own size again
    assert cax.get_position().bounds == pytest.approx((0.85, 0.2, 0.05, 0.6))


def test_unnamed_items_follow_the_script_s_figure_on_the_page_frame():
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(100 / 25.4, 80 / 25.4))
    sup = fig.suptitle("S")  # unnamed: the layout cannot move it by itself
    x0, y0 = sup.get_position()
    doc = {
        "panelist": 1,
        "page": {"width_mm": 100, "height_mm": 60},
        "targets": {"a": {"type": "Axes"}},
    }
    shifted = apply_edit(
        doc, {"op": "move_frame", "dx_mm": -5, "dy_mm": -10}
    )  # a trim moved everything 10 mm up
    apply_document(shifted, fig, {"a": ax})
    x, y = sup.get_position()
    assert (x * 100, (1 - y) * 60) == pytest.approx((x0 * 100 - 5, (1 - y0) * 80 - 10))
    half = apply_edit(
        doc, {"op": "move_frame", "kx": 0.5, "ky": 0.75}
    )  # a journal width: in proportion
    assert half["frame"] == {"scale": [0.5, 0.75]}
    apply_document({**half, "page": {"width_mm": 50, "height_mm": 60}}, fig, {"a": ax})
    assert sup.get_position()[0] == pytest.approx(x0)  # still centred on the page
    assert "frame" not in apply_edit(
        shifted, {"op": "move_frame", "dx_mm": 5, "dy_mm": 10}
    )  # back: dropped


def test_the_render_reports_what_no_target_names_but_not_what_the_layout_owns():
    from panelist.render import Renderer

    fig, t = make_fig()
    fig.suptitle("Unnamed")
    doc = make_doc()  # owns two letters: drawn, but not "unbound"
    apply_document(doc, fig, t)
    out = Renderer(fig, t).render(doc, 600)
    assert (
        len(out["unbound"]) == 1 and out["unbound"][0][1] < 20
    )  # the suptitle, at the top of the page
