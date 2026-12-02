"""Text colour and rotation: per role, per object (overrides), on the layout's own texts; tick label
rotation per axis. The script's come back when removed."""

import subprocess
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402
from matplotlib.colors import to_hex  # noqa: E402


def _doc(**extra):
    return {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {"a": {"type": "Axes"}, "note": {"type": "Text"}},
        **extra,
    }


def _fig():
    fig, a = plt.subplots(figsize=(6, 4))
    a.plot([0, 1], [0, 1])
    a.set_title("T")
    a.set_xlabel("x")
    note = fig.text(0.5, 0.95, "note")
    return fig, {"a": a, "note": note}


def _apply(doc, fig, t):
    load_module(compile_document(doc)).apply_layout(fig, t)
    fig.canvas.draw()


def test_role_colour_reaches_titles_and_tick_labels_and_comes_back():
    fig, t = _fig()
    fig.canvas.draw()
    own = (to_hex(t["a"].title.get_color()), to_hex(t["a"].get_xticklabels()[0].get_color()))
    doc = _doc(
        styles={
            "roles": {"title": {"color": "#cc0000"}, "tick_label": {"color": "#00aa00"}},
            "apply_to": ["a"],
        }
    )
    _apply(doc, fig, t)
    assert to_hex(t["a"].title.get_color()) == "#cc0000"
    assert to_hex(t["a"].get_xticklabels()[0].get_color()) == "#00aa00"
    _apply(_doc(), fig, t)
    assert (
        to_hex(t["a"].title.get_color()),
        to_hex(t["a"].get_xticklabels()[0].get_color()),
    ) == own
    plt.close(fig)


def test_override_colour_and_rotation_on_one_text():
    fig, t = _fig()
    _apply(_doc(overrides=[{"target": "note", "color": "#0000ff", "rotation": 30}]), fig, t)
    assert to_hex(t["note"].get_color()) == "#0000ff" and t["note"].get_rotation() == 30
    _apply(_doc(), fig, t)
    assert to_hex(t["note"].get_color()) == "#000000" and t["note"].get_rotation() == 0
    plt.close(fig)


def test_tick_label_rotation_per_axis():
    fig, t = _fig()
    _apply(_doc(ticks={"a": {"x": {"rotation": 45}}}), fig, t)
    assert (
        t["a"].get_xticklabels()[0].get_rotation() == 45
        and t["a"].get_yticklabels()[0].get_rotation() == 0
    )
    _apply(_doc(), fig, t)
    assert t["a"].get_xticklabels()[0].get_rotation() == 0
    plt.close(fig)


def test_an_owned_text_takes_colour_and_rotation():
    fig, t = _fig()
    _apply(
        _doc(
            texts=[
                {
                    "id": "lab",
                    "text": "hello",
                    "at_mm": [10, 10],
                    "color": "#ff8800",
                    "rotation": 90,
                    "ha": "center",
                }
            ]
        ),
        fig,
        t,
    )
    tx = next(x for x in fig.texts if x.get_gid() == "panelist:lab")
    assert (
        to_hex(tx.get_color()) == "#ff8800" and tx.get_rotation() == 90 and tx.get_ha() == "center"
    )
    plt.close(fig)


@pytest.mark.parametrize(
    "doc, msg",
    [
        (_doc(overrides=[{"target": "note", "color": "red"}]), "color"),
        (_doc(overrides=[{"target": "note", "rotation": 400}]), "rotation"),
        (_doc(ticks={"a": {"x": {"rotation": "up"}}}), "rotation"),
    ],
)
def test_bad_values(doc, msg):
    with pytest.raises(LayoutDocumentError, match=msg):
        validate(doc)


def test_set_override_edit():
    doc = apply_edit(
        _doc(),
        {"op": "set_override", "target": "note", "change": {"color": "#112233", "rotation": 10}},
    )
    assert doc["overrides"] == [{"target": "note", "color": "#112233", "rotation": 10}]
    doc = apply_edit(
        doc, {"op": "set_override", "target": "a", "role": "title", "change": {"color": "#445566"}}
    )
    doc = apply_edit(doc, {"op": "set_override", "target": "note", "change": {"rotation": None}})
    assert doc["overrides"] == [
        {"target": "note", "color": "#112233"},
        {"target": "a", "role": "title", "color": "#445566"},
    ]
    doc = apply_edit(doc, {"op": "set_override", "target": "note", "change": None})
    assert doc["overrides"] == [{"target": "a", "role": "title", "color": "#445566"}]


def test_text_props_run_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(
        compile_document(
            _doc(
                overrides=[{"target": "note", "color": "#0000ff", "rotation": 30}],
                ticks={"a": {"x": {"rotation": 45}}},
            )
        )
    )
    probe = (
        "import sys; sys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "from fig_layout import apply_layout\nfig, a = plt.subplots(); n = fig.text(0.5, 0.5, 'n')\n"
        "apply_layout(fig, {'a': a, 'note': n}); fig.canvas.draw()\n"
        "print(n.get_rotation(), a.get_xticklabels()[0].get_rotation())\n"
    )
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["30.0", "45.0"]


def test_tick_rotation_holds_on_a_figure_applied_before():
    # the editor applies every new layout to the same live figure: a styled figure, then ticks
    # rotated
    fig, t = _fig()
    styled = _doc(styles={"roles": {"tick_label": {"size": 6}}, "apply_to": ["a"]})
    _apply(styled, fig, t)
    _apply({**styled, "ticks": {"a": {"x": {"rotation": 45}}}}, fig, t)
    assert t["a"].get_xticklabels()[0].get_rotation() == 45
    _apply(styled, fig, t)
    assert t["a"].get_xticklabels()[0].get_rotation() == 0
    plt.close(fig)
