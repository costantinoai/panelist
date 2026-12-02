"""Layout edits, implemented once: pure functions document -> new document.

Every editor host (VS Code, standalone window) and any script changes a layout only through
`apply_edit`, so an edit means the same thing everywhere. Each edit returns a new, validated
document and never changes its input.

Edits (all lengths in page millimetres, y down):
  translate_group      {"group", "dx_mm", "dy_mm"}    add to a group's translation
  set_group_translate  {"group", "x_mm", "y_mm"}      set a group's translation
  translate_target     {"target", "dx_mm", "dy_mm"}   add to one target's own offset (any type)
  place_axes           {"target", "rect_mm": [x, y, w, h]}
                       the Axes' final rect on the page; the stored rect is the final rect minus the
                       target's offset (own + group), which the compiler adds back
  group                {"items": [names], "name"?}    one new group holding these targets and/or groups
                       (groups nest); it sits in the items' common parent group, or at the top level
                       when they have different parents; nothing moves on the page
  ungroup              {"group"}                      remove a group; its members go up one level and keep
                       their place
  move_to              {"item", "group"}              put a target or group into another group (null: the top
                       level) without moving it on the page: an element into another plot, or back to its panel
  plot_level           {"group", "on"}                a panel's plot level (plots.py): off dissolves the groups
                       inside it and marks it (`plots: false`) so the editor does not make them again; on clears
                       the mark (the editor then sends the plots it proposes in the same step)
  set_grid             {"grid", "spec"}               create or replace a layout grid (see AGENTS.md)
  delete_grid          {"grid"}                       remove a grid; what it held stays where it is
  set_styles           {"roles"?: {role: style | null}, "apply_to"?: "all" | [names], "replace"?: bool}
                       role styles: each given role's style is replaced (null removes it); with
                       replace, roles not given are removed too (a preset); "all" = every text in the
                       figure (all_text) plus every named target a role style can reach
                       (document.styled_targets); a list = only those targets
  set_page             {"width_mm"?, "height_mm"?}    the page size; nothing else moves (the editor sends the
                       rearranged grids and any scaled plots in the same batch)
  set_view             {"target", "xlim"?, "ylim"?, "typed"?}   a plot's limits (a crop); a limit set to null goes
                       back to the script's own; typed: limits typed in the inspector, the frame kept (a crop clears it)
  set_ticks            {"target", "axis": "x"|"y"|"z", "change"}   a plot axis's ticks: keys set, a key set to null goes
                       back to the script's; change null clears that axis (see AGENTS.md)
  set_override         {"target", "role"?, "change"}     one object's text style over the roles (size, weight, style,
                       family, color, rotation); a key set to null goes back; change null removes the override
  set_series           {"target", "key", "change"}        one line of a plot (key: its label or "#<n>"): color, linestyle,
                       linewidth_pt, marker, markersize_pt; null goes back to the script's; change null clears it
  set_legend           {"target", "change"}               a legend's ncols, frame, title, loc (null: the script's)
  set_preset           {"id": str | null}                the preset the layout follows (styles.effective); null: none
  set_zorder           {"names": {name: z | null}}   what is drawn in front (targets, owned shapes and texts); null
                       gives the script's order back
  set_hidden           {"names", "hidden"}            hide targets (the editor's Delete of what the script draws) or
                       show them again
  set_content          {"target", "text", "key"?}     write over a script's text (a Text target, or an Axes' title,
                       xlabel or ylabel); null gives the script's own back
  move_frame           {"dx_mm"?, "dy_mm"?, "kx"?, "ky"?}   shift and scale where the script's own figure sits on the page
  set_look             {"scope", "change"}            the figure's look ("figure") or one panel's or plot's override
  set_shape           {"shape": {...}}               add a shape the layout owns, or replace the one with its id
  set_text             {"text": {...}}                add a text the layout owns, or replace the one with its id
  delete_owned         {"id"}                         remove a shape or text the layout owns
  batch                {"edits": [...]}               several edits applied as one (one undo step)

Grid geometry (cells, anchoring, fitting items into cells) is computed by the canvas, which knows
each item's drawn size; it sends the grid with the place/translate edits of its items in one batch.
"""

from __future__ import annotations

import copy
from collections.abc import Callable

from .document import (
    TICK_WHERE,
    ancestors,
    follow_translation,
    group_owners,
    group_translation,
    merge_look,
    styled_targets,
    total_offset,
    validate,
)

DECIMALS = 2  # 0.01 mm: far below print resolution, and keeps the JSON readable

EDITS: dict[str, Callable[[dict, dict], dict]] = (
    {}
)  # operation name -> (document, edit) -> document


