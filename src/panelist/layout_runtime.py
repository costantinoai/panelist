"""The runtime of every compiled layout: the helpers apply_layout calls, in plain matplotlib (no
panelist import).

This file is real Python, so it is linted and tests can import it, but it is not imported by the
compiled figure: compiler.py reads it as text and copies the imports above the marker and everything
below it into each layout module (or once into a shared runtime module, `--runtime`). Keep it to
matplotlib and `warnings`; never import panelist here.
"""

import warnings

import matplotlib.axes
import matplotlib.collections
import matplotlib.colors
import matplotlib.container
import matplotlib.figure
import matplotlib.layout_engine
import matplotlib.legend
import matplotlib.lines
import matplotlib.offsetbox
import matplotlib.patches
import matplotlib.spines
import matplotlib.text
import matplotlib.ticker
import matplotlib.transforms
from matplotlib.text import Annotation


# ---- copied into layout modules from here ----
class LayoutBindingError(ValueError):
    """A target is missing, unknown, of the wrong type, bound twice, or not in this figure."""


_TYPES = {
    "Axes": matplotlib.axes.Axes,
    "Text": matplotlib.text.Text,
    "Legend": matplotlib.legend.Legend,
}
_GID = "panelist:"
_MM_PER_INCH = 25.4


def _carrier_offset(obj, targets, offsets):
    """The layout's offset of the plot a text in plot coordinates belongs to (no offset when that
    plot is no target)."""
    # The plot this text was drawn in (None for a figure text); its offset is that of the target
    # bound to it.
    owner = getattr(obj, "axes", None)
    return next(
        (
            offsets.get(n, (0.0, 0.0))
            for n, o in targets.items()
            if o is owner and owner is not None
        ),
        (0.0, 0.0),
    )


def _check(fig, targets, moving_texts, kinds, offsets=None):
    """Check every target before anything changes, so a bad call leaves the figure untouched.
    `kinds` maps each name the layout binds to its type (Axes, Text, Legend); `moving_texts` are the
    Text targets the layout moves. Every problem is collected and all are raised together as one
    LayoutBindingError, so the user can fix them in one go."""
    # All problems are collected first, so the error lists every one of them.
    errs = []
    if not isinstance(targets, dict):
        # Anything but a dict cannot be checked name by name: refuse it at once.
        raise LayoutBindingError(
            f"targets must be a dict of name -> artist, got {type(targets).__name__}"
        )
    # Names the layout binds but the call did not pass, then names the call passed that the layout
    # does not know.
    for name in sorted(set(kinds) - set(targets)):
        errs.append(f"missing target {name!r} ({kinds[name]})")
    for name in sorted(
        set(targets) - set(kinds), key=repr
    ):  # any key type: a non-str key is unknown too
        errs.append(f"unknown target {name!r} (not in the layout; typo?)")
    # Each artist passed, by identity, with the first name it was passed under (to catch
    # duplicates).
    seen = {}
    for name, obj in targets.items():
        # An unknown name was reported above; there is nothing to check its type against.
        if name not in kinds:
            continue
        # The artist must be of the type the layout expects for this name.
        want = _TYPES[kinds[name]]
        if not isinstance(obj, want):
            errs.append(f"target {name!r} must be {kinds[name]}, got {type(obj).__name__}")
            continue
        # One artist bound under two names would be placed twice.
        if id(obj) in seen:
            errs.append(f"targets {seen[id(obj)]!r} and {name!r} are the same object")
        seen[id(obj)] = name
        # An artist from another figure cannot be laid out on this one.
        if obj.get_figure(root=True) is not fig:
            errs.append(f"target {name!r} does not belong to this figure")
        # A text drawn in a plot's coordinates moves with its plot; it can only be moved on its own
        # when the layout gives it exactly its plot's offset, which is what it gets anyway.
        if (
            isinstance(obj, matplotlib.text.Text)
            and name in moving_texts
            and obj.get_transform() is not fig.transFigure
            and tuple(_carrier_offset(obj, targets, offsets or {}))
            != tuple((offsets or {}).get(name, (0.0, 0.0)))
        ):
            errs.append(
                f"cannot move text {obj.get_text()[:30]!r}: it is not in figure coordinates (it moves with its plot)"
            )
    # Refuse the whole call, listing every problem; nothing has been changed yet.
    if errs:
        raise LayoutBindingError(
            "cannot apply layout, nothing was changed:\n  " + "\n  ".join(errs)
        )


def _on_page(ax, bounds, back=False):
    """An Axes position, in fractions of the figure or SubFigure that holds it, as fractions of the
    root page (or, with back=True, the other way). The layout is in page mm; an Axes in a SubFigure
    has its own frame.
    """
    # An Axes of the figure itself already uses page fractions; one in a SubFigure is converted
    # through the transform from the subfigure's frame to the page's.
    sub, root = ax.get_figure(root=False), ax.get_figure(root=True)
    # An Axes of the figure itself: its fractions are already page fractions.
    if sub is root:
        return tuple(bounds)
    t = sub.transSubfigure - root.transFigure
    return tuple(
        matplotlib.transforms.Bbox.from_bounds(*bounds)
        .transformed(t.inverted() if back else t)
        .bounds
    )


def _lay_out(fig):
    """Let the layout engine (constrained, tight) of a figure that was never drawn place its plots.
    matplotlib runs an engine only when it draws: until then the plots sit at matplotlib's default
    positions, not where the script shows them. A figure the script has drawn is left as it is: an
    engine that runs again moves the plots again."""
    # Without an engine (or with the placeholder of one switched off) the positions are final.
    engine = fig.get_layout_engine()
    if engine is None or isinstance(engine, matplotlib.layout_engine.PlaceHolderLayoutEngine):
        return
    # Every artist is stale until it is drawn, so one that is not tells that the figure was drawn.
    if all(a.stale for a in fig.findobj()):
        fig.draw_without_rendering()


def _engine_state(fig):
    """What a layout engine changes when it runs, as (how to put it back, value) pairs: where its
    plots, their colorbars and the subfigures are, the figure's titles, and the subplot margins."""
    boxes, state = [], []
    for ax in fig.axes:
        if ax.get_subplotspec() is not None or hasattr(ax, "_colorbar_info"):
            boxes += [ax._originalPosition, ax._position]
    for f in _figures_in(fig):
        if f is not fig:
            boxes.append(f.bbox_relative)
        for text in (f._suptitle, f._supxlabel, f._supylabel):
            if text is not None:
                state.append((text.set_position, text.get_position()))
                state.append((text.set_verticalalignment, text.get_verticalalignment()))
                # whether the engine places it (the script gave no position of its own)
                free = {"_autopos": getattr(text, "_autopos", False)}
                state.append((vars(text).update, free))

    def put(box):
        """Set a box to the corners given, by an array of its own: matplotlib changes it in place."""
        return lambda corners: box.set_points(matplotlib.transforms.Bbox(corners).get_points())

    state += [(put(box), box.get_points().tolist()) for box in boxes]
    margins = ("left", "bottom", "right", "top", "wspace", "hspace")
    state.append((vars(fig.subplotpars).update, {m: getattr(fig.subplotpars, m) for m in margins}))
    return state


def _engine(fig, keep):
    """The script's layout engine: run once and then off, for a layout that places things itself; on,
    for one that keeps it, with every plot the layout moved back in its hands. The editor applies
    every layout to the same live figure, so each starts from the same two states of it: as the
    script left the figure (`start`, which a kept engine lays out at every draw), and as the engine
    shows it on the script's own page (`shown`)."""
    # Both states and the engine are kept once, on the first apply.
    if not hasattr(fig, "_panelist_engine"):
        fig._panelist_engine, start = fig.get_layout_engine(), _engine_state(fig)
        _lay_out(fig)
        fig._panelist_states = {"start": start, "shown": _engine_state(fig)}
        # The figure's titles are where the engine shows them, for every move of theirs.
        titles = [t for t in (fig._suptitle, fig._supxlabel, fig._supylabel) if t is not None]
        fig._panelist_own_place = {id(t): (t, tuple(t.get_position())) for t in titles}
        # The figure legends as the script placed them: their anchor box and corner.
        figures = _figures_in(fig)
        fig._panelist_anchors = [
            (leg, leg._bbox_to_anchor, _corner(leg)) for f in figures for leg in f.legends
        ]
    # This apply's moves of what a kept engine places (_past_engine).
    fig._panelist_waiting = []
    # An engine reserves room for a legend `outside` the plots only while it has the script's anchor.
    for leg, anchor, corner in fig._panelist_anchors:
        leg._bbox_to_anchor = anchor
        _set_corner(leg, corner)
    if not keep:
        # From a layout that kept the engine, or the first one: the engine goes, its work stays.
        if fig.get_layout_engine() is fig._panelist_engine:
            _put_back(fig._panelist_states["shown"])
        fig.set_layout_engine("none")
        return
    if fig.get_layout_engine() is not fig._panelist_engine:
        fig.set_layout_engine(fig._panelist_engine)
    # What the layout moved goes back to its own place, and into the engine's hands when it was.
    for ax in fig.axes:
        if hasattr(ax, "_panelist_base"):
            ax.set_position(ax._panelist_base)
        if "_panelist_in_layout" in ax.__dict__:
            ax.set_in_layout(ax._panelist_in_layout)
    _put_back(fig._panelist_states["start"])


def _put_back(state):
    """Set everything of an _engine_state again."""
    for put, value in state:
        put(value)


def _corner(leg):
    """Where a legend sits in its anchor box, and the side of the figure it is `outside` of the plots
    on (None: over them)."""
    return leg._loc, getattr(leg, "_outside_loc", None)


def _set_corner(leg, corner):
    """Put a legend at a _corner. matplotlib's own set_loc forgets the side for a corner's number."""
    leg.set_loc(corner[0])
    leg._outside_loc = corner[1]


def _by_engine(fig, ax):
    """Does a layout engine that the layout keeps place this Axes at every draw? A subplot, unless the
    script took it out of the engine's layout (tight layout places it all the same); and with
    constrained layout a colorbar beside such a subplot. A legend: does constrained layout reserve
    room for it, `outside` the plots?"""
    engine = fig.get_layout_engine()
    constrained = isinstance(engine, matplotlib.layout_engine.ConstrainedLayoutEngine)
    if isinstance(ax, matplotlib.legend.Legend):
        return constrained and bool(_corner(ax)[1]) and ax._bbox_to_anchor is None
    if isinstance(engine, matplotlib.layout_engine.TightLayoutEngine):
        return ax.get_subplotspec() is not None
    if not constrained:
        return False
    beside = getattr(ax, "_colorbar_info", {}).get("parents")
    if beside:
        return _by_engine(fig, beside[0])
    return ax.get_subplotspec() is not None and ax.__dict__.get(
        "_panelist_in_layout", ax.get_in_layout()
    )


def _settle_3d(fig):
    """A 3D plot tells a layout engine how much room it needs by where its last draw put its labels,
    whichever draw that was. One draw as the figure is now, without the engine, makes the engine find
    the same on every apply."""
    if any(hasattr(ax, "zaxis") for ax in fig.axes):
        engine = fig.get_layout_engine()
        fig.set_layout_engine("none")
        fig.draw_without_rendering()
        fig.set_layout_engine(engine)


