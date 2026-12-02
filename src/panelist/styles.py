"""Style presets: a journal's (or a lab's) text styles and page widths, one JSON file each.

A preset file holds {"$schema"?, "name", "roles"?: {role: style}, "look"?: look spec, "page"?:
{"widths_mm": {label: mm}, "max_height_mm"?, "source"?, "checked"?}, "rules"?: {"min_text_pt"?,
"max_text_pt"?, "letter_max_pt"?, ...}, "description"?, "source"?, "checked"?, "comment"?}, with at
least one of roles, look, page and rules. The roles are those of a layout's `styles.roles` and the
look is a `look.figure` spec (see AGENTS.md); both are checked the same way. preset.schema.json
describes the file for editors. Built-in presets live in the package (paths.PRESETS); more are read
from the folders in $PANELIST_STYLES (os.pathsep-separated), else from
$XDG_CONFIG_HOME/panelist/styles (default ~/.config/panelist/styles). A preset's id is its file name
without .json. A bad file never stops the others: it is reported with its path.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .document import look_spec_errors, meta_text_errors, page_preset_errors, role_style_errors
from .paths import PRESET_SCHEMA, PRESETS

KEYS = (
    "$schema",
    "name",
    "roles",
    "look",
    "page",
    "rules",
    "description",
    "source",
    "checked",
    "comment",
)
RULE_KEYS = (
    "min_text_pt",
    "max_text_pt",
    "letter_max_pt",
    "source",
    "checked",
    "comment",
)  # what preflight checks


def user_dirs() -> list[Path]:
    """The folders the user's own presets are read from: those in $PANELIST_STYLES
    (os.pathsep-separated), else $XDG_CONFIG_HOME/panelist/styles, with ~/.config when
    XDG_CONFIG_HOME is not set."""
    # An explicit list of folders wins; empty entries are ignored.
    env = os.environ.get("PANELIST_STYLES")
    if env:
        return [Path(p).expanduser() for p in env.split(os.pathsep) if p]
    # Else the usual per-user configuration folder.
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return [config / "panelist" / "styles"]


def _read(path: Path) -> tuple[dict | None, list[str]]:
    """Read and check one preset file: (spec, []) when it is a valid preset, else (None, problems),
    each problem prefixed with the file's path. This is the check panelist relies on; the JSON
    Schema is only for editors.
    """
    try:
        # A file that cannot be read or parsed is one problem, reported alone.
        spec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        return None, [f"{path}: cannot read: {e}"]
    # A preset is a JSON object.
    if not isinstance(spec, dict):
        return None, [f"{path}: expected an object"]
    # Every remaining problem is collected: unknown keys, a missing name, nothing to apply.
    errs = [
        f"{path}: unknown key '{k}' (allowed: {', '.join(KEYS)})" for k in spec if k not in KEYS
    ]
    if not isinstance(spec.get("name"), str) or not spec["name"]:
        errs.append(f"{path}: needs a 'name'")
    if not any(k in spec for k in ("roles", "look", "page", "rules")):
        errs.append(f"{path}: needs 'roles', 'look', 'page' or 'rules'")
    # Each part is checked by the same rules as the matching part of a layout.
    if "roles" in spec:
        errs += [f"{path}: {e}" for e in role_style_errors(spec["roles"], "roles")]
    if "look" in spec:
        errs += [f"{path}: {e}" for e in look_spec_errors(spec["look"], "look")]
    if "page" in spec:
        errs += [f"{path}: {e}" for e in page_preset_errors(spec["page"], "page")]
    if "rules" in spec:
        errs += [f"{path}: {e}" for e in rules_errors(spec["rules"])]
    # Description, source, checked and comment must be text.
    errs += [f"{path}: {e}" for e in meta_text_errors(spec)]
    # A file with any problem is skipped as a whole.
    return (None, errs) if errs else (spec, [])


def rules_errors(rules) -> list[str]:
    """Problems in a preset's preflight rules: text sizes in points (a journal's, from its
    guide)."""
    # Not an object: nothing else can be checked.
    if not isinstance(rules, dict):
        return ["rules: expected an object"]
    errs = [
        f"rules: unknown key '{k}' (allowed: {', '.join(RULE_KEYS)})"
        for k in rules
        if k not in RULE_KEYS
    ]
    # Each size given must be a positive number of points (not a boolean).
    for k in ("min_text_pt", "max_text_pt", "letter_max_pt"):
        v = rules.get(k)
        if k in rules and not (isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0):
            errs.append(f"rules.{k}: expected a size in points > 0, got {v!r}")
    # Source, checked and comment must be text.
    errs += meta_text_errors(rules, "rules")
    # A minimum above the maximum could never be met.
    lo, hi = rules.get("min_text_pt"), rules.get("max_text_pt")
    if isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and lo > hi:
        errs.append("rules: min_text_pt is larger than max_text_pt")
    return errs


def project_dir(layout: Path | None) -> Path | None:
    """A project's presets: `presets/` beside its layouts (for a figure,
    panelist-layouts/presets/)."""
    return Path(layout).parent / "presets" if layout is not None else None


def load_presets(user_dirs: list[Path] | None = None, layout: Path | None = None) -> dict:
    """{"presets": [{"id", "name", "roles", "builtin", "path", ...}], "errors": ["<path>:
    <problem>"]}. Read from the built-ins, then the project of `layout` (presets/ beside it), then
    the user's folders; an id met again is skipped and reported (a built-in is never shadowed; a
    project preset wins over a user one)."""
    # Folders in reading order: the built-ins (marked True), the project's (marked "project"), then
    # the user's (False). The `user_dirs` parameter hides the function of the same name, so it is
    # reached through globals().
    project = project_dir(layout)
    dirs = (
        [(PRESETS, True)]
        + ([(project, "project")] if project is not None else [])
        + [(Path(d), False) for d in (globals()["user_dirs"]() if user_dirs is None else user_dirs)]
    )
    # The presets read, the problems met, and the built-in ids (which no other file may take).
    found: list[dict] = []
    errors: list[str] = []
    builtin_ids: set[str] = set()
    # A missing folder is not an error: most users have no presets of their own.
    for folder, builtin in dirs:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            # A built-in id is never taken over by another file.
            if builtin is not True and path.stem in builtin_ids:
                errors.append(f"{path}: has the same name as a built-in preset; rename the file")
                continue
            # An id already read (from the project, which is read before the user's folders) wins.
            if builtin is not True and any(p["id"] == path.stem for p in found):
                errors.append(
                    f"{path}: a preset named {path.stem!r} was already read from the project; this one is skipped"
                )
                continue
            # Keep a valid preset with its id, origin and path; report a bad one and go on.
            spec, errs = _read(path)
            errors += errs
            if spec is not None:
                found.append(
                    {
                        "id": path.stem,
                        **{k: v for k, v in spec.items() if k != "$schema"},
                        "builtin": builtin is True,
                        "project": builtin == "project",
                        "path": str(path),
                    }
                )
                # Remember built-in ids so later folders cannot reuse them.
                if builtin is True:
                    builtin_ids.add(path.stem)
    return {"presets": found, "errors": errors}


# --- the preset file's JSON Schema: built from document.py's rules, so it cannot drift from them ------------------------
def _schema_colour() -> dict:
    """The schema of a colour: '#rrggbb', '#rrggbbaa' or 'none'. A fresh dict on every call, so the
    parts that extend it never share one object."""
    return {"type": "string", "pattern": "^(none|#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?)$"}


def _schema_flags(keys) -> dict:
    """The schema of an object whose keys are these and whose values are booleans (spines, show)."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {k: {"type": "boolean"} for k in keys},
    }