def edit_op(*keys: str, read: Callable[[dict], tuple] | None = None, **defaults):
    """Make the function the edit operation of its own name: an edit `{"op": <name>, ...}` calls it
    with the document, then the values of `keys` (the edit must hold these), then those of
    `defaults` (keys the edit may leave out, each with the value used then), in that order. `read`
    takes the arguments out of the edit when they are not plain keys. The function stays callable
    directly."""

    def register(fn):
        """Record `fn` in EDITS under its own name, wrapped so that it takes the edit as a dict;
        return `fn` itself."""

        def run(doc: dict, e: dict) -> dict:
            """Take the arguments of `fn` out of the edit `e` and apply it to `doc`. A key the edit
            must hold but does not raises KeyError, which `_apply` reports as a missing key."""
            # Required keys first, then optional ones with their defaults, in the order the function
            # takes them.
            args = (
                read(e)
                if read
                else (*(e[k] for k in keys), *(e.get(k, d) for k, d in defaults.items()))
            )
            return fn(doc, *args)

        # The edit's name in the layout protocol is the function's own name.
        EDITS[fn.__name__] = run
        return fn

    return register


def _r(x: float) -> float:
    """Round a length in mm to DECIMALS places, so stored values stay short and never read as
    -0.0."""
    return round(float(x), DECIMALS) + 0.0  # + 0.0 turns -0.0 into 0.0


def _group(doc: dict, name: str) -> dict:
    """The spec of group `name`, or a ValueError naming it (the editor shows the message) when there
    is none."""
    # An unknown group name becomes a message for the user rather than a bare KeyError.
    try:
        return doc["groups"][name]
    except KeyError:
        raise ValueError(f"no group {name!r}") from None


def _set_own(doc: dict, target: str, dx: float, dy: float) -> None:
    """Set a target's own offset to (dx, dy) mm. A zero offset is removed rather than stored, and so
    is an empty `offsets` table, so that a layout moved back to where it was saves to the same text
    as before.
    """
    # A move back to zero removes the entry, so the document holds only real offsets.
    offsets = doc.setdefault("offsets", {})
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        offsets.pop(target, None)
    else:
        offsets[target] = [_r(dx), _r(dy)]
    # No offsets left: drop the empty table.
    if not offsets:
        doc.pop("offsets")


def _reparent(doc: dict, name: str, parent: str | None) -> None:
    """Move a target or group into `parent` (None: the top level) without moving it on the page: the
    translation it loses (or gains) along its ancestry is folded into its own offset or translation.
    A group left empty is removed, together with its grid cell, and so on up the chain."""
    groups = doc.setdefault("groups", {})
    old = group_owners(doc).get(name)
    # Already in that group: nothing to do.
    if old == parent:
        return
    # The translation the item gets from its enclosing groups now, and the one it would get inside
    # `parent` (the parent's own translation plus that of the parent's ancestors). The difference is
    # what it must carry itself to stay put.
    (ox, oy), (nx, ny) = group_translation(doc, name), (0.0, 0.0)
    # Inside the new parent, the item would get the parent's translation and its ancestors'.
    if parent is not None:
        px, py = groups[parent].get("translate_mm", (0.0, 0.0))
        ax, ay = group_translation(doc, parent)
        nx, ny = px + ax, py + ay
    # What the item must add itself so that its place on the page does not change.
    dx, dy = ox - nx, oy - ny
    # A group carries the difference in its own translation (stored when non-zero or already
    # present), a target in its own offset.
    if name in groups:
        x, y = groups[name].get("translate_mm", (0.0, 0.0))
        if abs(x + dx) > 1e-9 or abs(y + dy) > 1e-9 or "translate_mm" in groups[name]:
            groups[name]["translate_mm"] = [_r(x + dx), _r(y + dy)]
    else:
        # A target: fold the difference into its own offset.
        x, y = doc.get("offsets", {}).get(name, (0.0, 0.0))
        _set_own(doc, name, x + dx, y + dy)
    # Join the new parent's members.
    if parent is not None:
        groups[parent]["members"].append(name)
    while old is not None:  # leave the old parent; drop it (and its cell) if now empty
        groups[old]["members"].remove(name)
        # The old parent still has members: it stays, and the climb stops here.
        if groups[old]["members"]:
            break
        # The old parent is now empty: its followers, cell and look go with it, and the loop goes on
        # with its own parent, which may in turn be left empty.
        name, old = old, group_owners(doc).get(old)
        _release_followers(doc, name, old)
        del groups[name]
        _leave_cells(doc, name)
        _drop_look(doc, name)
    # The last group went away: drop the empty table.
    if not groups:
        doc.pop("groups")


