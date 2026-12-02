"""z-order through the layout: targets (the script's order comes back when removed) and shapes or
texts the layout owns."""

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


def _doc(zorder=None, shapes=None):
    d = {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {"a": {"type": "Axes"}, "b": {"type": "Axes"}, "note": {"type": "Text"}},
    }
    if zorder:
        d["zorder"] = zorder
    if shapes:
        d["shapes"] = shapes
    return d


def _fig():
    fig = plt.figure(figsize=(6, 4))
    a = fig.add_axes([0.1, 0.1, 0.5, 0.5])
    b = fig.add_axes([0.3, 0.3, 0.5, 0.5])  # overlaps a, drawn after it (in front at equal z-order)
    note = fig.text(0.5, 0.5, "note")
    return fig, {"a": a, "b": b, "note": note}


def _apply(doc, fig, t):
    load_module(compile_document(doc)).apply_layout(fig, t)


def test_targets_take_their_zorder_and_get_the_scripts_back():
    fig, t = _fig()
    own = {n: o.get_zorder() for n, o in t.items()}
    _apply(_doc({"a": 5, "note": -1}), fig, t)
    _apply(_doc({"a": 5, "note": -1}), fig, t)  # idempotent
    assert (t["a"].get_zorder(), t["b"].get_zorder(), t["note"].get_zorder()) == (5, own["b"], -1)
    assert (
        fig.get_children().index(t["a"]) >= 0
        and sorted(fig.axes, key=lambda x: x.get_zorder())[-1] is t["a"]
    )
    _apply(_doc(), fig, t)
    assert {n: o.get_zorder() for n, o in t.items()} == own
    plt.close(fig)


def test_an_owned_shape_takes_its_zorder():
    shape = [{"id": "box1", "kind": "rect", "rect_mm": [10, 10, 30, 20]}]
    fig, t = _fig()
    _apply(_doc({"box1": 7}, shape), fig, t)
    boxes = fig.findobj(lambda o: o.get_gid() == "panelist:box1")
    assert boxes and all(o.get_zorder() == 7 for o in boxes)
    plt.close(fig)


@pytest.mark.parametrize(
    "doc, msg",
    [
        (_doc({"ghost": 1}), "expected a target or a shape or text"),
        (_doc({"a": "top"}), "zorder.a"),
        (
            _doc({"a": 1}, [{"id": "a", "kind": "rect", "rect_mm": [0, 0, 5, 5]}]),
            "both a target and",
        ),
    ],
)
def test_bad_zorder_is_reported(doc, msg):
    with pytest.raises(LayoutDocumentError, match=msg):
        validate(doc)


def test_set_zorder_edit():
    doc = apply_edit(_doc(), {"op": "set_zorder", "names": {"a": 3, "note": 4.123}})
    assert doc["zorder"] == {"a": 3.0, "note": 4.12}
    doc2 = apply_edit(doc, {"op": "set_zorder", "names": {"a": None, "note": None}})
    assert "zorder" not in doc2
    assert changed_targets(_doc(), doc) is None  # z-order redraws the whole figure


def test_zorder_runs_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(compile_document(_doc({"a": 9})))
    probe = (
        "import sys; sys.modules['panelist'] = None\n"
        "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "from fig_layout import apply_layout\n"
        "fig = plt.figure(); a = fig.add_axes([0.1, 0.1, 0.5, 0.5]); b = fig.add_axes([0.3, 0.3, 0.5, 0.5])\n"
        "n = fig.text(0.5, 0.5, 'n'); apply_layout(fig, {'a': a, 'b': b, 'note': n}); print(a.get_zorder())\n"
    )
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "9.0"


def test_typed_limits_flag_is_kept_with_limits_and_dropped_without():
    d = {
        "panelist": 1,
        "page": {"width_mm": 100, "height_mm": 80},
        "targets": {"a": {"type": "Axes"}},
    }
    doc = apply_edit(d, {"op": "set_view", "target": "a", "xlim": [0, 2], "typed": True})
    assert doc["views"] == {"a": {"xlim": [0, 2], "typed": True}}
    assert "views" not in apply_edit(
        doc, {"op": "set_view", "target": "a", "xlim": None}
    )  # no limits: no flag
    assert apply_edit(doc, {"op": "set_view", "target": "a", "typed": None})["views"] == {
        "a": {"xlim": [0, 2]}
    }
    with pytest.raises(LayoutDocumentError, match="typed"):
        validate({**d, "views": {"a": {"xlim": [0, 1], "typed": "yes"}}})
