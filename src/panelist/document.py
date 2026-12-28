"""Load and validate a panelist layout document (JSON, schema version 1).

The document is the editable source of a figure's layout. Every check here runs before anything
is compiled or applied, and every problem is reported at once, with its JSON path.

Coordinates: page millimetres, origin at the top-left corner, x to the right, y down.
"""

from __future__ import annotations

import re

import json
import math
from pathlib import Path

AXES_TEXTS = ("title", "xlabel", "ylabel")  # an Axes' texts the layout can rewrite (content)
FIGURE_TEXT_KEY = re.compile(
    r"fig:(?:(?:sub\d+:)?(?:suptitle|supxlabel|supylabel)|text\d+)"
)  # content keys of figure texts
SCHEMA_VERSION = 1
MIN_PAGE_MM, MAX_PAGE_MM = (
    1.0,
    5000.0,
)  # a page side: matplotlib needs a size its literals keep (and a canvas can hold)
TARGET_TYPES = ("Axes", "Text", "Legend")
OWNED_GID = "panelist:"  # the gid prefix the generated code gives the texts and shapes the layout owns (runtime _GID)
LAYOUT_REQUIRED = (
    "panelist",
    "page",
    "targets",
)  # a layout's top-level keys (the testbed's full layout uses all)
LAYOUT_OPTIONAL = (
    "layout_engine",
    "source",
    "place",
    "offsets",
    "groups",
    "grids",
    "styles",
    "overrides",
    "texts",
    "shapes",
    "views",
    "ticks",
    "zorder",
    "preset",
    "legends",
    "series",
    "look",
    "hidden",
    "content",
    "frame",
    "comment",
)
ROLES = (
    "panel_letter",
    "title",
    "axis_label",
    "tick_label",
    "legend",
    "legend_title",
    "annotation",
)
SHAPE_KINDS = (
    "line",
    "arrow",
    "rect",
    "ellipse",
    "inset",
)  # inset: a region box on a plot joined to its inset
DASHES = ("solid", "dashed", "dotted")
HEADS = ("end", "start", "both")
STYLE_KEYS = (
    "size",
    "weight",
    "family",
    "style",
    "color",
    "rotation",
)  # color: any text; rotation: not tick labels (ticks.<axis>.rotation)
WEIGHTS = ("normal", "bold")
FONT_STYLES = ("normal", "italic")
LAYOUT_ENGINES = ("none", "keep")
GRID_SIDES = ("below", "above", "left", "right")
SPINES = ("top", "right", "left", "bottom")
SHOWABLE = ("title", "axis_labels", "tick_labels", "legend", "grid", "colorbar")
TICK_DIRECTIONS = ("in", "out", "inout")
LINESTYLES = {
    "solid": "-",
    "dashed": "--",
    "dotted": ":",
    "dashdot": "-.",
}  # a series' line style, and matplotlib's
MARKERS = ("none", "o", "s", "^", "v", "D", "x", "+", ".")
SERIES_KEYS = ("color", "linestyle", "linewidth_pt", "marker", "markersize_pt", "comment")
LEGEND_LOCS = (
    "best",
    "upper right",
    "upper left",
    "lower left",
    "lower right",
    "right",
    "center left",
    "center right",
    "lower center",
    "upper center",
    "center",
)  # matplotlib's legend corners
TICK_WHERE = ("at", "step", "max_n")  # where ticks go: these values, every step, at most N
TICK_FORMATS = (
    "percent",
    "fraction_percent",
    "sci",
    "thousands",
)  # besides plain decimals; percent: 25 -> 25%, fraction_percent: 0.25 -> 25%
TICK_KEYS = (*TICK_WHERE, "format", "decimals", "labels", "minor", "rotation", "scale")
AXIS_SCALES = ("linear", "log", "symlog", "logit")
TICK_SIDES = {
    "x": ("bottom", "top"),
    "y": ("left", "right"),
    "z": (),
}  # a 3D plot's z axis: no labels per side
LOOK_WIDTHS = (
    "line_width_pt",
    "spine_width_pt",
    "tick_length_pt",
    "tick_width_pt",
    "bar_edge_width_pt",
)
LOOK_KEYS = (
    "palette",
    "colormap",
    *LOOK_WIDTHS,
    "spines",
    "tick_direction",
    "bar_edge_color",
    "show",
)


class LayoutDocumentError(ValueError):
    """The layout document is invalid; the message lists every problem with its JSON path."""


def load(path: str | Path) -> dict:
    """Read and validate a document; return it unchanged (validated)."""
    path = Path(path)
    # Invalid JSON gets the file name and the parser's position in the message.
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise LayoutDocumentError(f"{path}: not valid JSON: {e}") from e
    # Every problem of the document is reported at once; the document itself is returned as read.
    validate(doc)
    return doc


def dump(doc: dict) -> str:
    """The canonical text of a layout: one place decides how layouts look on disk (stable diffs)."""
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


# --- group ancestry: the one place that knows how groups nest (compiler, edits, diff and render use it) ----------
def group_owners(doc: dict) -> dict[str, str]:
    """Target or group -> the group that holds it directly. Membership is the only ownership
    source."""
    return {
        member: name for name, spec in doc.get("groups", {}).items() for member in spec["members"]
    }


def ancestors(doc: dict, name: str) -> list[str]:
    """The groups holding `name`, innermost first (a validated document has no cycles; guarded
    anyway)."""
    # Climb from owner to owner; a name met twice would be a cycle, so the climb stops there.
    owners, out = group_owners(doc), []
    # Each step goes one group out, innermost first.
    while name in owners and owners[name] not in out:
        name = owners[name]
        out.append(name)
    return out


def group_translation(doc: dict, name: str) -> tuple[float, float]:
    """The translation every enclosing group applies to `name`: the sum along its ancestry (mm, y
    down)."""
    groups, x, y = doc.get("groups", {}), 0.0, 0.0
    # Add the translation of each enclosing group, innermost to outermost.
    for g in ancestors(doc, name):
        gx, gy = groups[g].get("translate_mm", (0.0, 0.0))
        x, y = x + gx, y + gy
    return x, y


def total_offset(doc: dict, name: str) -> tuple[float, float]:
    """A target's total offset: its own offset plus every enclosing group's translation (mm, y
    down): what the compiled module applies, what edits keep and what the edit service checks."""
    # The groups' translation, plus the target's own offset.
    gx, gy = group_translation(doc, name)
    ox, oy = doc.get("offsets", {}).get(name, (0.0, 0.0))
    return gx + ox, gy + oy


def follow_translation(doc: dict, group: str) -> tuple[float, float]:
    """How far a shape or text that follows `group` moves with it (mm, y down): the group's
    translation plus its enclosing groups'. Only groups are followed: a plot's placement is
    absolute, a group's translation is what moves it. Compiler, render and edits share it."""
    # The enclosing groups' translation, plus the followed group's own.
    gx, gy = group_translation(doc, group)
    ox, oy = doc["groups"][group].get("translate_mm", (0.0, 0.0))
    return gx + ox, gy + oy


def merge_look(spec: dict, change: dict) -> dict:
    """A look spec with `change` applied: a key set to None is removed; spines and show change side
    by side. How set_look edits a scope and how the compiler stacks the figure's, a group's and a
    plot's looks: one rule.
    """
    # Copy the spec (nested objects too), so the input is never changed.
    out = {k: dict(v) if isinstance(v, dict) else v for k, v in spec.items()}
    for k, v in change.items():
        # Spines and show merge side by side; a side set to None is removed, and an empty object
        # goes away.
        if k in ("spines", "show") and v is not None:
            sub = {**out.get(k, {}), **v}
            out[k] = {s: x for s, x in sub.items() if x is not None}
            # No side left set: the key goes away.
            if not out[k]:
                del out[k]
        # Any other key: None removes it, a value replaces it.
        elif v is None:
            out.pop(k, None)
        else:
            out[k] = v
    return out


def look_chain(doc: dict, name: str) -> list[str]:
    """The panel looks that reach a plot or group, outermost first: its enclosing groups', then its
    own."""
    panels = doc.get("look", {}).get("panels", {})
    return [k for k in (*reversed(ancestors(doc, name)), name) if k in panels]