@edit_op("group", "dx_mm", "dy_mm")
def translate_group(doc: dict, group: str, dx_mm: float, dy_mm: float) -> dict:
    """Move a group by (dx_mm, dy_mm): the step is added to its translation, so all its members move
    with it."""
    # Add the step to the translation the group already has (none: zero).
    g = _group(doc, group)
    x, y = g.get("translate_mm", (0.0, 0.0))
    g["translate_mm"] = [_r(x + dx_mm), _r(y + dy_mm)]
    return doc


@edit_op("group", "x_mm", "y_mm")
def set_group_translate(doc: dict, group: str, x_mm: float, y_mm: float) -> dict:
    """Set a group's translation to (x_mm, y_mm), replacing the one it had (an absolute value, not a
    step)."""
    _group(doc, group)["translate_mm"] = [_r(x_mm), _r(y_mm)]
    return doc


@edit_op("target", "dx_mm", "dy_mm")
def translate_target(doc: dict, target: str, dx_mm: float, dy_mm: float) -> dict:
    """Move one target of any type by (dx_mm, dy_mm): the step is added to its own offset, on top of
    what its groups translate."""
    # Only a target the layout binds has an offset.
    if target not in doc["targets"]:
        raise ValueError(f"no target {target!r}")
    # Add the step to the target's own offset; a zero result is not stored.
    ox, oy = doc.get("offsets", {}).get(target, (0.0, 0.0))
    _set_own(doc, target, ox + dx_mm, oy + dy_mm)
    return doc


@edit_op("target", "rect_mm")
def place_axes(doc: dict, target: str, rect_mm) -> dict:
    """Put an Axes at `rect_mm` [x, y, w, h] on the page. The compiler adds the target's offset (its
    own plus its groups') to the stored rect, so that offset is taken off here and the Axes lands
    exactly at `rect_mm`.
    """
    # Only an Axes has a rect to place; texts and legends move by offsets.
    if doc["targets"].get(target, {}).get("type") != "Axes":
        raise ValueError(f"{target!r} is not an Axes target")
    # An empty or negative rect cannot be drawn: refuse it.
    x, y, w, h = (float(v) for v in rect_mm)
    if w <= 0 or h <= 0:
        raise ValueError(f"rect_mm needs a positive width and height, got {rect_mm!r}")
    # Store the rect without the offset the compiler adds back, so the Axes lands exactly at
    # `rect_mm`.
    dx, dy = total_offset(doc, target)
    stored = [_r(x - dx), _r(y - dy), _r(w), _r(h)]
    # Replace the target's existing placement, or add one: a target has at most one entry in
    # `place`.
    place = doc.setdefault("place", [])
    for p in place:
        if p["target"] == target:
            p["rect_mm"] = stored
            break
    else:
        # No entry yet for this target: add one.
        place.append({"target": target, "rect_mm": stored})
    return doc


@edit_op("items", name=None)
def group(doc: dict, items: list[str], name: str | None = None) -> dict:
    """Put targets and/or groups into one new group, without moving anything. Groups nest: the new
    group sits in the items' common parent, or at the top level when their parents differ. An item
    already inside another listed item goes with it (it is not taken out of its group)."""
    # Every listed item must exist.
    groups = doc.get("groups", {})
    for it in items:
        if it not in groups and it not in doc["targets"]:
            raise ValueError(f"no target or group {it!r}")
    # Keep only the outermost of the listed items (once each): an item whose group is also listed
    # comes along.
    picked = list(dict.fromkeys(it for it in items if not set(ancestors(doc, it)) & set(items)))
    if not picked:
        raise ValueError("nothing to group")
    # The first free name group_1, group_2, ... (targets, groups and grids share one namespace), or
    # the given one.
    if name is None:
        # Count up until the name is free.
        k = 1
        while (
            f"group_{k}" in groups
            or f"group_{k}" in doc["targets"]
            or f"group_{k}" in doc.get("grids", {})
        ):
            k += 1
        name = f"group_{k}"
    # A given name must be free.
    elif name in groups or name in doc["targets"] or name in doc.get("grids", {}):
        raise ValueError(f"name {name!r} is already used")
    # The new group goes where the items are when they share a parent, else at the top level.
    owners = group_owners(doc)
    parents = {owners.get(it) for it in picked}
    parent = parents.pop() if len(parents) == 1 else None
    # Make the empty group (in its parent when there is one), then move each item into it.
    doc.setdefault("groups", {})[name] = {"members": []}
    if parent is not None:
        doc["groups"][parent]["members"].append(name)
    for it in picked:  # what is grouped leaves its grid cell: the new group is placed instead
        _leave_cells(doc, it)
        _reparent(doc, it, name)
    return doc


