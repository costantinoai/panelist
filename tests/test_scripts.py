"""Plain figure scripts, without build(): run as Python runs them, their figures found by name, their
plots named by one rule here and in the compiled module, and nothing written or shown."""

import json
import subprocess
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import apply_document, load_module, runtime  # noqa: E402
from panelist.cli import main as cli  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402
from panelist.export import export  # noqa: E402
from panelist.layouts import layout_of, new_layout, same_figure  # noqa: E402
from panelist.scripts import FigureChoice, defines_build, script_figures  # noqa: E402
from panelist.serve import Session  # noqa: E402
from panelist.sources import build_figure, source_of  # noqa: E402

HEAD = "import matplotlib.pyplot as plt\n"
# One figure, with everything a name can stand for.
ONE = f"""{HEAD}
fig, axs = plt.subplots(1, 3, figsize=(6, 3))
axs[0].plot([0, 1], label="x")
axs[0].legend()
axs[0].twinx().plot([3, 1])
fig.colorbar(axs[1].imshow([[0, 1]]), ax=axs[1])
axs[2].inset_axes([0.6, 0.6, 0.3, 0.3]).plot([1, 2])
fig.legend(["y"])
fig.suptitle("All")
fig.text(0.01, 0.01, "note")
fig.savefig("fig.pdf")
"""
NAMES = ["ax1", "ax1.legend", "ax2", "ax3", "ax3.inset", "ax1.twin", "ax2.cbar"]
NAMES += ["suptitle", "text1", "legend"]
# Three figures: one saved and closed, one drawn on whatever figure is current, one only shown.
THREE = f"""{HEAD}
fig, ax = plt.subplots()
ax.set_title("first")
fig.savefig("out/fig one.png")
fig.savefig("fig_one.pdf")
plt.close()
plt.plot([0, 1])
plt.title("second")
plt.savefig("fig2.pdf")
plt.close()
plt.figure("maps")
plt.title("third")
plt.show()
"""


def write(folder: Path, text: str, name: str = "fig.py") -> Path:
    """A script in `folder`."""
    path = folder / name
    path.write_text(text)
    return path


def panelist(*arguments, **options) -> str:
    """What a panelist command prints, run as a process of its own, as in a terminal."""
    command = [sys.executable, "-m", "panelist.cli", *map(str, arguments)]
    done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", **options)
    assert done.returncode == 0, done.stderr
    return done.stdout


def names(fig) -> list:
    return list(runtime()._named(fig))


# --- running a script -------------------------------------------------------------------------------------------------
def test_a_script_runs_as_python_runs_it_and_leaves_nothing_behind(tmp_path):
    """Its own folder is the working folder and first on the import path, it is __main__ and has no
    arguments; no figure file is written, and this process is as it was before."""
    (tmp_path / "beside.py").write_text("VALUE = 3\n")
    (tmp_path / "data.txt").write_text("4")
    script = write(
        tmp_path,
        f"""import matplotlib
matplotlib.use("TkAgg")
import sys
{HEAD}from beside import VALUE
assert __name__ == "__main__" and len(sys.argv) == 1 and not plt.get_fignums()
fig, ax = plt.subplots()
ax.set_title(str(VALUE + int(open("data.txt").read())))
fig.savefig("fig.png")
plt.show()
sys.exit(0)
""",
    )
    mine = plt.figure()
    before = Path.cwd(), sys.path[:], sys.argv[:], plt.savefig, plt.show, plt.close
    (fig,) = script_figures(script).values()
    assert fig.axes[0].get_title() == "7"
    assert before == (Path.cwd(), sys.path[:], sys.argv[:], plt.savefig, plt.show, plt.close)
    assert plt.get_fignums() == [mine.number] and not mine.axes
    assert sorted(p.name for p in tmp_path.glob("*.p*")) == ["beside.py", "fig.py"]


