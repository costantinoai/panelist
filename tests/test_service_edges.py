"""The services around a layout: preflight's rules and what it counts, export never replacing a file
it was not asked to, the edit service refusing what the open figure cannot take, the redraw plan for
shapes drawn from two plots, the adapter helpers and preset checks."""

import base64
import io
import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PIL import Image  # noqa: E402

from panelist.adapters import letter_by_gid  # noqa: E402
from panelist.diff import changed_targets  # noqa: E402
from panelist.export import export  # noqa: E402
from panelist.preflight import preflight  # noqa: E402
from panelist.serve import Session  # noqa: E402
from panelist.styles import check_file, preset_schema  # noqa: E402


def _doc(targets=None, **extra):
    return {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {n: {"type": k} for n, k in (targets or {"a": "Axes"}).items()},
        **extra,
    }


@pytest.fixture(autouse=True)
def _close():
    yield
    plt.close("all")


def test_preflight_checks_a_letter_only_rule():
    fig, ax = plt.subplots()
    letter = fig.text(0.1, 0.95, "a", size=12)
    d = _doc({"letter": "Text"})
    d["targets"]["letter"]["role"] = "panel_letter"
    r = preflight(fig, {"letter": letter}, d, {"rules": {"letter_max_pt": 8}})
    assert any(i.get("select") == "letter" for i in r["issues"])


def test_preflight_skips_the_texts_of_a_plot_drawn_without_axes():
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.plot([1, 10, 100], [1, 10, 100])
    ax.set(
        xlim=(1, 100), ylim=(1, 100), title="T"
    )  # a title: tick labels then get their text in the draw
    ax.tick_params(labelsize=13)
    ax.set_axis_off()
    assert not preflight(fig, {"a": ax}, _doc(), {"rules": {"max_text_pt": 12}})["issues"]


def test_preflight_reports_a_legend_frame_off_the_page():
    fig, ax = plt.subplots()
    (line,) = ax.plot([0, 1], label="x")
    leg = fig.legend(handles=[line], loc="center left", bbox_to_anchor=(0.99, 0.5))
    leg.get_texts()[0].set_text("")
    r = preflight(fig, {"a": ax, "leg": leg}, _doc({"a": "Axes", "leg": "Legend"}), {})
    assert any(i.get("select") == "leg" for i in r["issues"])


def test_export_never_replaces_a_file_that_appears_during_the_build(tmp_path):
    out = tmp_path / "fig.png"
    (tmp_path / "adapter.py").write_text(
        "from pathlib import Path\nimport matplotlib.pyplot as plt\n"
        f"def build():\n    Path({str(out)!r}).write_bytes(b'made meanwhile')\n    fig, ax = plt.subplots()\n    return fig, {{'a': ax}}\n"
    )
    r = export(tmp_path / "x.layout.json", _doc(source={"adapter": "adapter.py"}), "png", out=out)
    assert r.get("exists") and out.read_bytes() == b"made meanwhile"
    assert not list(tmp_path.glob(".fig.png.*"))  # nothing staged is left behind


def test_the_edit_service_refuses_moving_a_text_in_plot_coordinates(tmp_path):
    (tmp_path / "adapter.py").write_text(
        "import matplotlib.pyplot as plt\ndef build():\n    fig, a = plt.subplots()\n"
        "    return fig, {'a': a, 'note': a.text(0.5, 0.5, 'Note', transform=a.transAxes)}\n"
    )
    d = _doc({"a": "Axes", "note": "Text"}, source={"adapter": "adapter.py"})
    s = Session()
    s.open(str(tmp_path / "x.layout.json"), json.dumps(d), 600)
    with pytest.raises(ValueError, match="cannot move text"):
        s.edit(json.dumps(d), {"op": "translate_target", "target": "note", "dx_mm": 5, "dy_mm": 0})


def test_moving_a_plot_of_an_inset_shape_needs_a_full_draw():
    shapes = [{"id": "c", "kind": "inset", "inset": "b", "parent": "a"}]
    old = _doc({"a": "Axes", "b": "Axes"}, shapes=shapes)
    new = _doc({"a": "Axes", "b": "Axes"}, shapes=shapes, offsets={"b": [12, 0]})
    assert changed_targets(old, new) is None