def effective_look(doc: dict, name: str | None = None) -> dict:
    """The look a plot or group gets (None: the figure's): the figure's, then each enclosing
    group's, then its own, merged. The compiler applies it and the editor shows it."""
    look = doc.get("look", {})
    # Start from the figure's look and merge each panel look on the way in.
    spec = look.get("figure", {})
    for k in look_chain(doc, name) if name else []:
        spec = merge_look(spec, look["panels"][k])
    return spec


def descendants(doc: dict, group: str) -> list[str]:
    """Every target inside `group`, at any depth, in member order."""
    groups, out = doc.get("groups", {}), []
    # A member group is replaced by the targets inside it.
    for m in groups.get(group, {}).get("members", []):
        out += descendants(doc, m) if m in groups else [m]
    return out


def styled_targets(doc: dict) -> list[str]:
    """The targets a role style can reach: every Axes and Legend, and every Text that has a role.
    What "apply to all" means, decided once (edits and the editor's render use it)."""
    return [n for n, t in doc["targets"].items() if t["type"] in ("Axes", "Legend") or "role" in t]


def page_preset_errors(page, where: str = "page") -> list[str]:
    """Problems in a preset's page sizes {"widths_mm": {label: mm}, "max_height_mm"?, "source"?,
    "checked"?}."""
    errs: list[str] = []
    # The widths must be a non-empty object of positive numbers; the page depth, when given, too.
    c = _Checker(errs)
    if c.keys(
        page,
        where,
        required=("widths_mm",),
        optional=("max_height_mm", "source", "checked", "comment"),
    ):
        # The journal's page widths, by label.
        widths = page["widths_mm"]
        if not isinstance(widths, dict) or not widths:
            c.err(f"{where}.widths_mm", "expected a non-empty object of label -> width in mm")
        else:
            for label, w in widths.items():
                c.number(w, f"{where}.widths_mm.{label}", positive=True)
        # The page depth, when given, and the free-text fields.
        if "max_height_mm" in page:
            c.number(page["max_height_mm"], f"{where}.max_height_mm", positive=True)
        errs += meta_text_errors(page, where)
    return errs


META_TEXT = (
    "$schema",
    "description",
    "source",
    "checked",
    "comment",
)  # free text in a preset and its parts


def meta_text_errors(spec: dict, where: str = "") -> list[str]:
    """A preset's free-text fields (description, source, checked, comment) must be text, as its
    schema says."""
    pre = f"{where}." if where else ""
    return [
        f"{pre}{k}: expected text, got {spec[k]!r}"
        for k in META_TEXT
        if k in spec and not isinstance(spec[k], str)
    ]


def look_spec_errors(spec, where: str = "look") -> list[str]:
    """Problems in one look spec (what `look.figure` holds; a style preset's `look`), with their
    path."""
    errs: list[str] = []
    _Checker(errs).look_spec(spec, where)
    return errs


def role_style_errors(roles, where: str = "roles") -> list[str]:
    """Problems in a map role -> style, with their path; empty when it is valid."""
    errs: list[str] = []
    _Checker(errs).roles(roles, where)
    return errs


def validate(doc: dict) -> None:
    """Raise LayoutDocumentError listing every problem; return None when the document is valid."""
    errs: list[str] = []
    _Checker(errs).document(doc)
    # Any problem: raise one error listing them all.
    if errs:
        raise LayoutDocumentError("invalid layout document:\n  " + "\n  ".join(errs))


