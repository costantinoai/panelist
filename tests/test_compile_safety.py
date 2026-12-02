"""`panelist compile` writes only generated modules: never over a script or any other file, never
two layouts to one module, and a file or a folder is checked whole before anything is written."""

import copy
import json

import pytest

from panelist.cli import main
from panelist.compiler import compile_document, document_sha256
from panelist.document import LayoutDocumentError, validate


def _doc(**extra):
    return {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {"a": {"type": "Axes"}},
        **extra,
    }


def test_compile_never_replaces_the_plotting_script(tmp_path):
    script = tmp_path / "fig.py"
    script.write_text("# plotting script\n")
    (tmp_path / "fig.layout.json").write_text(json.dumps(_doc(source={"adapter": "fig.py"})))
    assert main(["compile", str(tmp_path / "fig.layout.json"), "-o", str(script)]) == 1
    assert script.read_text() == "# plotting script\n"


def test_compile_never_replaces_another_file_at_the_default_name(tmp_path):
    own = tmp_path / "fig_layout.py"
    own.write_text("print('mine')\n")
    (tmp_path / "fig.layout.json").write_text(json.dumps(_doc()))
    assert main(["compile", str(tmp_path / "fig.layout.json")]) == 1
    assert own.read_text() == "print('mine')\n"


def test_compile_replaces_its_own_earlier_module(tmp_path):
    p = tmp_path / "fig.layout.json"
    p.write_text(json.dumps(_doc()))
    assert main(["compile", str(p)]) == 0
    p.write_text(json.dumps(_doc(page={"width_mm": 100, "height_mm": 50})))
    assert main(["compile", str(p)]) == 0
    assert "PAGE_MM = (100.0, 50.0)" in (tmp_path / "fig_layout.py").read_text()


def test_compile_output_is_a_py_file(tmp_path):
    p = tmp_path / "fig.layout.json"
    p.write_text(json.dumps(_doc()))
    assert main(["compile", str(p), "-o", str(tmp_path / "fig.txt")]) == 1
    assert not (tmp_path / "fig.txt").exists()


def test_two_layouts_with_one_module_name_are_refused(tmp_path):
    home = tmp_path / "panelist-layouts"
    home.mkdir()
    for name, width in (("fig.alt", 100), ("fig_alt", 120)):
        (home / f"{name}.layout.json").write_text(
            json.dumps(_doc(page={"width_mm": width, "height_mm": 50}))
        )
    assert main(["compile", str(home)]) == 1
    assert not list(tmp_path.glob("*.py"))


def test_a_folder_with_a_blocked_destination_writes_nothing(tmp_path):
    for name in ("a", "z"):
        (tmp_path / f"{name}.layout.json").write_text(json.dumps(_doc()))
    (tmp_path / "z_layout.py").mkdir()
    assert main(["compile", str(tmp_path)]) == 1
    assert (
        not (tmp_path / "a_layout.py").exists() and not (tmp_path / "panelist_runtime.py").exists()
    )


@pytest.mark.parametrize("name", ["class", "import", "1x", "a-b"])
def test_runtime_names_that_cannot_be_imported(tmp_path, name):
    p = tmp_path / "fig.layout.json"
    p.write_text(json.dumps(_doc()))
    assert main(["compile", str(p), "--runtime", name]) == 1
    assert not list(tmp_path.glob("*.py"))


def test_same_content_same_bytes_whatever_the_target_order():
    a = _doc(targets={"b": {"type": "Axes"}, "a": {"type": "Axes"}})
    b = copy.deepcopy(a)
    b["targets"] = dict(reversed(list(a["targets"].items())))
    assert document_sha256(a) == document_sha256(b)
    assert compile_document(a) == compile_document(b)


@pytest.mark.parametrize("width", [1e-12, 0.5, 6000])
def test_page_sides_out_of_range(width):
    with pytest.raises(LayoutDocumentError, match="page side"):
        validate(_doc(page={"width_mm": width, "height_mm": 100}))


def test_the_backends_compile_request_writes_what_the_command_writes(tmp_path):
    """The editor's Compile (serve's `compile` request) is `panelist compile LAYOUT`: the same
    module at the same place, and the same refusals."""
    from panelist import serve
    from panelist.publish import CompileRefused

    # A figure's layout in its panelist-layouts/ folder: the module belongs beside the script.
    home = tmp_path / "panelist-layouts"
    home.mkdir()
    layout = home / "fig.layout.json"
    layout.write_text(json.dumps(_doc()))
    handlers = serve._handlers(session=None)
    written = handlers["compile"]({"path": str(layout)})["written"]
    assert written == [str(tmp_path / "fig_layout.py")]
    by_request = (tmp_path / "fig_layout.py").read_text()
    # The command line writes the same bytes over it.
    assert main(["compile", str(layout)]) == 0
    assert (tmp_path / "fig_layout.py").read_text() == by_request
    # A file panelist did not generate is never written over, and the request says so.
    (tmp_path / "fig_layout.py").write_text("mine = 1\n")
    with pytest.raises(CompileRefused):
        handlers["compile"]({"path": str(layout)})
    assert (tmp_path / "fig_layout.py").read_text() == "mine = 1\n"


def test_a_compile_from_the_editor_joins_a_shared_runtime(tmp_path):
    """Where `panelist_runtime.py` already lies beside the module, the editor's Compile imports it
    instead of copying the helpers in, as the command does."""
    from panelist.publish import compile_layout

    # A folder compile first: it writes the shared runtime.
    (tmp_path / "a.layout.json").write_text(json.dumps(_doc()))
    (tmp_path / "b.layout.json").write_text(json.dumps(_doc()))
    assert main(["compile", str(tmp_path)]) == 0
    # One of its layouts compiled alone keeps importing that runtime, and writes it again with it.
    written = compile_layout(tmp_path / "a.layout.json")
    assert [p.name for p in written] == ["panelist_runtime.py", "a_layout.py"]
    assert "from panelist_runtime import" in (tmp_path / "a_layout.py").read_text()


def test_written_files_have_the_same_bytes_on_every_system(tmp_path):
    """A layout and its module are written with "\\n" line ends everywhere (Windows would write
    "\\r\\n" by default), so the same document is the same bytes on every system."""
    from panelist.files import write_atomic

    # A text file written by the package: its bytes are the text's, line ends unchanged.
    note = tmp_path / "note.json"
    write_atomic(note, "{\n}\n")
    assert note.read_bytes() == b"{\n}\n"
    # A compiled module: many lines, each ended by "\n" alone.
    layout = tmp_path / "fig.layout.json"
    layout.write_text(json.dumps(_doc()))
    assert main(["compile", str(layout)]) == 0
    written = (tmp_path / "fig_layout.py").read_bytes()
    assert written.count(b"\n") > 10 and b"\r" not in written