def _past_engine(fig, targets):
    """The moves of the plots that a kept engine places (_place and _shift leave them to this), last
    of all that changes the room a plot needs: the engine lays the page out as the layout made it,
    and each plot is moved from where it is then, out of the engine's hands. Its twin goes with it;
    its colorbar stays where the engine had it. What the engine would put back at the next draw is
    not moved, with a warning: every subplot of a tight layout, and a colorbar beside its plot."""
    tight = isinstance(fig.get_layout_engine(), matplotlib.layout_engine.TightLayoutEngine)
    waiting = {id(ax): (ax, rect, offset) for ax, rect, offset in fig._panelist_waiting}
    first = lambda ax: getattr(ax, "_colorbar_info", {}).get("parents", [None])[0]  # noqa: E731
    fixed = [
        i for i, (ax, *_) in waiting.items() if tight or first(ax) and id(first(ax)) not in waiting
    ]
    for name in [n for n, o in targets.items() if id(o) in fixed]:
        warnings.warn(
            f"layout {name!r}: not applied, because the script's {'tight' if tight else 'constrained'} "
            "layout places this plot at every draw; leave out layout_engine 'keep' to place it"
        )
    legends = [m for m in waiting.values() if isinstance(m[0], matplotlib.legend.Legend)]
    moves = {
        i: m
        for i, m in waiting.items()
        if i not in fixed and not isinstance(m[0], matplotlib.legend.Legend)
    }
    _settle_3d(fig)
    if not moves and not legends:
        return
    # Where the engine has everything on this page; then the figure as it was, for the real draw.
    fig.draw_without_rendering()
    shown = {id(ax): tuple(ax.get_position(original=True).bounds) for ax in fig.axes}
    _put_back(fig._panelist_states["start"])
    # A legend's corner becomes a point of its figure: it moves and the engine still reserves its room.
    for leg, _, (dx, dy) in legends:
        at, box = leg.get_window_extent(), leg.get_bbox_to_anchor()
        x, y = at.x0 + dx * fig.bbox.width, at.y0 + dy * fig.bbox.height
        _set_corner(leg, (((x - box.x0) / box.width, (y - box.y0) / box.height), _corner(leg)[1]))
    for ax, rect, (dx, dy) in moves.values():
        x, y, w, h = _on_page(ax, shown[id(ax)])
        # Out of the engine's hands, with its twins: the engine would move all of them.
        for twin in _twinned(ax):
            _own_in_layout(twin)
            twin.set_in_layout(False)
        ax.set_position(_on_page(ax, rect or (x + dx, y + dy, w, h), back=True))
    # The engine passes over the colorbar of a plot it does not place.
    for ax in fig.axes:
        if id(first(ax)) in moves and id(ax) not in moves:
            ax.set_position(shown[id(ax)])
    _carry(fig, targets, {i: shown[i] for i in moves})
    _settle_3d(fig)


def _own_in_layout(ax):
    """Keep whether the plotting code's layout engine lays out `ax`, before the first move (see
    _engine)."""
    ax.__dict__.setdefault("_panelist_in_layout", ax.get_in_layout())


def _nudged(axes, measure):
    """What `measure()` gives while these Axes sit a little to the side: how to find out whether
    something moves with them. They are then put back exactly as they were (both positions, and
    whether their engine lays them out: set_position turns that off)."""
    # The active position is read as it is: get_position() would first fit the Axes to its aspect.
    kept = [
        (ax, ax.get_position(original=True), ax._position.frozen(), ax.get_in_layout())
        for ax in axes
    ]
    for ax, original, active, _ in kept:
        ax.set_position(original.translated(0.01, 0.01), which="original")
        ax.set_position(active.translated(0.01, 0.01), which="active")
    # Measure, and put every Axes back, also when measuring fails.
    try:
        return measure()
    finally:
        for ax, original, active, in_layout in kept:
            ax.set_position(original, which="original")
            ax.set_position(active, which="active")
            ax.set_in_layout(in_layout)


def _located(ax):
    """The rect an Axes' own locator gives it now, in fractions of the figure that holds it."""
    renderer = ax.get_figure(root=True)._get_renderer()
    return tuple(float(v) for v in ax.get_axes_locator()(ax, renderer).bounds)


def _apart(a, b):
    """Are two rects (x, y, w, h) in different places?"""
    return any(abs(u - v) > 1e-9 for u, v in zip(a, b))


def _moves_with(ax, plot, rect):
    """Does the locator of `ax`, which puts it at `rect`, follow `plot`? Decided by nudging it."""
    return _apart(rect, _nudged([plot], lambda: _located(ax)))


def _own_locators(fig):
    """The Axes that a locator of their own places, by id: (Axes, locator, whether it follows
    another Axes). A locator is asked at every draw where its Axes goes, and the position set on the
    Axes is not used. ImageGrid's and nilearn's give the same rect wherever anything is moved; the
    one of a colorbar beside a plot (make_axes_locatable) or of an anchored inset follows that plot.
    A locator that follows its own Axes (the plot make_axes_locatable divides, a twin, most
    colorbars) is left out: moving that Axes works as for any other. Decided once, before the first
    move, by nudging the Axes."""
    if not hasattr(fig, "_panelist_locators"):
        every = _axes_in(fig)
        placed = [ax for ax in every if ax.get_axes_locator() is not None]
        # Where each locator puts its Axes, now and while every Axes of the figure is nudged.
        rects = [_located(ax) for ax in placed]
        nudged = _nudged(every, lambda: [_located(ax) for ax in placed]) if placed else []
        fig._panelist_locators = {}
        for ax, rect, moved in zip(placed, rects, nudged):
            # It follows another Axes when nudging all of them moves it and nudging its own does not.
            follows = _apart(rect, moved)
            if not follows or not _moves_with(ax, ax, rect):
                fig._panelist_locators[id(ax)] = (ax, ax.get_axes_locator(), follows)
    return fig._panelist_locators


def _follower(ax):
    """Does a locator of its own keep this Axes beside or on another one?"""
    return _own_locators(ax.get_figure(root=True)).get(id(ax), (None, None, False))[2]


def _locators(fig, keep, targets, placed, offsets):
    """Before anything is placed: switch off the locators that follow nothing, so their Axes stay
    where the script shows them and move like any other. With a layout that keeps the script's
    layout engine (`keep`) they stay on until the layout moves their Axes: some take their place
    from that engine. An Axes that follows another plot keeps its locator: it moves and scales with
    that plot, and a place (the names in `placed`) or an offset of its own is not applied, with a
    warning."""
    first, fig._panelist_located = not hasattr(fig, "_panelist_located"), True
    fig._panelist_placed = placed  # this apply's, for _goes_along
    for ax, locator, follows in _own_locators(fig).values():
        # On the first apply, a locator that follows nothing says where the script has its Axes: from
        # then on the Axes' own position does.
        if first and not follows:
            in_layout = ax.get_in_layout()
            ax.set_position(_located(ax))
            ax.set_in_layout(in_layout)
        ax.set_axes_locator(locator if follows or keep else None)
    plots = {n: o for n, o in targets.items() if isinstance(o, matplotlib.axes.Axes)}
    for name, ax in plots.items():
        if not _follower(ax):
            continue
        # Without a place or an offset nothing is asked of it. The same offset as the plot it follows
        # is that plot's move (a group's, say), which reaches it already.
        rect = _located(ax)
        alike = [o for n, o in plots.items() if o is not ax and offsets[n] == offsets[name]]
        moved = any(offsets[name]) and not any(_moves_with(ax, o, rect) for o in alike)
        if name in placed or moved:
            warnings.warn(
                f"layout {'place' if name in placed else 'offsets'} {name!r}: not applied, because "
                "the plotting code keeps this plot beside or inside another one; it moves with that one"
            )


def _goes_along(fig, artist, targets, offsets):
    """Is this an Axes that is where it belongs once another one is moved? One that its locator keeps
    beside or on a plot; and a twin that the layout does not move itself while it moves its twin: they
    share one frame, so putting it back to its own place would take the twin along."""
    if not isinstance(artist, matplotlib.axes.Axes):
        return False
    moved = [targets[n] for n in targets if n in fig._panelist_placed or any(offsets[n])]
    twins = [a for a in moved if a in _twinned(artist)]
    return _follower(artist) or bool(twins and artist not in moved)


def _allocated(ax):
    """The rect an Axes is given, in fractions of the figure that holds it: by its own locator while
    that is on, else the position set on it."""
    # Only the locators _own_locators lists disagree with the position.
    if id(ax) in _own_locators(ax.get_figure(root=True)) and ax.get_axes_locator() is not None:
        return _located(ax)
    return tuple(ax.get_position(original=True).bounds)


def _put_axes(ax, bounds):
    """Put an Axes at `bounds` (fractions of the figure that holds it), taking it off a locator that
    would put it elsewhere at draw time (_locators gives it back on the next apply)."""
    if id(ax) in _own_locators(ax.get_figure(root=True)):
        ax.set_axes_locator(None)
    ax.set_position(bounds)


def _page(fig, w_in, h_in, targets, frame):
    """Resize the figure to the page, remembering the script's own size the first time, then put
    every artist in figure coordinates that no target covers (plots, texts, legends) where it sat in
    mm from the top-left corner.
    """
    # Keep the script's own figure size once, then set the page size.
    if not hasattr(fig, "_panelist_own_size"):
        fig._panelist_own_size = tuple(fig.get_size_inches())
    fig.set_size_inches(w_in, h_in)
    # Artists bound to targets are placed by the layout itself; `seen` keeps each other artist's own
    # position, from the first apply, so every apply computes from the script's own figure.
    bound = {id(o) for o in targets.values()}
    seen = fig.__dict__.setdefault("_panelist_own_place", {})
    # a layout engine the layout keeps (layout_engine "keep") places the plots and subfigures
    # itself: setting a position would take that plot out of its layout, so they are left to it
    engine = isinstance(
        fig.get_layout_engine(),
        (
            matplotlib.layout_engine.ConstrainedLayoutEngine,
            matplotlib.layout_engine.TightLayoutEngine,
        ),
    )
    # Plots and subfigures (unless that engine places them), then figure texts and legends: each
    # keeps its mm on the page.
    if not engine:
        _keep_unbound_plots(fig, bound, frame)
        _keep_subfigures(fig, seen, frame)
    _keep_unbound_texts(fig, bound, seen, frame)
    _keep_unbound_legends(fig, bound, seen, frame)


def _keep_unbound_plots(fig, bound, frame):
    """Put the plots no target names, drawn on the figure itself (a subfigure's plots move with
    their subfigure), at the mm on the page where the script put them."""
    for ax in fig.axes:
        # Named plots are placed by the layout; a subfigure's plots move with their subfigure, and
        # one that its locator keeps beside another plot moves with that plot.
        if id(ax) in bound or ax.get_figure(root=False) is not fig or _follower(ax):
            continue
        # From the position the script gave it, kept the first time.
        _put_axes(ax, _kept(fig, _axes_base(ax), frame))


def _keep_subfigures(fig, seen, frame):
    """Put each top-level subfigure at the mm on the page where the script put it, so all it draws
    (plots, title, legends) keeps theirs."""
    # Each top-level subfigure; an old matplotlib without bbox_relative leaves them all to scale.
    for sub in fig.subfigs:
        rel = getattr(
            sub, "bbox_relative", None
        )  # public Bbox of the subfigure in its parent's fractions
        if not isinstance(rel, matplotlib.transforms.Bbox):
            warnings.warn(
                "this matplotlib has no SubFigure.bbox_relative: subfigures scale with the page"
            )
            return
        # The subfigure's own box, kept the first time, moved to where it keeps its mm on the new
        # page.
        own = seen.setdefault(id(sub), (sub, tuple(rel.bounds)))[1]
        rel.set_points(matplotlib.transforms.Bbox.from_bounds(*_kept(fig, own, frame)).get_points())


def _keep_unbound_texts(fig, bound, seen, frame):
    """Put the figure texts no target names at the mm where the script put them. Texts the layout
    owns are redrawn anyway, and texts in other coordinates move with what they belong to."""
    # Only unnamed texts the script placed in figure coordinates.
    for text in fig.texts:
        if (
            id(text) in bound
            or (text.get_gid() or "").startswith(_GID)
            or text.get_transform() is not fig.transFigure
        ):
            continue
        # A text is a point: give it a zero size to convert it like a rect, and keep only its
        # corner.
        own = seen.setdefault(id(text), (text, tuple(text.get_position())))[1]
        text.set_position(_kept(fig, (*own, 0.0, 0.0), frame)[:2])


def _keep_unbound_legends(fig, bound, seen, frame):
    """Put the figure legends no target names, except those anchored to a plot (they move with it),
    with their anchor box at the mm where the script put it."""
    # Only unnamed legends that no plot carries and no kept engine keeps room for.
    for leg in fig.legends:
        if id(leg) in bound or _carried_by_axes(leg) or _by_engine(fig, leg):
            continue
        # The legend's anchor box in figure fractions, kept the first time.
        if id(leg) not in seen:
            seen[id(leg)] = (
                leg,
                tuple(leg.get_bbox_to_anchor().transformed(fig.transFigure.inverted()).bounds),
            )
        leg.set_bbox_to_anchor(_kept(fig, seen[id(leg)][1], frame), transform=fig.transFigure)


