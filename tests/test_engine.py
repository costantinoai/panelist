"""Engine tests: document validation, compilation, strict binding, idempotence, anchors, public
route."""

import ast
import copy
import subprocess
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import apply_document, load_module  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.units import rect_mm_to_fraction  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402

NCOMMS = {
    "panel_letter": {"size": 8, "weight": "bold"},
    "title": {"size": 7},
    "axis_label": {"size": 6},
    "tick_label": {"size": 6},
    "legend": {"size": 6},
}


def make_doc():
    return {
        "panelist": 1,
        "page": {"width_mm": 180, "height_mm": 90},
        "targets": {
            "left": {"type": "Axes"},
            "right": {"type": "Axes"},
            "note": {"type": "Text", "role": "title"},
        },
        "place": [
            {"target": "left", "rect_mm": [15, 10, 70, 60]},
            {"target": "right", "rect_mm": [105, 10, 70, 60]},
        ],
        "groups": {"b": {"members": ["note"], "translate_mm": [9, 0]}},
        "styles": {"roles": NCOMMS, "apply_to": ["left", "right", "note"]},
        "texts": [
            {
                "id": "letter-a",
                "text": "a",
                "role": "panel_letter",
                "anchor": {"target": "left", "point": [0, 1], "offset_mm": [-10, -4]},
            },
            {"id": "letter-b", "text": "b", "role": "panel_letter", "at_mm": [98, 6]},
        ],
    }


def make_fig():
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(5, 3))
    a1.plot([0, 1], [0, 1], label="x")
    a1.set_xlabel("time (s)")
    a1.legend()
    a2.imshow([[0, 1], [1, 0]])
    note = fig.text(0.5, 0.95, "Heading", ha="center")
    return fig, {"left": a1, "right": a2, "note": note}


# --- documents ------------------------------------------------------------------------------------------------------
def test_valid_document_passes():
    validate(make_doc())


@pytest.mark.parametrize(
    "mutate, expect",
    [
        (
            lambda d: d["place"].append({"target": "nope", "rect_mm": [0, 0, 1, 1]}),
            "unknown target 'nope'",
        ),
        (
            lambda d: d["place"].append({"target": "note", "rect_mm": [0, 0, 1, 1]}),
            "only Axes can be placed",
        ),
        (lambda d: d["groups"].update(c={"members": ["note"]}), "already a member of group 'b'"),
        (lambda d: d["texts"][0].update(at_mm=[1, 1]), "exactly one of 'anchor'"),
        (lambda d: d["place"][0].update(rect_mm=[0, 0, -5, 1]), "must be > 0"),
        (lambda d: d.update(panelist=2), "schema version must be 1"),
        (lambda d: d["targets"]["left"].update(type="Line2D"), "expected one of"),
        (lambda d: d.update(extra=1), "unknown key 'extra'"),
    ],
)
def test_invalid_documents_name_the_problem(mutate, expect):
    d = make_doc()
    mutate(d)
    with pytest.raises(LayoutDocumentError, match=expect):
        validate(d)


def test_rect_mm_known_answer():
    # 180 x 90 mm page, rect at x=18, y=9 (from top), 36 x 18 mm
    assert rect_mm_to_fraction((18, 9, 36, 18), 180, 90) == pytest.approx((0.1, 0.7, 0.2, 0.2))


# --- compiler -------------------------------------------------------------------------------------------------------
def test_compile_is_deterministic_and_imports_matplotlib_only():
    d = make_doc()
    a, b = compile_document(d, "f.json"), compile_document(copy.deepcopy(d), "f.json")
    assert a == b
    mods = set()
    for node in ast.walk(ast.parse(a)):
        if isinstance(node, ast.Import):
            mods |= {n.name.split(".")[0] for n in node.names}
        elif isinstance(node, ast.ImportFrom):
            mods.add(node.module.split(".")[0])
    assert mods == {
        "matplotlib",
        "warnings",
    }  # warnings: the standard library's (a palette with too few colours)


# --- binding --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "break_targets, expect",
    [
        (lambda t: t.pop("right"), "missing target 'right'"),
        (lambda t: t.update(extra=t["left"]), "unknown target 'extra'"),
        (lambda t: t.update(right=t["note"]), "must be Axes, got Text"),
        (lambda t: t.update(right=t["left"]), "are the same object"),
        (lambda t: t.update(right=plt.figure().add_subplot()), "does not belong to this figure"),
    ],
)
def test_binding_errors_change_nothing(break_targets, expect):
    fig, t = make_fig()
    size0 = tuple(fig.get_size_inches())
    pos0 = t["left"].get_position().bounds
    break_targets(t)
    mod = load_module(compile_document(make_doc()))
    with pytest.raises(mod.LayoutBindingError, match=expect):
        mod.apply_layout(fig, t)
    assert tuple(fig.get_size_inches()) == size0
    assert t["left"].get_position().bounds == pos0