def test_what_a_moved_plot_carries_moves_with_it():
    old, new = _doc({"a": "Axes", "leg": "Legend"}), _doc(
        {"a": "Axes", "leg": "Legend"}, offsets={"a": [3, 0]}
    )
    assert changed_targets(old, new, {"a": {"leg"}}) == {"a", "leg"}


def _decode(payload):
    return np.asarray(Image.open(io.BytesIO(base64.b64decode(payload)))).copy()


def test_an_inset_move_shows_what_a_full_draw_shows(tmp_path):
    (tmp_path / "adapter.py").write_text(
        "import matplotlib.pyplot as plt\ndef build():\n    fig = plt.figure(figsize=(6, 4))\n"
        "    a = fig.add_axes([.08, .10, .35, .40]); a.set(xlim=(0, 10), ylim=(0, 10)); a.set_axis_off()\n"
        "    b = fig.add_axes([.63, .60, .23, .23]); b.set(xlim=(2, 4), ylim=(2, 4)); b.set_axis_off()\n"
        "    return fig, {'a': a, 'b': b}\n"
    )
    d = _doc(
        {"a": "Axes", "b": "Axes"},
        source={"adapter": "adapter.py"},
        shapes=[
            {
                "id": "c",
                "kind": "inset",
                "parent": "a",
                "inset": "b",
                "style": {"color": "#ff0000", "width_pt": 2},
            }
        ],
    )
    s = Session()
    before = s.open(str(tmp_path / "x.layout.json"), json.dumps(d), 600)
    s.prepare(["b"])
    s.idle()
    moved = s.edit(
        json.dumps(d), {"op": "translate_target", "target": "b", "dx_mm": 12, "dy_mm": 0}
    )["text"]
    after = s.update(moved, 600)
    shown = _decode(after["png"]) if "png" in after else _decode(before["png"])
    if p := after.get("patch"):
        shown[p["y"] : p["y"] + p["h"], p["x"] : p["x"] + p["w"]] = _decode(p["png"])
    full = _decode(s.update(moved, 600, exact=True)["png"])
    assert not after["exact"] or not np.any(shown != full)


def test_letter_by_gid_with_a_custom_prefix():
    fig = plt.figure()
    assert letter_by_gid("panel-")(fig.text(0.1, 0.9, "a", gid="panel-a")) == "a"


@pytest.mark.parametrize("key", ["description", "source", "checked", "comment"])
def test_preset_free_text_is_text_as_the_schema_says(tmp_path, key):
    p = tmp_path / "x.json"
    p.write_text(json.dumps({"name": "X", key: 4, "roles": {"title": {"size": 8}}}))
    assert preset_schema()["properties"][key]["type"] == "string"
    errors, _ = check_file(p)
    assert errors and key in errors[0]


def test_a_panel_holding_a_text_in_plot_coordinates_can_move(tmp_path):
    """Moving the group moves the text with its plot; only a move of the text's own is refused."""
    (tmp_path / "adapter.py").write_text(
        "import matplotlib.pyplot as plt\ndef build():\n    fig, a = plt.subplots()\n"
        "    return fig, {'a': a, 'note': a.text(0.5, 0.5, 'Note', transform=a.transAxes)}\n"
    )
    d = _doc(
        {"a": "Axes", "note": "Text"},
        source={"adapter": "adapter.py"},
        groups={"panel": {"members": ["a", "note"]}},
    )
    s = Session()
    s.open(str(tmp_path / "x.layout.json"), json.dumps(d), 600)
    moved = s.edit(
        json.dumps(d), {"op": "translate_group", "group": "panel", "dx_mm": 6, "dy_mm": 0}
    )["text"]
    r = s.update(moved, 600)
    assert "error" not in r and json.loads(moved)["groups"]["panel"]["translate_mm"] == [6, 0]


TWO_PLOTS = (
    "import matplotlib.pyplot as plt\ndef build():\n    fig = plt.figure(figsize=(6, 4))\n"
    "    a = fig.add_axes([.08, .15, .35, .7]); a.plot([0, 1], [0, 1])\n"
    "    b = fig.add_axes([.58, .15, .35, .7]); b.plot([0, 1], [1, 0])\n"
    "    return fig, {'a': a, 'b': b}\n"
)