@edit_op("group")
def ungroup(doc: dict, group_name: str) -> dict:
    """Dissolve a group: its members go up one level (to its parent, or the top level) and keep
    their place."""
    # Members go up to the group's own parent (None: the top level).
    parent = group_owners(doc).get(group_name)
    panels = doc.get("look", {}).get("panels", {})
    if (
        group_name in panels
    ):  # its look goes to its members (their own settings win): the page is unchanged
        for m in _group(doc, group_name)["members"]:
            if m in doc.get("groups", {}) or doc["targets"][m]["type"] == "Axes":
                panels[m] = merge_look(panels[group_name], panels.get(m, {}))
    for m in list(_group(doc, group_name)["members"]):
        _reparent(doc, m, parent)  # the last one out removes the empty group and its cell
    return doc


@edit_op("item", group=None)
def move_to(doc: dict, item: str, to: str | None) -> dict:
    """Put a target or group into group `to` (None: the top level), keeping its place on the
    page."""
    # Refuse what does not exist, and a move into the item itself or its own content.
    groups = doc.get("groups", {})
    if item not in groups and item not in doc["targets"]:
        raise ValueError(f"no target or group {item!r}")
    # The destination must be an existing group (or None, the top level).
    if to is not None and to not in groups:
        raise ValueError(f"no group {to!r}")
    # A group cannot go into itself or into a group it contains.
    if to == item or (to is not None and item in ancestors(doc, to)):
        raise ValueError(f"{item!r} cannot go inside itself")
    # Top-level items are the only ones placed in grid cells.
    if group_owners(doc).get(item) is None and to is not None:
        _leave_cells(doc, item)  # a top-level item that joins a group leaves its grid cell
    _reparent(doc, item, to)
    return doc


@edit_op("group", "on")
def plot_level(doc: dict, group_name: str, on: bool) -> dict:
    """Switch a panel's plot level: off dissolves every group directly inside it and marks the panel
    so that no plots are made for it again; on clears the mark."""
    # Switching on only removes the mark; the editor sends the plots it makes in the same batch.
    spec = _group(doc, group_name)
    if on:
        spec.pop("plots", None)
        return doc
    # Switching off dissolves each group directly inside the panel (its members stay put) and marks
    # the panel.
    for m in [m for m in spec["members"] if m in doc.get("groups", {})]:
        ungroup(doc, m)
    spec["plots"] = False
    return doc


def _release_followers(doc: dict, group_name: str, parent: str | None) -> None:
    """Shapes and texts following a group that goes away follow its parent group (or the page)
    instead, their coordinates corrected by the translation they lose, so nothing moves on the
    page."""
    # What the followers lose: the translation they got from the group, less what they will get from
    # its parent.
    fx, fy = follow_translation(doc, group_name)
    px, py = follow_translation(doc, parent) if parent else (0.0, 0.0)
    dx, dy = fx - px, fy - py
    # Each follower stores its coordinates relative to the group it follows: shift every kind of
    # coordinate it has by the difference, then hand it to the parent (or to the page when there is
    # none).
    for item in [*doc.get("shapes", []), *doc.get("texts", [])]:
        # Only items that follow the group that goes away.
        if item.get("follow") != group_name:
            continue
        # A line or arrow: both ends.
        if "points_mm" in item:
            item["points_mm"] = [[_r(x + dx), _r(y + dy)] for x, y in item["points_mm"]]
        # A box or ellipse: its corner (the size stays).
        if "rect_mm" in item:
            x, y, w, h = item["rect_mm"]
            item["rect_mm"] = [_r(x + dx), _r(y + dy), w, h]
        # A text at a point.
        if "at_mm" in item:
            item["at_mm"] = [_r(item["at_mm"][0] + dx), _r(item["at_mm"][1] + dy)]
        # Follow the parent group, or nothing (the page) when the group was at the top level.
        if parent:
            item["follow"] = parent
        else:
            del item["follow"]


def _leave_cells(doc: dict, item: str) -> None:
    """Take an item out of any grid cell (it stays where it is on the page)."""
    # An item can sit in a cell of any grid: look in all of them.
    for spec in doc.get("grids", {}).values():
        spec.get("cells", {}).pop(item, None)
        if item in spec.get("place", {}):  # its place in the cell goes with the cell
            spec["place"].pop(item)
            if not spec["place"]:
                spec.pop("place")


@edit_op("grid", "spec")
def set_grid(doc: dict, name: str, spec: dict) -> dict:
    """Create grid `name`, or replace it whole with `spec`. The spec is stored as the canvas sent it
    (the canvas computes grid geometry); the document's validation checks it. A name used by a
    target or group is refused.
    """
    # Targets, groups and grids share one namespace.
    if name in doc["targets"] or name in doc.get("groups", {}):
        raise ValueError(f"name {name!r} is already used by a target or group")
    # A copy, so the stored spec shares nothing with the edit that carried it.
    doc.setdefault("grids", {})[name] = copy.deepcopy(spec)
    return doc