def test_a_save_into_memory_is_made_and_a_figure_without_pyplot_counts(tmp_path):
    text = """import io
from matplotlib.figure import Figure
fig = Figure()
fig.add_subplot().plot([0, 1])
buffer = io.BytesIO()
fig.savefig(buffer, format="png")
assert buffer.getvalue().startswith(b"\\x89PNG")
"""
    assert list(script_figures(write(tmp_path, text))) == ["figure"]


def test_an_export_is_a_run_of_its_own(tmp_path):
    """What the script changes for good (a colormap, a setting, a date converter it registers) is
    not there yet when the export draws it, although the editor has run the script before."""
    text = f"""import matplotlib
import matplotlib.dates
import matplotlib.units
import datetime
from matplotlib.colors import ListedColormap
{HEAD}matplotlib.colormaps.register(ListedColormap(["red", "blue"], name="of_the_script"))
plt.rcParams["font.size"] *= 1.5
fig, (a, b) = plt.subplots(1, 2, figsize=(6, 3))
a.imshow([[0, 1]], cmap="of_the_script")
b.plot([datetime.date(2026, 1, 1), datetime.date(2026, 3, 1)], [0, 1])
fig.savefig("fig.png")
matplotlib.units.registry[datetime.date] = matplotlib.dates.ConciseDateConverter()
"""
    layout = tmp_path / "panelist-layouts" / "fig.layout.json"
    panelist("new", write(tmp_path, text))
    # the editor's backend, asked as the editor asks it: open the figure, then export it
    at = {"path": str(layout), "text": layout.read_text()}
    wanted = [("open", {**at, "width_px": 600}), ("export", {**at, "format": "png", "dpi": 100})]
    lines = [json.dumps({"id": i, "method": m, "params": p}) for i, (m, p) in enumerate(wanted)]
    said = panelist("serve", input="\n".join(lines) + "\n").splitlines()
    answers = {a["id"]: a for a in map(json.loads, said) if "id" in a}
    assert answers[0]["result"]["size_px"] == [600, 300]
    # exactly the picture of a process that ran the script once
    panelist("apply", layout, tmp_path / "fig.py", "-o", tmp_path / "once.png", "--dpi", 100)
    saved = plt.imread(answers[1]["result"]["path"])
    assert np.array_equal(saved, plt.imread(tmp_path / "once.png"))
    # and when it fails, it says why
    write(tmp_path, "raise OSError('no data here')\n")
    with pytest.raises(RuntimeError, match="for the export: OSError: no data here"):
        export(layout, json.loads(layout.read_text()), "png", 100, tmp_path / "again.png")
    assert not (tmp_path / "again.png").exists()


def test_a_failing_script_fails_here_too(tmp_path):
    with pytest.raises(ZeroDivisionError):
        script_figures(write(tmp_path, HEAD + "plt.figure()\n1 / 0\n"))
    with pytest.raises(RuntimeError, match="fig.py ended with exit code 3"):
        script_figures(write(tmp_path, "import sys\nsys.exit(3)\n"))
    # and everything held during the run is back
    fig = plt.figure()
    fig.savefig(tmp_path / "mine.png")
    assert (tmp_path / "mine.png").exists()


@pytest.mark.parametrize(
    "text, adapter",
    [
        ("def build():\n    return 1\n", True),
        ("try:\n    from figures import draw as build\nexcept ImportError:\n    raise\n", True),
        ("build = lambda: 1\n", True),
        ("def main():\n    def build():\n        pass\n", False),
        ("import build\nplt = build\n", False),  # the packaging tool
    ],
)
def test_an_adapter_is_recognised_without_running_it(tmp_path, text, adapter):
    assert defines_build(write(tmp_path, text)) is adapter


# --- several figures ----------------------------------------------------------------------------------------------------
def test_several_figures_are_named_after_their_files_or_labels(tmp_path):
    drawn = script_figures(write(tmp_path, THREE))
    # plt.plot after plt.close starts a figure of its own, as in the script's own run
    assert {n: [ax.get_title() for ax in f.axes] for n, f in drawn.items()} == {
        "fig_one": ["first"],
        "fig2": ["second"],
        "maps": ["third"],
    }


