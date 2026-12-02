"""Plot units: how a panel splits into plots, each one plot Axes with what belongs to it.

A panel is entered one level at a time: panel > plot > element. The plot level is made of nested
groups; the editor proposes them from the live figure the first time a panel is entered and saves
them, so they never drift when something moves. The rules, decided once (used by the render, which
sends the proposal):

  certain   a colorbar drawn for one plot (its mappable lives in that plot) goes with it, unless it reaches
            past that plot (a colorbar shared by a row); an inset (its frame inside another plot's frame)
            and a twin (the same frame) go with their host; texts and legends an Axes draws go with it
  companions plots stacked within STACK_MM with nothing in between are one plot when they have the same width
            or share their x axis (a heatmap and the bars under it), or sit side by side sharing their y axis
  geometry  a figure-level text or legend goes with a plot when its centre lies in that one plot's frame,
            or else when it lies within NEAR_MM of that one plot's extent and its centre is level with the
            plot's frame (above, below or beside it), or else when it is a title of that one plot: above it
            within TITLE_MM (a text further below a plot usually heads the next row), centred on it, no wider
            than it, with nothing else in between
  otherwise it stays at the panel level: titles over several plots, row labels, shared colorbars and legends,
            panel letters. Nothing is ever attached on a guess between two plots.
"""

from __future__ import annotations

import re

NEAR_MM = 2.0  # how close a figure-level text must sit to one plot to go with it
TITLE_MM = 6.0  # how far above its plot a title may sit (with nothing in between)
SAME_MM = 0.1  # frames this close are the same frame (twin axes)
STACK_MM = 3.0  # plots this close (same width, or a shared axis) are one plot
WIDTH_MM = 0.5  # "the same width": left edges and widths this close
LETTER = re.compile(r"^\(?[A-Za-z]\)?\.?$")  # a panel letter: "d", "(d)", "D."

Rect = tuple[float, float, float, float]  # x, y, w, h in mm from the page's top-left


def _inside(a: Rect, b: Rect, tol: float = SAME_MM) -> bool:
    """Does rect `a` lie inside rect `b`, give or take `tol` mm on every side?"""
    return (
        a[0] >= b[0] - tol
        and a[1] >= b[1] - tol
        and a[0] + a[2] <= b[0] + b[2] + tol
        and a[1] + a[3] <= b[1] + b[3] + tol
    )


def _same(a: Rect, b: Rect) -> bool:
    """Are two rects the same, every value within SAME_MM (the frames of twin axes)?"""
    return all(abs(u - v) <= SAME_MM for u, v in zip(a, b))


def union_rect(rs: list[Rect]) -> Rect:
    """The smallest rect around all of `rs` (x, y, w, h); the render uses it too."""
    # The top-left corner is the smallest x and y; the far corner the largest right and bottom edge.
    x0, y0 = min(r[0] for r in rs), min(r[1] for r in rs)
    return x0, y0, max(r[0] + r[2] for r in rs) - x0, max(r[1] + r[3] for r in rs) - y0


def _gap(a: Rect, b: Rect) -> float:
    """The distance between two rects (0 when they touch or overlap)."""
    # The horizontal and vertical gaps (0 where the rects overlap on that axis), then the
    # straight-line distance.
    dx = max(b[0] - (a[0] + a[2]), a[0] - (b[0] + b[2]), 0.0)
    dy = max(b[1] - (a[1] + a[3]), a[1] - (b[1] + b[3]), 0.0)
    return (dx * dx + dy * dy) ** 0.5