@edit_op("grid")
def delete_grid(doc: dict, name: str) -> dict:
    """Remove grid `name`. What it held stays where it is, because items are stored by their place
    and offsets, not by the grid. A grid that another grid is anchored to or splits a cell of is
    refused, since those grids would lose their position."""
    grids = doc.get("grids", {})
    if name not in grids:
        raise ValueError(f"no grid {name!r}")
    # Grids positioned on this one: anchored to an edge of it, or splitting one of its cells.
    children = [
        g
        for g, s in grids.items()
        if s.get("anchor", {}).get("to") == name or s.get("in", {}).get("grid") == name
    ]
    if children:
        raise ValueError(
            f"grid {name!r} carries {', '.join(children)}: give them their own place first"
        )
    # Remove the grid, and the grids table when it was the last one.
    del grids[name]
    if not grids:
        doc.pop("grids")
    return doc


@edit_op(roles=None, apply_to=None, replace=False)
def set_styles(doc: dict, roles: dict | None = None, apply_to=None, replace: bool = False) -> dict:
    """Change the text styles by role and what they reach. Each given role's style is replaced (None
    removes it); with `replace`, roles not given are removed too, as when a preset is picked.
    `apply_to` "all" reaches every text in the figure, a list only those targets, None leaves the
    reach as it was. Empty parts are dropped.
    """
    styles = doc.setdefault("styles", {})
    # Start from nothing (a preset replaces all roles) or from the current roles, then apply the
    # given ones.
    new = {} if replace else dict(styles.get("roles", {}))
    # None removes a role's style; a style replaces the role's old one whole.
    for role, st in (roles or {}).items():
        # None: the role goes back to the script's own style.
        if st is None:
            new.pop(role, None)
        else:
            new[role] = dict(st)
    # An empty role table is not stored.
    if new:
        styles["roles"] = new
    else:
        styles.pop("roles", None)
    # The only text value is "all"; any other string is a mistake.
    if isinstance(apply_to, str) and apply_to != "all":
        raise ValueError(
            f"set_styles: apply_to must be 'all' or a list of target names, got {apply_to!r}"
        )
    if apply_to == "all":  # every text in the figure, and the named targets by their role
        styles["apply_to"] = styled_targets(doc)
        styles["all_text"] = True
    elif apply_to is not None:  # only these targets
        styles["apply_to"] = list(apply_to)
        styles.pop("all_text", None)
    # Leave no empty keys behind: an empty `styles` disappears from the document.
    if not styles.get("apply_to"):
        styles.pop("apply_to", None)
    if not styles:
        doc.pop("styles")
    return doc


@edit_op(width_mm=None, height_mm=None)
def set_page(doc: dict, width_mm=None, height_mm=None) -> dict:
    """Set the page width, height or both. Nothing else moves: the editor plans how the content
    follows a new page and sends those edits in the same batch."""
    # An edit that sets neither would be a mistake: refuse it.
    if width_mm is None and height_mm is None:
        raise ValueError("set_page needs width_mm or height_mm")
    # Set only the sides given.
    if width_mm is not None:
        doc["page"]["width_mm"] = width_mm
    if height_mm is not None:
        doc["page"]["height_mm"] = height_mm
    return doc


@edit_op("target", "axis", "change")
def set_ticks(doc: dict, target: str, axis: str, change: dict | None) -> dict:
    """One plot axis's ticks: each key in `change` is set (None removes it, the script's again);
    `labels` changes side by side; change None clears the axis. Exactly one way of placing ticks is
    kept: a new one replaces the old.
    """
    # A plot has at most three axes.
    if axis not in ("x", "y", "z"):
        raise ValueError(f"set_ticks: axis must be 'x', 'y' or 'z', got {axis!r}")
    # The plot's tick settings, and this axis's (empty when the change clears the axis).
    ticks = doc.setdefault("ticks", {})
    both = dict(ticks.get(target, {}))
    spec = {} if change is None else dict(both.get(axis, {}))
    for k, v in (change or {}).items():
        # A new way of placing ticks (values, step or a maximum count) drops the others.
        if k in TICK_WHERE and v is not None:
            for other in TICK_WHERE:
                spec.pop(other, None)
        # Labels merge side by side; a side set to None goes back to the script's.
        if k == "labels" and isinstance(v, dict):
            labels = {**spec.get("labels", {}), **v}
            labels = {s: on for s, on in labels.items() if on is not None}
            if labels:
                spec["labels"] = labels
            else:
                spec.pop("labels", None)
        # Any other key: None removes it, a value replaces it.
        elif v is None:
            spec.pop(k, None)
        else:
            spec[k] = v
    # Drop what is left empty, from the axis up to the `ticks` table itself.
    if spec:
        both[axis] = spec
    else:
        both.pop(axis, None)
    # No axis of the plot left with settings: drop the plot's entry, then an empty table.
    if both:
        ticks[target] = both
    else:
        ticks.pop(target, None)
    if not ticks:
        doc.pop("ticks")
    return doc