def test_a_figure_cleared_and_saved_again_has_the_name_of_what_it_shows(tmp_path):
    text = 'fig = plt.figure()\nfor n in ("a", "b"):\n    fig.clear()\n    fig.suptitle(n)\n'
    drawn = script_figures(write(tmp_path, HEAD + text + '    fig.savefig(n + ".png")\n'))
    assert {n: f.get_suptitle() for n, f in drawn.items()} == {"b": "b"}


def test_the_figure_has_to_be_chosen_and_to_exist(tmp_path, capsys):
    script = write(tmp_path, THREE)
    # the message the VS Code extension reads: one name per indented line
    assert cli(["new", str(script)]) == 1
    listed = "choose one with --figure:\n  fig_one\n  fig2\n  maps\n"
    assert capsys.readouterr().err == "fig.py draws several; " + listed
    assert cli(["new", str(script), "--figure", "fig3"]) == 1
    assert capsys.readouterr().err == "fig.py draws no figure 'fig3'; " + listed
    assert cli(["inspect", str(write(tmp_path, "x = 1\n", "none.py"))]) == 1
    assert "none.py draws no figure" in capsys.readouterr().err
    adapter = write(tmp_path, "def build():\n    raise SystemError\n", "adapter.py")
    with pytest.raises(FigureChoice, match="one figure"):
        source_of(adapter, "fig2")


def test_each_figure_has_its_own_layouts(tmp_path):
    script = write(tmp_path, THREE)
    assert cli(["new", str(script), "--figure", "fig2"]) == 0
    first = tmp_path / "panelist-layouts" / "fig.fig2.layout.json"
    assert json.loads(first.read_text())["source"] == {"script": "../fig.py", "figure": "fig2"}
    # one figure with a layout: `edit fig.py` opens it; a variant keeps the figure's name
    assert layout_of(script) == first
    variant = new_layout(first, "wide", first.read_text())
    assert variant.name == "fig.fig2.wide.layout.json"
    assert new_layout(variant, "slim", first.read_text()).name == "fig.fig2.slim.layout.json"
    # with layouts of two figures one has to be named
    assert cli(["new", str(script), "--figure", "maps"]) == 0
    with pytest.raises(FigureChoice, match="  fig2\n  maps$"):
        layout_of(script)
    assert layout_of(script, "maps").name == "fig.maps.layout.json"
    assert len(same_figure(first)) == 3 and len(same_figure(layout_of(script, "maps"))) == 1


# --- names ------------------------------------------------------------------------------------------------------------
def test_every_plot_text_and_legend_has_a_name_that_adding_a_colorbar_does_not_change(tmp_path):
    assert names(script_figures(write(tmp_path, ONE))["fig"]) == NAMES
    more = ONE.replace(
        "fig.legend", "fig.colorbar(axs[0].scatter([0], [0], c=[1]), ax=axs[0])\nfig.legend"
    )
    now = names(script_figures(write(tmp_path, more))["fig"])
    assert set(now) - set(NAMES) == {"ax1.cbar"} and set(NAMES) <= set(now)


def test_labels_name_plots_and_taken_names_are_numbered():
    fig, axs = plt.subplot_mosaic("AB;CC")
    for _ in range(2):
        fig.colorbar(axs["A"].imshow([[0, 1]]), ax=axs["A"])
    fig.add_subplot(label="A")
    fig.add_subplot(label="with space")
    fig.add_artist(axs["B"].legend(["x"]))
    assert names(fig)[:4] == ["A", "B", "B.legend", "C"]
    assert names(fig)[4:] == ["A.cbar", "A.cbar2", "A2", "ax1"]


def test_plots_of_subfigures_and_a_colorbar_of_several_plots():
    fig = plt.figure()
    left, right = fig.subfigures(1, 2)
    axs = left.subplots(2, 1)
    left.colorbar(plt.cm.ScalarMappable(), ax=axs)
    right.add_subplot()
    right.suptitle("Right")
    assert names(fig) == ["ax1", "ax2", "ax1.cbar", "ax3", "sub2.suptitle"]