def _kept(fig, bounds, frame=(0.0, 0.0, 1.0, 1.0)):
    """A rect (x, y, w, h) in fractions of the script's own figure, as fractions of the page now:
    the script's figure sits on the page at `frame` (offset in mm from the top-left corner, scale),
    so with no frame it keeps its mm from the top-left corner and its size (the identity while the
    page is the script's own size)."""
    # The script's figure size and the page size now, in inches.
    (w0, h0), (w1, h1) = (
        getattr(fig, "_panelist_own_size", fig.get_size_inches()),
        fig.get_size_inches(),
    )
    ox, oy, sx, sy = frame
    x, y, w, h = bounds
    # How much one fraction of the script's figure is in fractions of the page, the frame's scale
    # included.
    kx, ky = w0 * sx / w1, h0 * sy / h1
    # Measure from the top-left corner (matplotlib measures from the bottom), add the frame's
    # offset, and turn the top back into matplotlib's bottom edge.
    left, top = ox / _MM_PER_INCH / w1 + x * kx, oy / _MM_PER_INCH / h1 + (1 - y - h) * ky
    return (left, 1 - top - h * ky, w * kx, h * ky)


def _twinned(ax):
    """An Axes and every Axes twinned with it (twinx, twiny): matplotlib gives them one position,
    so placing one moves them all."""
    # matplotlib keeps twins in a grouper; an Axes without one stands alone.
    grouper = getattr(ax, "_twinned_axes", None)
    return grouper.get_siblings(ax) if grouper is not None else [ax]


def _axes_base(ax):
    """Keep an Axes' own position (and whether its engine lays it out) before its first move, and
    its twins' at the same time: matplotlib moves twinned axes together, so a twin first met after
    the move would keep a moved base.
    """
    # First move of this Axes: keep its own position, and that of every Axes twinned with it, which
    # moves with it.
    if not hasattr(ax, "_panelist_base"):
        # Each twin is kept only once: the first kept base is the script's own.
        for a in _twinned(ax):
            if not hasattr(a, "_panelist_base"):
                a._panelist_base = tuple(a.get_position(original=True).bounds)
                _own_in_layout(a)
    # Every later call finds the base kept on the first.
    return ax._panelist_base


def _place(ax, rect):
    """Put an Axes at `rect` (fractions of the page), first keeping where the plotting code put it
    so that a later apply, or a layout without this placement, can start from the script's own
    position again."""
    # An Axes that its locator keeps beside or on another plot stays there (_locators says so).
    if _follower(ax):
        return
    fig = ax.get_figure(root=True)
    if _by_engine(fig, ax):
        fig._panelist_waiting.append((ax, rect, (0.0, 0.0)))
        return
    # Keep the source geometry: undo can remove the first absolute placement entirely.
    _axes_base(ax)
    _put_axes(ax, _on_page(ax, rect, back=True))


def _held(fig, targets):
    """The Axes no target names that a named plot holds, each with that plot: its frame lies inside
    the plot's frame in the script's figure (the innermost plot, when several hold it). That is what
    a library draws in the Axes it is given: nilearn's slices and their colorbar."""
    named = [o for o in targets.values() if isinstance(o, matplotlib.axes.Axes)]
    bound = {id(ax) for ax in named}
    tol = 1e-3  # a thousandth of the figure: frames that only just touch the plot's edge

    def home(ax):
        """Where the script put an Axes: kept before its first move, else where it still is."""
        return getattr(ax, "_panelist_base", None) or _allocated(ax)

    def inside(a, b):
        """Does rect `a` lie inside rect `b`?"""
        return all(b[i] - tol <= a[i] and a[i] + a[i + 2] <= b[i] + b[i + 2] + tol for i in (0, 1))

    out = []
    for ax in fig.axes:
        # A named plot is placed by the layout, a follower by its locator.
        if id(ax) in bound or _follower(ax):
            continue
        # The named plots of the same figure (or subfigure) around it; the smallest holds it.
        around = [
            p
            for p in named
            if p.get_figure(root=False) is ax.get_figure(root=False)
            and not _follower(p)
            and inside(home(ax), home(p))
        ]
        holder = min(around, key=lambda p: home(p)[2] * home(p)[3], default=None)
        # A twin shares its plot's position already.
        if holder is not None and not holder._twinned_axes.joined(holder, ax):
            out.append((ax, holder))
    return out


def _script_shows(fig, ax):
    """Is this Axes visible in the script's own figure, whatever a layout has hidden since?"""
    look, hidden = (fig.__dict__.get(k, {}) for k in ("_panelist_look", "_panelist_hidden"))
    if (id(ax), "visible") in look:
        return look[id(ax), "visible"][2]
    return hidden[id(ax)][1] if id(ax) in hidden else ax.get_visible()


def _library_parts(fig):
    """The Axes a library drew inside a plot it was given, by id. A locator of the library places at
    least one of them there (nilearn's slices); then all of them, their colorbar too, are parts of
    that plot, which takes them along (_carry)."""
    placed = {i for i, (_, _, follows) in _own_locators(fig).items() if not follows}
    parts = set()
    # The plot was there before its parts, and is no hidden helper (an ImageGrid keeps unused
    # colorbar Axes as large as the whole grid). Without a placed Axes there is nothing to look for.
    for i, plot in enumerate(fig.axes if placed else ()):
        if id(plot) in placed or not _script_shows(fig, plot):
            continue
        later = {id(ax) for ax in fig.axes[i + 1 :]}
        inside = {id(ax) for ax, _ in _held(fig, {"plot": plot})} & later
        if inside & placed:
            parts |= inside
    return parts


def _plot_name(ax, name_of):
    """What a plot is called by what it is, or None for one that is only counted; `name_of` holds the
    names of the plots before it, by id."""
    # A colorbar belongs to the plot it was drawn for, else to the first one it took room from.
    bar = getattr(ax, "_colorbar", None)
    if bar is not None:
        plots = [getattr(bar.mappable, "axes", None)]
        plots += getattr(ax, "_colorbar_info", {}).get("parents", [])
        plot = next((name_of[id(a)] for a in plots if id(a) in name_of), None)
        return f"{plot}.cbar" if plot else "cbar"
    # A twin belongs to the plot whose frame it shares (the shortest name: not another twin).
    twins = [name_of[id(a)] for a in _twinned(ax) if id(a) in name_of]
    if twins:
        return f"{min(twins, key=len)}.twin"
    # A label of the author's own, when it can be a name.
    label = str(ax.get_label())
    plain = label and not label.startswith("_") and all(c.isalnum() or c in "_-" for c in label)
    return label if plain else None


def _text_names(fig):
    """The figure texts that say something, as (name, text), by their kind and counted from 1
    (_figure_texts: "fig:suptitle", "fig:sub0:suptitle", "fig:text0")."""
    # The script's own words, also after a layout wrote others.
    written, found, count = fig.__dict__.get("_panelist_content", {}), [], 0
    for key, text in _figure_texts(fig).items():
        *sub, kind = key.split(":")[1:]
        if not written.get((id(text), "text"), (None, None, text.get_text()))[2].strip():
            continue
        if kind.startswith("text"):
            count += 1
            kind = f"text{count}"
        found.append((f"sub{int(sub[0][3:]) + 1}.{kind}" if sub else kind, text))
    return found


def _named(fig):
    """The plots, texts and legends of a figure by name, for a script whose author names none. A name
    depends on the plotting code alone, so it is the same in every run:

    - a plot: its label when it has a plain one (subplot_mosaic sets it), else ax1, ax2, ... in the
      order they were made; with .cbar, .twin or .inset after its plot's name for a colorbar, a twin
      and an inset, so adding one renames no other plot
    - a legend: .legend after its plot's name; the figure's own: legend
    - a figure text: suptitle, supxlabel, supylabel (sub1.suptitle in the first subfigure), else
      text1, text2, ... in the order they were made

    A name taken already gets 2, 3, ... at its end. A plot the script hides has no name, nor has what a
    library drew inside a plot it was given: that is part of the plot."""
    named, name_of, parts, counted = {}, {}, _library_parts(fig), 0

    def add(name, artist):
        """Name one artist, numbering a name that is taken."""
        n, free = 1, name
        while free in named:
            n += 1
            free = f"{name}{n}"
        named[free], name_of[id(artist)] = artist, free

    def add_plot(ax, name):
        """Name a plot, its legends (the current one first) and the insets it holds."""
        add(name, ax)
        name = name_of[id(ax)]
        others = [a for a in ax.artists if isinstance(a, matplotlib.legend.Legend)]
        for legend in [ax.get_legend(), *others]:
            if legend is not None:
                add(f"{name}.legend", legend)
        for inset in ax.child_axes:
            if isinstance(inset, matplotlib.axes.Axes):
                add_plot(inset, f"{name}.inset")

    for ax in fig.axes:
        if id(ax) in parts or not _script_shows(fig, ax):
            continue
        name = _plot_name(ax, name_of)
        counted += name is None
        add_plot(ax, name or f"ax{counted}")
    for name, text in _text_names(fig):
        add(name, text)
    for legend in fig.legends:
        add("legend", legend)
    return named


def _carry(fig, targets, shown={}):
    """Move what each named plot holds (_held) with it, and at its scale. A plot that is back where
    the script put it brings all of that back too. `shown`: where a kept layout engine had the plots
    that were moved from there (_past_engine), by id."""
    for ax, plot in _held(fig, targets):
        # A plot that never moved has moved nothing.
        if not hasattr(plot, "_panelist_base") and id(plot) not in shown:
            continue
        # The plot's frame before its move and now; the held Axes keeps its place in it.
        x0, y0, w0, h0 = shown[id(plot)] if id(plot) in shown else _axes_base(plot)
        x1, y1, w1, h1 = plot.get_position(original=True).bounds
        x, y, w, h = _axes_base(ax)
        kx, ky = w1 / w0, h1 / h0
        _put_axes(ax, (x1 + (x - x0) * kx, y1 + (y - y0) * ky, w * kx, h * ky))


def _carried_by_axes(leg):
    """Does this legend's anchor move with the Axes that drew it? Decided once, before the first
    move, by trying it: nudge the Axes and see whether the anchor follows. Any anchor transform
    built on the Axes (transAxes, the default for bbox_to_anchor, offset_copy(ax.transAxes, ...),
    transData) is carried; one in figure coordinates is not and moves on its own."""
    # Decided once and kept on the legend: the test moves the Axes and must not be repeated after a
    # layout moved it.
    if not hasattr(leg, "_panelist_carried"):
        owner, carried = leg.parent, False
        # Only a legend drawn by an Axes can be carried by one; a figure legend never is.
        if isinstance(owner, matplotlib.axes.Axes):
            before = leg.get_bbox_to_anchor().x0
            # The anchor moved with the Axes: it is carried.
            after = _nudged([owner], lambda: leg.get_bbox_to_anchor().x0)
            carried = bool(abs(after - before) > 1e-9)
        # Kept on the legend, so the test is never run again.
        leg._panelist_carried = carried
    return leg._panelist_carried


