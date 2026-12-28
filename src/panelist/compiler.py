"""Compile a validated layout document into a self-contained, plain-matplotlib Python module.

The generated module defines `apply_layout(fig, targets)` and imports only matplotlib. It is the
single code path for both the panelist preview (`panelist.apply`) and the public figure, so the
two cannot diverge. Output is deterministic: the same document always gives the same bytes.
"""

from __future__ import annotations

import hashlib
import json
import re
from functools import partial
from pathlib import Path

from . import __version__
from .document import effective_look, follow_translation, look_chain, total_offset, validate
from .units import PT_PER_MM, mm_to_inches, rect_mm_to_fraction


def document_sha256(doc: dict) -> str:
    """Hash of the document's content, independent of whitespace and key order."""
    # Sorted keys and no spaces: the same content always gives the same text.
    canon = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def _f(x: float) -> str:
    """Deterministic number literal (full precision to 1e-10, no float noise like
    0.30000000000000004)."""
    # Negative zero is written as 0.0, so it cannot change the bytes.
    v = round(float(x), 10)
    return repr(0.0 if v == 0 else v)


def _in_docstring(name: str) -> str:
    """A file's name as it stands inside the module's docstring: read back it is the same text, and
    it cannot end the docstring. A file name may hold quotes and backslashes; written as they are,
    three quotes would close the docstring and make the rest of the name code that runs when the
    module is imported, and a backslash would start an escape. (A preset's note needs none of this:
    its id is letters, digits, - and _, and its file is named after it.)"""
    return name.replace("\\", "\\\\").replace('"', '\\"')


def _style_literal(st: dict) -> str:
    """A text style as a Python dict literal for the generated code: only the style keys, in a fixed
    order, numbers written by _f, so the same style always gives the same text."""
    items = []
    # Size and rotation are numbers, written by _f; the other keys are strings or lists, written by
    # repr.
    for k in ("size", "weight", "style", "family", "color", "rotation"):
        if k in st:
            v = st[k]
            items.append(f"{k!r}: {_f(v) if k in ('size', 'rotation') else repr(v)}")
    return "{" + ", ".join(items) + "}"


def _lit(x) -> str:
    """A deterministic Python literal (keys sorted, numbers as _f) for a look spec."""
    # Objects with sorted keys and lists item by item, both written recursively; numbers through _f,
    # anything else as repr.
    if isinstance(x, dict):
        return "{" + ", ".join(f"{k!r}: {_lit(x[k])}" for k in sorted(x)) + "}"
    if isinstance(x, list):
        return "[" + ", ".join(_lit(v) for v in x) + "]"
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return _f(x)
    return repr(x)


def _compile_look(doc: dict, add) -> None:
    """The look: one spec for every plot, a merged spec (figure < groups, outer first < the plot)
    for each plot a panel overrides, and one recolouring per palette scope (a panel's palette is its
    own scope; the figure's has the rest).
    """
    # For each Axes target: when a panel or the plot itself sets a look, its merged spec (palette
    # left out: palettes recolour per scope); and the innermost scope with a palette collects the
    # plot.
    look = doc["look"]
    panels, fig_spec = look.get("panels", {}), look.get("figure", {})
    own, scopes = [], {}
    # Only Axes have a look.
    for name, t in doc["targets"].items():
        if t["type"] != "Axes":
            continue
        chain, spec = look_chain(doc, name), effective_look(doc, name)
        if chain:
            own.append((name, {k: v for k, v in spec.items() if k != "palette"}))
        src = next((k for k in reversed(chain) if "palette" in panels[k]), None)
        if src is not None:
            scopes.setdefault(src, (panels[src]["palette"]["colors"], []))[1].append(name)
    # One call sets the figure's look and each overriding plot's merged look; then one recolouring
    # per panel palette.
    base = {k: v for k, v in fig_spec.items() if k != "palette"}
    add(
        f"    _look(fig, {_lit(base)}, ["
        + ", ".join(f"(t[{n!r}], {_lit(sp)})" for n, sp in own)
        + "])"
    )
    for colors, names in scopes.values():
        add(f"    _recolor(fig, {_lit(colors)}, [" + ", ".join(f"t[{n!r}]" for n in names) + "])")
    # The figure's palette recolours the rest: every plot not already taken by a panel palette.
    if "palette" in fig_spec:
        taken = [n for _, names in scopes.values() for n in names]
        add(
            f"    _recolor(fig, {_lit(fig_spec['palette']['colors'])}, None, ["
            + ", ".join(f"t[{n!r}]" for n in taken)
            + "])"
        )