def test_a_library_s_parts_of_a_plot_have_no_name_but_every_plot_of_a_grid_has():
    from test_axes_locators import image_grid, library_plot

    # three slices and their colorbar go with the plot they were drawn in
    assert names(library_plot()[0]) == ["ax1", "ax2"]
    assert names(image_grid()[0]) == ["ax1", "ax2", "ax3", "ax4", "ax4.cbar"]


def test_names_stay_when_a_layout_hides_and_rewrites_things():
    """targets(fig) asked again, after a layout was applied, names the script's own figure."""
    fig, axs = plt.subplots(1, 2)
    fig.colorbar(axs[1].imshow([[0, 1]]), ax=axs[1])
    fig.text(0.1, 0.1, "note")
    axs[0].twinx().set_visible(False)  # hidden by the script: no name
    before = names(fig)
    assert before == ["ax1", "ax2", "ax2.cbar", "text1"]
    kinds = {n: {"type": "Text" if n == "text1" else "Axes"} for n in before}
    layout = {"panelist": 1, "page": {"width_mm": 160, "height_mm": 120}, "targets": kinds}
    layout |= {"hidden": ["ax1"], "content": {"text1": ""}, "source": {"script": "fig.py"}}
    layout["look"] = {"figure": {"show": {"colorbar": False}}}
    module = load_module(compile_document(layout))
    for _ in range(2):
        module.apply_layout(fig, module.targets(fig))
        assert names(fig) == before


@pytest.mark.parametrize("moved", ["ax1", "ax1.twin"])
@pytest.mark.parametrize("offset", [True, False])
def test_named_twins_move_together(moved, offset):
    fig, ax = plt.subplots(figsize=(6, 4))
    t = {"ax1": ax, "ax1.twin": ax.twinx()}
    home = np.array(ax.get_position().bounds)
    page = {"width_mm": 152.4, "height_mm": 101.6}
    layout = {"panelist": 1, "page": page, "targets": {n: {"type": "Axes"} for n in t}}
    move = {"place": [{"target": moved, "rect_mm": [30, 20, 60, 40]}]}
    if offset:
        move = {"offsets": {moved: [15.24, 0]}}
    want = home + [0.1, 0, 0, 0] if offset else [30 / 152.4, 1 - 60 / 101.6, 60 / 152.4, 40 / 101.6]
    for _ in range(2):
        apply_document({**layout, **move}, fig, t)
        for plot in t.values():
            assert plot.get_position().bounds == pytest.approx(tuple(want))
    apply_document(layout, fig, t)
    assert t["ax1.twin"].get_position().bounds == pytest.approx(tuple(home))


# --- from the script to the published figure -----------------------------------------------------------------------------
ADOPT = "from fig_layout import apply_layout, targets\napply_layout(fig, targets(fig))\n"


def adopt(folder: Path) -> Path:
    """The script with its layout adopted, compiled to fig_layout.py beside it."""
    script = write(folder, ONE)
    assert cli(["new", str(script)]) == 0
    layout = folder / "panelist-layouts" / "fig.layout.json"
    doc = json.loads(layout.read_text())
    doc["place"] = [{"target": "ax1", "rect_mm": [15, 10, 30, 40]}]
    layout.write_text(json.dumps(doc))
    assert cli(["compile", str(layout)]) == 0
    write(folder, ONE.replace("fig.savefig", ADOPT + "fig.savefig"))
    return layout


def run_python(folder: Path, code: str) -> subprocess.CompletedProcess:
    """`code` in a Python of its own where panelist cannot be imported."""
    blocked = (
        "import sys\nsys.modules['panelist'] = None\nimport matplotlib\nmatplotlib.use('Agg')\n"
    )
    return subprocess.run(
        [sys.executable, "-c", blocked + code], cwd=folder, capture_output=True, text=True
    )