def _shift(fig, obj, dx, dy, targets=None, offsets=None):
    """Move obj by (dx, dy) figure fraction from its position before the first apply
    (idempotent)."""
    if _goes_along(fig, obj, targets or {}, offsets or {}):
        return
    # What a kept layout engine places or keeps room for: its own move is made after that engine
    # (_past_engine).
    placed = (matplotlib.axes.Axes, matplotlib.legend.Legend)
    if isinstance(obj, placed) and _by_engine(fig, obj):
        fig._panelist_waiting += [(obj, None, (dx, dy))] if dx or dy else []
        return
    # Whether the page is still the script's own size.
    own = tuple(getattr(fig, "_panelist_own_size", fig.get_size_inches())) == tuple(
        fig.get_size_inches()
    )
    if dx == 0 and dy == 0 and not hasattr(obj, "_panelist_base") and own:
        return  # never moved, page unchanged: nothing to restore, nothing to check
    # Each kind from its own position, kept on its first move.
    if isinstance(obj, matplotlib.axes.Axes):
        x, y, w, h = _on_page(obj, _axes_base(obj))
        if (
            obj.get_figure(root=False) is fig
        ):  # a plot of the page itself keeps its mm (a SubFigure's: its own frame)
            x, y, w, h = _kept(fig, (x, y, w, h))
        _put_axes(obj, _on_page(obj, (x + dx, y + dy, w, h), back=True))
    elif isinstance(obj, matplotlib.text.Text):
        _shift_text(fig, obj, dx, dy)
    elif isinstance(obj, matplotlib.legend.Legend) and _carried_by_axes(obj):
        owner = next(
            (offsets[n] for n, o in (targets or {}).items() if o is obj.parent), (0.0, 0.0)
        )
        _shift_carried_legend(fig, obj, dx - owner[0], dy - owner[1])
    # A legend anchored in figure coordinates: its own anchor box at its mm on the page now, plus the
    # offset.
    elif isinstance(obj, matplotlib.legend.Legend):
        if not hasattr(obj, "_panelist_base"):
            bb = obj.get_bbox_to_anchor().transformed(fig.transFigure.inverted())
            obj._panelist_base = tuple(bb.bounds)
        x, y, w, h = _kept(fig, obj._panelist_base)
        obj.set_bbox_to_anchor((x + dx, y + dy, w, h), transform=fig.transFigure)


def _shift_text(fig, obj, dx, dy):
    """Move a figure text by (dx, dy) figure fraction from its own position."""
    # a text in a plot's coordinates goes with its plot and its own move is refused by _check:
    # nothing is kept (a kept base would make the next apply refuse it)
    if obj.get_transform() is not fig.transFigure:
        return
    # The text's own position, kept on its first move.
    if not hasattr(obj, "_panelist_base"):
        seen = fig.__dict__.get("_panelist_own_place", {})
        obj._panelist_base = seen.get(id(obj), (obj, tuple(obj.get_position())))[1]
    # A title that the layout moves is no longer placed by a layout engine that it keeps.
    if hasattr(obj, "_autopos") and (dx or dy):
        obj._autopos = False
    # Where that point sits on the page now, plus the offset.
    x, y = _kept(fig, (*obj._panelist_base, 0.0, 0.0))[:2]
    obj.set_position((x + dx, y + dy))


def _shift_carried_legend(fig, obj, dx, dy):
    """Move a legend that its Axes carries by (dx, dy) figure fraction from where it is on that Axes:
    it follows the Axes already, so this is its own offset less the Axes'. The anchor keeps its own
    transform (and any point offset in it); the offset is converted through it."""
    # The anchor as the script set it (box and transform), kept once; without one a legend
    # anchors to its Axes' whole frame.
    if not hasattr(obj, "_panelist_base"):
        a = obj._bbox_to_anchor
        obj._panelist_base = (
            (tuple(a._bbox.bounds), a._transform)
            if a is not None
            else ((0.0, 0.0, 1.0, 1.0), obj.parent.transAxes)
        )
    # Move the anchor's corner by the offset in pixels, and convert it back to the anchor's own
    # coordinates.
    (x, y, w, h), t = obj._panelist_base
    px, py = t.transform((x, y))
    x, y = t.inverted().transform((px + dx * fig.bbox.width, py + dy * fig.bbox.height))
    obj.set_bbox_to_anchor((x, y, w, h), transform=t)


def _remember(text, tick_label=False):
    """Keep a text's style as the plotting code set it, once, so a later apply can start from it
    again. Texts the layout owns are made anew by every apply and need no memory. A tick label's
    colour and rotation belong to its axis's tick settings (labelcolor, labelrotation), restored
    there: they are not kept per label.
    """
    fig = text.get_figure(root=True)
    # A text without a figure has nothing to restore it on; texts the layout owns are made anew on
    # every apply.
    if fig is None or (text.get_gid() or "").startswith(_GID):
        return
    # The style the plotting code gave the text, kept the first time only: later applies see the
    # layout's style.
    seen = fig.__dict__.setdefault("_panelist_styled", {})
    if id(text) not in seen:
        seen[id(text)] = (
            text,
            text.get_fontsize(),
            text.get_fontweight(),
            text.get_fontstyle(),
            list(text.get_fontfamily()),
            None if tick_label else text.get_color(),
            None if tick_label else text.get_rotation(),
        )


def _remember_ticks(axis):
    """Keep an axis's tick label settings as the plotting code left them (size, font family and
    colour, for major and minor ticks), once, before a role style changes them through tick_params.
    A label whose colour differs from its axis's setting was coloured on its own by the script, and
    its colour is kept separately so it can be given back."""
    fig = axis.get_figure(root=True)
    # Each axis is remembered once.
    seen = fig.__dict__.setdefault("_panelist_ticks", {})
    if id(axis) not in seen:
        # An axis records only the tick settings that were set explicitly: the rest are rcParams
        # defaults ('inherit' label colour means the tick colour).
        rc = matplotlib.rcParams
        # The rcParams the axis falls back on: label size, font family and label colour.
        n = _rc_axis(axis)
        color = rc.get(f"{n}tick.labelcolor", "inherit")
        default = (
            rc.get(f"{n}tick.labelsize", "medium"),
            list(rc["font.family"]),
            rc[f"{n}tick.color"] if color == "inherit" else color,
        )
        # For major and minor ticks: the value the script set, else the default.
        seen[id(axis)] = (
            axis,
            *[
                (
                    kw.get("labelsize", default[0]),
                    kw.get("labelfontfamily", default[1]),
                    kw.get("labelcolor", default[2]),
                )
                for kw in (axis._major_tick_kw, axis._minor_tick_kw)
            ],
        )
        # Each existing tick label: keep its own style, and its colour when the script coloured it
        # apart from its axis.
        own = fig.__dict__.setdefault("_panelist_tick_colors", {})
        for which, ticks in (
            (1, axis.get_major_ticks()),
            (2, axis.get_minor_ticks()),
        ):  # labels styled one by one
            for tick in ticks:
                for label in (tick.label1, tick.label2):
                    _remember(label, tick_label=True)
                    if not matplotlib.colors.same_color(
                        label.get_color(), seen[id(axis)][which][2]
                    ):
                        own[id(label)] = (
                            label,
                            label.get_color(),
                        )  # its own colour, given back after the axis's


def _restore_styles(fig):
    """Give every text the layout styled its plotting-code style back, so that each apply starts
    from the script's own figure and a role the layout no longer sets leaves no trace."""
    # the axes' tick settings first (they restyle every existing tick label), then each text's own
    # style
    for axis, major, minor in fig.__dict__.get("_panelist_ticks", {}).values():
        axis.set_tick_params(
            which="major", labelsize=major[0], labelfontfamily=major[1], labelcolor=major[2]
        )
        axis.set_tick_params(
            which="minor", labelsize=minor[0], labelfontfamily=minor[1], labelcolor=minor[2]
        )
    # Tick labels the script coloured one by one get their own colour back after their axis's
    # colour.
    for label, color in fig.__dict__.get("_panelist_tick_colors", {}).values():
        label.set_color(color)
    # Then each text's own font; colour and rotation only where they were kept (not for tick labels,
    # whose axis owns them).
    for text, size, weight, style, family, color, rotation in fig.__dict__.get(
        "_panelist_styled", {}
    ).values():
        # Font size, weight, style and family always come back.
        text.set_fontsize(size)
        text.set_fontweight(weight)
        text.set_fontstyle(style)
        text.set_fontfamily(family)
        # Colour and rotation only where they were kept (not for tick labels).
        if color is not None:
            text.set_color(color)
        if rotation is not None:
            text.set_rotation(rotation)


def _style_text(text, st):
    """Apply a text style (size, weight, style, family, colour, rotation; each optional) to one
    text, keeping the text's own style first so it can be restored."""
    # Keep the plotting code's style before the first change; an empty style changes nothing.
    if st:
        _remember(text)
    # Set only the keys the style gives; the others stay as the script drew them.
    if "size" in st:
        text.set_fontsize(st["size"])
    if "weight" in st:
        text.set_fontweight(st["weight"])
    # Italic or upright, the font family list, the colour and the rotation, when given.
    if "style" in st:
        text.set_fontstyle(st["style"])
    if "family" in st:
        text.set_fontfamily(st["family"])
    if "color" in st:
        text.set_color(st["color"])
    if "rotation" in st:
        text.set_rotation(st["rotation"])


def _style_legend(leg, st, title_st):
    """Style a legend's labels with `st` (the legend role) and its title with `title_st` (the
    legend_title role)."""
    # Every entry label takes the legend style; the title its own, when given.
    for tx in leg.get_texts():
        _style_text(tx, st)
    if title_st:
        _style_text(leg.get_title(), title_st)


def _style_axes(ax, roles):
    """Style an Axes' own texts by role; tick labels through the axis, so later ticks keep the
    style."""
    # All three titles an Axes can have: centre, left and right.
    if "title" in roles:
        for tx in (ax.title, getattr(ax, "_left_title", None), getattr(ax, "_right_title", None)):
            if tx is not None:
                _style_text(tx, roles["title"])
    # The label of every axis, a 3D plot's z axis included.
    if "axis_label" in roles:
        for axis in (ax.xaxis, ax.yaxis, getattr(ax, "zaxis", None)):
            if axis is not None:
                _style_text(axis.label, roles["axis_label"])
    # Tick labels are styled through the axes' tick settings, so ticks matplotlib makes later (after
    # a zoom or a new locator) get the style too; each axis's settings are remembered first.
    if "tick_label" in roles:
        st = roles["tick_label"]
        # Tick label size, font family and colour, set as tick settings.
        kw = {}
        if "size" in st:
            kw["labelsize"] = st["size"]
        # A font family list for the tick labels, and their colour (rotation is per axis).
        if "family" in st:
            kw["labelfontfamily"] = st["family"]
        if "color" in st:  # rotation of tick labels is per axis: ticks.<axis>.rotation
            kw["labelcolor"] = st["color"]
        # Remember each axis's tick label settings first, then set them for all ticks, major and
        # minor.
        if kw:
            for axis in (ax.xaxis, ax.yaxis, getattr(ax, "zaxis", None)):
                if axis is not None:
                    _remember_ticks(axis)
                    # The offset text's own style is kept here too, before the tick settings
                    # change: matplotlib gives it the tick labels' colour itself, so kept after
                    # them it would be remembered in the layout's colour and never go back.
                    _remember(axis.get_offset_text())
            # One call styles the tick labels of both axes, major and minor.
            ax.tick_params(axis="both", which="both", **kw)
        # The offset text (the '1e3' at an axis end) is styled like the tick labels.
        for axis in (ax.xaxis, ax.yaxis, getattr(ax, "zaxis", None)):
            if axis is not None:
                _style_text(axis.get_offset_text(), st)
    # The plot's own legend, by the legend roles.
    leg = ax.get_legend()
    if leg is not None and ("legend" in roles or "legend_title" in roles):
        _style_legend(leg, roles.get("legend", {}), roles.get("legend_title", {}))
    if "annotation" in roles:  # notes: ax.text and ax.annotate
        for tx in ax.texts:
            _style_text(tx, roles["annotation"])
    for m in (*ax.images, *ax.collections):  # a colorbar drawn for this Axes: its label and ticks
        cb = getattr(m, "colorbar", None)
        if cb is not None and cb.ax is not ax:
            _style_axes(cb.ax, {r: roles[r] for r in ("axis_label", "tick_label") if r in roles})


def _axes_in(artist):
    """Every Axes under a figure, a subfigure or an Axes (its insets), in the order
    `findobj(Axes)` gives them: an artist's children first, then the artist itself. Only figures
    and Axes hold Axes, so only those are walked; findobj visits every line, tick and text of the
    figure for the same list, and every apply asks for it several times."""
    found = []
    # What a figure or an Axes holds that can hold Axes itself: subfigures and Axes (insets).
    for child in artist.get_children():
        if isinstance(child, (matplotlib.axes.Axes, matplotlib.figure.FigureBase)):
            found += _axes_in(child)
    # Then the artist itself, when it is an Axes (a figure is not listed).
    if isinstance(artist, matplotlib.axes.Axes):
        found.append(artist)
    return found