@edit_op("target", role=None, change=None)
def set_override(doc: dict, target: str, role: str | None, change: dict | None) -> dict:
    """The style override of one target (and role, for an Axes' texts of that role): keys set, None
    removes one."""
    ovs = doc.setdefault("overrides", [])
    # The existing entry for this target and role, if any; its style keys are the starting point.
    i = next(
        (k for k, o in enumerate(ovs) if o["target"] == target and o.get("role") == role), None
    )
    # A new entry, or one the change clears, starts empty.
    o = (
        {}
        if i is None or change is None
        else {k: v for k, v in ovs[i].items() if k not in ("target", "role")}
    )
    # Set or remove each key the change names.
    for k, v in (change or {}).items():
        # None removes a key, so the role's value applies again.
        if v is None:
            o.pop(k, None)
        else:
            o[k] = v
    entry = {"target": target, **({"role": role} if role else {}), **o}
    # The entry keeps its place in the list (overrides apply in order); one with no style left is
    # removed.
    if i is not None:
        ovs.pop(i)
    if o:
        ovs.insert(i if i is not None else len(ovs), entry)
    # No overrides left: drop the empty list.
    if not ovs:
        doc.pop("overrides")
    return doc


@edit_op("target", "key", change=None)
def set_series(doc: dict, target: str, key: str, change: dict | None) -> dict:
    """One line of a plot: keys set, None goes back to the script's; change None clears the line's
    settings."""
    # The plot's lines, and this line's settings (empty when the change clears it).
    series = doc.setdefault("series", {})
    # A change of None clears every setting of the line.
    per = dict(series.get(target, {}))
    st = {} if change is None else dict(per.get(key, {}))
    # Set or remove each key the change names.
    for k, v in (change or {}).items():
        if v is None:
            st.pop(k, None)
        else:
            st[k] = v
    # Drop what is left empty: the line, then the plot, then the `series` table.
    if st:
        per[key] = st
    else:
        per.pop(key, None)
    # No line of the plot left with settings: drop the plot's entry, then an empty table.
    if per:
        series[target] = per
    else:
        series.pop(target, None)
    # Nothing set on any plot: the series table goes away.
    if not series:
        doc.pop("series")
    return doc


@edit_op("target", change=None)
def set_legend(doc: dict, target: str, change: dict | None) -> dict:
    """A legend's settings: keys set, a key set to None goes back to the script's; change None
    clears them all."""
    # The legend's settings (empty when the change clears them).
    legends = doc.setdefault("legends", {})
    spec = {} if change is None else dict(legends.get(target, {}))
    # Set or remove each key the change names.
    for k, v in (change or {}).items():
        if v is None:
            spec.pop(k, None)
        else:
            spec[k] = v
    # Drop the legend's entry, then the `legends` table, when nothing is left in them.
    if spec:
        legends[target] = spec
    else:
        legends.pop(target, None)
    # No legend left with settings: drop the table.
    if not legends:
        doc.pop("legends")
    return doc


@edit_op(id=None)
def set_preset(doc: dict, preset_id: str | None) -> dict:
    """Follow a preset by reference (its text styles and look, resolved at compile), or none."""
    # No preset: the layout follows only its own styles.
    if preset_id is None:
        doc.pop("preset", None)
    else:
        doc["preset"] = preset_id
    return doc


@edit_op("names")
def set_zorder(doc: dict, names: dict) -> dict:
    """Each name's z-order (a target, or a shape or text the layout owns); None removes it (the
    script's again)."""
    # Set or remove each name's z-order; an empty table is not stored.
    z = doc.setdefault("zorder", {})
    # Z-orders are rounded like lengths so the stored text stays short.
    for name, v in names.items():
        if v is None:
            z.pop(name, None)
        else:
            z[name] = round(float(v), DECIMALS)
    # No z-order left: the script's drawing order everywhere.
    if not z:
        doc.pop("zorder")
    return doc


