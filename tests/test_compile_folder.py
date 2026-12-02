"""`panelist compile <folder>`: every layout there with one shared runtime; nothing written when one
fails."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

from panelist.cli import main
from panelist.compiler import LAYOUT_HEADER

ROOT = Path(__file__).resolve().parents[1]


def _project(tmp_path):
    (tmp_path / "panelist-layouts").mkdir()
    shutil.copy(ROOT / "examples/demo/demo_figure.py", tmp_path / "demo_figure.py")
    doc = json.loads((ROOT / "examples/demo/panelist-layouts/demo.layout.json").read_text())
    (tmp_path / "panelist-layouts" / "demo.layout.json").write_text(json.dumps(doc))
    doc["page"]["width_mm"] = 120
    (tmp_path / "panelist-layouts" / "demo.compact.layout.json").write_text(json.dumps(doc))
    return tmp_path / "panelist-layouts"


def test_a_folder_compiles_to_small_modules_and_one_runtime(tmp_path):
    folder = _project(tmp_path)
    (tmp_path / "demo_layout.py").write_text(
        LAYOUT_HEADER + " (an old self-contained module)\n" + "#\n" * 700
    )
    assert main(["compile", str(folder)]) == 0
    mods = [tmp_path / "demo_layout.py", tmp_path / "demo_compact_layout.py"]
    runtime = (tmp_path / "panelist_runtime.py").read_text()
    for m in mods:
        src = m.read_text()
        assert "from panelist_runtime import (" in src and "def _place(" not in src
        assert len(src.splitlines()) < len(runtime.splitlines()) / 3
    probe = (
        "import sys, json; sys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg')\nimport importlib\n"
        "from demo_figure import build\n"
        "out = []\n"
        "for m in ('demo_layout', 'demo_compact_layout'):\n"
        "    fig, t = build(); importlib.import_module(m).apply_layout(fig, t)\n"
        "    out.append(round(fig.get_size_inches()[0] * 25.4, 1))\n"
        "print(json.dumps(out))\n"
    )
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [180.0, 120.0]  # each module its own page, one runtime


def test_one_bad_layout_writes_nothing(tmp_path):
    folder = _project(tmp_path)
    (folder / "broken.layout.json").write_text('{"panelist": 1}')
    assert main(["compile", str(folder)]) == 2
    assert (
        not list(tmp_path.glob("*_layout.py")) and not (tmp_path / "panelist_runtime.py").exists()
    )


def test_a_folder_refuses_one_output_name_and_an_empty_folder(tmp_path):
    folder = _project(tmp_path)
    assert main(["compile", str(folder), "-o", str(tmp_path / "x.py")]) == 1
    (tmp_path / "empty").mkdir()
    assert main(["compile", str(tmp_path / "empty")]) == 1