class _Checker:
    """Collects every problem of a layout document (or of a preset's parts) into `errs`, each as
    '<JSON path>: <message>', so the user sees all of them at once. The primitives check one value
    and return whether it was valid, so callers can skip checks that would only repeat the same
    problem; the section methods check one top- level key each."""

    def __init__(self, errs: list[str]):
        """Problems go to the caller's `errs` list. `target_specs` (the target entries that are
        objects) and `owners` (member -> the group holding it) are filled while the document is
        checked, for the checks that need them later."""
        self.errs = errs
        self.target_specs: dict = {}
        self.owners: dict[str, str] = {}

    def err(self, where: str, msg: str) -> None:
        """Record one problem at JSON path `where`."""
        self.errs.append(f"{where}: {msg}")

    # --- primitives -----------------------------------------------------------------------------------------------
    def keys(self, obj, where, required=(), optional=()) -> bool:
        """Check that `obj` is an object holding every `required` key and no key outside `required`
        and `optional`. Returns whether it is an object with all required keys, so the caller may
        index them."""
        # Not an object: nothing else can be checked.
        if not isinstance(obj, dict):
            self.err(where, f"expected an object, got {type(obj).__name__}")
            return False
        # Report each missing required key, then each key that is not allowed.
        for k in required:
            if k not in obj:
                self.err(where, f"missing key '{k}'")
        # Every key outside the two lists is a typo or a key of a newer schema.
        for k in obj:
            if k not in required and k not in optional:
                self.err(where, f"unknown key '{k}' (allowed: {', '.join((*required, *optional))})")
        # Callers can only index required fields after this structural check succeeds.
        return all(k in obj for k in required)

    def target(self, name, where, tnames) -> bool:
        """Check references before hashing them: hand-edited JSON can contain any value."""
        # The name must be one of the known names.
        if not isinstance(name, str) or name not in tnames:
            self.err(where, f"unknown target {name!r}")
            return False
        return True

    def number(self, x, where, positive=False) -> bool:
        """Check that `x` is a finite number (a boolean is not one), above zero when `positive`.
        Returns whether it is."""
        # JSON true/false load as Python booleans, which are ints: refuse them explicitly, and
        # refuse NaN and infinity.
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            self.err(where, f"expected a finite number, got {x!r}")
            return False
        # Some numbers (sizes, widths) must be above zero.
        if positive and x <= 0:
            self.err(where, f"must be > 0, got {x!r}")
            return False
        return True

    def numbers(self, xs, where, n, positive_from=None) -> bool:
        """Check that `xs` is a list of exactly `n` finite numbers; with `positive_from`, the items
        from that index on must be above zero (the width and height of a rect [x, y, w, h]). Returns
        whether all are valid.
        """
        # Wrong shape: one problem for the whole list.
        if not isinstance(xs, list) or len(xs) != n:
            self.err(where, f"expected a list of {n} numbers, got {xs!r}")
            return False
        # Check every item, so each bad one is reported, and say whether all were valid.
        ok = True
        for i, x in enumerate(xs):
            ok &= self.number(
                x, f"{where}[{i}]", positive=positive_from is not None and i >= positive_from
            )
        return ok

    def ident(self, s, where) -> bool:
        """Check that `s` is a non-empty name of letters, digits, '_', '-' and '.', the characters a
        target, group, grid or owned item may be named with. Returns whether it is."""
        # Names end up in JSON paths, gids and generated code: keep them to plain characters.
        if not isinstance(s, str) or not s or not all(c.isalnum() or c in "_-." for c in s):
            self.err(where, f"expected a name of letters, digits, '_', '-', '.', got {s!r}")
            return False
        return True

    def style(self, st, where) -> None:
        """Check one text style: size above zero, a known weight and font style, a colour (never
        'none' for text), a rotation in degrees from -360 to 360, and a non-empty list of font
        names."""
        # Only style keys are allowed; then each given key is checked.
        if not self.keys(st, where, optional=STYLE_KEYS):
            return
        if "size" in st:
            self.number(st["size"], f"{where}.size", positive=True)
        # Weight and font style from the short lists matplotlib understands the same everywhere.
        if "weight" in st and st["weight"] not in WEIGHTS:
            self.err(
                f"{where}.weight",
                f"expected {' or '.join(map(repr, WEIGHTS))}, got {st['weight']!r}",
            )
        if "style" in st and st["style"] not in FONT_STYLES:
            self.err(
                f"{where}.style",
                f"expected {' or '.join(map(repr, FONT_STYLES))}, got {st['style']!r}",
            )
        # A text must stay visible: 'none' is refused; any other value must be a colour.
        if "color" in st:
            # A text colour of 'none' would hide the text: refused.
            if st["color"] == "none":
                self.err(f"{where}.color", "a text colour cannot be 'none'")
            else:
                self.color(st["color"], f"{where}.color")
        # Rotation in degrees, at most one full turn either way; the font family is a non-empty list
        # of names.
        if (
            "rotation" in st
            and self.number(st["rotation"], f"{where}.rotation")
            and not -360 <= st["rotation"] <= 360
        ):
            self.err(
                f"{where}.rotation", f"expected degrees from -360 to 360, got {st['rotation']!r}"
            )
        # A family is a non-empty list of font names.
        if "family" in st and not (
            isinstance(st["family"], list)
            and st["family"]
            and all(isinstance(f, str) and f for f in st["family"])
        ):
            self.err(
                f"{where}.family", f"expected a non-empty list of font names, got {st['family']!r}"
            )

    def cell_place(self, place, cells, w) -> None:
        """Where each panel sits in its cell: [fx, fy], fractions of the cell's free room (0
        left/top, 1 right/bottom)."""
        # Not an object: nothing else can be checked.
        if not isinstance(place, dict):
            self.err(f"{w}.place", "expected an object of item name -> [fx, fy]")
            return
        # Each entry: an item in a cell of this grid, and two fractions from 0 to 1.
        for item, f in place.items():
            pw = f"{w}.place.{item}"
            # A place only for an item that sits in this grid, as two fractions from 0 to 1.
            if item not in cells:
                self.err(pw, f"{item!r} is not in a cell of this grid")
            # Two numbers, each a fraction of the cell's free room.
            elif not (isinstance(f, list) and len(f) == 2):
                self.err(pw, f"expected [fx, fy], got {f!r}")
            elif all([self.number(v, pw) for v in f]) and not all(0 <= v <= 1 for v in f):
                self.err(pw, f"fractions must be between 0 and 1, got {f!r}")

    def roles(self, roles, where) -> None:
        """A map role -> style (layout documents and style presets share it)."""
        # Only known roles, each with a valid style.
        if self.keys(roles, where, optional=ROLES):
            for r, st in roles.items():
                self.style(st, f"{where}.{r}")

    # --- document -------------------------------------------------------------------------------------------------
    def document(self, doc) -> None:
        """Check a whole layout document: its top-level keys and schema version, then each section
        in turn. A document that is not an object, or lacks a required key, stops here."""
        if not self.keys(doc, "$", required=LAYOUT_REQUIRED, optional=LAYOUT_OPTIONAL):
            return
        # Only schema version 1 exists.
        if doc.get("panelist") != SCHEMA_VERSION:
            self.err(
                "$.panelist",
                f"schema version must be {SCHEMA_VERSION}, got {doc.get('panelist')!r}",
            )
        # The page, the adapter and the layout engine.
        self.page_source_engine(doc)
        # Targets: keep the entries that are objects for later checks, then check each name, type
        # and role. Any key is allowed in `targets` itself, since the keys are the target names.
        targets = doc.get("targets", {})
        self.target_entries(targets)
        # The target names and types every later section is checked against.
        tnames = set(targets) if isinstance(targets, dict) else set()
        types = (
            {n: t.get("type") for n, t in targets.items() if isinstance(t, dict)}
            if isinstance(targets, dict)
            else {}
        )
        # Then each section of the document, in turn.
        self.place(doc.get("place", []), tnames, types)
        self.offsets(doc.get("offsets", {}), tnames)
        # Groups before grids: grids may hold groups.
        groups = doc.get("groups", {})
        self.groups(groups, tnames)
        self.grids(doc.get("grids", {}), tnames, set(groups) if isinstance(groups, dict) else set())
        # Text styles, then per-object overrides.
        self.styles(doc.get("styles", {}), tnames, types)
        self.overrides(doc.get("overrides", []), tnames, types)
        self.views(doc.get("views", {}), tnames, types)
        self.ticks(doc.get("ticks", {}), tnames, types)
        self.hidden(doc.get("hidden", []), tnames)
        self.content(doc.get("content", {}), tnames, types)
        # Where the script's own figure sits.
        if "frame" in doc:
            self.frame_spec(doc["frame"])
        followable = (
            set(groups) if isinstance(groups, dict) else set()
        )  # panels: what the editor makes things follow
        # Owned texts first, so shapes can be checked against the ids they use.
        ids = self.texts(doc.get("texts", []), tnames, types, followable)
        self.shapes(doc.get("shapes", []), followable, ids)
        # Then the sections that name targets or owned items one by one.
        self.zorder(doc.get("zorder", {}), tnames, doc)
        self.legends(doc.get("legends", {}), tnames, types)
        self.series(doc.get("series", {}), tnames, types)
        # The preset the layout follows, by its id.
        if "preset" in doc:
            self.preset_id(doc["preset"])
        if "look" in doc:
            self.look(doc["look"], types, set(groups) if isinstance(groups, dict) else set())

    def page_source_engine(self, doc) -> None:
        """Check the page size, the source the figure is drawn by and the layout engine."""
        # Both page sides, each within the sizes matplotlib and the canvas can hold.
        if "page" in doc and self.keys(doc["page"], "$.page", required=("width_mm", "height_mm")):
            for side in ("width_mm", "height_mm"):
                v = doc["page"][side]
                if (
                    self.number(v, f"$.page.{side}", positive=True)
                    and not MIN_PAGE_MM <= v <= MAX_PAGE_MM
                ):
                    self.err(
                        f"$.page.{side}",
                        f"a page side is {MIN_PAGE_MM:g} to {MAX_PAGE_MM:g} mm, got {v!r}",
                    )
        # What draws the figure: an adapter, or a plain script and which of its figures.
        if "source" in doc and self.keys(
            doc["source"], "$.source", optional=("adapter", "script", "figure", "comment")
        ):
            self.source(doc["source"])
        # The layout engine: 'none' (the default) or 'keep'.
        if doc.get("layout_engine", "none") not in LAYOUT_ENGINES:
            self.err(
                "$.layout_engine", f"expected one of {LAYOUT_ENGINES}, got {doc['layout_engine']!r}"
            )

    def source(self, source: dict) -> None:
        """Check the source: exactly one .py file, and a figure's name only for a plain script (an
        adapter returns one figure)."""
        given = [k for k in ("adapter", "script") if k in source]
        if not given:
            self.err("$.source", "missing key 'adapter' (a file with build()) or 'script'")
        elif len(given) > 1:
            self.err("$.source", "'adapter' and 'script' are both given: the figure has one source")
        for k in given:
            if not isinstance(source[k], str) or not source[k].endswith(".py"):
                self.err(f"$.source.{k}", "expected a path to a .py file, relative to the layout")
        # The figure is one plain word, as in the layout's file name.
        if "figure" in source:
            if "script" not in source:
                self.err("$.source.figure", "only a 'script' draws several figures to choose from")
            elif self.ident(source["figure"], "$.source.figure") and "." in source["figure"]:
                self.err("$.source.figure", "a figure's name has no dots")

    def target_entries(self, targets) -> None:
        """Keep the target entries that are objects for later checks, then check each name, type
        and role. Any key is allowed in `targets` itself, since the keys are the target names."""
        self.target_specs = (
            {k: v for k, v in targets.items() if isinstance(v, dict)}
            if isinstance(targets, dict)
            else {}
        )
        if self.keys(
            targets, "$.targets", optional=tuple(targets) if isinstance(targets, dict) else ()
        ):
            # Each target: a plain name, a known type, and a known role when it has one.
            for name, t in targets.items():
                w = f"$.targets.{name}"
                # A plain name and a type are required; the role, when given, must be known.
                if self.ident(name, w) and self.keys(
                    t, w, required=("type",), optional=("role", "comment")
                ):
                    if t["type"] not in TARGET_TYPES:
                        self.err(f"{w}.type", f"expected one of {TARGET_TYPES}, got {t['type']!r}")
                    if "role" in t and t["role"] not in ROLES:
                        self.err(f"{w}.role", f"expected one of {ROLES}, got {t['role']!r}")

    def frame_spec(self, frame) -> None:
        """Check where the script's own figure sits: an offset in mm and a positive scale per
        axis."""
        # An object with only these keys; then each value.
        if self.keys(frame, "$.frame", optional=("offset_mm", "scale")):
            if "offset_mm" in frame:
                self.numbers(frame["offset_mm"], "$.frame.offset_mm", 2)
            if (
                "scale" in frame
                and self.numbers(frame["scale"], "$.frame.scale", 2)
                and not all(v > 0 for v in frame["scale"])
            ):
                self.err("$.frame.scale", "must be > 0")

    def preset_id(self, preset) -> None:
        """Check the id of the preset the layout follows."""
        # A preset id is a file name: letters, digits, '-' and '_'.
        if not (isinstance(preset, str) and re.fullmatch(r"[A-Za-z0-9_-]+", preset)):
            self.err(
                "$.preset",
                f"expected a preset id (letters, digits, - and _), got {preset!r}",
            )

    def legends(self, legends, tnames, types) -> None:
        """A legend's columns, frame, title and corner."""
        # Not an object: nothing else can be checked.
        if not isinstance(legends, dict):
            self.err("$.legends", "expected an object of Legend name -> settings")
            return
        # Each entry must be a Legend target with known settings.
        for name, spec in legends.items():
            w = f"$.legends.{name}"
            # An unknown name, or a target of another type, cannot hold legend settings.
            if not self.target(name, w, tnames):
                continue
            if types.get(name) != "Legend":
                self.err(w, "only a Legend has legend settings")
                continue
            if not self.keys(spec, w, optional=("ncols", "frame", "title", "loc", "comment")):
                continue
            # Columns: a whole number from 1 to 10; frame true/false; title text; a corner
            # matplotlib knows.
            n = spec.get("ncols")
            if "ncols" in spec and not (
                isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 10
            ):
                self.err(f"{w}.ncols", f"expected a whole number from 1 to 10, got {n!r}")
            if "frame" in spec and not isinstance(spec["frame"], bool):
                self.err(f"{w}.frame", f"expected true or false, got {spec['frame']!r}")
            if "title" in spec and not isinstance(spec["title"], str):
                self.err(f"{w}.title", f"expected text, got {spec['title']!r}")
            if "loc" in spec and spec["loc"] not in LEGEND_LOCS:
                self.err(f"{w}.loc", f"expected one of {LEGEND_LOCS}, got {spec['loc']!r}")

    def series(self, series, tnames, types) -> None:
        """A plot's lines one by one, by label or "#<n>"."""
        # Not an object: nothing else can be checked.
        if not isinstance(series, dict):
            self.err("$.series", "expected an object of Axes name -> {series key: style}")
            return
        # Each entry must be an Axes target holding an object of lines.
        for name, per in series.items():
            w = f"$.series.{name}"
            # An unknown name, or a target that is not an Axes, has no lines.
            if not self.target(name, w, tnames):
                continue
            if types.get(name) != "Axes":
                self.err(w, "only an Axes has series")
                continue
            if not isinstance(per, dict):
                self.err(w, "expected an object of series key -> style")
                continue
            # Each line: known keys, a colour, a known line style and marker, and widths and sizes
            # of zero or more.
            for key, st in per.items():
                # Only line settings are allowed; a colour other than 'none' must be a colour.
                ws = f"{w}.{key}"
                if not self.keys(st, ws, optional=SERIES_KEYS):
                    continue
                if "color" in st and st["color"] != "none":
                    self.color(st["color"], f"{ws}.color")
                if "linestyle" in st and st["linestyle"] not in LINESTYLES:
                    self.err(
                        f"{ws}.linestyle",
                        f"expected one of {tuple(LINESTYLES)}, got {st['linestyle']!r}",
                    )
                if "marker" in st and st["marker"] not in MARKERS:
                    self.err(f"{ws}.marker", f"expected one of {MARKERS}, got {st['marker']!r}")
                for k in ("linewidth_pt", "markersize_pt"):
                    if k in st and self.number(st[k], f"{ws}.{k}") and st[k] < 0:
                        self.err(f"{ws}.{k}", f"must be >= 0, got {st[k]!r}")

    def zorder(self, zorder, tnames, doc) -> None:
        """What is drawn in front: a number per target or per shape or text the layout owns (higher
        is in front)."""
        # Not an object: nothing else can be checked.
        if not isinstance(zorder, dict):
            self.err("$.zorder", "expected an object of name -> number")
            return
        # Each name must be a target or an owned item, never both (it would be ambiguous), and its
        # value a number.
        owned = {
            o.get("id") for k in ("texts", "shapes") for o in doc.get(k, []) if isinstance(o, dict)
        }
        for name, z in zorder.items():
            w = f"$.zorder.{name}"
            if name in tnames and name in owned:
                self.err(
                    w, f"{name!r} is both a target and a shape or text the layout owns; rename one"
                )
            elif name not in tnames and name not in owned:
                self.err(w, f"expected a target or a shape or text the layout owns, got {name!r}")
            else:
                self.number(z, w)

    def look(self, look, types, gnames) -> None:
        """The figure's look: one spec for every plot, and specs for panels (a group or an Axes)
        that override it."""
        if not self.keys(look, "$.look", optional=("figure", "panels", "comment")):
            return
        # The figure's spec, then each panel's: a panel is a group or an Axes.
        if "figure" in look:
            self.look_spec(look["figure"], "$.look.figure")
        panels = look.get("panels", {})
        # Panels must be an object; each name a group or an Axes, with a valid spec.
        if not isinstance(panels, dict):
            self.err("$.look.panels", "expected an object of group or Axes name -> look")
            return
        # Each panel is a group or an Axes target, with a valid look spec.
        for name, spec in panels.items():
            w = f"$.look.panels.{name}"
            if name in gnames or types.get(name) == "Axes":
                self.look_spec(spec, w)
            else:
                self.err(w, f"expected a group or an Axes, got {name!r}")

    def look_spec(self, spec, where) -> None:
        """Check one look spec: widths in points (line width above zero, the others zero or more),
        spines and show as true/false per side or element, the tick direction, the bar edge colour,
        and a palette (at least one colour) or colour map (at least two stops), whose colours cannot
        be 'none'."""
        if not self.keys(spec, where, optional=LOOK_KEYS):
            return
        for k in LOOK_WIDTHS:
            # A zero line width would hide every line: it must be above zero; other widths may be
            # zero.
            if (
                k in spec
                and self.number(spec[k], f"{where}.{k}", positive=k == "line_width_pt")
                and spec[k] < 0
            ):
                self.err(f"{where}.{k}", f"must be >= 0, got {spec[k]!r}")
        for k, allowed in (("spines", SPINES), ("show", SHOWABLE)):
            # Known sides or elements only, each true or false.
            if k in spec and self.keys(spec[k], f"{where}.{k}", optional=allowed):
                for side, v in spec[k].items():
                    if not isinstance(v, bool):
                        self.err(f"{where}.{k}.{side}", f"expected true or false, got {v!r}")
        if "tick_direction" in spec and spec["tick_direction"] not in TICK_DIRECTIONS:
            self.err(
                f"{where}.tick_direction",
                f"expected one of {TICK_DIRECTIONS}, got {spec['tick_direction']!r}",
            )
        if "bar_edge_color" in spec:
            self.color(spec["bar_edge_color"], f"{where}.bar_edge_color")
        for key, least in (("palette", 1), ("colormap", 2)):  # a colour map: its stops, low to high
            if key in spec and self.keys(spec[key], f"{where}.{key}", required=("name", "colors")):
                # A named list of colours; a colour map needs at least two stops to make a gradient.
                p = spec[key]
                if not isinstance(p["name"], str) or not p["name"]:
                    self.err(f"{where}.{key}.name", f"expected a name, got {p['name']!r}")
                if not isinstance(p["colors"], list) or len(p["colors"]) < least:
                    self.err(
                        f"{where}.{key}.colors",
                        f"expected a list of at least {least} colour{'s' if least > 1 else ''}",
                    )
                else:
                    for i, c in enumerate(p["colors"]):
                        if c == "none":
                            self.err(
                                f"{where}.{key}.colors[{i}]", f"a {key} colour cannot be 'none'"
                            )
                        else:
                            self.color(c, f"{where}.{key}.colors[{i}]")

    def ticks(self, ticks, tnames, types) -> None:
        """Ticks per plot axis: where (one of at, step, max_n), the number format, labels per side,
        minor ticks."""
        # Not an object: nothing else can be checked.
        if not isinstance(ticks, dict):
            self.err("$.ticks", "expected an object of Axes name -> {x, y}")
            return
        # Each entry must be an Axes target with settings for x, y or z.
        for name, both in ticks.items():
            w = f"$.ticks.{name}"
            # An unknown name, or a target that is not an Axes, has no ticks.
            if not self.target(name, w, tnames):
                continue
            if types.get(name) != "Axes":
                self.err(w, "only an Axes has ticks")
                continue
            if not self.keys(both, w, optional=("x", "y", "z", "comment")):
                continue
            for axis in ("x", "y", "z"):
                if axis in both:
                    self.tick_spec(both[axis], f"{w}.{axis}", TICK_SIDES[axis])

    def tick_spec(self, spec, w, sides) -> None:
        """Check one plot axis's tick settings. `sides` are the label sides this axis has; an axis
        without any (a 3D plot's z axis) may not set labels."""
        if not self.keys(
            spec, w, optional=TICK_KEYS if sides else tuple(k for k in TICK_KEYS if k != "labels")
        ):
            return
        # One way of placing ticks only: values, a step, or a maximum count.
        if sum(k in spec for k in TICK_WHERE) > 1:
            self.err(w, f"at most one of {', '.join(TICK_WHERE)}")
        # Tick values: a non-empty list of finite numbers.
        if "at" in spec and not (
            isinstance(spec["at"], list)
            and spec["at"]
            and all(
                isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
                for v in spec["at"]
            )
        ):
            self.err(f"{w}.at", f"expected a non-empty list of numbers, got {spec['at']!r}")
        # A step above zero, or a maximum count from 2 to 50 (fewer would show no scale).
        if "step" in spec:
            self.number(spec["step"], f"{w}.step", positive=True)
        if "max_n" in spec and not (
            isinstance(spec["max_n"], int)
            and not isinstance(spec["max_n"], bool)
            and 2 <= spec["max_n"] <= 50
        ):
            self.err(f"{w}.max_n", f"expected a whole number from 2 to 50, got {spec['max_n']!r}")
        # The label format and decimals, the labels' rotation, the scale, and minor ticks on or off.
        if "format" in spec and spec["format"] not in TICK_FORMATS:
            self.err(f"{w}.format", f"expected one of {TICK_FORMATS}, got {spec['format']!r}")
        if "decimals" in spec and not (
            isinstance(spec["decimals"], int)
            and not isinstance(spec["decimals"], bool)
            and 0 <= spec["decimals"] <= 6
        ):
            self.err(
                f"{w}.decimals", f"expected a whole number from 0 to 6, got {spec['decimals']!r}"
            )
        # The tick labels' rotation, in degrees from -360 to 360.
        if (
            "rotation" in spec
            and self.number(spec["rotation"], f"{w}.rotation")
            and not -360 <= spec["rotation"] <= 360
        ):
            self.err(
                f"{w}.rotation", f"expected degrees from -360 to 360, got {spec['rotation']!r}"
            )
        if "scale" in spec and spec["scale"] not in AXIS_SCALES:
            self.err(f"{w}.scale", f"expected one of {AXIS_SCALES}, got {spec['scale']!r}")
        if "minor" in spec and not isinstance(spec["minor"], bool):
            self.err(f"{w}.minor", f"expected true or false, got {spec['minor']!r}")
        # Labels per side: true or false for each side this axis has.
        if "labels" in spec and self.keys(spec["labels"], f"{w}.labels", optional=sides):
            for side, v in spec["labels"].items():
                if not isinstance(v, bool):
                    self.err(f"{w}.labels.{side}", f"expected true or false, got {v!r}")

    def views(self, views, tnames, types) -> None:
        """A plot's view: its x and y limits (a crop), in data units."""
        # Not an object: nothing else can be checked.
        if not isinstance(views, dict):
            self.err("$.views", "expected an object of Axes name -> {xlim, ylim}")
            return
        # Each entry must be an Axes target.
        for name, v in views.items():
            w = f"$.views.{name}"
            # An unknown name, or a target that is not an Axes, has no view.
            if not self.target(name, w, tnames):
                continue
            if types.get(name) != "Axes":
                self.err(w, "only an Axes has a view")
                continue
            if "typed" in v and not isinstance(v["typed"], bool):
                self.err(f"{w}.typed", f"expected true or false, got {v['typed']!r}")
            # Each limit is two different numbers (equal limits would make an empty view).
            if self.keys(v, w, optional=("xlim", "ylim", "typed", "comment")):
                for k in ("xlim", "ylim"):
                    if k in v and self.numbers(v[k], f"{w}.{k}", 2) and v[k][0] == v[k][1]:
                        self.err(f"{w}.{k}", f"expected two different values, got {v[k]!r}")

    def hidden(self, hidden, tnames) -> None:
        """Targets the layout hides (the editor's Delete): each a target, once."""
        # Not a list: nothing else can be checked.
        if not isinstance(hidden, list):
            self.err("$.hidden", "expected a list of target names")
            return
        # Each a known target, listed once.
        for i, name in enumerate(hidden):
            if self.target(name, f"$.hidden[{i}]", tnames) and hidden.index(name) != i:
                self.err(f"$.hidden[{i}]", f"{name!r} is listed twice")

    def content(self, content, tnames, types) -> None:
        """Text the layout writes over the script's: a Text target's string, or an Axes' title and
        axis labels."""
        # Not an object: nothing else can be checked.
        if not isinstance(content, dict):
            self.err("$.content", "expected an object of target name -> text")
            return
        # Each key is a figure text's kind or a target.
        for name, v in content.items():
            w = f"$.content.{name}"
            # A figure text no target names: its key must name a kind the runtime can find, and its
            # content is a string.
            if isinstance(name, str) and name.startswith(
                "fig:"
            ):  # a figure text by its kind (runtime _figure_texts)
                if not FIGURE_TEXT_KEY.fullmatch(name):
                    self.err(
                        w,
                        "expected fig:suptitle, fig:supxlabel, fig:supylabel, fig:sub<i>:<one of those> or fig:text<i>",
                    )
                elif not isinstance(v, str):
                    self.err(w, "a figure text's content is a string")
                continue
            # Otherwise the key is a target: a Text takes a string, an Axes its title and labels.
            if not self.target(name, w, tnames):
                continue
            # A Text target takes a string; an Axes takes an object of its title and axis labels.
            if types.get(name) == "Text":
                if not isinstance(v, str):
                    self.err(w, "a Text target's content is a string")
            # An Axes takes an object of its title and axis labels, each a string.
            elif types.get(name) == "Axes":
                if self.keys(v, w, optional=AXES_TEXTS):
                    for k, s in v.items():
                        if not isinstance(s, str):
                            self.err(f"{w}.{k}", "expected a string")
            else:
                self.err(w, "only a Text or an Axes has content")

    def color(self, c, where) -> None:
        """Check that `c` is 'none' or a colour written '#rrggbb' or '#rrggbbaa'."""
        if not (
            c == "none"
            or (
                isinstance(c, str)
                and len(c) in (7, 9)
                and c[0] == "#"
                and all(ch in "0123456789abcdefABCDEF" for ch in c[1:])
            )
        ):
            self.err(where, f"expected a colour '#rrggbb' (or '#rrggbbaa', or 'none'), got {c!r}")

    def follow(self, name, where, followable) -> None:
        """Check that `name` is a group an owned item can follow."""
        if not isinstance(name, str) or name not in followable:
            self.err(where, f"expected a group to follow, got {name!r}")

    def shapes(self, shapes, followable, ids) -> None:
        """Shapes the layout owns: lines and arrows between two points, boxes and ellipses in a rect
        (page mm)."""
        # Not a list: nothing else can be checked.
        if not isinstance(shapes, list):
            self.err("$.shapes", "expected a list")
            return
        # Each shape: a known kind with its geometry, a unique id, and a valid style.
        for i, s in enumerate(shapes):
            self.shape(s, f"$.shapes[{i}]", followable, ids)

    def shape(self, s, w, followable, ids) -> None:
        """Check one shape at `w`: a known kind with its geometry, a unique id (added to `ids`), and
        a valid style."""
        # The keys a shape needs depend on its kind: two points, a rect, or an inset's two plots; an
        # inset may give a region, the others may follow a group.
        kind = s.get("kind") if isinstance(s, dict) else None
        geom = (
            ("points_mm",)
            if kind in ("line", "arrow")
            else (
                ("rect_mm",)
                if kind in ("rect", "ellipse")
                else ("inset", "parent") if kind == "inset" else ()
            )
        )
        extra = ("region",) if kind == "inset" else ("follow",)
        if not self.keys(
            s, w, required=("id", "kind", *geom), optional=("style", *extra, "comment")
        ):
            return
        # An inset joins two different Axes, and its region, when given, has a width and a height.
        if kind == "inset":
            self.inset_shape(s, w)
        # An unknown kind: its geometry cannot be checked.
        if kind not in SHAPE_KINDS:
            self.err(f"{w}.kind", f"expected one of {SHAPE_KINDS}, got {kind!r}")
            return
        # Ids are unique across shapes and texts.
        if self.ident(s["id"], f"{w}.id"):
            if s["id"] in ids:
                self.err(f"{w}.id", f"duplicate id {s['id']!r} (shapes and texts share ids)")
            ids.add(s["id"])
        # Geometry: two points, or a rect with a positive width and height; a group to follow.
        self.shape_geometry(s, w, followable)
        # The stroke: colours, a positive width, a known dash; heads only on arrows, a fill only on
        # boxes and ellipses.
        self.shape_style(s.get("style", {}), w, kind)

    def inset_shape(self, s, w) -> None:
        """Check an inset shape: it joins two different Axes, and its region, when given, has a
        width and a height."""
        # Both plots must be Axes targets, and two different ones.
        for k in ("inset", "parent"):
            if (
                self.target(s[k], f"{w}.{k}", self.target_specs)
                and self.target_specs[s[k]].get("type") != "Axes"
            ):
                self.err(f"{w}.{k}", "expected an Axes")
        if s["inset"] == s["parent"]:
            self.err(w, "an inset and its parent are two different plots")
        # A region given must not be flat in either direction.
        if (
            "region" in s
            and self.numbers(s["region"], f"{w}.region", 4)
            and (s["region"][0] == s["region"][2] or s["region"][1] == s["region"][3])
        ):
            self.err(f"{w}.region", "expected [x0, y0, x1, y1] with x0 != x1 and y0 != y1")

    def shape_geometry(self, s, w, followable) -> None:
        """Check a shape's geometry: two points, or a rect with a positive width and height; and
        the group it follows."""
        if "points_mm" in s:
            pts = s["points_mm"]
            # A line or arrow: exactly two points, each [x, y] in mm.
            if not (isinstance(pts, list) and len(pts) == 2):
                self.err(f"{w}.points_mm", "expected two points [[x, y], [x, y]]")
            else:
                for j, pt in enumerate(pts):
                    self.numbers(pt, f"{w}.points_mm[{j}]", 2)
        # A box or ellipse: [x, y, w, h] with a positive size.
        if "rect_mm" in s:
            self.numbers(s["rect_mm"], f"{w}.rect_mm", 4, positive_from=2)
        # The group it follows must be one the editor can follow.
        if "follow" in s:
            self.follow(s["follow"], f"{w}.follow", followable)

    def shape_style(self, st, w, kind) -> None:
        """Check a shape's stroke: colours, a positive width, a known dash; heads only on arrows, a
        fill only on boxes and ellipses."""
        if self.keys(st, f"{w}.style", optional=("color", "fill", "width_pt", "dash", "heads")):
            # Stroke and fill colours.
            for k in ("color", "fill"):
                if k in st:
                    self.color(st[k], f"{w}.style.{k}")
            # A positive width and a known dash.
            if "width_pt" in st:
                self.number(st["width_pt"], f"{w}.style.width_pt", positive=True)
            if "dash" in st and st["dash"] not in DASHES:
                self.err(f"{w}.style.dash", f"expected one of {DASHES}, got {st['dash']!r}")
            # Arrow heads, only on arrows, from the known ends.
            if "heads" in st:
                if kind != "arrow":
                    self.err(f"{w}.style.heads", "only arrows have heads")
                elif st["heads"] not in HEADS:
                    self.err(f"{w}.style.heads", f"expected one of {HEADS}, got {st['heads']!r}")
            # A fill only on what has an inside.
            if "fill" in st and kind in ("line", "arrow"):
                self.err(f"{w}.style.fill", "only boxes and ellipses are filled")

    def place(self, place, tnames, types) -> None:
        """Check `place`: a list of {target, rect_mm}, each target an Axes placed at most once, its
        rect with a positive width and height."""
        # Not a list: nothing else can be checked.
        if not isinstance(place, list):
            self.err("$.place", "expected a list")
            return
        # Each entry: a known Axes target, placed once, at a rect with a positive width and height.
        seen = set()
        # Each entry: a target and a rect.
        for i, p in enumerate(place):
            w = f"$.place[{i}]"
            if not self.keys(p, w, required=("target", "rect_mm"), optional=("comment",)):
                continue
            # Only an Axes has a rect; a target placed twice would be ambiguous.
            t = p["target"]
            if not self.target(t, f"{w}.target", tnames):
                continue
            if types.get(t) != "Axes":
                self.err(
                    f"{w}.target", f"only Axes can be placed by rect_mm, {t!r} is {types.get(t)}"
                )
            if t in seen:
                self.err(f"{w}.target", f"{t!r} placed twice")
            seen.add(t)
            self.numbers(p["rect_mm"], f"{w}.rect_mm", 4, positive_from=2)

    def offsets(self, offsets, tnames) -> None:
        """Check `offsets`: each key a known target, each value [dx, dy] in mm."""
        # Not an object: nothing else can be checked.
        if not isinstance(offsets, dict):
            self.err("$.offsets", "expected an object of target name -> [dx_mm, dy_mm]")
            return
        # Each key a known target, each value two numbers.
        for t, v in offsets.items():
            if t not in tnames:
                self.err(f"$.offsets.{t}", f"unknown target {t!r}")
            self.numbers(v, f"$.offsets.{t}", 2)

    def groups(self, groups, tnames) -> None:
        """Check `groups`: each group's name, members (known targets or groups, each in one group
        only), translation and plot-level mark, then that no group ends up inside itself. Fills
        `owners` for later checks.
        """
        # Not an object: nothing else can be checked.
        if not isinstance(groups, dict):
            self.err("$.groups", "expected an object")
            return
        # Member -> its group, filled here and kept for the grid checks.
        owner = self.owners
        # Each group: a plain name, members, and at most a translation and the plot-level mark.
        for g, spec in groups.items():
            w = f"$.groups.{g}"
            if not (
                self.ident(g, w)
                and self.keys(
                    spec, w, required=("members",), optional=("translate_mm", "plots", "comment")
                )
            ):
                continue
            # The plot-level mark can only be false; a group cannot share a target's name.
            if "plots" in spec and spec["plots"] is not False:
                self.err(f"{w}.plots", "expected false (the panel has no plot level) or no key")
            if g in tnames:
                self.err(w, f"group name {g!r} is also a target name")
            # A group needs at least one member.
            m = spec["members"]
            if not isinstance(m, list) or not m:
                self.err(f"{w}.members", "expected a non-empty list of target or group names")
                continue
            # Each member is known, not the group itself, and not already in another group.
            for j, t in enumerate(m):  # a member is a target or another group (nested groups)
                if not isinstance(t, str) or (t not in tnames and t not in groups):
                    self.err(f"{w}.members[{j}]", f"unknown target or group {t!r}")
                elif t == g:
                    self.err(f"{w}.members[{j}]", f"group {g!r} cannot contain itself")
                elif t in owner:
                    self.err(
                        f"{w}.members[{j}]", f"{t!r} is already a member of group {owner[t]!r}"
                    )
                else:
                    owner[t] = g
            if "translate_mm" in spec:
                self.numbers(spec["translate_mm"], f"{w}.translate_mm", 2)
        for g in groups:  # a group may not end up inside itself through others
            seen, cur = {g}, owner.get(g)
            while cur is not None and cur not in seen:
                seen.add(cur)
                cur = owner.get(cur)
            # Back at the start: the groups contain each other.
            if cur == g:
                self.err(f"$.groups.{g}", "groups contain each other in a cycle")

    def grids(self, grids, tnames, gnames) -> None:
        """Layout grids (editor data; the canvas fits items into cells and stores their places as
        usual).

        A grid's box comes from exactly one parent: `rect_mm` (on the page), `anchor` (an edge of
        another grid, following it), or `in` (one cell of another grid, a nested split). Rows and
        columns are weights; `cells` puts targets or groups in cells [row, col, rowspan, colspan];
        `place` says where each sits in its cell, [fx, fy] fractions of the free room (missing:
        centred).
        """
        if not isinstance(grids, dict):
            self.err("$.grids", "expected an object of grid name -> grid")
            return
        placed: dict[str, str] = {}  # item -> the grid that holds it (an item is in one grid)
        parent: dict[str, str] = {}  # grid -> the grid it is anchored to or nested in
        nested: dict[str, list[int]] = {}  # grid -> the [row, col] of its parent it splits
        occupied: dict[str, dict[tuple[int, int], str]] = (
            {}
        )  # grid -> {cell: the item or nested grid in it}
        # First each grid by itself: its name, tracks, position and cells.
        for g, spec in grids.items():
            w = f"$.grids.{g}"
            # A grid with a bad name or missing rows/cols cannot be checked further.
            if not (
                self.ident(g, w)
                and self.keys(
                    spec,
                    w,
                    required=("rows", "cols"),
                    optional=("rect_mm", "anchor", "in", "gap_mm", "cells", "place", "comment"),
                )
            ):
                continue
            # Grids share the canvas's namespace with targets and groups: a click must mean one
            # thing.
            if g in tnames or g in gnames:
                self.err(w, f"grid name {g!r} is also a target or group name")
            dims = self._grid_tracks(spec, w)
            self._grid_position(g, spec, w, parent, nested)
            cells = spec.get("cells", {})
            if not isinstance(cells, dict):
                self.err(
                    f"{w}.cells", "expected an object of item name -> [row, col, rowspan, colspan]"
                )
                continue
            self._grid_cells(g, cells, dims, w, placed, occupied.setdefault(g, {}), tnames, gnames)
            self.cell_place(spec.get("place", {}), cells, w)
        # Then the grids together: every parent exists, nested grids fit their parent's cell, no
        # cycles.
        self._grid_parents(grids, parent, nested, occupied)

    def _grid_tracks(self, spec: dict, w: str) -> list[int]:
        """Check a grid's rows, columns and gaps. Returns [number of rows, number of columns], with
        0 for a list that is not usable (then cells are not checked against it)."""
        dims = []
        for k in ("rows", "cols"):
            ws = spec[k]
            # Each is a list of positive weights, one per row or column, and never empty.
            if not isinstance(ws, list) or not ws:
                self.err(f"{w}.{k}", "expected a non-empty list of weights")
                dims.append(0)
                continue
            dims.append(
                len(ws)
                if all(self.number(x, f"{w}.{k}[{i}]", positive=True) for i, x in enumerate(ws))
                else 0
            )
        # The gaps between columns and between rows: two numbers, none negative.
        if (
            "gap_mm" in spec
            and self.numbers(spec["gap_mm"], f"{w}.gap_mm", 2)
            and min(spec["gap_mm"]) < 0
        ):
            self.err(f"{w}.gap_mm", "gaps must be >= 0")
        return dims

    def _grid_position(
        self, g: str, spec: dict, w: str, parent: dict[str, str], nested: dict[str, list[int]]
    ) -> None:
        """Check the one way a grid is positioned, and note the grid it depends on in `parent` (and
        for a nested grid the cell it splits in `nested`)."""
        sources = [k for k in ("rect_mm", "anchor", "in") if k in spec]
        if len(sources) != 1:
            self.err(
                w,
                "give exactly one of 'rect_mm' (on the page), 'anchor' (edge of a grid) or 'in' (cell of a grid)",
            )
        elif "rect_mm" in spec:
            # On the page: x, y, then a width and a height that must be positive.
            self.numbers(spec["rect_mm"], f"{w}.rect_mm", 4, positive_from=2)
        elif "anchor" in spec:
            # On an edge of another grid: which grid, which side, how large, and the gap between
            # them.
            a = spec["anchor"]
            if self.keys(
                a, f"{w}.anchor", required=("to", "side", "size_mm"), optional=("gap_mm",)
            ):
                if self.ident(a["to"], f"{w}.anchor.to"):
                    parent[g] = a["to"]
                if a["side"] not in GRID_SIDES:
                    self.err(f"{w}.anchor.side", f"expected one of {GRID_SIDES}, got {a['side']!r}")
                self.number(a["size_mm"], f"{w}.anchor.size_mm", positive=True)
                if "gap_mm" in a:
                    self.number(a["gap_mm"], f"{w}.anchor.gap_mm")
        elif self.keys(spec["in"], f"{w}.in", required=("grid", "cell")):
            # Inside one cell of another grid: which grid, and which [row, col] of it.
            if self.ident(spec["in"]["grid"], f"{w}.in.grid"):
                parent[g] = spec["in"]["grid"]
            cell = spec["in"]["cell"]
            if (
                isinstance(cell, list)
                and len(cell) == 2
                and all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in cell)
            ):
                nested[g] = cell
            else:
                self.err(f"{w}.in.cell", "expected [row, col] nonnegative integers")

    def _grid_cells(
        self,
        g: str,
        cells: dict,
        dims: list[int],
        w: str,
        placed: dict[str, str],
        used: dict[tuple[int, int], str],
        tnames,
        gnames,
    ) -> None:
        """Check the items a grid holds: each is a known top-level target or group, sits in one grid
        only, inside the grid, and shares no cell with another. Fills `placed` and `used`."""
        for item, c in cells.items():
            cw = f"{w}.cells.{item}"
            if item not in tnames and item not in gnames:
                self.err(cw, f"unknown target or group {item!r}")
            # Only top-level items occupy cells: a group's member moves with its group.
            if item in self.owners:
                self.err(
                    cw,
                    f"{item!r} belongs to group {self.owners[item]!r}; assign the top-level group",
                )
            if item in placed:
                self.err(cw, f"{item!r} is already in grid {placed[item]!r}")
            placed[item] = g
            # The cell itself: where the item starts and how many rows and columns it spans.
            if not (
                isinstance(c, list)
                and len(c) == 4
                and all(isinstance(x, int) and not isinstance(x, bool) for x in c)
            ):
                self.err(cw, f"expected [row, col, rowspan, colspan] integers, got {c!r}")
                continue
            r, col, rs, cs = c
            # Inside the grid (checked only when the grid's own rows and columns were usable).
            if min(dims) and not (
                0 <= r
                and 0 <= col
                and rs >= 1
                and cs >= 1
                and r + rs <= dims[0]
                and col + cs <= dims[1]
            ):
                self.err(cw, f"cell {c} is outside the {dims[0]} x {dims[1]} grid")
                continue
            # Every cell it covers must be free; the first clash is reported.
            for cell in ((i, j) for i in range(r, r + rs) for j in range(col, col + cs)):
                if cell in used:
                    self.err(cw, f"overlaps {used[cell]!r} in cell {list(cell)}")
                    break
                used[cell] = item

    def _grid_parents(
        self,
        grids: dict,
        parent: dict[str, str],
        nested: dict[str, list[int]],
        occupied: dict[str, dict[tuple[int, int], str]],
    ) -> None:
        """Check how grids depend on each other: the grid one is anchored to or nested in exists, a
        nested grid's cell exists in its parent and is free, and no grid is its own ancestor."""
        for g, p in parent.items():
            if p not in grids:
                self.err(f"$.grids.{g}", f"parent grid {p!r} does not exist")
                continue
            if g in nested:
                # The parent's rows and columns must be usable lists to check the cell against them.
                spec = grids[p]
                if isinstance(spec, dict) and all(
                    isinstance(spec.get(k), list) for k in ("rows", "cols")
                ):
                    r, c = nested[g]
                    if r >= len(spec["rows"]) or c >= len(spec["cols"]):
                        self.err(
                            f"$.grids.{g}.in.cell", f"cell {nested[g]} is outside parent grid {p!r}"
                        )
                    else:
                        # The nested grid takes that cell of its parent: nothing else may be in it.
                        used = occupied.setdefault(p, {})
                        if (r, c) in used:
                            self.err(
                                f"$.grids.{g}.in.cell",
                                f"cell {nested[g]} is occupied by {used[r, c]!r}",
                            )
                        used[r, c] = g
            # Walk up from this grid's parent; coming back to a grid already passed is a cycle.
            seen, cur = {g}, p
            while cur in parent and cur not in seen:
                seen.add(cur)
                cur = parent[cur]
            if cur in seen:
                self.err(f"$.grids.{g}", "grids anchor to each other in a cycle")

    def styles(self, styles, tnames, types) -> None:
        """Check `styles`: the role styles, `all_text` as true/false, and `apply_to` as a list of
        targets; a Text target there needs a role, since role styles reach texts only through their
        role."""
        if not self.keys(styles, "$.styles", optional=("roles", "apply_to", "all_text", "comment")):
            return
        # `all_text` is true or false, and the role styles are valid.
        if "all_text" in styles and not isinstance(styles["all_text"], bool):
            self.err("$.styles.all_text", f"expected true or false, got {styles['all_text']!r}")
        self.roles(styles.get("roles", {}), "$.styles.roles")
        # `apply_to`: a list of known targets; a Text target among them needs a role.
        at = styles.get("apply_to", [])
        if not isinstance(at, list):
            self.err("$.styles.apply_to", "expected a list of target names")
        else:
            # Each name a known target; a Text target needs a role to take a role style.
            for j, t in enumerate(at):
                if not self.target(t, f"$.styles.apply_to[{j}]", tnames):
                    continue
                if types.get(t) == "Text" and "role" not in self.target_specs.get(t, {}):
                    self.err(
                        f"$.styles.apply_to[{j}]",
                        f"Text target {t!r} needs a 'role' to receive a role style",
                    )

    def overrides(self, ovs, tnames, types) -> None:
        """Check `overrides`: each entry names a known target, its style keys are valid, and a role
        is given only for an Axes (where it picks that Axes' texts of the role)."""
        # Not a list: nothing else can be checked.
        if not isinstance(ovs, list):
            self.err("$.overrides", "expected a list")
            return
        # Each entry: a known target, an optional role (Axes only), and style keys.
        for i, o in enumerate(ovs):
            w = f"$.overrides[{i}]"
            if not self.keys(o, w, required=("target",), optional=(*STYLE_KEYS, "role", "comment")):
                continue
            if not self.target(o["target"], f"{w}.target", tnames):
                continue
            # A role picks an Axes' texts of that role; a Text target is styled as a whole.
            if "role" in o:
                if o["role"] not in ROLES:
                    self.err(f"{w}.role", f"expected one of {ROLES}, got {o['role']!r}")
                if types.get(o["target"]) != "Axes":
                    self.err(
                        f"{w}.role",
                        "a role override applies to an Axes' texts of that role; use no role for Text",
                    )
            self.style({k: v for k, v in o.items() if k in STYLE_KEYS}, w)

    def texts(self, texts, tnames, types, followable=frozenset()) -> set:
        """Check the texts the layout owns and return their ids, which shapes must not reuse (shapes
        and texts share one namespace)."""
        # The ids seen, returned for the shape checks.
        ids: set = set()
        if not isinstance(texts, list):
            self.err("$.texts", "expected a list")
            return ids
        # Each text: an id and a string, then its optional settings.
        for i, t in enumerate(texts):
            self.owned_text(t, f"$.texts[{i}]", tnames, types, followable, ids)
        return ids

    def owned_text(self, t, w, tnames, types, followable, ids) -> None:
        """Check one owned text at `w`: an id (unique, added to `ids`) and a string, then its role,
        colour, rotation, alignment, position, box and anchor."""
        # An id and a text are required; anything else is optional.
        if not self.keys(
            t,
            w,
            required=("id", "text"),
            optional=(
                "role",
                "anchor",
                "at_mm",
                "ha",
                "va",
                "box",
                "follow",
                "color",
                "rotation",
                "comment",
            ),
        ):
            return
        # A unique id and a string.
        if self.ident(t["id"], f"{w}.id"):
            if t["id"] in ids:
                self.err(f"{w}.id", f"duplicate text id {t['id']!r}")
            ids.add(t["id"])
        if not isinstance(t["text"], str):
            self.err(f"{w}.text", "expected a string")
        # A known role, a colour, a rotation, and a known alignment.
        if t.get("role", "annotation") not in ROLES:
            self.err(f"{w}.role", f"expected one of {ROLES}, got {t['role']!r}")
        if "color" in t and t["color"] != "none":
            self.color(t["color"], f"{w}.color")
        if "rotation" in t:
            self.number(t["rotation"], f"{w}.rotation")
        for k, ok in (
            ("ha", ("left", "center", "right")),
            ("va", ("top", "center", "bottom", "baseline")),
        ):
            if k in t and t[k] not in ok:
                self.err(f"{w}.{k}", f"expected one of {ok}, got {t[k]!r}")
        # Where it sits and what it follows; then its box and its anchor.
        self.text_position(t, w, followable)
        # A box: fill and edge colours and a padding of zero or more.
        if "box" in t and self.keys(t["box"], f"{w}.box", optional=("fill", "edge", "pad_mm")):
            self.text_box(t["box"], w)
        # An anchor: an Axes target, a point in fractions of its frame, and an optional offset in
        # mm.
        if "anchor" in t:
            self.text_anchor(t["anchor"], w, tnames, types)

    def text_position(self, t, w, followable) -> None:
        """Check that an owned text has exactly one position (anchored to a plot, or fixed on the
        page) and that only a text fixed on the page follows a group."""
        # Exactly one position: anchored to a plot, or fixed on the page.
        if ("anchor" in t) == ("at_mm" in t):
            self.err(
                w,
                "give exactly one of 'anchor' (follows a target) or 'at_mm' (fixed page position)",
            )
        if "at_mm" in t:
            self.numbers(t["at_mm"], f"{w}.at_mm", 2)
        # Following a group only makes sense for a text fixed on the page.
        if "follow" in t:
            if "anchor" in t:
                self.err(
                    f"{w}.follow",
                    "an anchored text already follows its plot; follow is for texts placed with at_mm",
                )
            else:
                self.follow(t["follow"], f"{w}.follow", followable)

    def text_box(self, box, w) -> None:
        """Check an owned text's box: fill and edge colours and a padding of zero or more."""
        # Fill and edge colours.
        for k in ("fill", "edge"):
            if k in box:
                self.color(box[k], f"{w}.box.{k}")
        # A padding of zero or more.
        if "pad_mm" in box and self.number(box["pad_mm"], f"{w}.box.pad_mm") and box["pad_mm"] < 0:
            self.err(f"{w}.box.pad_mm", "must be >= 0")

    def text_anchor(self, a, w, tnames, types) -> None:
        """Check an owned text's anchor: an Axes target, a point in fractions of its frame, and an
        optional offset in mm."""
        if self.keys(a, f"{w}.anchor", required=("target", "point"), optional=("offset_mm",)):
            # The anchor's target must exist and be an Axes (a text anchors to a plot frame).
            if not self.target(a["target"], f"{w}.anchor.target", tnames):
                return
            if types.get(a["target"]) != "Axes":
                self.err(f"{w}.anchor.target", "phase 0 anchors attach to an Axes frame only")
            # The point in the frame, and an offset when given.
            self.numbers(a["point"], f"{w}.anchor.point", 2)
            if "offset_mm" in a:
                self.numbers(a["offset_mm"], f"{w}.anchor.offset_mm", 2)
