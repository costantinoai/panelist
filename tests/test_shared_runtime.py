"""A shared runtime (compile with runtime=): two layouts import one copy of the helpers, and give
the same figure as the self-contained module of the same document, with panelist blocked from
import."""

import subprocess
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from panelist.apply import load_module  # noqa: E402
from panelist.compiler import _RUNTIME_NAMES, compile_document, compile_runtime  # noqa: E402
from test_engine import make_doc, make_fig  # noqa: E402


def _state(fig, targets):
    """Every target's position and size, the figure size and the owned texts: what the layout
    sets."""
    pos = {
        n: (
            tuple(o.get_position().bounds)
            if hasattr(o.get_position(), "bounds")
            else tuple(o.get_position())
        )
        for n, o in targets.items()
    }
    owned = sorted(
        (t.get_gid(), t.get_text(), tuple(t.get_position())) for t in fig.texts if t.get_gid()
    )
    return tuple(fig.get_size_inches()), pos, owned


def test_shared_runtime_module_carries_no_helpers_and_imports_what_it_calls():
    src = compile_document(make_doc(), "fig.json", runtime="panelist_runtime")
    assert "from panelist_runtime import (LayoutBindingError, " in src
    assert not any(f"def {n}(" in src for n in _RUNTIME_NAMES)  # no copy of any helper
    assert compile_runtime() == compile_runtime()  # deterministic
    assert all(f"def {n}(" in compile_runtime() for n in _RUNTIME_NAMES)


def test_shared_runtime_gives_the_self_contained_figure(tmp_path, monkeypatch):
    (tmp_path / "panelist_runtime.py").write_text(compile_runtime())
    (tmp_path / "shared_layout.py").write_text(
        compile_document(make_doc(), "fig.json", runtime="panelist_runtime")
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    import shared_layout

    states = []
    for apply in (
        load_module(compile_document(make_doc(), "fig.json")).apply_layout,
        shared_layout.apply_layout,
    ):
        fig, targets = make_fig()
        apply(fig, targets)
        apply(fig, targets)  # idempotent through the shared helpers too
        states.append(_state(fig, targets))
        plt.close(fig)
    assert states[0] == states[1]


def test_shared_runtime_runs_with_panelist_blocked(tmp_path):
    (tmp_path / "panelist_runtime.py").write_text(compile_runtime())
    (tmp_path / "fig_layout.py").write_text(
        compile_document(make_doc(), "fig.json", runtime="panelist_runtime")
    )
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
        "print('ok')\n"
    )
    r = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr


def _compile_cli(tmp_path, *args):
    """Run `panelist compile` on a valid layout in tmp_path; the exit code."""
    import json

    from panelist.cli import main

    (tmp_path / "fig.layout.json").write_text(json.dumps(make_doc()))
    return main(["compile", str(tmp_path / "fig.layout.json"), *args])


def test_runtime_never_overwrites_a_plotting_script(tmp_path):
    script = tmp_path / "fig_script.py"
    script.write_text("import matplotlib\n")
    assert _compile_cli(tmp_path, "--runtime", "fig_script") == 1
    assert script.read_text() == "import matplotlib\n"
    assert not (tmp_path / "fig_layout.py").exists()  # nothing written when refused


def test_runtime_is_never_the_layout_module_itself(tmp_path):
    assert _compile_cli(tmp_path, "-o", str(tmp_path / "custom.py"), "--runtime", "custom") == 1
    assert not (tmp_path / "custom.py").exists()


def test_runtime_rewrites_an_earlier_runtime(tmp_path):
    (tmp_path / "panelist_runtime.py").write_text(
        compile_runtime().replace("def _page", "def _old_page")
    )
    assert _compile_cli(tmp_path, "--runtime", "panelist_runtime") == 0
    assert (tmp_path / "panelist_runtime.py").read_text() == compile_runtime()


def test_an_invalid_layout_writes_no_runtime(tmp_path):
    (tmp_path / "fig.layout.json").write_text('{"panelist": 1}')
    from panelist.cli import main

    assert (
        main(["compile", str(tmp_path / "fig.layout.json"), "--runtime", "panelist_runtime"]) == 2
    )
    assert not (tmp_path / "panelist_runtime.py").exists()


def test_the_runtime_source_imports_only_matplotlib_and_warnings():
    """layout_runtime.py is copied into every published figure: it may import nothing else (never
    panelist)."""
    import ast
    from pathlib import Path

    import panelist

    src = (Path(panelist.__file__).with_name("layout_runtime.py")).read_text()
    tree = ast.parse(src)
    mods = {
        a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names
    }
    mods |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert mods == {"matplotlib", "warnings"}