_SOURCE = (Path(__file__).with_name("layout_runtime.py")).read_text(encoding="utf-8")
_MARK = "# ---- copied into layout modules from here ----"
_HEAD, _BODY = _SOURCE.split(_MARK + "\n")
_IMPORTS = _HEAD.split('"""\n', 1)[1].strip("\n")  # the import block below the module docstring
_RUNTIME = _BODY.strip("\n")  # the helpers, copied verbatim


FIGURE_TEXT_PREFIX = "fig:"  # content keys for figure texts no target names (runtime _figure_texts)
RUNTIME_HEADER = '"""Layout runtime generated by panelist'  # how a runtime file is recognised
LAYOUT_HEADER = '"""Figure layout generated by panelist'  # how a layout module is recognised


def compile_runtime() -> str:
    """Return the Python source of the shared runtime module: the helpers every layout module calls,
    once, for the layouts compiled with `runtime=` (plain matplotlib, like a self-contained
    module)."""
    return "\n".join(
        [
            f"{RUNTIME_HEADER} {__version__}: the helpers of the layout modules compiled with",
            "a shared runtime. Do not edit this file by hand; recompile. Needs matplotlib only.",
            '"""',
            _IMPORTS,
            _RUNTIME,
            "",
        ]
    )


HELD = "_panelist_held"  # set on Figure while panelist runs a script (adapters.held_swaps)
HASH_LINE = "SOURCE_SHA256 = "  # the generated line that records the layout document's hash


def module_body(source: str) -> str:
    """A compiled layout module without the line that records its document's hash: what it does to a
    figure. Two documents with the same body (they differ in editor data only: groups that move
    nothing, grids, comments) give the same figure."""
    return "\n".join(line for line in source.split("\n") if not line.startswith(HASH_LINE))


def module_parts(source: str) -> tuple[str, str, str]:
    """A compiled layout module in three parts: what stands above the helpers, the helpers (the same
    text in every module that carries its own copy) and what follows them (apply_layout). A source
    without the helpers (compiled with `runtime=`) comes back whole, as the first part."""
    return source.partition(_RUNTIME)


def compile_document(
    doc: dict, source_name: str = "layout.json", runtime: str | None = None, layout=None
) -> str:
    """Return the Python source of the layout module for `doc` (validated first). With `runtime` (a
    module name), the module imports its helpers from that module (compile_runtime) instead of
    carrying its own copy. A layout that names a preset gets it resolved into plain values
    (styles.effective; `layout`, its file, finds the project's presets), and the module's header
    records which preset file it used."""
    # A layout that follows a preset is resolved into plain values first, and checked again.
    validate(doc)
    note = None
    if "preset" in doc:
        # Imported here: compiling a layout without a preset does not need the presets.
        from .styles import effective, load_presets, preset_note

        found = load_presets(layout=layout)
        note = preset_note(doc, layout, found)
        doc = effective(doc, layout, found)
        validate(doc)
    # Emit the header, then the function; `head` is where a shared runtime's import goes.
    L: list[str] = []
    emit = _Emitter(doc, L)
    head = emit.header(source_name, note, runtime)
    emit.apply_layout()
    if runtime:  # import exactly the helpers the body calls, plus the error it raises
        body = "\n".join(L[head:])
        used = sorted(n for n in _RUNTIME_NAMES if re.search(rf"\b{n}\(", body))
        L.insert(
            head,
            f"from {runtime} import (LayoutBindingError, " + ", ".join(used) + ")  # noqa: F401\n",
        )
    return "\n".join(L)