def _schema_text_style() -> dict:
    """The schema of one text style, as in a layout's styles.roles."""
    # The allowed values come from document.py, so the schema follows its rules.
    from .document import FONT_STYLES, WEIGHTS

    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "size": {"type": "number", "exclusiveMinimum": 0, "description": "points"},
            "weight": {"enum": list(WEIGHTS)},
            "style": {"enum": list(FONT_STYLES)},
            "color": {
                **_schema_colour(),
                "not": {"const": "none"},
                "description": "text colour; tick labels too",
            },
            "rotation": {
                "type": "number",
                "minimum": -360,
                "maximum": 360,
                "description": "degrees; not for tick labels (a plot axis's ticks.rotation turns those)",
            },
            "family": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string", "minLength": 1},
                "description": "fonts in order of preference; the first installed one is used. End with a font "
                "matplotlib ships (DejaVu Sans)",
            },
        },
    }


def _schema_colours(name_and_stops: dict, min_items: int) -> dict:
    """The schema of a palette or a colour map: a name and at least min_items colours (never
    'none'); name_and_stops holds the keys that come before the properties (its description)."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["name", "colors"],
        **name_and_stops,
        "properties": {
            "name": {"type": "string", "minLength": 1},
            "colors": {
                "type": "array",
                "minItems": min_items,
                "items": {**_schema_colour(), "not": {"const": "none"}},
            },
        },
    }


def _schema_look() -> dict:
    """The schema of the look, as a layout's look.figure; palettes and colour maps are stored as
    colours."""
    # The allowed values come from document.py, so the schema follows its rules.
    from .document import LOOK_WIDTHS, SHOWABLE, SPINES, TICK_DIRECTIONS

    # The look's widths, all in points (line width above zero).
    widths = {
        k: {
            "type": "number",
            ("exclusiveMinimum" if k == "line_width_pt" else "minimum"): 0,
            "description": "points",
        }
        for k in LOOK_WIDTHS
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            **widths,
            "tick_direction": {"enum": list(TICK_DIRECTIONS)},
            "spines": _schema_flags(SPINES),
            "show": _schema_flags(SHOWABLE),
            "bar_edge_color": _schema_colour(),
            "palette": _schema_colours({}, 1),
            "colormap": _schema_colours(
                {
                    "description": "the colour map of colour-mapped plots (images, heatmaps): its stops, "
                    "low to high"
                },
                2,
            ),
        },
    }


def _schema_page() -> dict:
    """The schema of the journal's figure widths and page depth."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["widths_mm"],
        "properties": {
            "widths_mm": {
                "type": "object",
                "minProperties": 1,
                "additionalProperties": {"type": "number", "exclusiveMinimum": 0},
                "description": "label -> figure width in mm, as the journal's guide gives them",
            },
            "max_height_mm": {"type": "number", "exclusiveMinimum": 0},
            "source": {"type": "string"},
            "checked": {"type": "string"},
            "comment": {"type": "string"},
        },
    }