def _title_of(b: Rect, frame: Rect, extent: Rect, others: list[Rect]) -> bool:
    """Is a text at `b` a title of the plot with this frame and extent: above it within TITLE_MM,
    centred on its frame, no wider than it, and nothing else in the strip between the two?"""
    # The text's centre must lie over the frame, and the text be no wider than the frame plus a
    # margin.
    cx = b[0] + b[2] / 2
    if not (frame[0] <= cx <= frame[0] + frame[2]) or b[2] > frame[2] + 2 * NEAR_MM:
        return False
    # The text's bottom edge must sit above the plot's extent, at most TITLE_MM away.
    top, bottom = b[1] + b[3], extent[1]
    if not 0 <= bottom - top <= TITLE_MM:
        return False
    # Nothing else (outside the plot's own extent) may reach into the strip between the text and the
    # plot.
    strip = (
        max(b[0], frame[0]),
        top,
        min(b[0] + b[2], frame[0] + frame[2]) - max(b[0], frame[0]),
        bottom - top,
    )
    return not any(
        o[0] < strip[0] + strip[2]
        and strip[0] < o[0] + o[2]
        and o[1] < strip[1] + strip[3]
        and strip[1] < o[1] + o[3]
        for o in others
        if not _inside(o, extent)
    )


def _companions(a, b, fa: Rect, fb: Rect, obstacles: list[Rect]) -> bool:
    """Are two plots one plot: stacked within STACK_MM with the same width or a shared x axis, or
    side by side within STACK_MM with a shared y axis, and nothing (another frame, a text) in the
    gap between them?
    """

    def gap_clear(strip: Rect) -> bool:
        """Is the strip between the two plots free of every obstacle other than the two plots' own
        frames?"""
        return not any(
            o[0] < strip[0] + strip[2]
            and strip[0] < o[0] + o[2]
            and o[1] < strip[1] + strip[3]
            and strip[1] < o[1] + o[3]
            for o in obstacles
            if o not in (fa, fb)
        )

    # Stacked: the same width, or a shared x axis with overlapping columns, and a clear gap of at
    # most STACK_MM between them.
    upper, lower = sorted((fa, fb), key=lambda r: r[1])
    x0, x1 = max(fa[0], fb[0]), min(fa[0] + fa[2], fb[0] + fb[2])
    same_width = abs(fa[0] - fb[0]) <= WIDTH_MM and abs(fa[2] - fb[2]) <= WIDTH_MM
    if same_width or (a.get_shared_x_axes().joined(a, b) and x1 > x0):
        g = lower[1] - (upper[1] + upper[3])
        if 0 <= g <= STACK_MM and gap_clear((x0, upper[1] + upper[3], x1 - x0, g)):
            return True
    # Side by side: a shared y axis with overlapping rows, and a clear gap of at most STACK_MM
    # between them.
    left, right = sorted((fa, fb), key=lambda r: r[0])
    y0, y1 = max(fa[1], fb[1]), min(fa[1] + fa[3], fb[1] + fb[3])
    if a.get_shared_y_axes().joined(a, b) and y1 > y0:
        g = right[0] - (left[0] + left[2])
        if 0 <= g <= STACK_MM and gap_clear((left[0] + left[2], y0, g, y1 - y0)):
            return True
    return False


def _colorbar_parent(cb_ax, axes: dict) -> list[str]:
    """The plots whose own images or collections the colorbar was drawn for."""
    # Each plot that holds an image or collection whose colorbar is drawn in `cb_ax`.
    return [
        n
        for n, a in axes.items()
        if any(
            getattr(getattr(m, "colorbar", None), "ax", None) is cb_ax
            for m in (*a.images, *a.collections)
        )
    ]


def _contains(r: Rect, x: float, y: float) -> bool:
    """Is the point (x, y) inside the rect?"""
    return r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]


def _hosts(plots: list[str], frames: dict[str, Rect]) -> dict[str, str]:
    """Which plot each twin or inset sits on: {guest: host}. A twin has the same frame as its host
    (the plot drawn first is the host); an inset's frame lies inside its host's."""
    host: dict[str, str] = {}
    for p in plots:
        for q in plots:
            # A plot is never its own host, and a plot that is itself a guest cannot host another.
            if q == p or host.get(q, q) != q:
                continue
            # The same frame: twin axes. The one drawn first hosts the other.
            if _same(frames[p], frames[q]) and plots.index(q) < plots.index(p):
                host[p] = q
                break
            # A frame inside another frame: an inset on that plot.
            if not _same(frames[p], frames[q]) and _inside(frames[p], frames[q]):
                host[p] = q
                break
    return host