class _Emitter:
    """Writes a layout module line by line into `lines`: `header` the part above apply_layout,
    `apply_layout` the function itself, one method per part of the layout. The order of those parts
    is the order the generated code runs in, and each part says why it sits where it does."""

    def __init__(self, doc: dict, lines: list[str]):
        """Keep the document, the output lines and the values every part needs: the page size in mm,
        the targets sorted by name, the role styles, and a target's total offset."""
        self.doc, self.lines, self.add = doc, lines, lines.append
        self.W, self.H = float(doc["page"]["width_mm"]), float(doc["page"]["height_mm"])
        self.targets = dict(
            sorted(doc["targets"].items())
        )  # by name: the same layout content gives the same bytes
        self.roles = doc.get("styles", {}).get("roles", {})
        # a plain script's plots were named by panelist: its module names them too
        self.plain = "script" in doc.get("source", {})
        self.offset_of = partial(
            total_offset, doc
        )  # a target's own offset plus its groups' translations (mm, y down)

    def header(self, source_name: str, note: str | None, runtime: str | None) -> int:
        """The module docstring, the imports and helpers (its own copy unless `runtime` names a
        shared module) and the constants. Returns the line index where a shared runtime's import
        goes once the body is known.
        """
        doc, add, W, H, targets = self.doc, self.add, self.W, self.H, self.targets
        add(f"{LAYOUT_HEADER} {__version__} from {_in_docstring(source_name)}.")
        # The docstring names the preset followed, how to change the module, and how to use it.
        if note:
            add(f"Follows {note}: recompile after changing it.")
        add("")
        add(
            "Edit the JSON and recompile; do not edit this file by hand. Needs matplotlib only"
            + (f" and {runtime}.py." if runtime else ".")
        )
        bound = "targets(fig)" if self.plain else "targets={name: artist, ...}"
        add(f"Use: apply_layout(fig, {bound}) after the figure is fully drawn, before savefig.")
        add('"""')
        head = len(self.lines)  # the helpers' import goes here once the body is known (runtime=)
        if not runtime:
            add(_IMPORTS)
        add("")
        # The constants: the document's hash, the page, the frame, the targets' types and their
        # offsets.
        add(f"{HASH_LINE}{document_sha256(doc)!r}")
        add(f"PAGE_MM = ({_f(W)}, {_f(H)})")
        fr = doc.get("frame", {})
        add(
            f"FRAME = ({', '.join(_f(v) for v in [*fr.get('offset_mm', [0, 0]), *fr.get('scale', [1, 1])])})   "
            "# the script's own figure on the page: offset (mm) and scale"
        )
        add("TARGETS = {" + ", ".join(f"{n!r}: {t['type']!r}" for n, t in targets.items()) + "}")
        # each target's total offset (own + group), figure fraction: an Axes' own legend applies
        # only its offset relative to that Axes, since it already follows the Axes (ownership: a
        # child never moves twice)
        add(
            "OFFSETS = {"
            + ", ".join(
                f"{n!r}: ({_f(self.offset_of(n)[0] / W)}, {_f(-self.offset_of(n)[1] / H)})"
                for n in targets
            )
            + "}"
        )
        add("")
        # The helpers themselves, unless they come from a shared runtime module.
        if not runtime:
            add(_RUNTIME)
        add("")
        return head

    def apply_layout(self) -> None:
        """The function a plotting script calls. Its parts, in the order they must run."""
        if self.plain:
            self.targets_function()
        self.check_and_page()
        self.content()
        self.legends()
        self.placement()
        self.scales_and_views()
        self.look_series_zorder()
        self.ticks()
        self.styles()
        self.hidden()
        self.past_engine()
        self.owned_texts()
        self.owned_shapes()
        self.add("    return fig")
        self.add("")

    def targets_function(self) -> None:
        """The function that finds the layout's targets in a plain script's figure."""
        self.add("def targets(fig):")
        self.add(
            '    """The figure\'s plots, texts and legends by the names this layout knows them by, as a dict: '
            'apply_layout(fig, targets(fig))."""'
        )
        self.add("    return _named(fig)")
        self.add("")
        self.add("")

    def check_and_page(self) -> None:
        """Check every target before anything changes, then the layout engine and the page size."""
        doc, add, W, H, targets = self.doc, self.add, self.W, self.H, self.targets
        add("def apply_layout(fig, targets):")
        add(
            '    """Apply the layout to `fig`. Every target is checked before anything changes; idempotent."""'
        )
        add(
            f"    if getattr(fig, {HELD!r}, False):  # panelist runs the script to edit this layout"
        )
        add("        return fig")
        # texts that move: _check refuses one in a plot's coordinates unless its plot moves by as
        # much (then it is carried, e.g. a panel moved as a whole)
        moving_texts = tuple(
            n for n, t in targets.items() if t["type"] == "Text" and any(self.offset_of(n))
        )
        add(f"    _check(fig, targets, {moving_texts!r}, TARGETS, OFFSETS)")
        add("    t = targets")
        keep = doc.get("layout_engine", "none") == "keep"
        add(f"    _engine(fig, {keep})")
        # the Axes a library places by a locator, asked while the page is still the script's
        placed = tuple(p["target"] for p in doc.get("place", []))
        add(f"    _locators(fig, {keep}, t, {placed!r}, OFFSETS)")
        # the page: everything the layout does not place keeps its mm from the page's top-left
        # corner, so a page size (trim, one edge moved) only cuts or extends the page and never
        # moves or stretches what the script drew
        add(f"    _page(fig, {mm_to_inches(W)!r}, {mm_to_inches(H)!r}, t, FRAME)")

    def content(self) -> None:
        """Hidden targets shown again, then the text the layout writes over the script's."""
        doc, add = self.doc, self.add
        # hidden targets come back first: the look below may set the same visibility, and a target
        # the layout no longer hides must be drawn as the script drew it
        add("    _restore_hidden(fig)")

        # text the layout writes over the script's (titles, labels, a Text target): from the
        # script's own each time
        add("    _restore_content(fig)")
        for name, v in doc.get("content", {}).items():
            if name.startswith(
                FIGURE_TEXT_PREFIX
            ):  # a figure text no target names (a suptitle), by its kind
                add(f"    _figure_content(fig, {name!r}, {v!r})")
                continue
            # A Text target's text, or an Axes' title and labels in sorted order.
            for key, text in ([("text", v)] if isinstance(v, str) else sorted(v.items())):
                add(f"    _content(fig, t[{name!r}], {key!r}, {text!r})")

    def legends(self) -> None:
        """Legends' columns, frame, title and corner, before placement so their new size is what
        gets placed."""
        doc, add = self.doc, self.add
        # Every legend gets its script's columns back first, except those laid out in columns right
        # after; then each legend's settings.
        columned = [n for n, spec in doc.get("legends", {}).items() if "ncols" in spec]
        add(
            "    _restore_legends(fig"
            + (", (" + "".join(f"t[{n!r}], " for n in columned) + "))" if columned else ")")
        )
        for name, spec in doc.get("legends", {}).items():
            add(f"    _legend(fig, t[{name!r}], {spec!r})")

    def placement(self) -> None:
        """Where every target goes: placed Axes at their rectangle, every other target at its
        offset."""
        doc, add, W, H = self.doc, self.add, self.W, self.H
        # absolute placement; the target's offset (own + group) is folded into the placed rect
        placed = set()
        for p in doc.get("place", []):
            # The rect plus the target's offset, as figure fractions.
            x, y, w, h = p["rect_mm"]
            dx, dy = self.offset_of(p["target"])
            fr = rect_mm_to_fraction((x + dx, y + dy, w, h), W, H)
            add(f"    _place(t[{p['target']!r}], ({', '.join(_f(v) for v in fr)}))")
            placed.add(p["target"])

        # every other target is set to its offset from where the plotting code put it, including a
        # zero offset: an object moved earlier in an editor session must return when its offset goes
        # back to 0
        for name in self.targets:
            if name not in placed:
                dx, dy = self.offset_of(name)
                add(f"    _shift(fig, t[{name!r}], {_f(dx / W)}, {_f(-dy / H)}, t, OFFSETS)")
        # then what those plots hold and no target names
        add("    _carry(fig, t)")

    def scales_and_views(self) -> None:
        """Axis scales, then the views (crops), each from the plotting code's own."""
        doc, add = self.doc, self.add
        # the plotting code's locators and formatters first, then axis scales (log, symlog, ...): a
        # new scale brings its own locators, which the restore must not undo; scales before the
        # views, so a crop's limits are data units in them
        add("    _restore_ticks(fig)")
        add("    _restore_scales(fig)")
        # A scale for each axis that names one.
        for name, both in doc.get("ticks", {}).items():
            for axis in ("x", "y", "z"):
                if "scale" in both.get(axis, {}):
                    add(f"    _scale(fig, t[{name!r}], {axis!r}, {both[axis]['scale']!r})")

        # views (crops): from the plotting code's own limits, so a removed crop gives them back
        add("    _restore_views(fig)")
        # Each view's limits, or None for an axis the view leaves alone.
        for name, v in doc.get("views", {}).items():
            lims = [
                (
                    f"({_f(a)}, {_f(b)})"
                    if (lim := v.get(k)) and (a := lim[0]) is not None and (b := lim[1]) is not None
                    else "None"
                )
                for k in ("xlim", "ylim")
            ]
            add(f"    _view(t[{name!r}], {lims[0]}, {lims[1]})")

    def look_series_zorder(self) -> None:
        """The figure's look, then single lines, then what is drawn in front."""
        doc, add = self.doc, self.add
        # the look (lines, spines, ticks, bars, show and hide, palettes), from the plotting code's
        # own values: a setting the layout no longer has gives the script's value back
        add("    _restore_look(fig)")
        if doc.get("look"):
            _compile_look(doc, add)

        # a plot's lines one by one (after the look, so a line's own colour beats the palette);
        # through _put
        for name, per in doc.get("series", {}).items():
            add(f"    _series(fig, t[{name!r}], {per!r})")

        # z-order of what the script draws (through _put, so _restore_look gives the script's order
        # back)
        for name, z in doc.get("zorder", {}).items():
            if name in self.targets:
                add(f"    _put(fig, t[{name!r}], 'zorder', {_f(z)})")

    def ticks(self) -> None:
        """Ticks per plot axis (where, number format, labels per side, minor), after the look so a
        side's labels the layout names win over the look's show/hide; on the locators and formatters
        restored (and scaled) above.
        """
        for name, both in self.doc.get("ticks", {}).items():
            for axis in ("x", "y", "z"):
                if axis in both:
                    self.add(f"    _ticks(fig, t[{name!r}], {axis!r}, {both[axis]!r})")

    def styles(self) -> None:
        """Role styles, then per-object overrides, from the plotting code's own styles: a style the
        layout no longer sets (undo, a removed role) returns to what the script drew, as in a fresh
        run."""
        doc, add, targets, roles = self.doc, self.add, self.targets, self.roles
        add("    _restore_styles(fig)")
        if (
            doc.get("styles", {}).get("all_text") and roles
        ):  # every text in the figure, before the named ones
            named_texts = ", ".join(f"t[{n!r}]" for n, s in targets.items() if s["type"] == "Text")
            add(
                "    _style_figure(fig, {"
                + ", ".join(f"{r!r}: {_style_literal(s)}" for r, s in roles.items())
                + f"}}, [{named_texts}])"
            )
        # Named targets, by type: an Axes gets the roles that reach its texts, a Text its own role, a Legend its legend
        # and title roles.
        for name in doc.get("styles", {}).get("apply_to", []):
            typ = targets[name]["type"]
            # An Axes gets the roles that reach its texts, when the layout styles any of them.
            if typ == "Axes":
                sel = {r: roles[r] for r in AXES_ROLES if r in roles}
                if sel:
                    add(
                        f"    _style_axes(t[{name!r}], {{"
                        + ", ".join(f"{r!r}: {_style_literal(s)}" for r, s in sel.items())
                        + "})"
                    )
            elif typ == "Text":
                r = targets[name]["role"]
                if r in roles:
                    add(f"    _style_text(t[{name!r}], {_style_literal(roles[r])})")
            elif typ == "Legend":
                add(
                    f"    _style_legend(t[{name!r}], {_style_literal(roles.get('legend', {}))}, "
                    f"{_style_literal(roles.get('legend_title', {}))})"
                )
        # Then the overrides: a role picks that role's texts of an Axes; without one, a Text or
        # Legend is styled whole and an Axes gets the style on its titles, labels, ticks and legend.
        for o in doc.get("overrides", []):
            st = {
                k: v
                for k, v in o.items()
                if k in ("size", "weight", "style", "family", "color", "rotation")
            }
            typ = targets[o["target"]]["type"]
            # Each override goes through the helper for its target's type.
            if "role" in o:
                add(f"    _style_axes(t[{o['target']!r}], {{{o['role']!r}: {_style_literal(st)}}})")
            elif typ == "Text":
                add(f"    _style_text(t[{o['target']!r}], {_style_literal(st)})")
            elif typ == "Legend":
                add(f"    _style_legend(t[{o['target']!r}], {_style_literal(st)}, {{}})")
            else:
                add(
                    f"    _style_axes(t[{o['target']!r}], "
                    + "{"
                    + ", ".join(
                        f"{r!r}: {_style_literal(st)}"
                        for r in ("title", "axis_label", "tick_label", "legend")
                    )
                    + "})"
                )

    def hidden(self) -> None:
        """Targets the layout removes (the editor's Delete): hidden, never taken out of the script's
        figure."""
        for name in self.doc.get("hidden", []):
            self.add(f"    _hide(fig, t[{name!r}])")

    def past_engine(self) -> None:
        """The moves of plots that the script's layout engine places, when the layout keeps it: after
        everything that changes the room the plots need, before what is drawn at their places."""
        if self.doc.get("layout_engine", "none") == "keep":
            self.add("    _past_engine(fig, t)")

    def owned_texts(self) -> None:
        """The texts the layout owns (panel letters, labels, text boxes): all removed, then drawn
        from the layout, so one removed by undo or a JSON edit is gone too."""
        doc, add, W, H = self.doc, self.add, self.W, self.H
        add("    _clear_owned_texts(fig)")
        # Each owned text: its role style with its own colour and rotation, and its alignment.
        for tx in doc.get("texts", []):
            st = {
                **self.roles.get(tx.get("role", "annotation"), {}),
                **{k: tx[k] for k in ("color", "rotation") if k in tx},
            }
            ha, va = tx.get("ha", "left"), tx.get("va", "top" if "anchor" in tx else "baseline")
            box = ""  # a box around the text, anchored or placed alike
            if "box" in tx:
                b = tx["box"]
                box = (
                    f", box=({b.get('fill', 'none')!r}, {b.get('edge', 'none')!r}, "
                    f"{_f(b.get('pad_mm', 1.0) * PT_PER_MM)})"
                )
            # Anchored: a point of its plot's frame plus an offset in points (y up).
            if "anchor" in tx:
                a = tx["anchor"]
                dx, dy = a.get("offset_mm", (0.0, 0.0))
                add(
                    f"    _owned_text(fig, {tx['id']!r}, {tx['text']!r}, {_style_literal(st)}, {ha!r}, {va!r}, "
                    f"anchor=(t[{a['target']!r}], ({_f(a['point'][0])}, {_f(a['point'][1])}), "
                    f"({_f(dx * PT_PER_MM)}, {_f(-dy * PT_PER_MM)})){box})"
                )
            # Placed: its page position plus what its followed group adds, as a figure fraction.
            else:
                fx, fy = follow_translation(doc, tx["follow"]) if "follow" in tx else (0.0, 0.0)
                x, y = tx["at_mm"][0] + fx, tx["at_mm"][1] + fy
                add(
                    f"    _owned_text(fig, {tx['id']!r}, {tx['text']!r}, {_style_literal(st)}, {ha!r}, {va!r}, "
                    f"at=({_f(x / W)}, {_f(1 - y / H)}){box})"
                )

    def owned_shapes(self) -> None:
        """The lines, arrows, boxes, ellipses and inset connectors the layout owns (page mm, y
        down), then the z-order of the owned items."""
        doc, add, W, H = self.doc, self.add, self.W, self.H
        for s in doc.get("shapes", []):
            if (
                s["kind"] == "inset"
            ):  # a region box on a plot joined to its inset: in their own coordinates
                st = s.get("style", {})
                style = (
                    "{"
                    + ", ".join(
                        f"{k!r}: {st[k]!r}" for k in ("color", "width_pt", "dash") if k in st
                    )
                    + "}"
                )
                region = tuple(_f(v) for v in s["region"]) if "region" in s else None
                add(
                    f"    _owned_inset(fig, {s['id']!r}, t[{s['inset']!r}], t[{s['parent']!r}], "
                    f"{'(' + ', '.join(region) + ')' if region else 'None'}, {style})"
                )
                continue
            # Other shapes in figure fractions (y up), moved by the group they follow: a line's two
            # ends, or a box's lower-left corner and size.
            fx, fy = follow_translation(doc, s["follow"]) if "follow" in s else (0.0, 0.0)
            if "points_mm" in s:
                (x0, y0), (x1, y1) = s["points_mm"]
                xy = (x0 + fx) / W, 1 - (y0 + fy) / H, (x1 + fx) / W, 1 - (y1 + fy) / H
            else:
                x, y, w, h = s["rect_mm"]
                xy = (x + fx) / W, 1 - (y + fy + h) / H, w / W, h / H
            st = s.get("style", {})
            style = (
                "{"
                + ", ".join(
                    f"{k!r}: {st[k]!r}"
                    for k in ("color", "fill", "width_pt", "dash", "heads")
                    if k in st
                )
                + "}"
            )
            add(
                f"    _owned_shape(fig, {s['id']!r}, {s['kind']!r}, ({', '.join(_f(v) for v in xy)}), {style})"
            )
        owned_z = {k: v for k, v in doc.get("zorder", {}).items() if k not in self.targets}
        for (
            key,
            z,
        ) in owned_z.items():  # owned items are drawn anew each apply: set theirs once drawn
            add(f"    _owned_zorder(fig, {key!r}, {_f(z)})")


# the roles that reach an Axes' own texts: its titles, axis labels, ticks, legend, notes and
# colorbars
AXES_ROLES = ("title", "axis_label", "tick_label", "legend", "legend_title", "annotation")

# the helpers (layout_runtime.py) are copied verbatim into every generated module (plain matplotlib,
# no panelist import)


# the helpers a layout module may call: what runtime= imports from the shared module
_RUNTIME_NAMES = tuple(re.findall(r"^def (_\w+)\(", _RUNTIME, re.M))