def _figures_in(fig):
    """A figure's subfigures, at every depth, and then the figure itself: the order of
    `findobj(FigureBase)`, without visiting what the figures hold."""
    found = []
    # Each subfigure's own subfigures come before it, and the figure asked about comes last.
    for sub in fig.subfigs:
        found += _figures_in(sub)
    return found + [fig]


def _style_figure(fig, roles, named):
    """Every text in the figure (styles.all_text): every Axes, and in the figure and its subfigures
    the titles (suptitle: title; supxlabel, supylabel: axis_label), legends and other texts
    (annotation). Texts the layout owns and named Text targets are left to their own role."""
    # Named Text targets are styled by their own role, after this.
    named = {id(x) for x in named}
    # Every Axes, also those in subfigures, by the same rules as a named one.
    for ax in _axes_in(fig):
        _style_axes(ax, roles)
    # Then the figure and each subfigure: their figure-level titles and texts by kind, and their
    # legends.
    for f in _figures_in(fig):
        sup = {
            id(getattr(f, "_suptitle", None)): "title",
            id(getattr(f, "_supxlabel", None)): "axis_label",
            id(getattr(f, "_supylabel", None)): "axis_label",
        }
        # A figure-level title takes its role, any other figure text the annotation role; named Text
        # targets and the layout's own texts are skipped.
        for tx in f.texts:
            role = sup.get(id(tx), "annotation")
            if id(tx) not in named and not (tx.get_gid() or "").startswith(_GID) and role in roles:
                _style_text(tx, roles[role])
        # Figure and subfigure legends take the legend roles.
        for leg in f.legends:
            if "legend" in roles or "legend_title" in roles:
                _style_legend(leg, roles.get("legend", {}), roles.get("legend_title", {}))


def _legend_own(fig, leg):
    """The plotting code's legend, kept the first time: columns, frame, title text and corner."""
    return fig.__dict__.setdefault("_panelist_legends", {}).setdefault(
        id(leg),
        (
            leg,
            getattr(leg, "_ncols", 1),
            leg.get_frame_on(),
            leg.get_title().get_text(),
            _corner(leg),
        ),
    )


def _key_artists(leg):
    """Everything a legend draws in its keys (lines, patches, collections). One key can be several
    artists: an error bar's is a line, a marker, caps and bars, of which `legend_handles` holds only
    the first."""
    kinds = (
        matplotlib.lines.Line2D,
        matplotlib.patches.Patch,
        matplotlib.collections.Collection,
    )
    # The legend's own frame is a patch too, but no key.
    frame = leg.get_frame()
    return [a for a in leg.findobj(lambda a: isinstance(a, kinds)) if a is not frame]


def _legend_ncols(leg, n):
    """Lay a legend out in n columns. Legend.set_ncols only stores the number (the columns are built
    when the legend is made), so its entries are dealt over new columns here, as matplotlib does it:
    in order, the first columns one longer when they do not divide evenly. The entries themselves,
    each key with everything it draws and its label, stay the ones the script made."""
    # Already in n columns: nothing to deal.
    if getattr(leg, "_ncols", None) == n:
        return
    # The box that holds the columns, each a box of entries, is private: a matplotlib without it
    # keeps the script's columns.
    columns = getattr(leg, "_legend_handle_box", None)
    if columns is None:
        warnings.warn(
            "layout legends: this matplotlib cannot lay a legend out again; its columns are left as drawn"
        )
        return
    entries = [entry for column in columns.get_children() for entry in column.get_children()]
    size, longer = divmod(len(entries), n)
    dealt = []
    for i in range(min(n, len(entries))):
        # Each new column is packed like the script's first one.
        like, take = columns.get_children()[0], size + (i < longer)
        column = matplotlib.offsetbox.VPacker(
            pad=like.pad, sep=like.sep, align=like.align, children=entries[:take]
        )
        column.set_figure(leg.get_figure(root=False))
        column.axes = leg.axes
        dealt, entries = [*dealt, column], entries[take:]
    columns._children = dealt
    leg.set_ncols(n)


def _legend(fig, leg, spec):
    """A legend's columns, frame, title and corner, remembering the plotting code's the first
    time."""
    # Keep the plotting code's legend first, then set only what the layout gives.
    _legend_own(fig, leg)
    # Columns, frame, title and corner, each only when the layout sets it.
    if "ncols" in spec:
        _legend_ncols(leg, spec["ncols"])
    if "frame" in spec:
        leg.set_frame_on(spec["frame"])
    # A new title, and a corner (a matplotlib location such as 'upper right').
    if "title" in spec:
        leg.set_title(spec["title"])
    if "loc" in spec:
        leg.set_loc(spec["loc"])


def _restore_legends(fig, columned=()):
    """The plotting code's legends back; the columns only of the legends the layout does not lay out
    in columns again right after (`columned`), so an unchanged layout never deals them anew."""
    # Legends whose columns the layout sets again right after keep their current box; the others get
    # the script's columns.
    keep = {id(leg) for leg in columned}
    for own in list(fig.__dict__.get("_panelist_legends", {}).values()):
        # Frame, title and corner always come back; the layout sets its own after.
        leg, ncols, frame, title, corner = own
        # Columns only for legends the layout does not lay out again right after.
        if id(leg) not in keep:
            _legend_ncols(leg, ncols)
        leg.set_frame_on(frame)
        leg.set_title(title)
        _set_corner(leg, corner)


def _owned(fig):
    """The texts and shapes the layout owns: the figure's own texts and artists that carry its gid
    prefix (every one is made with fig.text or fig.add_artist, so nothing else needs a look)."""
    return [a for a in [*fig.texts, *fig.artists] if (a.get_gid() or "").startswith(_GID)]


def _owned_zorder(fig, key, z):
    """The z-order of a shape or text the layout owns (found by its gid)."""
    # An inset shape is several artists under one gid (its box and its lines): all of them.
    for a in _owned(fig):
        if a.get_gid() == _GID + key:
            a.set_zorder(z)


def _clear_owned_texts(fig):
    """Remove the previous document's text set before creating the current set."""
    # Every apply removes the layout's own texts and shapes and draws the current ones.
    for a in _owned(fig):
        a.remove()


def _owned_text(fig, key, text, st, ha, va, anchor=None, at=None, box=None):
    """Create a text belonging to the current layout, separate from the source's texts; `box` (fill,
    edge, pad in points) draws it in a box."""
    # An anchored text is an annotation at a point of its plot's frame, offset in points, so it
    # moves with the plot.
    if anchor is not None:
        # The anchor's Axes, the point in fractions of its frame, and the offset in points.
        target, point, offset_pt = anchor
        a = Annotation(
            text,
            xy=point,
            xycoords=target,
            xytext=offset_pt,
            textcoords="offset points",
            ha=ha,
            va=va,
            annotation_clip=False,
        )
        # Added to the figure rather than its Axes, and not clipped, so it can sit outside the plot
        # frame like a panel letter.
        fig.add_artist(a)
    else:
        # Otherwise a figure text at a fixed point of the page.
        a = fig.text(at[0], at[1], text, ha=ha, va=va)
    # The gid marks it as the layout's own (see _clear_owned_texts).
    a.set_gid(_GID + key)
    _style_text(a, st)
    # The box's padding is given in points; matplotlib's square box takes it as a fraction of the
    # font size.
    if box is not None:
        fill, edge, pad_pt = box
        a.set_bbox(
            {
                "boxstyle": f"square,pad={pad_pt / a.get_fontsize():.4f}",
                "facecolor": fill,
                "edgecolor": edge,
                "linewidth": 0.5,
            }
        )
    # The text, for callers that set more on it (such as its z-order).
    return a


def _view(ax, xlim, ylim):
    """Set a plot's limits (a crop), remembering the plotting code's own the first time: its own and
    those of every plot sharing an axis with it, before any of them changes (a shared axis carries a
    crop to its siblings). Shared plots have one view; when the layout crops two of them, the later
    crop wins."""
    fig = ax.get_figure(root=True)
    # Remember the limits of this plot and every plot sharing an axis with it, before the crop
    # changes them all.
    seen = fig.__dict__.setdefault("_panelist_views", {})
    uncropped = fig.__dict__.setdefault("_panelist_uncropped", {})
    for a in (
        ax,
        *ax.get_shared_x_axes().get_siblings(ax),
        *ax.get_shared_y_axes().get_siblings(ax),
    ):
        # The limits this apply found before its first crop of the plot, in the scales the layout
        # sets: what the editor shows as the plot's own limits and a crop's reset grows back to.
        uncropped.setdefault(id(a), (a, a.get_xlim(), a.get_ylim()))
        if id(a) not in seen:
            seen[id(a)] = (
                a,
                a.get_xlim(),
                a.get_ylim(),
                a.get_autoscalex_on(),
                a.get_autoscaley_on(),
            )
    # Set only the limits the layout gives; the other axis keeps the script's.
    if xlim is not None:
        ax.set_xlim(xlim)
    if ylim is not None:
        ax.set_ylim(ylim)


def _restore_views(fig):
    """Give every plot whose limits the layout set the plotting code's limits and autoscale settings
    back, before the layout's current views are set again."""
    # The limits before this apply's crops are noted again by _view.
    fig.__dict__["_panelist_uncropped"] = {}
    for ax, xlim, ylim, auto_x, auto_y in fig.__dict__.get("_panelist_views", {}).values():
        # An axis whose scale the layout has changed is left alone: _restore_scales has given its
        # limits back already, and the layout's scale may have moved them since (the script's
        # linear limits would be wrong on a log axis; what was kept for it here may be that
        # scale's limits). Autoscale last, since setting limits turned it off.
        if not _rescaled(fig, ax, "x"):
            ax.set_xlim(xlim)
            ax.set_autoscalex_on(auto_x)
        if not _rescaled(fig, ax, "y"):
            ax.set_ylim(ylim)
            ax.set_autoscaley_on(auto_y)


def _rescaled(fig, ax, name):
    """Whether the layout has changed the scale of this plot's `name` axis ("x" or "y"), or of a
    plot sharing that axis with it (they share the scale and the limits): _scale kept the script's
    scale and limits for it, and _restore_scales gives them back."""
    return (
        _kept_shared(fig.__dict__.get("_panelist_scales", {}), getattr(ax, name + "axis"))
        is not None
    )


_CONTENT = {
    "text": (lambda o: o.get_text(), lambda o, s: o.set_text(s)),
    "title": (lambda o: o.get_title(), lambda o, s: o.set_title(s)),
    "xlabel": (lambda o: o.get_xlabel(), lambda o, s: o.set_xlabel(s)),
    "ylabel": (lambda o: o.get_ylabel(), lambda o, s: o.set_ylabel(s)),
}


def _content(fig, obj, key, text):
    """Write `text` over one of the script's texts, remembering the script's own the first time."""
    # Keep the script's own string the first time (by object and kind of text), then write the
    # layout's.
    get, put = _CONTENT[key]
    fig.__dict__.setdefault("_panelist_content", {}).setdefault(
        (id(obj), key), (obj, key, get(obj))
    )
    put(obj, text)


def _figure_texts(fig):
    """The figure's texts by kind, for the ones no target has to name: fig:suptitle, fig:supxlabel,
    fig:supylabel, the same for each top-level subfigure (fig:sub0:suptitle, ...), and fig:text0,
    fig:text1, ... for the other figure texts in drawing order (the layout's own texts left out). A
    figure has one of each kind, so those keys are stable; fig:text<i> shifts when the script adds a
    figure text before it."""
    # Texts found by kind, then the remaining figure texts by their order.
    out = {}

    def kinds(f, prefix):
        """Add the suptitle, supxlabel and supylabel of figure or subfigure `f` to `out`, under
        `prefix` + kind."""
        for kind in ("suptitle", "supxlabel", "supylabel"):
            t = getattr(f, "_" + kind, None)  # set by Figure.suptitle and friends; None until then
            if not isinstance(t, matplotlib.text.Text):
                # matplotlib keeps the Text object only in that private attribute; should it go,
                # find the one figure text whose string is the public getter's (get_suptitle, ...):
                # ambiguous or empty means none
                said = getattr(f, "get_" + kind, lambda: "")()
                same = [
                    x
                    for x in f.texts
                    if said and x.get_text() == said and not (x.get_gid() or "").startswith(_GID)
                ]
                t = same[0] if len(same) == 1 else None
            if t is not None:
                # Found by either route: record it under its kind.
                out[prefix + kind] = t

    # The figure's own titles, then those of each top-level subfigure.
    kinds(fig, "fig:")
    for i, sub in enumerate(fig.subfigs):
        kinds(sub, f"fig:sub{i}:")
    # Every other figure text, except the layout's own, numbered in drawing order.
    taken = {id(t) for t in out.values()}
    others = [
        t for t in fig.texts if id(t) not in taken and not (t.get_gid() or "").startswith(_GID)
    ]
    out.update((f"fig:text{i}", t) for i, t in enumerate(others))
    return out


