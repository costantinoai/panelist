"""A layout that names a preset: its text styles and look written once, resolved at compile under
the layout's own; the project's presets (panelist-layouts/presets/) are found from the layout's
folder."""

import json
import subprocess
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.cli import main  # noqa: E402
from panelist.document import LayoutDocumentError  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402
from panelist.styles import effective, load_presets  # noqa: E402

LAB = {
    "name": "Lab",
    "roles": {"title": {"size": 9, "weight": "bold"}, "tick_label": {"size": 5}},
    "look": {"line_width_pt": 2.0, "tick_direction": "in"},
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "PANELIST_STYLES", str(tmp_path / "user")
    )  # no user presets from this machine
    folder = tmp_path / "panelist-layouts"
    (folder / "presets").mkdir(parents=True)
    (folder / "presets" / "lab.json").write_text(json.dumps(LAB))
    script = tmp_path / "fig.py"
    script.write_text(
        "import matplotlib.pyplot as plt\n\n\ndef build():\n    fig = plt.figure(figsize=(4, 3))\n"
        "    a = fig.add_axes([0.2, 0.2, 0.6, 0.6]); a.plot([0, 1], [0, 1]); a.set_title('t')\n"
        "    return fig, {'a': a}\n"
    )
    layout = folder / "fig.layout.json"
    doc = {
        "panelist": 1,
        "page": {"width_mm": 101.6, "height_mm": 76.2},
        "source": {"adapter": "../fig.py"},
        "targets": {"a": {"type": "Axes"}},
        "preset": "lab",
        "styles": {"roles": {"title": {"size": 11}}},
    }
    layout.write_text(json.dumps(doc))
    return layout


def test_the_project_preset_is_found_and_merged_under_the_layouts_own(project):
    doc = json.loads(project.read_text())
    out = effective(doc, project)
    assert "preset" not in out
    assert out["styles"]["roles"] == {
        "title": {"size": 11, "weight": "bold"},
        "tick_label": {"size": 5},
    }  # layout wins
    assert out["styles"]["all_text"] is True
    assert out["look"]["figure"] == {"line_width_pt": 2.0, "tick_direction": "in"}
    assert any(
        p["id"] == "lab" and "presets" in p["path"] for p in load_presets(layout=project)["presets"]
    )


def test_compile_resolves_it_records_it_and_runs_with_panelist_blocked(project):
    assert main(["compile", str(project)]) == 0
    module = project.parent.parent / "fig_layout.py"
    src = module.read_text()
    assert "Follows preset lab (lab.json sha256 " in src
    probe = (
        "import sys; sys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg')\n"
        "from fig import build; from fig_layout import apply_layout\n"
        "fig, t = build(); apply_layout(fig, t)\n"
        "print(t['a'].title.get_fontsize(), t['a'].lines[0].get_linewidth())\n"
    )
    r = subprocess.run(
        [sys.executable, "-c", probe], cwd=project.parent.parent, capture_output=True, text=True
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["11.0", "2.0"]


def test_changing_the_preset_changes_the_next_compile_only(project):
    sys.path.insert(0, str(project.parent.parent))
    from fig import build

    fig, t = build()
    apply_document(project, fig, t)
    assert t["a"].lines[0].get_linewidth() == 2.0
    lab = json.loads((project.parent / "presets" / "lab.json").read_text())
    lab["look"]["line_width_pt"] = 0.5
    (project.parent / "presets" / "lab.json").write_text(json.dumps(lab))
    apply_document(project, fig, t)
    assert t["a"].lines[0].get_linewidth() == 0.5  # every layout naming it follows
    plt.close(fig)
    sys.path.remove(str(project.parent.parent))


def test_a_missing_preset_says_where_it_looked(project):
    doc = json.loads(project.read_text())
    doc["preset"] = "nowhere"
    with pytest.raises(LayoutDocumentError, match="no preset 'nowhere'.*presets"):
        effective(doc, project)


def test_set_preset_edit_and_validation():
    d = {"panelist": 1, "page": {"width_mm": 10, "height_mm": 10}, "targets": {}}
    assert apply_edit(d, {"op": "set_preset", "id": "nature"})["preset"] == "nature"
    assert "preset" not in apply_edit({**d, "preset": "nature"}, {"op": "set_preset", "id": None})
    with pytest.raises(Exception, match="preset"):
        apply_edit(d, {"op": "set_preset", "id": "no spaces"})


def test_a_project_preset_wins_over_a_users_and_never_over_a_built_in(project, tmp_path):
    user = tmp_path / "user"
    user.mkdir()
    (user / "lab.json").write_text(
        json.dumps({"name": "User lab", "roles": {"title": {"size": 20}}})
    )
    (project.parent / "presets" / "nature.json").write_text(
        json.dumps({"name": "Fake", "roles": {"title": {"size": 20}}})
    )
    found = load_presets(layout=project)
    assert next(p for p in found["presets"] if p["id"] == "lab")["name"] == "Lab"
    assert next(p for p in found["presets"] if p["id"] == "nature")["builtin"]
    assert len(found["errors"]) == 2