@edit_op(read=lambda e: (e["target"], {k: e[k] for k in ("xlim", "ylim", "typed") if k in e}))
def set_view(doc: dict, target: str, change: dict) -> dict:
    """A plot's limits (a crop, or limits typed in the inspector). Only the keys the edit holds
    change: a limit set to None goes back to the script's own; `typed` marks limits typed in the
    inspector, which keep the plot's frame.
    """
    views = doc.setdefault("views", {})
    view = dict(views.get(target, {}))
    # A key absent from the edit is left alone; None (or a false `typed`) removes it; a value is
    # stored.
    for k in ("xlim", "ylim", "typed"):
        if k in change:
            if change[k] is None or (k == "typed" and not change[k]):
                view.pop(k, None)
            else:
                view[k] = change[k] if k == "typed" else list(change[k])
    if "xlim" not in view and "ylim" not in view:  # no limits left: nothing to mark as typed either
        view.pop("typed", None)
    # Drop the plot's entry, then the views table, when nothing is left.
    if view:
        views[target] = view
    else:
        views.pop(target, None)
    # No plot left with limits: drop the table.
    if not views:
        doc.pop("views")
    return doc


@edit_op("names", "hidden")
def set_hidden(doc: dict, names: list[str], hidden: bool) -> dict:
    """Hide targets (the editor's Delete of what the script draws) or show them again; kept in
    target order."""
    # Only targets can be hidden; owned items are deleted instead.
    unknown = [n for n in names if n not in doc["targets"]]
    if unknown:
        raise ValueError(f"no target {unknown[0]!r}")
    # The new hidden set, written in the order of `targets` so the stored list does not depend on
    # click order.
    now = (
        set(doc.get("hidden", [])) | set(names)
        if hidden
        else set(doc.get("hidden", [])) - set(names)
    )
    doc["hidden"] = [n for n in doc["targets"] if n in now]
    # Nothing hidden: no empty list is stored.
    if not doc["hidden"]:
        doc.pop("hidden")
    return doc


@edit_op("target", "text", key=None)
def set_content(doc: dict, target: str, text: str | None, key: str | None = None) -> dict:
    """Write over a script's text: a Text target's string (no key), or an Axes' title, xlabel or
    ylabel (key). None gives the script's own back."""
    content = doc.setdefault("content", {})
    # A Text target stores a string; an Axes stores a dict of its title and labels, dropped when
    # empty.
    if key is None:
        # A Text target: None gives the script's string back, a string writes over it.
        if text is None:
            content.pop(target, None)
        else:
            content[target] = text
    else:
        # An Axes' texts: set or remove one of title, xlabel and ylabel.
        own = dict(content.get(target) or {})
        if text is None:
            own.pop(key, None)
        else:
            own[key] = text
        # No text of the Axes left: drop its entry.
        if own:
            content[target] = own
        else:
            content.pop(target, None)
    # Nothing written over: the table goes away.
    if not content:
        doc.pop("content")
    return doc


@edit_op(dx_mm=0.0, dy_mm=0.0, kx=1.0, ky=1.0)
def move_frame(
    doc: dict, dx_mm: float = 0.0, dy_mm: float = 0.0, kx: float = 1.0, ky: float = 1.0
) -> dict:
    """Move the script's own figure on the page: what the layout does not place (an unnamed
    suptitle, colorbars) is drawn relative to it. A trim or a moved edge shifts it with the panels;
    a scaled page scales it about the page's top-left corner, offset included. Dropped when it is
    back where the script drew."""
    # Where the script's figure sits now (no frame: at the top-left corner, at its own size).
    f = doc.get("frame", {})
    (ox, oy), (sx, sy) = f.get("offset_mm", [0.0, 0.0]), f.get("scale", [1.0, 1.0])
    # Scale about the page's top-left corner first (the offset scales too), then shift. Only the
    # parts that differ from the identity are kept.
    ox, oy, sx, sy = _r(ox * kx + dx_mm), _r(oy * ky + dy_mm), round(sx * kx, 6), round(sy * ky, 6)
    out = {
        k: v
        for k, v in (("offset_mm", [ox, oy]), ("scale", [sx, sy]))
        if v not in ([0.0, 0.0], [1.0, 1.0])
    }
    # Back at the identity: no frame is stored.
    if out:
        doc["frame"] = out
    else:
        doc.pop("frame", None)
    return doc