def _schema_rules() -> dict:
    """The schema of the rules preflight checks, from the journal's guide."""
    return {
        "type": "object",
        "additionalProperties": False,
        "description": "what preflight checks, from the guide",
        "properties": {
            "min_text_pt": {"type": "number", "exclusiveMinimum": 0},
            "max_text_pt": {"type": "number", "exclusiveMinimum": 0},
            "letter_max_pt": {
                "type": "number",
                "exclusiveMinimum": 0,
                "description": "panel letters' own cap when it differs",
            },
            "source": {"type": "string"},
            "checked": {"type": "string"},
            "comment": {"type": "string"},
        },
    }


def preset_schema() -> dict:
    """The JSON Schema of a preset file, for editors (completion and checks while typing). panelist
    itself checks files with _read; preset.schema.json in the package is this function's output (a
    test keeps them equal).
    """
    # The role names come from document.py, so the schema follows its rules.
    from .document import ROLES

    # One text style per role; the same style schema serves every role.
    style = _schema_text_style()
    # The whole file: a name and at least one of roles, look, page and rules.
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "panelist style preset",
        "description": "One preset: text styles by role, the figure's look and page widths (at least one). The file "
        "name is the preset's id. A journal preset names the guide it follows (source) and when it was "
        "read (checked).",
        "type": "object",
        "additionalProperties": False,
        "required": ["name"],
        "anyOf": [
            {"required": ["roles"]},
            {"required": ["look"]},
            {"required": ["page"]},
            {"required": ["rules"]},
        ],
        "properties": {
            "$schema": {"type": "string"},
            "name": {
                "type": "string",
                "minLength": 1,
                "description": "shown in the Text styles menu",
            },
            "description": {"type": "string"},
            "source": {"type": "string", "description": "the guide the values come from (a URL)"},
            "checked": {"type": "string", "description": "the date the guide was read, YYYY-MM-DD"},
            "comment": {"type": "string"},
            "roles": {
                "type": "object",
                "additionalProperties": False,
                "properties": {r: style for r in ROLES},
            },
            "look": _schema_look(),
            "page": _schema_page(),
            "rules": _schema_rules(),
        },
    }