def _two_plots(tmp_path):
    """An open session on a two-plot figure, with counters of the figure's draws and the layout's
    applies."""
    (tmp_path / "adapter.py").write_text(TWO_PLOTS)
    text = json.dumps(_doc({"a": "Axes", "b": "Axes"}, source={"adapter": "adapter.py"}))
    s = Session()
    first = s.open(str(tmp_path / "x.layout.json"), text, 600)
    return s, text, first


def test_grouping_sends_no_image_and_draws_nothing(tmp_path, monkeypatch):
    s, text, first = _two_plots(tmp_path)
    draws = []
    monkeypatch.setattr(s.renderer.fig.canvas, "draw", lambda *a, **k: draws.append(1))
    grouped = s.edit(text, {"op": "group", "items": ["a", "b"], "name": "pair"})["text"]
    r = s.update(grouped, 600, have=first["picture"])
    assert "png" not in r and "patch" not in r and not draws  # the picture shown is still right
    assert r["picture"] == first["picture"] + 1 and r["exact"] and not r["partial"]
    assert [g["name"] for g in r["groups"]] == ["pair"] and r["targets"]["a"]["group"] == "pair"
    back = s.update(
        s.edit(grouped, {"op": "ungroup", "group": "pair"})["text"], 600, have=r["picture"]
    )
    assert (
        "png" not in back
        and not draws
        and back["groups"] == []
        and back["targets"]["a"]["group"] is None
    )


def test_a_canvas_that_missed_a_render_gets_the_whole_page(tmp_path):
    # the host dropped a render (its text changed meanwhile): its canvas still shows an older
    # picture, so the next render, even one that changes nothing that is drawn, comes with the whole
    # page
    s, text, first = _two_plots(tmp_path)
    moved = s.edit(text, {"op": "translate_target", "target": "b", "dx_mm": 5, "dy_mm": 0})["text"]
    s.update(moved, 600, have=first["picture"])  # never passed on to the canvas
    grouped = s.edit(moved, {"op": "group", "items": ["a", "b"], "name": "pair"})["text"]
    r = s.update(grouped, 600, have=first["picture"])
    assert "png" in r and r["picture"] == first["picture"] + 2
    fresh = Session().open(str(tmp_path / "x.layout.json"), grouped, 600)
    assert not np.any(
        _decode(r["png"]) != _decode(fresh["png"])
    )  # and it is the picture a fresh run shows


def test_the_same_text_again_is_not_sent_twice_to_a_canvas_in_step(tmp_path):
    s, text, first = _two_plots(tmp_path)
    again = s.update(text, 600, have=first["picture"])
    assert "png" not in again and again["picture"] == first["picture"]
    assert "png" in s.update(
        text, 600, have=first["picture"] - 1
    )  # a canvas that is not in step: all of it


def test_a_tick_step_far_too_small_for_the_axis_is_refused_with_the_numbers(tmp_path):
    """The edit service refuses a step that asks for more ticks than matplotlib allows on one axis
    (the figure would take minutes to draw, or never appear), and stores nothing; a step that fits
    is taken, and a layout that already holds such a step can still be edited."""
    (tmp_path / "adapter.py").write_text(
        "import matplotlib.pyplot as plt\ndef build():\n    fig, a = plt.subplots()\n"
        "    a.plot([0, 1], [0, 1e6])\n    a.set_ylim(0, 1e6)\n    return fig, {'a': a}\n"
    )
    text = json.dumps(_doc(source={"adapter": "adapter.py"}))
    s = Session()
    s.open(str(tmp_path / "x.layout.json"), text, 600)

    def every(step, on=text):
        change = {"op": "set_ticks", "target": "a", "axis": "y", "change": {"step": step}}
        return s.edit(on, change)["text"]

    with pytest.raises(
        ValueError, match=r"a tick every 0.5 would be 2,000,000 ticks on the y axis"
    ):
        every(0.5)
    assert json.loads(every(250000))["ticks"]["a"]["y"] == {"step": 250000}
    # a layout that came with such a step: other edits still go through
    held = json.loads(text) | {"ticks": {"a": {"y": {"step": 0.5}}}}
    moved = s.edit(json.dumps(held), {"op": "set_page", "width_mm": 160, "height_mm": 100})["text"]
    assert json.loads(moved)["page"]["width_mm"] == 160