@edit_op("scope", "change")
def set_look(doc: dict, scope: str, change: dict | None) -> dict:
    """Change the figure's look (scope "figure") or one panel's (a group or an Axes; it overrides
    the figure's). `change` maps keys to values, None removing one; spines and show change side by
    side; change None clears the scope. A palette given as {name, n} is resolved to the colours of
    that palette for n series, a colour map given as {name} to its stops."""
    from .palettes import colormap_stops, resolve

    # The spec of the scope being changed, before the change.
    look = doc.setdefault("look", {})
    panels = look.setdefault("panels", {})
    old = look.get("figure", {}) if scope == "figure" else panels.get(scope, {})
    # Palettes and colour maps are stored as their colours, so the published figure needs neither
    # seaborn nor a given matplotlib version: resolve a name sent by the editor here.
    if change is not None and isinstance(change.get("palette"), dict) and "n" in change["palette"]:
        p = change["palette"]
        change = {
            **change,
            "palette": {"name": p["name"], "colors": resolve(p["name"], int(p["n"]))},
        }
    # A colour map sent by name only is stored as its colour stops.
    if (
        change is not None
        and isinstance(change.get("colormap"), dict)
        and "colors" not in change["colormap"]
    ):
        name = change["colormap"]["name"]
        change = {**change, "colormap": {"name": name, "colors": colormap_stops(name)}}
    # Merge the change into the scope's spec (None clears the scope).
    new = {} if change is None else merge_look(old, change)
    # The figure's spec lives at look.figure, a panel's at look.panels[scope]; an empty spec is
    # removed.
    home = look if scope == "figure" else panels
    key = "figure" if scope == "figure" else scope
    # Store the merged spec, or remove the scope's entry when nothing is left in it.
    if new:
        home[key] = new
    else:
        home.pop(key, None)
    # Remove what the change left empty.
    _tidy_look(doc)
    return doc


def _tidy_look(doc: dict) -> None:
    """Remove an empty `look.panels`, then an empty `look`, so a layout with no look settings stores
    none."""
    # No look at all: nothing to tidy.
    look = doc.get("look")
    if look is None:
        return
    # Drop the panels table when empty, then the look itself.
    if not look.get("panels"):
        look.pop("panels", None)
    if not look:
        doc.pop("look")


def _drop_look(doc: dict, group_name: str) -> None:
    """A group that went away takes its look override with it."""
    doc.get("look", {}).get("panels", {}).pop(group_name, None)
    _tidy_look(doc)


def _put(items: list, item: dict) -> list:
    """The list with `item` in place of the entry with its id, or appended."""
    # Replace in place, so an edited item keeps its drawing order; a new id is added at the end.
    out = [item if isinstance(x, dict) and x.get("id") == item.get("id") else x for x in items]
    return (
        out
        if any(isinstance(x, dict) and x.get("id") == item.get("id") for x in items)
        else [*out, item]
    )


@edit_op("shape")
def set_shape(doc: dict, shape: dict) -> dict:
    """Add a shape the layout owns, or replace the one with the same id (keeping its place in the
    list)."""
    doc["shapes"] = _put(doc.get("shapes", []), dict(shape))
    return doc


@edit_op("text")
def set_text(doc: dict, text: dict) -> dict:
    """Add a text the layout owns, or replace the one with the same id (keeping its place in the
    list)."""
    doc["texts"] = _put(doc.get("texts", []), dict(text))
    return doc


@edit_op("id")
def delete_owned(doc: dict, item_id: str) -> dict:
    """Remove the shape or text the layout owns with id `item_id` (shapes and texts share one id
    namespace); an unknown id is refused."""
    # Look in shapes, then texts; remove the first match and drop a list that becomes empty.
    for key in ("shapes", "texts"):
        kept = [x for x in doc.get(key, []) if x.get("id") != item_id]
        # Something was removed from this list: keep the rest, or drop the list when empty.
        if len(kept) != len(doc.get(key, [])):
            # Other items remain in the list: keep them; else the list goes away.
            if kept:
                doc[key] = kept
            else:
                doc.pop(key)
            return doc
    # No shape or text has that id.
    raise ValueError(f"delete_owned: no shape or text {item_id!r}")


@edit_op("edits")
def batch(doc: dict, edits: list[dict]) -> dict:
    """Apply several edits in order as one edit (one undo step in the editor). Only the end result
    is validated, so a batch may pass through states that would be refused on their own."""
    # Each edit works on the result of the previous one.
    for e in edits:
        doc = _apply(doc, e)
    return doc


def _apply(doc: dict, edit: dict) -> dict:
    """Apply one edit to `doc` (changed in place) without validating. An unknown operation, or a key
    the operation needs that the edit lacks, is turned into a ValueError the editor can show."""
    # An unknown operation is refused with the list of known ones.
    kind = edit.get("op")
    if kind not in EDITS:
        raise ValueError(f"unknown edit {kind!r} (known: {', '.join(EDITS)})")
    # A KeyError from the operation means the edit lacked a key it needs.
    try:
        return EDITS[kind](doc, edit)
    except KeyError as e:
        raise ValueError(f"edit {kind!r} is missing {e}") from None


def apply_edit(doc: dict, edit: dict) -> dict:
    """Return a new validated document with `edit` applied; the input is left unchanged."""
    # Work on a copy, then validate: a refused edit raises and leaves the caller's document as it
    # was.
    new = _apply(copy.deepcopy(doc), edit)
    validate(new)
    return new