def schema_text() -> str:
    """The preset JSON Schema as the text stored in preset.schema.json (one-space indent, final
    newline), so a test can compare the file with it byte for byte."""
    import json

    return json.dumps(preset_schema(), indent=1) + "\n"


# --- `panelist styles new` and `panelist styles check` ------------------------------------------------------------------
def new_preset(preset_id: str, from_id: str | None = None, folder: Path | None = None) -> Path:
    """Write a starter preset `<folder>/<preset_id>.json` (default: the first user folder) and
    return its path: a copy of preset `from_id` with its source and checked dates emptied (they
    belong to the new guide), or a small example. Never overwrites, and refuses the id of a built-in
    preset."""
    import json
    from .files import write_atomic

    # The id becomes the file name: keep it plain.
    if not preset_id or not all(ch.isalnum() or ch in "-_" for ch in preset_id):
        raise ValueError(f"preset id {preset_id!r}: use letters, digits, '-' and '_'")
    # A built-in id cannot be reused: the new file would be skipped.
    found = load_presets()["presets"]
    if any(p["id"] == preset_id and p["builtin"] for p in found):
        raise ValueError(f"{preset_id!r} is a built-in preset; choose another id")
    # Never overwrite an existing preset file.
    folder = Path(folder) if folder is not None else user_dirs()[0]
    path = folder / f"{preset_id}.json"
    if path.exists():
        raise ValueError(f"{path} already exists")
    # No preset to start from: a small example of roles and look, its source and date left to fill
    # in.
    if from_id is None:
        spec = {
            "name": preset_id,
            "description": "",
            "source": "",
            "checked": "",
            "roles": {
                "title": {"size": 8, "weight": "bold"},
                "axis_label": {"size": 7},
                "tick_label": {"size": 6},
                "legend": {"size": 6},
                "panel_letter": {"size": 9, "weight": "bold"},
            },
            "look": {
                "line_width_pt": 1.0,
                "spine_width_pt": 0.6,
                "tick_width_pt": 0.6,
                "tick_length_pt": 3,
            },
        }
    else:
        # A copy of an existing preset, with the new id as its name and its source and dates emptied
        # (top level and page).
        base = next((p for p in found if p["id"] == from_id), None)
        if base is None:
            raise ValueError(f"no preset {from_id!r} (see `panelist styles`)")
        spec = {k: base[k] for k in KEYS if k in base and k != "$schema"}
        spec["name"] = preset_id
        # Empty the source and checked dates: they belong to the guide the new preset follows.
        for d in (spec, spec.get("page", {})):
            for k in ("source", "checked"):
                if k in d:
                    d[k] = ""
    # The $schema line lets editors check the file while it is typed.
    folder.mkdir(parents=True, exist_ok=True)
    write_atomic(path, json.dumps({"$schema": PRESET_SCHEMA.as_uri(), **spec}, indent=1) + "\n")
    return path


def missing_fonts(spec: dict) -> list[str]:
    """Font families a preset names that matplotlib cannot find here (the next one in its list is
    used instead)."""
    # Font names matplotlib knows here, and those the preset's roles ask for.
    from matplotlib import font_manager

    known = {f.name.lower() for f in font_manager.fontManager.ttflist}
    names = {f for st in (spec.get("roles") or {}).values() for f in st.get("family", [])}
    # Generic family names always resolve to some font: they are never missing.
    generic = {"serif", "sans-serif", "sans serif", "monospace", "cursive", "fantasy"}
    return sorted(f for f in names if f.lower() not in known and f.lower() not in generic)