def _figure_content(fig, key, text):
    """Write `text` over the figure text `key` (see _figure_texts); a figure without that text is
    left as it is."""
    # A figure that lacks the text (the script changed) gets a warning, not an error.
    obj = _figure_texts(fig).get(key)
    if obj is None:
        warnings.warn(f"layout content {key!r}: this figure draws no such text; left as it is")
        return
    # The figure text found: write over it like any other text.
    _content(fig, obj, "text", text)


def _restore_content(fig):
    """Give every text the layout wrote over its plotting-code string back, before the layout's
    current content is written again."""
    for obj, key, text in fig.__dict__.get("_panelist_content", {}).values():
        _CONTENT[key][1](obj, text)


def _hide(fig, obj):
    """Hide a target the layout removes, remembering the plotting code's visibility the first
    time."""
    # Keep the plotting code's visibility once, then hide the target.
    seen = fig.__dict__.setdefault("_panelist_hidden", {})
    seen.setdefault(id(obj), (obj, obj.get_visible()))
    obj.set_visible(False)


def _restore_hidden(fig):
    """Make everything the layout hid as visible (or not) as the plotting code left it, before the
    layout hides its current set again."""
    for obj, visible in fig.__dict__.get("_panelist_hidden", {}).values():
        obj.set_visible(visible)


_DASH = {"solid": "-", "dashed": "--", "dotted": ":"}
_HEADS = {"end": "-|>", "start": "<|-", "both": "<|-|>"}


def _owned_shape(fig, key, kind, xy, st):
    """Create a shape belonging to the current layout, in figure fractions: a line or arrow from
    (x0, y0) to (x1, y1), or a box or ellipse in (x, y, w, h)."""
    # The stroke, with black solid 1 pt lines when the style leaves them out.
    color, lw, ls = (
        st.get("color", "#000000"),
        st.get("width_pt", 1.0),
        _DASH[st.get("dash", "solid")],
    )
    # A line between the two points, in figure fractions.
    if kind == "line":
        a = matplotlib.lines.Line2D(
            [xy[0], xy[2]],
            [xy[1], xy[3]],
            transform=fig.transFigure,
            color=color,
            linewidth=lw,
            linestyle=ls,
        )
    # An arrow between the two points; its head grows with the line width, and it is not shortened
    # at its ends.
    elif kind == "arrow":
        a = matplotlib.patches.FancyArrowPatch(
            (xy[0], xy[1]),
            (xy[2], xy[3]),
            transform=fig.transFigure,
            arrowstyle=_HEADS[st.get("heads", "end")],
            mutation_scale=4 + 3 * lw,
            shrinkA=0,
            shrinkB=0,
            color=color,
            linewidth=lw,
            linestyle=ls,
        )
    # A box or an ellipse in the rect (x, y, w, h); an ellipse is given by its centre and size.
    else:
        # Outline and fill (none by default) in figure fractions.
        kw = {
            "transform": fig.transFigure,
            "edgecolor": color,
            "facecolor": st.get("fill", "none"),
            "linewidth": lw,
            "linestyle": ls,
        }
        a = (
            matplotlib.patches.Rectangle((xy[0], xy[1]), xy[2], xy[3], **kw)
            if kind == "rect"
            else matplotlib.patches.Ellipse(
                (xy[0] + xy[2] / 2, xy[1] + xy[3] / 2), xy[2], xy[3], **kw
            )
        )
    # The gid marks it as the layout's own (see _clear_owned_texts).
    a.set_gid(_GID + key)
    fig.add_artist(a)
    return a


def _owned_inset(fig, key, inset, parent, region, st):
    """A box on `parent` around `region` (data [x0, y0, x1, y1]; None: the inset's limits) and two
    lines from it to the `inset` plot, joining the corners that face each other so the lines never
    cross. In the plots' own coordinates, so it follows both through moves and crops."""
    # The stroke, with black solid 0.75 pt lines when the style leaves them out.
    color, lw, ls = (
        st.get("color", "#000000"),
        st.get("width_pt", 0.75),
        _DASH[st.get("dash", "solid")],
    )
    # Without a region, the box marks what the inset plot shows.
    if region is None:
        (x0, x1), (y0, y1) = inset.get_xlim(), inset.get_ylim()
    else:
        x0, y0, x1, y1 = region
    # The box in the parent's data coordinates, so it follows the parent's moves and crops.
    box = matplotlib.patches.Rectangle(
        (min(x0, x1), min(y0, y1)),
        abs(x1 - x0),
        abs(y1 - y0),
        transform=parent.transData,
        fill=False,
        edgecolor=color,
        linewidth=lw,
        linestyle=ls,
    )
    box.set_gid(_GID + key)
    fig.add_artist(box)
    # The region corners and inset corners to join, in order, so the lines do not cross.
    corners = [(x, y) for x in (x0, x1) for y in (y0, y1)]  # data, on the parent
    joins = _inset_joins(fig, parent, inset, corners)
    # Each line runs from the parent's data coordinates to the inset's frame, so both ends follow
    # their plot.
    for corner, end in joins:
        line = matplotlib.patches.ConnectionPatch(
            xyA=corner,
            coordsA=parent.transData,
            xyB=end,
            coordsB=inset.transAxes,
            color=color,
            linewidth=lw,
            linestyle=ls,
        )
        # Every part of the inset shape carries the same gid, so all of it is replaced together.
        line.set_gid(_GID + key)
        fig.add_artist(line)


_LINESTYLES = {"solid": "-", "dashed": "--", "dotted": ":", "dashdot": "-."}


def _inset_joins(fig, parent, inset, corners):
    """The pairs (region corner in the parent's data coordinates, inset corner as a fraction of
    its frame) an inset shape joins with lines: the two region corners on the side facing the
    inset and the two inset corners facing back, each pair sorted along that side so the lines
    do not cross."""
    # To choose which corners to join, compare the region and the inset in figure fractions.
    inv = fig.transFigure.inverted()
    at = [
        tuple(inv.transform(parent.transData.transform(c))) for c in corners
    ]  # the same, figure fractions
    ib = inset.get_position()
    # The inset's corners, as fractions of its frame and as figure fractions.
    ends = [
        ((fx, fy), (ib.x0 + fx * ib.width, ib.y0 + fy * ib.height))
        for fx in (0, 1)
        for fy in (0, 1)
    ]
    # From the region's centre to the inset's centre: the larger component says on which side the
    # inset lies.
    rx, ry = sum(p[0] for p in at) / 4, sum(p[1] for p in at) / 4
    dx, dy = ib.x0 + ib.width / 2 - rx, ib.y0 + ib.height / 2 - ry
    h = abs(dx) >= abs(dy)  # the inset lies beside the region (else above or below it)
    k = 0 if h else 1  # the figure axis that separates them
    near = (
        max if (dx if h else dy) > 0 else min
    )  # the region's side facing the inset, and the inset's facing back
    far = min if near is max else max
    # The two region corners on the side facing the inset and the two inset corners facing back,
    # each pair sorted along that side, so the lines join them in order and do not cross.
    side_r = sorted(
        [i for i in range(4) if at[i][k] == near(p[k] for p in at)], key=lambda i: at[i][1 - k]
    )
    side_i = sorted(
        [i for i in range(4) if ends[i][1][k] == far(e[1][k] for e in ends)],
        key=lambda i: ends[i][1][1 - k],
    )
    # Pair them in order along the side.
    return [(corners[r], ends[i][0]) for r, i in zip(side_r, side_i)]


def _lines_by_key(ax):
    """Each line of a plot by its key: its label when it has one, unique in the plot; else "#<n>"
    (drawing order). "#<n>" keys are reserved for that: a label like "#1" counts as no label, so no
    two lines share a key.
    """
    # A label is usable as a key when it is shown in legends (no leading '_'), is not a reserved '#'
    # key and is unique.
    labels = [ln.get_label() for ln in ax.lines]
    usable = lambda lab: not lab.startswith(("_", "#")) and labels.count(lab) == 1  # noqa: E731
    return {
        (lab if usable(lab) else f"#{i}"): ln for i, (ln, lab) in enumerate(zip(ax.lines, labels))
    }


def _legend_keys(fig, ax):
    """The legend keys that stand for a plot's lines, by label: in the plot's own legend and in
    figure legends."""
    keys = {}
    # The plot's legend and every figure and subfigure legend: their line keys (handles with a
    # marker) by label text.
    for leg in [ax.get_legend(), *fig.legends, *(lg for sf in fig.subfigs for lg in sf.legends)]:
        if leg is not None:
            for text, handle in zip(leg.texts, leg.legend_handles):
                # Only keys that draw a line or marker (they have set_marker) stand for a line.
                if hasattr(handle, "set_marker"):
                    keys.setdefault(text.get_text(), []).append(handle)
    return keys


def _series(fig, ax, per):
    """A plot's lines one by one (colour, line style and width, marker and its size); the legend key
    of the same label follows. Through _put, so a setting the layout drops gives the script's value
    back."""
    # The plot's lines by key, and every legend key by its label.
    lines = _lines_by_key(ax)
    keys = _legend_keys(fig, ax)
    for key, st in per.items():
        line = lines.get(key)
        # A key the plot no longer has (the script changed): warn and go on with the others.
        if line is None:
            warnings.warn(f"layout series: the plot has no line {key!r}; left as it is")
            continue
        # The line and the legend keys standing for it get the same settings, so the legend matches.
        for obj in [line, *keys.get(line.get_label(), [])]:
            # A colour colours the line and its markers alike (lines and line keys have markers).
            if "color" in st:
                props = ("color",)
                if hasattr(obj, "set_markerfacecolor"):
                    props = ("color", "markerfacecolor", "markeredgecolor")
                # The script's three colours are kept before any of them changes: a marker the
                # script did not colour reports its line's colour, so read after the line was
                # coloured it would be kept as the layout's colour and never go back.
                for prop in props:
                    _keep(fig, obj, prop)
                for prop in props:
                    _put(fig, obj, prop, st["color"])
            # Line style by name, width, marker ('none': no marker) and marker size.
            if "linestyle" in st:
                _put(fig, obj, "linestyle", _LINESTYLES[st["linestyle"]])
            if "linewidth_pt" in st:
                _put(fig, obj, "linewidth", st["linewidth_pt"])
            # 'none' takes the marker away (matplotlib's empty marker).
            if "marker" in st:
                _put(fig, obj, "marker", "" if st["marker"] == "none" else st["marker"])
            if "markersize_pt" in st:
                _put(fig, obj, "markersize", st["markersize_pt"])


def _keep(fig, obj, prop):
    """Remember the plotting code's value of obj's `prop` (get_<prop>), the first time only, for
    _restore_look. _put does this itself; call it first for a property whose reported value follows
    another property that is about to change (a marker's colour follows its line's)."""
    # The first time this property of this object is kept, store the plotting code's value (a copy,
    # for arrays).
    seen = fig.__dict__.setdefault("_panelist_look", {})
    if (id(obj), prop) not in seen:
        v = getattr(obj, "get_" + prop)()
        if (
            prop == "linestyle"
            and v not in ("-", "None", " ", "")
            and hasattr(obj, "_unscaled_dash_pattern")
        ):
            v = (
                obj._unscaled_dash_pattern
            )  # the whole dash pattern: get_linestyle says "--" for any of them
        seen[(id(obj), prop)] = (obj, prop, v.copy() if hasattr(v, "copy") else v)


