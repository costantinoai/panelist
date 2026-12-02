"""Several layouts of one figure: which files belong together, a new one from the open one, module
names."""

import json
from pathlib import Path

import pytest

from panelist.cli import main as cli
from panelist.layouts import module_path, new_layout, same_figure, stem
from panelist.serve import _layouts


def _layout(path: Path, adapter: str = "adapter.py", **extra) -> Path:
    doc = {
        "panelist": 1,
        "source": {"adapter": adapter},
        "page": {"width_mm": 100, "height_mm": 50},
        "targets": {"a": {"type": "Axes"}},
        **extra,
    }
    path.write_text(json.dumps(doc))
    return path


def test_names_and_module_names_keep_the_old_default_and_give_each_variant_its_own():
    assert (
        stem(Path("fig.layout.json")) == "fig"
        and stem(Path("fig.compact.layout.json")) == "fig.compact"
    )
    assert module_path(Path("d/fig.layout.json")) == Path("d/fig_layout.py")
    assert module_path(Path("d/fig.compact.layout.json")) == Path("d/fig_compact_layout.py")
    assert module_path(Path("d/fig.two-col.layout.json")) == Path("d/fig_two_col_layout.py")


def test_the_layouts_of_one_figure_are_the_files_with_the_same_adapter(tmp_path):
    main = _layout(tmp_path / "fig.layout.json")
    alt = _layout(
        tmp_path / "fig.compact.layout.json", adapter="./adapter.py"
    )  # same file, written differently
    _layout(tmp_path / "other.layout.json", adapter="other_adapter.py")
    (tmp_path / "broken.layout.json").write_text("{not json")
    assert same_figure(alt) == [main.resolve(), alt.resolve()]
    r = _layouts(main)
    assert r["current"] == str(main.resolve()) and [x["name"] for x in r["layouts"]] == [
        "fig",
        "fig.compact",
    ]


def test_a_new_layout_copies_the_open_text_never_overwrites_and_takes_one_word(tmp_path):
    main = _layout(tmp_path / "fig.layout.json")
    text = main.read_text().replace("100", "89")  # the open layout, unsaved changes included
    out = new_layout(main, "nature", text)
    assert out == (tmp_path / "fig.nature.layout.json").resolve() and out.read_text() == text
    assert (
        new_layout(out, "wide", text).name == "fig.wide.layout.json"
    )  # from a variant: still the figure's name
    with pytest.raises(ValueError, match="already exists"):
        new_layout(main, "nature", text)
    for bad in ("two words", "a.b", "", "../x"):
        with pytest.raises(ValueError, match="one word"):
            new_layout(main, bad, text)


def test_compile_writes_each_layout_to_its_own_module(tmp_path, capsys):
    main = _layout(tmp_path / "fig.layout.json")
    alt = _layout(tmp_path / "fig.compact.layout.json")
    assert cli(["compile", str(main)]) == 0 and cli(["compile", str(alt)]) == 0
    assert (tmp_path / "fig_layout.py").exists() and (tmp_path / "fig_compact_layout.py").exists()


def test_a_figure_s_layouts_live_in_its_panelist_layouts_folder_and_compile_beside_the_script(
    tmp_path,
):
    from panelist.layouts import default_layout, starter

    script = tmp_path / "fig5.py"
    script.write_text(
        "import matplotlib\nmatplotlib.use('Agg')\nimport matplotlib.pyplot as plt\n"
        "def build():\n    fig, ax = plt.subplots(figsize=(4, 2))\n    t = fig.suptitle('S')\n"
        "    return fig, {'a': ax, 'title': t, 'a.legend': ax.legend(['x'])}\n"
    )
    assert default_layout(script) == tmp_path / "panelist-layouts" / "fig5.layout.json"
    assert (
        module_path(tmp_path / "panelist-layouts" / "fig5.compact.layout.json")
        == tmp_path / "fig5_compact_layout.py"
    )
    doc = starter(script)
    assert doc["source"] == {"adapter": "../fig5.py"} and doc["page"] == {
        "width_mm": 101.6,
        "height_mm": 50.8,
    }
    assert doc["targets"] == {
        "a": {"type": "Axes"},
        "title": {"type": "Text"},
        "a.legend": {"type": "Legend"},
    }
    assert cli(["new", str(script)]) == 0 and json.loads(default_layout(script).read_text()) == doc
    assert cli(["new", str(script)]) == 1  # never overwrites


def test_edit_on_a_script_opens_the_layout_that_draws_it(tmp_path):
    from panelist.layouts import default_layout, layout_of

    script = tmp_path / "fig5.py"
    script.write_text("")
    assert layout_of(script) == default_layout(script)  # none yet: the default, to be made
    (tmp_path / "panelist-layouts").mkdir()
    other = _layout(tmp_path / "panelist-layouts" / "other.layout.json", adapter="../other.py")
    mine = _layout(tmp_path / "panelist-layouts" / "f5.layout.json", adapter="../fig5.py")
    _layout(tmp_path / "panelist-layouts" / "f5.compact.layout.json", adapter="../fig5.py")
    assert layout_of(script) == mine.resolve() and other.exists()


def test_new_names_the_layout_it_wrote_and_the_one_already_there(tmp_path, capsys):
    """The VS Code extension's "New layout" runs `panelist new` and opens the layout these two
    lines name: `wrote <path>` on stdout, or `<path> already exists` on stderr (exit 1)."""
    import re
    import shutil

    # A copy of the demo's script alone: it has no layout yet.
    script = tmp_path / "demo_figure.py"
    shutil.copy(Path(__file__).parent.parent / "examples" / "demo" / "demo_figure.py", script)
    layout = tmp_path / "panelist-layouts" / "demo_figure.layout.json"
    # The first run writes the layout and names it, as the extension's pattern reads it.
    assert cli(["new", str(script)]) == 0
    assert re.search(r"^wrote (.+)$", capsys.readouterr().out, re.M).group(1) == str(layout)
    assert layout.is_file()
    # A second run never writes over it, and names the one that is there.
    assert cli(["new", str(script)]) == 1
    assert re.search(r"^(.+) already exists$", capsys.readouterr().err, re.M).group(1) == str(
        layout
    )