# --- application ----------------------------------------------------------------------------------------------------
def test_apply_places_sizes_and_styles():
    fig, t = make_fig()
    apply_document(make_doc(), fig, t)
    assert tuple(fig.get_size_inches()) == pytest.approx((180 / 25.4, 90 / 25.4))
    assert t["left"].get_position().bounds == pytest.approx(
        rect_mm_to_fraction((15, 10, 70, 60), 180, 90)
    )
    assert t["left"].xaxis.label.get_fontsize() == 6
    assert t["note"].get_fontsize() == 7
    assert t["left"].get_legend().get_texts()[0].get_fontsize() == 6
    assert (
        fig.get_layout_engine() is None
        or type(fig.get_layout_engine()).__name__ == "PlaceHolderLayoutEngine"
    )


def test_tick_style_reaches_ticks_created_later():
    fig, t = make_fig()
    apply_document(make_doc(), fig, t)
    t["left"].set_xticks([0, 0.25, 0.5, 0.75, 1])  # new ticks after the layout
    fig.canvas.draw()
    assert {lab.get_fontsize() for lab in t["left"].get_xticklabels()} == {6}


def test_apply_twice_is_idempotent():
    fig, t = make_fig()
    doc = make_doc()
    apply_document(doc, fig, t)
    fig.canvas.draw()
    state1 = (
        len(fig.texts),
        len(fig.artists),
        t["note"].get_position(),
        t["left"].get_position().bounds,
    )
    apply_document(doc, fig, t)
    fig.canvas.draw()
    state2 = (
        len(fig.texts),
        len(fig.artists),
        t["note"].get_position(),
        t["left"].get_position().bounds,
    )
    assert state1 == state2
    # the script's figure is 127 mm wide: its text at 0.5 sits 63.5 mm from the left, and stays
    # there on the 180 mm page
    assert t["note"].get_position()[0] == pytest.approx((63.5 + 9) / 180)  # moved once by 9 mm


def test_anchored_letter_follows_its_axes():
    fig, t = make_fig()
    doc = make_doc()
    apply_document(doc, fig, t)
    fig.canvas.draw()
    letter = next(a for a in fig.artists if a.get_gid() == "panelist:letter-a")
    x0 = letter.get_window_extent().x0
    doc["place"][0]["rect_mm"] = [35, 10, 50, 60]  # move the left axes 20 mm right
    apply_document(doc, fig, t)
    fig.canvas.draw()
    letter = next(a for a in fig.artists if a.get_gid() == "panelist:letter-a")
    moved_px = letter.get_window_extent().x0 - x0
    assert moved_px == pytest.approx(20 / 25.4 * fig.dpi, abs=1.0)
    assert letter.get_fontsize() == 8 and letter.get_fontweight() == "bold"


# --- public route ---------------------------------------------------------------------------------------------------
def test_generated_module_runs_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(compile_document(make_doc(), "fig.json"))
    script = tmp_path / "public.py"
    script.write_text(
        "import sys\n"
        "sys.modules['panelist'] = None  # any import of panelist now fails\n"
        "import matplotlib; matplotlib.use('Agg')\n"
        "import matplotlib.pyplot as plt\n"
        "from fig_layout import apply_layout\n"
        "fig, (a1, a2) = plt.subplots(1, 2)\n"
        "note = fig.text(0.5, 0.95, 'Heading')\n"
        "apply_layout(fig, {'left': a1, 'right': a2, 'note': note})\n"
        "fig.savefig(sys.argv[1])\n"
        "print('ok')\n"
    )
    out = tmp_path / "fig.pdf"
    r = subprocess.run(
        [sys.executable, str(script), str(out)], cwd=tmp_path, capture_output=True, text=True
    )
    assert r.returncode == 0, r.stderr
    assert out.stat().st_size > 1000


def test_offsets_move_any_target_and_return_to_zero():
    # a Text target moves by its own offset (added to its group's translation) and returns when it
    # goes back to 0
    fig, t = make_fig()
    doc = make_doc()
    doc["offsets"] = {"note": [0, 9]}  # group b already adds 9 mm in x
    apply_document(doc, fig, t)
    # the script's 127 x 76.2 mm figure puts it 63.5 mm from the left and 3.81 mm from the top: kept
    # in mm on the page
    assert t["note"].get_position() == pytest.approx(((63.5 + 9) / 180, 1 - (3.81 + 9) / 90))
    doc["offsets"] = {}
    doc["groups"]["b"]["translate_mm"] = [0, 0]
    apply_document(doc, fig, t)
    assert t["note"].get_position() == pytest.approx(
        (63.5 / 180, 1 - 3.81 / 90)
    )  # back where the plotting code put it


def test_a_never_moved_text_in_axes_coordinates_is_left_alone():
    fig, t = make_fig()
    t["note"] = t["left"].text(0.1, 0.1, "in axes coords")  # not in figure coordinates
    doc = make_doc()
    doc["groups"]["b"]["translate_mm"] = [0, 0]  # nothing moves it
    apply_document(doc, fig, t)  # must not raise