def _join_companions(
    roots: list[str],
    units: dict[str, list[str]],
    axes: dict,
    frames: dict[str, Rect],
    obstacles: list[Rect],
) -> list[str]:
    """Merge plots that are one plot to the eye (a heatmap and the bars under it; see _companions)
    into one unit, led by the upper (then left) one. Changes `units`; returns the plots that still
    lead a unit."""
    lead: dict[str, str] = {}  # {a plot that joined another: the plot it joined}
    for p in roots:
        for q in roots:
            # Only two plots that both still lead their own unit can be joined.
            both_lead = p != q and lead.get(q, q) == q and lead.get(p, p) == p
            if both_lead and _companions(axes[p], axes[q], frames[p], frames[q], obstacles):
                # The first in reading order (top, then left) leads; the other's members move into
                # its unit.
                first, second = sorted((p, q), key=lambda r: (frames[r][1], frames[r][0]))
                lead[second] = first
                units[first] += units.pop(second)
    return [r for r in roots if r not in lead]


def _attach_colorbars(
    units: dict[str, list[str]],
    axes: dict,
    plots: list[str],
    frames: dict[str, Rect],
    rects: dict[str, Rect],
    frame: dict[str, Rect],
    root_of: dict[str, str],
) -> None:
    """Add each colorbar to the one plot it was drawn for, unless it reaches past that plot (then it
    is shared by a row or column and stays with the panel)."""
    plot_axes = {n: axes[n] for n in plots}
    for c in (n for n in axes if hasattr(axes[n], "_colorbar")):
        # The plots whose images or collections this colorbar describes; drawn for several, it
        # belongs to none.
        parents = {root_of[p] for p in _colorbar_parent(axes[c], plot_axes)}
        if len(parents) != 1:
            continue
        r = parents.pop()
        # The room that plot takes: its frames, and the rects matplotlib allotted to them (larger
        # for a plot that keeps its aspect ratio).
        x, y, w, h = frames[c]
        fx, fy, fw, fh = union_rect([frame[r], *(rects.get(m, frames[m]) for m in units[r])])
        # The colorbar's long side must lie within that room: a vertical bar within its height, a
        # horizontal one within its width.
        if h >= w:
            long_side_within = fy - NEAR_MM <= y and y + h <= fy + fh + NEAR_MM
        else:
            long_side_within = fx - NEAR_MM <= x and x + w <= fx + fw + NEAR_MM
        if long_side_within:
            units[r].append(c)


def _plot_of_text(
    n: str,
    b: Rect,
    roots: list[str],
    frame: dict[str, Rect],
    extent: dict[str, Rect],
    members: list[str],
    boxes: dict[str, Rect],
) -> str | None:
    """The one plot a figure-level text or legend at `b` belongs to by where it sits, or None. Three
    rules, each tried only when the one before found no plot; a rule that finds two plots decides
    nothing."""
    cx, cy = b[0] + b[2] / 2, b[1] + b[3] / 2
    # 1. Its centre lies inside a plot's frame.
    hit = [r for r in roots if _contains(frame[r], cx, cy)]
    # 2. It sits within NEAR_MM of a plot and level with its frame (directly above, below or beside it).
    if not hit:
        hit = [
            r
            for r in roots
            if _gap(b, extent[r]) <= NEAR_MM
            and (
                frame[r][0] <= cx <= frame[r][0] + frame[r][2]
                or frame[r][1] <= cy <= frame[r][1] + frame[r][3]
            )
        ]
    # 3. It is a title of a plot: a little further above, centred on it, with nothing in between.
    if not hit:
        others = [boxes[m] for m in members if m != n and m in boxes]
        hit = [r for r in roots if _title_of(b, frame[r], extent[r], others)]
    return hit[0] if len(hit) == 1 else None