def test_the_script_adopts_its_layout_with_two_lines_and_matplotlib_only(tmp_path):
    adopt(tmp_path)
    code = "exec(open('fig.py').read())\nprint(*(v.round(4) for v in targets(fig)['ax1'].get_position().bounds))"
    r = run_python(tmp_path, code)
    assert r.returncode == 0, r.stderr
    # 15, 10, 30, 40 mm from the top left of a 152.4 x 76.2 mm page, as fractions from the bottom left
    want = (15 / 152.4, 1 - 50 / 76.2, 30 / 152.4, 40 / 76.2)
    assert [float(v) for v in r.stdout.split()] == pytest.approx(want, abs=1e-3)


def test_a_changed_script_refuses_its_old_layout_and_still_opens(tmp_path):
    layout = adopt(tmp_path)
    script = tmp_path / "fig.py"
    script.write_text(script.read_text().replace("(1, 3,", "(1, 4,"))
    # the published run says what does not fit and changes nothing
    r = run_python(tmp_path, "exec(open('fig.py').read())")
    assert (
        r.returncode == 1
        and "unknown target 'ax4'" in r.stderr
        and "nothing was changed" in r.stderr
    )
    # panelist draws the script's own figure, whatever the module beside it knows or notes on it
    assert not [k for k in vars(script_figures(script)["fig"]) if k.startswith("_panelist")]
    assert "ax4" in build_figure(source_of(script))[1]
    session = Session()
    with pytest.raises(ValueError, match="unknown target 'ax4'"):
        session.open(str(layout), layout.read_text(), 600)


@pytest.mark.parametrize("adapter", [True, False])
def test_a_figure_made_without_pyplot_opens_too(tmp_path, adapter):
    text = "from matplotlib.figure import Figure\nfig = Figure()\nax = fig.add_subplot(label='A')\n"
    text += "def build():\n    return fig, {'A': ax}\n" if adapter else "fig.savefig('fig.png')\n"
    assert cli(["new", str(write(tmp_path, text))]) == 0
    layout = tmp_path / "panelist-layouts" / "fig.layout.json"
    out = Session().open(str(layout), layout.read_text(), 600)
    assert out["size_px"] == [600, 450] and list(out["targets"]) == ["A"]


def test_the_editor_and_the_export_draw_a_plain_script(tmp_path):
    layout = adopt(tmp_path)
    doc = json.loads(layout.read_text())
    out = Session().open(str(layout), layout.read_text(), 600)
    assert set(out["targets"]) == set(NAMES)
    assert out["targets"]["ax1"]["rect_mm"] == pytest.approx([15, 10, 30, 40], abs=0.01)
    # the export is a fresh run: the same picture through `panelist apply`
    export(layout, doc, "png", 100, tmp_path / "a.png")
    panelist("apply", layout, tmp_path / "fig.py", "-o", tmp_path / "b.png", "--dpi", 100)
    assert np.array_equal(plt.imread(tmp_path / "a.png"), plt.imread(tmp_path / "b.png"))


@pytest.mark.parametrize(
    "source, problem",
    [
        ({}, r"\$\.source: missing key 'adapter' .* or 'script'"),
        ({"adapter": "a.py", "script": "a.py"}, r"\$\.source: .* both given"),
        ({"script": "a.txt"}, r"\$\.source\.script: expected a path to a \.py file"),
        ({"adapter": "a.py", "figure": "f"}, r"\$\.source\.figure: only a 'script'"),
        ({"script": "a.py", "figure": "a.b"}, r"\$\.source\.figure: a figure's name has no dots"),
    ],
)
def test_a_wrong_source_is_reported_with_its_path(source, problem):
    doc = {"panelist": 1, "page": {"width_mm": 9, "height_mm": 9}, "targets": {}}
    validate({**doc, "source": {"script": "a.py", "figure": "fig2"}})
    with pytest.raises(LayoutDocumentError, match=problem):
        validate({**doc, "source": source})