def _put(fig, obj, prop, value):
    """Set obj's `prop` (set_<prop>), remembering the plotting code's value the first time
    (_restore_look)."""
    # Keep the plotting code's value, then set the layout's.
    _keep(fig, obj, prop)
    getattr(obj, "set_" + prop)(value)


def _orig(fig, obj, prop):
    """The plotting code's own value of obj's `prop`, also while the look has changed it."""
    # The kept value when the property was changed, else the current one (still the script's).
    hit = fig.__dict__.get("_panelist_look", {}).get((id(obj), prop))
    return hit[2] if hit else getattr(obj, "get_" + prop)()


def _rc_axis(axis):
    """The rcParams prefix of an axis's ticks: "x" or "y"; a 3D plot's z axis draws x-type ticks (no
    ztick.* exists)."""
    return axis.axis_name if axis.axis_name in ("x", "y") else "x"


def _tick_default(axis, which, key):
    """The value a tick setting has when the plotting code never set it: matplotlib's rcParams
    default for that axis, tick size (`which`: major or minor) and key (size, width, tickdir,
    gridOn, label1On, label2On). Needed because an axis only records the tick settings that were set
    explicitly."""
    n, rc = _rc_axis(axis), matplotlib.rcParams
    # Tick length and width per tick size.
    if key in ("size", "width"):
        return rc[f"{n}tick.{which}.{key}"]
    # Tick direction is one setting for major and minor ticks.
    if key == "tickdir":
        return rc[f"{n}tick.direction"]
    # Grid lines are on when the grid is on and its rcParams include this tick size and this axis.
    if key == "gridOn":
        return bool(
            rc["axes.grid"]
            and rc["axes.grid.which"] in (which, "both")
            and rc["axes.grid.axis"] in (axis.axis_name, "both")
        )
    # label1On and label2On: labels on the first side (bottom, left) or the second (top, right).
    sides = ("bottom", "top") if n == "x" else ("left", "right")
    return rc[f"{n}tick.label{sides[0 if key == 'label1On' else 1]}"]


def _tick(fig, axis, which, key, value):
    """Set one tick setting of an axis (its ticks now and later), remembering the plotting code's
    the first time."""
    # Keep the plotting code's value of this setting the first time: the one it set, or the default
    # it got.
    seen = fig.__dict__.setdefault("_panelist_tick_look", {})
    if (id(axis), which, key) not in seen:
        kw = axis._major_tick_kw if which == "major" else axis._minor_tick_kw
        seen[(id(axis), which, key)] = (
            axis,
            which,
            key,
            kw[key] if key in kw else _tick_default(axis, which, key),
        )
    # Then set it for the axis's ticks, present and future, and note it as changed: only a changed
    # setting needs giving back (_restore_look).
    fig.__dict__.setdefault("_panelist_ticks_changed", set()).add((id(axis), which, key))
    axis.set_tick_params(which=which, **{key: value})


def _restore_look(fig):
    """Give back every tick setting and artist property the look and series settings changed, so a
    removed look setting shows the plotting code's value again."""
    # Tick settings first, then the properties set through _put. Only the tick settings changed
    # since they were last given back: the others still hold the plotting code's value, and giving
    # one back goes through every tick of its axis. The note is emptied once all are back.
    changed = fig.__dict__.get("_panelist_ticks_changed", set())
    for name, (axis, which, key, v) in fig.__dict__.get("_panelist_tick_look", {}).items():
        if name in changed:
            axis.set_tick_params(which=which, **{key: v})
    changed.clear()
    for obj, prop, v in fig.__dict__.get("_panelist_look", {}).values():
        getattr(obj, "set_" + prop)(v)


def _remember_tickers(fig, axis):
    """The plotting code's locators and formatter of an axis, kept once (ticks and scales change
    them)."""
    # Plots sharing an axis share its locators and formatter: they are kept once for all of them,
    # or the second plot would keep what the layout set through the first as the script's own.
    seen = fig.__dict__.setdefault("_panelist_tickers", {})
    if _kept_shared(seen, axis) is None:
        seen[id(axis)] = (
            axis,
            axis.get_major_locator(),
            axis.get_major_formatter(),
            axis.get_minor_locator(),
        )


def _sharing(axis):
    """This axis and the same axis of every plot that shares it (sharex, sharey, twins): they have
    one scale, one pair of limits, one set of locators and one formatter."""
    # The plots sharing this axis, itself included, each with its axis of that name. matplotlib
    # lists them for x and y; a 3D plot's z axis stands alone here.
    shared = getattr(axis.axes, f"get_shared_{axis.axis_name}_axes", None)
    plots = shared().get_siblings(axis.axes) if shared is not None else [axis.axes]
    return [getattr(a, axis.axis_name + "axis") for a in plots]


def _kept_shared(seen, axis):
    """What `seen` (a memory keyed by id(axis)) holds for this axis or for one sharing it; None when
    it holds nothing for any of them."""
    # The first of the sharing axes that was kept.
    for other in _sharing(axis):
        if id(other) in seen:
            return seen[id(other)]
    return None


def _scale(fig, ax, name, scale):
    """A plot axis's scale, remembering the plotting code's scale, limits, locators and formatter
    before the first change (set_*scale replaces the locators and may move the limits)."""
    # A plot without this axis (a z axis on a 2D plot): warn and skip.
    axis = getattr(ax, name + "axis", None)
    if axis is None:
        warnings.warn(f"layout ticks: this plot has no {name} axis; its scale is left as it is")
        return
    # Keep the locators and formatter, which a new scale replaces.
    _remember_tickers(fig, axis)
    seen = fig.__dict__.setdefault("_panelist_scales", {})
    # Kept once for all plots sharing the axis (they have one scale): the second plot would keep
    # the scale the layout set through the first as the script's own. The scale object itself is
    # kept: it carries symlog's linthresh, log's base.
    if _kept_shared(seen, axis) is None:
        _undo_crop(fig, ax, name)
        own = getattr(axis, "_scale", None) or axis.get_scale()
        seen[id(axis)] = (
            ax,
            name,
            own,
            tuple(getattr(ax, f"get_{name}lim")()),
            getattr(ax, f"get_autoscale{name}_on")(),
        )
    # Change the scale only when it differs, so an unchanged layout resets nothing.
    if axis.get_scale() != scale:
        getattr(ax, f"set_{name}scale")(scale)


def _undo_crop(fig, ax, name):
    """Give a plot axis the script's limits and autoscale setting back when it still carries a crop
    of an earlier apply. Views are given back after the scales, so _scale calls this before it
    keeps the axis's limits as the script's; from then on _restore_scales gives them back."""
    # What _view kept for this plot, and where in it this axis's limits are (a z axis has no views).
    kept = fig.__dict__.get("_panelist_views", {}).get(id(ax))
    at = {"x": 1, "y": 2}.get(name)
    if kept is None or at is None:
        return
    # Limits first, then autoscale: setting limits turns it off.
    getattr(ax, f"set_{name}lim")(kept[at])
    getattr(ax, f"set_autoscale{name}_on")(kept[at + 2])


def _restore_scales(fig):
    """Give every axis whose scale the layout changed its plotting-code scale back, with its
    locators, formatter, limits and autoscale setting (changing a scale replaces the locators and
    may move the limits).
    """
    tickers = fig.__dict__.get("_panelist_tickers", {})
    # Put the script's own scale object back when it was replaced, so its parameters come back with
    # it.
    for ax, name, scale, lim, auto in fig.__dict__.get("_panelist_scales", {}).values():
        axis = getattr(ax, name + "axis")
        if getattr(axis, "_scale", None) is not scale and axis.get_scale() != scale:
            getattr(ax, f"set_{name}scale")(scale)
        kept = _kept_shared(tickers, axis)
        if kept is not None:  # set_*scale put the scale's defaults in: the script's back
            _, major, formatter, minor = kept
            axis.set_major_locator(major)
            axis.set_major_formatter(formatter)
            axis.set_minor_locator(minor)
        # Last, the limits and autoscale setting the script had.
        getattr(ax, f"set_{name}lim")(lim)
        getattr(ax, f"set_autoscale{name}_on")(auto)


def _tick_overflow(step, low, high):
    """How many ticks a tick every `step` asks for between two limits, when that is more than
    matplotlib allows on one axis (Locator.MAXTICKS, 1000); None when the step fits. The one rule
    for the locator below and for the editor's edit service, which refuses such a step."""
    # Limits that are not finite numbers count as fitting: matplotlib deals with them.
    count = abs(high - low) / step
    return count if matplotlib.ticker.Locator.MAXTICKS < count < float("inf") else None


class _Every(matplotlib.ticker.MultipleLocator):
    """A tick every `step`, as matplotlib's MultipleLocator, unless that is more ticks than
    matplotlib allows on one axis: then automatic ticks, with a warning.

    MultipleLocator only logs past that limit and goes on making the ticks. A step far too small
    for the axis (0.5 on an axis that runs to a million) then draws for minutes and can use up the
    memory: in the editor, a figure that never appears.
    """

    def __init__(self, step):
        """A tick every `step` data units."""
        super().__init__(step)
        self._step = step  # kept here: MultipleLocator has no public way to read it back

    def tick_values(self, vmin, vmax):
        """The ticks between `vmin` and `vmax`: every step, or automatic ones (and a warning) when
        the step asks for too many."""
        count = _tick_overflow(self._step, vmin, vmax)
        if count is None:
            return super().tick_values(vmin, vmax)
        warnings.warn(
            f"layout ticks: a tick every {self._step:g} would be {count:,.0f} ticks between "
            f"{vmin:g} and {vmax:g}; automatic ticks are drawn instead"
        )
        # About ten ticks at round numbers, as matplotlib places them by default.
        auto = matplotlib.ticker.MaxNLocator(nbins=9, steps=[1, 2, 2.5, 5, 10])
        return auto.tick_values(vmin, vmax)


def _ticks(fig, ax, name, spec):
    """One plot axis's ticks (see AGENTS.md, `ticks`), remembering the plotting code's locators and
    formatter first."""
    axis = getattr(ax, name + "axis", None)  # xaxis, yaxis, zaxis (a 3D plot)
    if axis is None:
        warnings.warn(f"layout ticks: this plot has no {name} axis; left as it is")
        return
    T = matplotlib.ticker
    # Keep the plotting code's locators and formatter, then set where ticks go.
    _remember_tickers(fig, axis)
    # Where major ticks go: at these values, every `step`, or at most `max_n` of them.
    if "at" in spec:
        axis.set_major_locator(T.FixedLocator(spec["at"]))
    elif "step" in spec:
        axis.set_major_locator(_Every(spec["step"]))
    elif "max_n" in spec:  # at most N ticks: N - 1 intervals
        axis.set_major_locator(T.MaxNLocator(nbins=spec["max_n"] - 1))
    # How tick labels are written: a format, or decimals alone.
    fmt, d = spec.get("format"), spec.get("decimals")
    if fmt in (
        "percent",
        "fraction_percent",
    ):  # data already in percent (25 -> 25%), or fractions (0.25 -> 25%)
        axis.set_major_formatter(
            T.PercentFormatter(xmax=100 if fmt == "percent" else 1, decimals=d)
        )
    # Scientific notation: always a power-of-ten factor, written in math text.
    elif fmt == "sci":
        f = T.ScalarFormatter(useMathText=True)
        f.set_powerlimits((0, 0))
        axis.set_major_formatter(f)
    # A thousands separator, with the given decimals (none by default).
    elif fmt == "thousands":
        axis.set_major_formatter(T.StrMethodFormatter("{x:,.%df}" % (d or 0)))
    # Decimals alone: a fixed number of decimals.
    elif d is not None:
        axis.set_major_formatter(T.StrMethodFormatter("{x:.%df}" % d))
    # Minor ticks on (matplotlib chooses them) or off.
    if "minor" in spec:
        axis.set_minor_locator(T.AutoMinorLocator() if spec["minor"] else T.NullLocator())
    # Labels per side, for major and minor ticks: the first side (bottom, left) or the second (top,
    # right).
    for side, on in spec.get("labels", {}).items():
        key = "label1On" if side in ("bottom", "left") else "label2On"
        for which in ("major", "minor"):
            _tick(fig, axis, which, key, on)
    if "rotation" in spec:  # tick labels of this axis only (a role's rotation would turn both)
        for which in ("major", "minor"):
            _tick(fig, axis, which, "labelrotation", spec["rotation"])