def check_file(path: Path) -> tuple[list[str], list[str]]:
    """(problems, notes) for one preset file: problems are what makes panelist skip it, by JSON
    path; notes are fonts not installed here and journal values without their source or date."""
    path = Path(path)
    # An invalid file: its problems, and no notes.
    spec, errs = _read(path)
    if spec is None:
        return errs, []
    # Notes: missing fonts, and journal values (the preset, and its page when it has one) without
    # source and date.
    notes = [
        f"{path}: font {f!r} is not installed here; the next font in its list is used"
        for f in missing_fonts(spec)
    ]
    for where, d in (("", spec), ("page.", spec.get("page") or {})):
        if d and not (d.get("source") and d.get("checked")) and (where or "page" in spec):
            notes.append(
                f"{path}: {where or ''}source and checked are empty: a journal's values need the guide's URL and the date it was read"
            )
    return [], notes


# --- a layout that names a preset ------------------------------------------------------------------------------------
def effective(doc: dict, layout: Path | None = None, presets: dict | None = None) -> dict:
    """The layout with the preset it names (`preset`) resolved into plain values: the preset's text
    styles under the layout's own (role by role, key by key; every text reached, as picking a preset
    does), and its look under look.figure. What compile, apply, export and the editor's render use;
    the layout file keeps only the reference. A layout without `preset` is returned unchanged."""
    # No preset named: nothing to resolve.
    if "preset" not in doc:
        return doc
    import copy

    from .document import LayoutDocumentError, merge_look, styled_targets

    # Find the named preset; a missing one is an error that lists where it was looked for.
    found = presets if presets is not None else load_presets(layout=layout)
    p = next((x for x in found["presets"] if x["id"] == doc["preset"]), None)
    if p is None:
        where = ", ".join(
            str(d) for d in [PRESETS, project_dir(layout), *user_dirs()] if d is not None
        )
        raise LayoutDocumentError(f"$.preset: no preset {doc['preset']!r} (looked in {where})")
    # Work on a copy and drop the reference: the result holds plain values only.
    out = copy.deepcopy(doc)
    out.pop("preset")
    # Roles: the preset's style under the layout's own, key by key, for every role either names.
    if p.get("roles"):
        styles = out.setdefault("styles", {})
        own = styles.get("roles", {})
        styles["roles"] = {
            r: {**p["roles"].get(r, {}), **own.get(r, {})}
            for r in [*p["roles"], *[r for r in own if r not in p["roles"]]]
        }
        # A layout that says nothing about reach gets every text, as picking a preset in the editor
        # does.
        if "all_text" not in styles and "apply_to" not in styles:
            styles["all_text"], styles["apply_to"] = True, styled_targets(out)
    # Look: the preset's under the layout's own look.figure.
    if p.get("look"):
        look = out.setdefault("look", {})
        look["figure"] = merge_look(p["look"], look.get("figure", {}))
    return out


def preset_note(doc: dict, layout: Path | None = None, presets: dict | None = None) -> str | None:
    """ "preset <id> (<file> sha256 <12 hex>)" for a layout that names a preset: what its compiled module records."""
    # No preset named: nothing to record.
    if "preset" not in doc:
        return None
    # A missing preset gives no note here; compiling reports it through `effective`.
    found = presets if presets is not None else load_presets(layout=layout)
    p = next((x for x in found["presets"] if x["id"] == doc["preset"]), None)
    return (
        None if p is None else f"preset {p['id']} ({Path(p['path']).name} sha256 {preset_hash(p)})"
    )


def preset_hash(p: dict) -> str:
    """The first 12 hex digits of the sha256 of a preset's file (what a compiled module records)."""
    import hashlib

    return hashlib.sha256(Path(p["path"]).read_bytes()).hexdigest()[:12]