def _attach_members(
    units: dict[str, list[str]],
    members: list[str],
    artists: dict,
    axes: dict,
    roots: list[str],
    frame: dict[str, Rect],
    extent: dict[str, Rect],
    root_of: dict[str, str],
    boxes: dict[str, Rect],
) -> None:
    """Add every text and legend of the panel to the plot it belongs to; what belongs to no single
    plot stays with the panel."""
    by_artist = {id(a): n for n, a in axes.items()}
    for n in members:
        # Axes were dealt with before (plots, twins, insets, colorbars).
        if n in axes:
            continue
        a = artists[n]
        # Certain: drawn by an Axes (a legend's `parent`, a text's `axes`), it goes with that Axes'
        # plot.
        owner = (
            getattr(a, "parent", None)
            if hasattr(a, "get_bbox_to_anchor")
            else getattr(a, "axes", None)
        )
        if owner is not None and id(owner) in by_artist:
            r = root_of.get(by_artist[id(owner)])
            if r is not None:
                units[r].append(n)
            continue
        # A panel letter ("a", "(b)") belongs to the panel, wherever it sits.
        if hasattr(a, "get_text") and LETTER.match(a.get_text().strip()):
            continue
        # A figure-level text or legend: by where it was drawn (one never drawn has no box and
        # stays).
        b = boxes.get(n)
        if b is None:
            continue
        r = _plot_of_text(n, b, roots, frame, extent, members, boxes)
        if r is not None:
            units[r].append(n)


def _reading_order(roots: list[str], frame: dict[str, Rect]) -> list[str]:
    """The plots row by row, each row left to right. A plot whose middle lies within the height of a
    row's first plot is in that row."""
    rows: list[list[str]] = []
    for r in sorted(roots, key=lambda r: frame[r][1]):  # from the top down
        mid = frame[r][1] + frame[r][3] / 2
        row = next(
            (row for row in rows if frame[row[0]][1] <= mid <= frame[row[0]][1] + frame[row[0]][3]),
            None,
        )
        if row is not None:
            row.append(r)
        else:
            rows.append([r])
    return [r for row in rows for r in sorted(row, key=lambda r: frame[r][0])]


def plot_units(
    members: list[str],
    artists: dict,
    frames: dict[str, Rect],
    boxes: dict[str, Rect],
    rects: dict[str, Rect] | None = None,
) -> list[list[str]]:
    """The plots of a panel whose direct members are `members` (targets only), each a list of member
    names led by its plot Axes, in reading order (row by row); [] when the panel holds fewer than
    two plots. `frames`: each Axes' drawn frame; `rects`: its allocated rect (larger when it keeps
    its aspect; default the frame); `boxes`: each member's drawn extent (an Axes with its labels and
    ticks); all in mm."""
    rects = rects or frames
    axes = {n: artists[n] for n in members if n in frames}  # the members that are Axes
    plots = [n for n in axes if not hasattr(axes[n], "_colorbar")]  # ... and are not colorbars

    # Twins and insets go with the plot they sit on. A unit starts as one such plot with its guests.
    host = _hosts(plots, frames)
    roots = [p for p in plots if p not in host]
    if len(roots) < 2:  # a panel of one plot has no plot level
        return []
    units = {r: [r] for r in roots}
    for p, q in host.items():
        while q in host:  # an inset on a twin: follow up to the plot that leads
            q = host[q]
        units[q].append(p)

    # Plots that read as one plot become one unit. What may lie between two plots and keep them
    # apart: any other frame, any text or legend of the panel.
    obstacles = [frames[n] for n in axes] + [
        boxes[n] for n in members if n not in axes and n in boxes
    ]
    roots = _join_companions(roots, units, axes, frames, obstacles)
    if len(roots) < 2:
        return []

    # Each unit's frame (its plots' frames together), its extent (with labels and ticks), and the
    # unit of each Axes.
    frame = {r: union_rect([frames[n] for n in u]) for r, u in units.items()}
    extent = {r: union_rect([boxes.get(n, frames[n]) for n in u]) for r, u in units.items()}
    root_of = {n: r for r, u in units.items() for n in u}

    # Colorbars, then texts and legends, each to its one plot or left with the panel.
    _attach_colorbars(units, axes, plots, frames, rects, frame, root_of)
    _attach_members(units, members, artists, axes, roots, frame, extent, root_of, boxes)

    return [units[r] for r in _reading_order(roots, frame)]