def _restore_ticks(fig):
    """Give every axis whose ticks the layout changed its plotting-code locators and formatter
    back."""
    # Every axis whose ticks or scale changed gets the plotting code's tickers back.
    for axis, major, formatter, minor in fig.__dict__.get("_panelist_tickers", {}).values():
        axis.set_major_locator(major)
        axis.set_major_formatter(formatter)
        axis.set_minor_locator(minor)


def _plots(fig, exclude=()):
    """Every plot in the figure (and its subfigures), colorbars left out."""
    # Every Axes (also in subfigures) except colorbars, which matplotlib marks with `_colorbar`, and
    # the excluded ones.
    ex = {id(a) for a in exclude}
    return [a for a in _axes_in(fig) if not hasattr(a, "_colorbar") and id(a) not in ex]


def _axes_look(fig, ax, s):
    """Apply one look spec `s` to one plot: line, spine and tick widths, tick length and direction,
    which spines show, bar edges, the colour map, and Show/Hide for titles, axis labels, tick
    labels, the legend, grid lines and colorbars. Each change goes through _put or _tick, which
    remember the plotting code's value for _restore_look."""
    # Line, spine and tick strokes; then bar edges and the colour map; then what is shown.
    _look_strokes(fig, ax, s)
    _look_fills(fig, ax, s)
    # Show or hide each kind of element; a kind the spec does not name stays as the script drew it.
    _look_shown(fig, ax, s.get("show", {}))


def _look_strokes(fig, ax, s):
    """Apply a look spec's strokes to one plot: line width (legend keys too), which spines show
    and their width, tick length, width and direction."""
    # Line width of the plot's lines, and of its legend's line keys so they match.
    if "line_width_pt" in s:
        leg = ax.get_legend()
        keys = [
            h
            for h in (_key_artists(leg) if leg is not None else [])
            if isinstance(h, matplotlib.lines.Line2D)
        ]
        for line in (*ax.lines, *keys):  # the legend's keys too, so they match
            _put(fig, line, "linewidth", s["line_width_pt"])
    # Which spines show, and their width.
    for side, sp in ax.spines.items():
        if side in s.get("spines", {}):
            _put(fig, sp, "visible", s["spines"][side])
        # Spine width applies to every side, shown or not.
        if "spine_width_pt" in s:
            _put(fig, sp, "linewidth", s["spine_width_pt"])
    # Tick length (major ticks only, so minor ticks stay shorter), width and direction, for both
    # kinds of ticks.
    for axis in (ax.xaxis, ax.yaxis):
        for which in ("major", "minor"):
            if "tick_length_pt" in s and which == "major":
                _tick(fig, axis, which, "size", s["tick_length_pt"])
            # Tick width and direction for both kinds of ticks.
            if "tick_width_pt" in s:
                _tick(fig, axis, which, "width", s["tick_width_pt"])
            if "tick_direction" in s:
                _tick(fig, axis, which, "tickdir", s["tick_direction"])


def _look_fills(fig, ax, s):
    """Apply a look spec's bar edges (bar charts only) and colour map (colour-mapped data, whose
    colorbars follow) to one plot."""
    # Edges of the bars of every bar chart in the plot.
    if "bar_edge_color" in s or "bar_edge_width_pt" in s:
        # Only bar charts: other patches (the frame, a filled area) keep their edges.
        for c in ax.containers:
            if isinstance(c, matplotlib.container.BarContainer):
                for p in c.patches:
                    # Each bar's edge colour and width, when given.
                    if "bar_edge_color" in s:
                        _put(fig, p, "edgecolor", s["bar_edge_color"])
                    if "bar_edge_width_pt" in s:
                        _put(fig, p, "linewidth", s["bar_edge_width_pt"])
    if "colormap" in s:  # colour-mapped data; its colorbar follows its mappable
        cmap = matplotlib.colors.LinearSegmentedColormap.from_list(
            s["colormap"]["name"], s["colormap"]["colors"]
        )
        for m in _mapped(ax):
            _put(fig, m, "cmap", cmap)


def _look_shown(fig, ax, show):
    """Show or hide each kind of element of one plot that `show` names: titles, axis labels, tick
    labels, the legend, grid lines and colorbars."""
    if "title" in show:
        # All three titles an Axes can have.
        for tx in (ax.title, getattr(ax, "_left_title", None), getattr(ax, "_right_title", None)):
            if tx is not None:
                _put(fig, tx, "visible", show["title"])
    # The label of the x and y axes.
    if "axis_labels" in show:
        for axis in (ax.xaxis, ax.yaxis):
            _put(fig, axis.label, "visible", show["axis_labels"])
    # Tick labels: showing them turns on the first side's labels; hiding them hides both sides and
    # the offset text.
    if "tick_labels" in show:
        for axis in (ax.xaxis, ax.yaxis):
            # The offset text's visibility is kept before the tick settings change: matplotlib
            # shows or hides it itself whenever the labels of a side are switched, so kept after
            # them it would be remembered as hidden and stay hidden when the labels come back.
            _keep(fig, axis.get_offset_text(), "visible")
            for which in ("major", "minor"):
                _tick(fig, axis, which, "label1On", show["tick_labels"])
                # Hiding also hides the second side's labels; showing leaves that side as the script
                # set it.
                if not show["tick_labels"]:
                    _tick(fig, axis, which, "label2On", False)
            _put(fig, axis.get_offset_text(), "visible", show["tick_labels"])
    if "legend" in show and ax.get_legend() is not None:
        _put(fig, ax.get_legend(), "visible", show["legend"])
    # Grid lines at the major ticks.
    if "grid" in show:
        for axis in (ax.xaxis, ax.yaxis):
            _tick(fig, axis, "major", "gridOn", show["grid"])
    # The colorbars drawn for this plot's images and collections.
    if "colorbar" in show:
        # A colorbar belongs to the image or collection it was drawn for.
        for m in (*ax.images, *ax.collections):
            cb = getattr(m, "colorbar", None)
            if cb is not None:
                _put(fig, cb.ax, "visible", show["colorbar"])


def _mapped(ax):
    """What a plot draws through a colour map: images, and collections coloured by their values (a
    heatmap's mesh, a colour-coded scatter)."""
    return [m for m in (*ax.images, *ax.collections) if m.get_array() is not None]


def _look(fig, base, own):
    """The figure's look on every plot; a plot a panel overrides gets its merged spec instead."""
    # Every plot gets the figure's spec, or its panel's merged spec when it has one.
    own = {id(ax): spec for ax, spec in own}
    for ax in _plots(fig):
        _axes_look(fig, ax, own.get(id(ax), base))


def _key(c):
    """A series colour as a key: its hue and lightness, so a desaturated copy (seaborn's bars) is
    the same series while a light and a dark colour of one hue (paired palettes) are two. None for
    greys, black and white (not series).
    """
    # A colour with almost no saturation (a grey, black or white) is not a series colour.
    r, g, b = matplotlib.colors.to_rgb(c)
    hi, lo = max(r, g, b), min(r, g, b)
    if hi - lo < 0.08:
        return None
    return (
        round(float(matplotlib.colors.rgb_to_hsv((r, g, b))[0]), 2),
        round((hi + lo) / 2, 2),
    )  # 2 decimals: hex rounding stays in


def _paintable(ax):
    """What a plot draws in its series' colours, in drawing order: lines, patches, and collections
    not on a colormap."""
    # Skip the frame (spines and background patch): only what the data draws is a series.
    for a in ax.get_children():
        if isinstance(a, matplotlib.spines.Spine) or a is ax.patch:
            continue
        # Lines and patches always carry a series colour.
        if isinstance(a, (matplotlib.lines.Line2D, matplotlib.patches.Patch)):
            yield a
        # A collection only when it is not coloured by its values (those follow a colour map
        # instead).
        elif isinstance(a, matplotlib.collections.Collection) and a.get_array() is None:
            yield a


def _colors_of(fig, a):
    """The plotting code's colours of one drawn artist, for telling its series apart: a line's
    colour, a patch's fill (its edge when it is not filled), a collection's face colours (its edge
    colours when it has no faces).
    """
    # A line: its colour. A patch: its fill, or its edge when not filled.
    if isinstance(a, matplotlib.lines.Line2D):
        return [_orig(fig, a, "color")]
    if isinstance(a, matplotlib.patches.Patch):
        return [_orig(fig, a, "facecolor") if a.get_fill() else _orig(fig, a, "edgecolor")]
    # A collection: its face colours, or its edge colours when it has no faces.
    fc = _orig(fig, a, "facecolor")
    return list(fc) if len(fc) else list(_orig(fig, a, "edgecolor"))


def _series_keys(fig, axes):
    """The distinct series colours of these plots, in drawing order (the script's own colours)."""
    # Each colour's key, once, in the order the artists are drawn.
    keys = []
    for ax in axes:
        for a in _paintable(ax):
            for c in _colors_of(fig, a):
                # Greys, black and white are not series.
                k = _key(c)
                if k is not None and k not in keys:
                    keys.append(k)
    return keys


def _paint(fig, a, new):
    """Recolour `a` through `new` (series key -> rgb), keeping each colour's alpha."""

    def swap(c):
        """The new colour for colour `c` (its alpha kept), or None when `c` is not one of the series
        being recoloured."""
        k = _key(c)
        return None if k not in new else (*new[k], matplotlib.colors.to_rgba(c)[3])

    # A line or patch: each colour property that holds a series colour takes its new colour.
    if isinstance(a, (matplotlib.lines.Line2D, matplotlib.patches.Patch)):
        # A line's colour and marker colours, or a patch's face and edge; each from the script's
        # value, so a second apply recolours the same series.
        props = (
            ("color", "markerfacecolor", "markeredgecolor")
            if isinstance(a, matplotlib.lines.Line2D)
            else ("facecolor", "edgecolor")
        )
        # All of them are kept before one changes: a marker the script did not colour reports its
        # line's colour, so read after the line was recoloured it would be taken for the series
        # that owns the new colour (a palette of the script's own colours in another order) and
        # painted a second time. _orig then reads what was kept.
        for prop in props:
            _keep(fig, a, prop)
        for prop in props:
            c = swap(_orig(fig, a, prop))
            if c is not None:
                _put(fig, a, prop, c)
    # A collection: colours one per element; those of a series change, the others keep their own.
    elif isinstance(a, matplotlib.collections.Collection):
        for prop in ("facecolor", "edgecolor"):
            old = _orig(fig, a, prop)
            # Change the property only when at least one element is a series colour.
            cs = [swap(c) for c in old]
            if any(c is not None for c in cs):
                _put(fig, a, prop, [c if c is not None else tuple(o) for c, o in zip(cs, old)])


def _recolor(fig, colors, axes, exclude=()):
    """A palette on these plots (None: every plot but `exclude`, and the figure's own legends): the
    n-th series colour in drawing order becomes the palette's n-th, the palette repeating (with a
    warning) when it has fewer colours.
    """
    # With no plots given, the palette is the figure's: every plot not excluded, and every figure
    # legend.
    legends = []
    if axes is None:
        axes = _plots(fig, exclude)
        legends = [leg for f in _figures_in(fig) for leg in f.legends]
    # The n-th series colour takes the n-th palette colour; a short palette repeats.
    keys = _series_keys(fig, axes)
    if len(keys) > len(colors):
        warnings.warn(
            f"panelist: {len(keys)} colour groups but the palette has {len(colors)} colours; colours repeat",
            stacklevel=3,
        )
    # Series key -> its new colour, in drawing order.
    new = {k: matplotlib.colors.to_rgb(colors[i % len(colors)]) for i, k in enumerate(keys)}
    # Recolour what each plot draws, then every legend key concerned so the legends match.
    for ax in axes:
        for a in _paintable(ax):
            _paint(fig, a, new)
        if ax.get_legend() is not None:
            # The plot's own legend is recoloured with the plots.
            legends.append(ax.get_legend())
    for leg in legends:
        for a in _key_artists(leg):
            _paint(fig, a, new)
