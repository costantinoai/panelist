"""Style preset files: look and $schema in a preset, the shipped JSON Schema (built from
document.py's rules), and `panelist styles new` / `check`."""

import json

import pytest

from panelist import document, styles
from panelist.cli import main
from panelist.paths import PRESET_SCHEMA


def test_the_shipped_schema_is_the_built_one():
    assert (
        PRESET_SCHEMA.read_text() == styles.schema_text()
    )  # regenerate with styles.schema_text() after a change


def test_the_schema_names_exactly_what_panelist_accepts():
    s = styles.preset_schema()
    assert set(s["properties"]) == set(styles.KEYS)
    assert set(s["properties"]["roles"]["properties"]) == set(document.ROLES)
    style = s["properties"]["roles"]["properties"]["title"]
    assert set(style["properties"]) == set(document.STYLE_KEYS)
    assert style["properties"]["weight"]["enum"] == list(document.WEIGHTS)
    assert style["properties"]["style"]["enum"] == list(document.FONT_STYLES)
    look = s["properties"]["look"]["properties"]
    assert set(look) == set(document.LOOK_KEYS)
    assert look["tick_direction"]["enum"] == list(document.TICK_DIRECTIONS)
    assert set(look["spines"]["properties"]) == set(document.SPINES)
    assert set(look["show"]["properties"]) == set(document.SHOWABLE)


def _write(folder, name, spec):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps(spec))
    return folder / f"{name}.json"


def test_a_preset_may_carry_a_look_and_a_schema_link(tmp_path):
    _write(
        tmp_path,
        "thin",
        {
            "$schema": "x",
            "name": "Thin lines",
            "look": {"line_width_pt": 0.5, "tick_direction": "in"},
        },
    )
    found = styles.load_presets([tmp_path])
    thin = next(p for p in found["presets"] if p["id"] == "thin")
    assert found["errors"] == [] and thin["look"] == {"line_width_pt": 0.5, "tick_direction": "in"}
    assert "$schema" not in thin


@pytest.mark.parametrize(
    "look, expect",
    [
        ({"line_width_pt": 0}, "look.line_width_pt"),
        ({"tick_direction": "up"}, "look.tick_direction"),
        ({"spines": {"middle": False}}, "look.spines"),
        ({"thickness": 1}, "look: unknown key"),
    ],
)
def test_a_bad_look_is_reported_by_its_path(tmp_path, look, expect):
    path = _write(tmp_path, "bad", {"name": "Bad", "look": look})
    errs, _ = styles.check_file(path)
    assert errs and expect in " ".join(errs) and str(path) in errs[0]


def test_styles_new_writes_a_valid_starter_and_never_overwrites(tmp_path):
    path = styles.new_preset("lab-poster", folder=tmp_path)
    spec = json.loads(path.read_text())
    assert spec["$schema"] == PRESET_SCHEMA.as_uri() and "roles" in spec and "look" in spec
    assert styles.check_file(path)[0] == []
    with pytest.raises(ValueError, match="already exists"):
        styles.new_preset("lab-poster", folder=tmp_path)
    with pytest.raises(ValueError, match="built-in"):
        styles.new_preset("nature", folder=tmp_path)
    with pytest.raises(ValueError, match="letters, digits"):
        styles.new_preset("my poster", folder=tmp_path)


def test_styles_new_from_a_journal_empties_its_source_and_dates(tmp_path):
    path = styles.new_preset("my-journal", "nature", tmp_path)
    spec = json.loads(path.read_text())
    nature = next(p for p in styles.load_presets([])["presets"] if p["id"] == "nature")
    assert (
        spec["roles"] == nature["roles"]
        and spec["page"]["widths_mm"] == nature["page"]["widths_mm"]
    )
    assert (
        spec["source"] == spec["checked"] == spec["page"]["source"] == spec["page"]["checked"] == ""
    )
    errs, notes = styles.check_file(path)
    assert errs == [] and any("source and checked are empty" in n for n in notes)


def test_check_names_fonts_that_are_not_installed(tmp_path):
    path = _write(
        tmp_path,
        "f",
        {"name": "F", "roles": {"title": {"family": ["No Such Font 123", "DejaVu Sans"]}}},
    )
    errs, notes = styles.check_file(path)
    assert errs == [] and len(notes) == 1 and "No Such Font 123" in notes[0]


def test_the_styles_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PANELIST_STYLES", str(tmp_path))
    assert main(["styles", "new", "poster"]) == 0
    assert main(["styles", "check", str(tmp_path / "poster.json")]) == 0
    assert main(["styles", "new", "poster"]) == 1  # never overwrites
    _write(tmp_path, "broken", {"name": "B", "roles": {"title": {"size": -1}}})
    assert main(["styles", "check", str(tmp_path / "broken.json")]) == 1
    assert main(["styles"]) == 1  # the list reports the broken file
    assert "poster" in capsys.readouterr().out
