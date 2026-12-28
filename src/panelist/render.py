"""Render a live figure for the canvas, redrawing only what changed when it can.

Geometry is reported from the page's top-left corner, so the canvas can hit-test and snap locally:
  box      the drawn extent in page pixels (an Axes includes its labels and ticks): selection and snapping.
           Page pixels use the renderer's scale (px_per_mm) and start at the figure's true top edge; the
           image buffer, cut to whole pixels, starts `top_px` (under one pixel) below it
  rect_mm  an Axes' allocated rect (what `place` sets) in mm, exact (from figure fractions): resize handles
  drawn_mm an Axes' drawn frame in mm; smaller than rect_mm when the Axes keeps a fixed aspect
           (images, RDMs, set_aspect), which then fills only part of its allocated rect
  fixed_aspect  True for those Axes: the editor resizes them proportionally

Partial redraw (matplotlib's blitting, done here on the server): when the user selects something,
`prepare(names)` marks those artists animated, so normal draws leave them out, and with them the
texts and shapes the layout owns that move whenever they do (diff.carried_owned: a panel's letter,
the notes and shapes that follow it). While the server is idle, `idle()` draws the page once without
them and keeps that background. An edit that moves only those artists then restores the background
and draws just them on top, in the order a full draw stacks them. Anything else, or an explicit
`exact` request, is a full draw.

A partial render sends only the changed region (old and new extent of the selection) as a PNG patch.
It is marked `exact` when the selection now overlaps no other artist: animated artists are drawn
last, so only where they overlap others can the stacking differ from a full draw, and only then does the
canvas ask for an exact redraw when idle. That redraw leaves the background as it is: it holds
everything but the selection, and only the selection moved.

No redraw: when the layout's compiled module is the one already applied (diff.same_module: a group
made or dissolved, a grid around panels that stay put), the picture shown is still right. Nothing is
drawn and no image is sent; only what the layout says about the targets (their groups) is described
again.

Every render is numbered (`picture`). A caller that says which picture its canvas shows (`have`)
gets the whole page again whenever that is not the last one made (a render it never passed on), so a
patch or a render without an image is never laid over a picture the canvas does not have.

A full draw for such a caller is also sent as a patch: the picture its canvas shows is kept here,
pixel for pixel (`sent`), and only the rectangle around the pixels that differ from it is encoded
(one moved panel, not the page; nothing when none differ). Pasted on that picture it gives exactly
the full draw. A caller that does not say what it shows gets the whole page from every full draw.
"""

from __future__ import annotations

import base64
import io
import time

import matplotlib.colors
import numpy as np
from matplotlib.axes import Axes
from matplotlib.transforms import Bbox
from PIL import Image

from .apply import runtime
from .diff import carried_owned, redraw
from .document import (
    OWNED_GID,
    ancestors,
    descendants,
    effective_look,
    follow_translation,
    group_owners,
    styled_targets,
)
from .plots import plot_units, union_rect
from .units import MM_PER_INCH, rect_fraction_to_mm

PNG_COMPRESS = 1  # zlib level 1: about 3x faster than the default for ~10% larger images
PATCH_MARGIN_PX = 3  # antialiasing and line caps can reach just outside an artist's extent
PATCH_MAX_SHARE = (
    0.6  # a full draw that changed more of the page than this is sent whole, not as a patch
)
DEFAULT_WIDTH_PX = 1400  # render width when the canvas has not asked for one
MIN_WIDTH_PX, MAX_WIDTH_PX = 400, 4000
UNNAMED = OWNED_GID + "unnamed"  # stands for the Axes no target names, among what a plot carries
DPI_ROUNDING_PX = (
    1e-3  # Agg sizes its buffer with int(width_in * dpi): aim a hair above the width asked for
)


def _intersects(a, b) -> bool:
    """Whether two boxes (x, y, w, h) overlap; boxes that only touch do not."""
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _png(rgba) -> str:
    """Encode RGBA pixels as a PNG, base64 text for the JSON message; fast compression, since a
    render waits for it."""
    buf = io.BytesIO()
    Image.fromarray(np.asarray(rgba), "RGBA").save(buf, format="PNG", compress_level=PNG_COMPRESS)
    return base64.b64encode(buf.getvalue()).decode("ascii")


class Renderer:
    """One live figure: its last draw, its target geometry, and the background for partial
    redraws."""

    def __init__(self, fig, targets: dict):
        """Start with nothing drawn: no width, no geometry, nothing prepared for partial redraws and
        no picture sent. `targets` maps the layout's names to the figure's artists."""
        self.fig, self.targets = fig, targets
        self.width_px = 0
        self.info: dict[str, dict] = {}  # last geometry per target (reused for untouched targets)
        self.prepared: frozenset[str] = frozenset()
        self.carried: frozenset[str] = (
            frozenset()
        )  # gids of the owned texts and shapes that move with the prepared targets
        self.owned_boxes: dict[str, list] = (
            {}
        )  # last drawn box of each owned text and shape, by gid
        self.background = (
            None  # pixels of the page without the prepared artists and what they carry
        )
        self.unbound: list[list[float]] = (
            []
        )  # boxes of figure artists no target names (they can overlap too)
        self.figure_texts: list[dict] = (
            []
        )  # the figure's texts by kind key (runtime _figure_texts): text, own, box
        # Axes -> what it carries (its legends, texts and the Axes on it); known once the layout was
        # applied (see render)
        self.dependents: dict[str, set[str]] = {}
        self.picture = 0  # number of the last render: the picture a canvas in step shows
        self.shown_partial, self.shown_exact = (
            False,
            True,
        )  # how that picture was made (kept by a render without a draw)
        self.sent = None  # that picture's pixels (RGBA), as a canvas in step has them

    # --- partial-redraw state -----------------------------------------------------------------------------------
    def prepare(self, names, doc: dict | None = None) -> None:
        """Make `names` the artists the next edits are expected to move (the canvas selection), with
        the owned texts and shapes of `doc` (the layout shown) that move with them."""
        # Names that are not targets (groups, owned items) cannot be animated: dropped.
        names = frozenset(n for n in names if n in self.targets)
        self._set_moving(names, frozenset(carried_owned(doc, names)) if doc else frozenset())

    def _set_moving(self, names: frozenset, carried: frozenset) -> None:
        """Change what a partial redraw moves. The background must leave out exactly these artists,
        so a kept one is dropped and the next idle moment draws it again."""
        # The same set as before: the kept background is still right.
        if (names, carried) == (self.prepared, self.carried):
            return
        # Put the old set back into normal draws, animate the new one, and forget the background.
        self._animate(False)
        self.prepared, self.carried = names, carried
        self._animate(True)
        self.background = None

    def in_step(self, have: int | None) -> bool:
        """True when the caller's canvas shows the last picture made (`have` None: a caller that
        does not say)."""
        return have is None or have == self.picture

    def has_idle_work(self) -> bool:
        """True when a background for the prepared artists is still to be drawn."""
        return bool(self.prepared) and self.background is None and self.width_px > 0

    def idle(self) -> None:
        """Draw the page without the prepared artists and keep it (called when no request is
        waiting)."""
        self.fig.canvas.draw()  # animated artists are skipped by matplotlib
        self.background = self.fig.canvas.copy_from_bbox(self.fig.bbox)

    def _moving(self) -> list:
        """The prepared artists and the owned ones they carry (as the figure holds them now: the
        generated code makes its texts and shapes anew on every apply), in the order a full draw
        stacks them: figure-level artists by z-order, then in the figure's own order, an Axes' own
        artists right after it."""
        # The owned artists the selection carries, and each figure child's place in the figure's
        # drawing order.
        owned = [a for a in [*self.fig.texts, *self.fig.artists] if a.get_gid() in self.carried]
        place = {id(a): i for i, a in enumerate(self.fig.get_children())}

        def key(a):
            """Sort key reproducing a full draw's stacking: the figure-level artist's z-order and
            its place among the figure's children, then the artist's own z-order within its Axes."""
            top = (
                getattr(a, "axes", None) or a
            )  # what the figure itself draws: the artist, or its Axes
            return (top.get_zorder(), place.get(id(top), len(place)), top is not a, a.get_zorder())

        return sorted([*(self.targets[n] for n in sorted(self.prepared)), *owned], key=key)

    def _animate(self, on: bool) -> None:
        """Mark the moving artists as animated (left out of a normal draw) or as ordinary ones
        again."""
        for a in self._moving():
            a.set_animated(on)

    def _boxes(self, moving: bool) -> list:
        """The last drawn boxes (page px) of the artists a partial redraw moves (`moving`), or of
        all the others."""
        # Targets on the chosen side, then owned texts and shapes on the same side.
        boxes = [
            i["box"]
            for n, i in self.info.items()
            if (n in self.prepared) == moving and i.get("box")
        ]
        return boxes + [
            b for g, b in self.owned_boxes.items() if (g in self.carried) == moving and b
        ]

    # --- rendering ----------------------------------------------------------------------------------------------
    def render(
        self,
        doc: dict,
        width_px: int = DEFAULT_WIDTH_PX,
        changed: set[str] | None = None,
        exact: bool = False,
        unchanged: bool = False,
        have: int | None = None,
    ) -> dict:
        """Draw for the canvas: partial (a patch) when `changed` lies inside the prepared set, else
        full; nothing at all when the figure is `unchanged` (diff.same_module) and the picture shown
        will do.

        `changed` is what the layout diff says may have moved (None: anything), what moved Axes
        carry included (diff.changed_targets with `carries=self.dependents`; the diff alone
        decides); geometry is recomputed only for those targets unless the render size changed.
        `have`: the picture the caller's canvas shows (None: the last one made); any other than the
        last one means the whole page is drawn and sent.
        """
        # What each plot carries, asked of the live figure once, after its first layout.
        if self.width_px == 0:
            self.dependents = _dependents(self.fig, self.targets)
        # Clamp the width; a new width, or a canvas that missed a render, needs the whole page.
        width_px = int(min(max(width_px, MIN_WIDTH_PX), MAX_WIDTH_PX))
        resized = width_px != self.width_px or not self.in_step(have)
        carried = frozenset(
            carried_owned(doc, self.prepared)
        )  # what the prepared targets carry in this layout
        # What the layout change asks for (diff.redraw), then what the picture itself adds: another
        # size or a canvas out of step needs the whole page, and so does an exact picture where a
        # patch would be, or was, shown.
        kind = redraw(unchanged, changed, self.prepared, self.carried, carried)
        # The kept background holds everything but the prepared artists: while only those moved, it
        # stays right, also when the picture is drawn whole to be exact.
        if resized or kind == "full":
            self.background = None
        if resized or (exact and (kind == "partial" or self.shown_partial)):
            kind = "full"
        before = (
            self._boxes(moving=True) if kind == "partial" else []
        )  # where the moving artists were
        # Draw as decided, and note which targets and owned items need their geometry measured
        # again.
        t0 = time.perf_counter()
        described, drawn = self._draw_as(kind, width_px, changed, resized)
        t1 = time.perf_counter()
        rgba = self.fig.canvas.buffer_rgba()
        # Geometry is in page pixels counted from the figure's true top edge. Agg cuts the buffer to
        # whole pixels at the top, so the buffer's first row lies `top` (under one pixel) below the
        # page top.
        top = self.fig.bbox.height - rgba.shape[0]
        # Measure what was drawn and refresh each target's group.
        self._describe(doc, described)
        self._relate(doc)
        # After any draw, the artists no target names and the figure's texts too: a subfigure's
        # box follows the named plots inside it, and a figure text that is a target moves with
        # its offset, so their boxes change with a move of one target as well. (Measuring them
        # is cheap beside a draw: a few boxes, no pixels.)
        if kind != "none":
            self._describe_unbound()
        t2 = time.perf_counter()
        # The report, then the image: none, a patch of what moved, or the page (or the part of it
        # that changed).
        out = self._report(doc, self._owned(doc, drawn), rgba, top)
        self._attach_image(out, kind, rgba, top, before, compare=have is not None and not resized)
        # Remember how the picture now shown was made, for the next render's choice.
        self.shown_partial, self.shown_exact = out["partial"], out["exact"]
        # the layout may have changed what the selection carries (a letter added, a group made)
        self._set_moving(self.prepared, carried)
        # Number this picture, and report how long each stage took.
        self.picture += 1
        out["picture"] = self.picture
        out["timing_ms"] = {
            "draw": round((t1 - t0) * 1000, 1),
            "describe": round((t2 - t1) * 1000, 1),
            "encode": round((time.perf_counter() - t2) * 1000, 1),
        }
        return out

    def _draw_as(self, kind: str, width_px: int, changed, resized: bool) -> tuple:
        """Draw as `kind` says ("none", "partial" or "full") and return (described, drawn): the
        targets whose geometry must be measured again and the gids of the owned items just drawn
        (None: all of them)."""
        if kind == "none":  # the canvas keeps its picture
            return set(), frozenset()
        # A partial redraw: only the prepared artists and what they carry are described again.
        if kind == "partial":
            self._draw_moving()
            return self.prepared, self.carried
        # A full draw: geometry for every target after a resize or an unknown change, else only for
        # the changed ones.
        self._draw_page(width_px)
        described = (
            set(self.targets) if (changed is None or resized) else set(changed) & set(self.targets)
        )
        return described, None  # every owned text and shape was drawn

    def _attach_image(self, out: dict, kind: str, rgba, top: float, before: list, compare: bool):
        """Put into the report `out` how the picture was made (partial, exact) and the image it
        needs: none, a patch of what moved, or the page (whole, or the part that differs from what
        the canvas shows when `compare`)."""
        # No draw: the canvas keeps its picture, so the report says how that picture was made.
        if kind == "none":
            out["partial"], out["exact"] = self.shown_partial, self.shown_exact
        elif kind == "partial":
            out["partial"], out["exact"] = True, self._send_moved(out, rgba, top, before)
        # A full draw: the exact picture, sent whole or as the part that differs from what the
        # canvas shows.
        else:
            out["partial"], out["exact"] = False, True
            self._send_page(out, rgba, compare=compare)

    def _draw_moving(self) -> None:
        """A partial redraw: the kept background, then the moving artists over it in their stacking
        order."""
        if self.background is None:  # selected but not idle yet: pay for the background now
            self.idle()
        # Paste the background, then draw the moving artists over it in stacking order.
        self.fig.canvas.restore_region(self.background)
        moving = self._moving()
        for a in moving:
            self.fig.draw_artist(a)
        for a in moving:  # the owned ones are new artists: out of the next background too
            a.set_animated(True)

    def _draw_page(self, width_px: int) -> None:
        """A full draw at `width_px`: the exact picture, everything in its normal stacking order."""
        self.width_px = width_px
        # From the figure's own width, and a hair over: a compiled layout's width carries float
        # round-off (176.9999999998 mm), and int() would then give a buffer one pixel short.
        self.fig.set_dpi((width_px + DPI_ROUNDING_PX) / self.fig.get_size_inches()[0])
        # Draw everything, the prepared artists included, then mark them animated again for the next
        # partial redraw.
        self._animate(False)
        self.fig.canvas.draw()
        self._animate(True)

    def _report(self, doc: dict, owned: list[dict], rgba, top: float) -> dict:
        """What the canvas needs besides the image: the page, every target's geometry, the groups,
        the owned texts and shapes, and the parts of the layout its panels show."""
        styles = doc.get("styles", {})
        # Besides geometry, the report carries the layout parts the inspector's sections read.
        return {
            "page_mm": [doc["page"]["width_mm"], doc["page"]["height_mm"]],
            "size_px": [rgba.shape[1], rgba.shape[0]],
            "top_px": round(top, 4),
            "px_per_mm": self.fig.dpi / MM_PER_INCH,  # the renderer's scale (see _describe)
            "groups": self._groups(doc, owned),
            "targets": self.info,
            "owned": owned,  # shapes and texts the layout owns: selectable, in their panel's box
            "unbound": self.unbound,  # what no target names (an unnamed suptitle): page content for a trim
            "figure_texts": self.figure_texts,  # suptitles and other figure texts by kind key (the Page section)
            "ticks": doc.get("ticks", {}),  # the layout's ticks per plot (the Ticks section)
            "legends": doc.get("legends", {}),  # the layout's legend settings (the Legend section)
            "overrides": doc.get(
                "overrides", []
            ),  # per-object text styles: colour and rotation in the inspector
            "series": doc.get("series", {}),  # the layout's per-line settings (the Series section)
            "grids": doc.get("grids", {}),  # editor data: the canvas computes their geometry
            "styles": {
                "roles": styles.get("roles", {}),
                "apply_to": styles.get("apply_to", []),  # the Text panel
                "reachable": styled_targets(doc),
                "all_text": styles.get("all_text", False),
            },
            "look": {
                "look": doc.get("look", {}),
                "series": self._series(doc),
                "mapped": self._mapped(doc),  # the Look panel
                "effective": {
                    "figure": effective_look(doc),
                    **{n: effective_look(doc, n) for n in axes_and_groups(doc)},
                },
            },
        }

    def _send_moved(self, out: dict, rgba, top: float, before: list) -> bool:
        """After a partial redraw: send the rectangle around where the moving artists were
        (`before`) and are now. Returns whether that patch is exact: it is not when something that
        did not move reaches into where they are now, because they are drawn over everything. Where
        they were, the background is exact."""
        # The rectangle around the old and new boxes of what moved, in buffer rows (shifted by
        # `top`).
        h_px, w_px = rgba.shape[0], rgba.shape[1]
        now = self._boxes(moving=True)
        x, y, w, h = region = self._region(
            [[x, y - top, w, h] for x, y, w, h in before + now], w_px, h_px
        )  # buffer rows
        if w > 0 and h > 0:  # else all of it is off the page: nothing visible changed, no patch
            self._patch(out, np.asarray(rgba), region)
        # Each artist's box, with the margin its antialiasing can reach.
        m = PATCH_MARGIN_PX
        drawn = [[x - m, y - m, w + 2 * m, h + 2 * m] for x, y, w, h in now]
        still = self._boxes(moving=False) + self.unbound
        return not any(_intersects(a, b) for a in drawn for b in still)

    def _send_page(self, out: dict, rgba, compare: bool) -> None:
        """After a full draw: the whole page, or with `compare` (the canvas shows the last picture)
        only the rectangle of pixels that differ from it, unless that is most of the page; nothing
        when no pixel differs.
        """
        # Without a picture to compare (or with most of it changed) send the whole page and keep it;
        # else only what differs.
        pixels = np.asarray(rgba)
        region = self._differing(pixels) if compare else None
        # The whole page: also the picture kept for the next comparison.
        if (
            region is None
            or region[2] * region[3] > PATCH_MAX_SHARE * pixels.shape[1] * pixels.shape[0]
        ):
            out["png"] = _png(rgba)
            self.sent = pixels.copy()
        # Some pixels differ: send just their rectangle (none differ: nothing to send).
        elif region[2] > 0:
            self._patch(out, pixels, region)

    def _patch(self, out: dict, pixels, region) -> None:
        """Send `region` of the drawn `pixels` as the render's patch, and note it in the picture the
        canvas shows."""
        # The patch, cut from the drawn pixels; the kept picture gets the same pixels, so it stays
        # what the canvas shows.
        x, y, w, h = region
        out["patch"] = {"x": x, "y": y, "w": w, "h": h, "png": _png(pixels[y : y + h, x : x + w])}
        if self.sent is not None and self.sent.shape == pixels.shape:
            self.sent[y : y + h, x : x + w] = pixels[y : y + h, x : x + w]

    def _differing(self, pixels) -> list[int] | None:
        """The rectangle [x, y, w, h] around the pixels that differ from the picture the canvas
        shows ([0, 0, 0, 0]: none do), or None when no picture of this size was sent."""
        # No picture of this size was sent: nothing to compare with.
        if self.sent is None or self.sent.shape != pixels.shape:
            return None
        differ = (
            pixels.view(np.uint32)[..., 0] != self.sent.view(np.uint32)[..., 0]
        )  # one RGBA pixel, one number
        # The first and last rows and columns that differ bound the changed rectangle.
        rows, cols = np.flatnonzero(differ.any(axis=1)), np.flatnonzero(differ.any(axis=0))
        if not len(rows):
            return [0, 0, 0, 0]
        return [
            int(cols[0]),
            int(rows[0]),
            int(cols[-1] - cols[0] + 1),
            int(rows[-1] - rows[0] + 1),
        ]

    @staticmethod
    def _region(boxes, w_px: int, h_px: int) -> list[int]:
        """Integer pixel rect around `boxes` plus a margin, clipped to the image."""
        # Whole pixels outward, with a margin for antialiasing, clipped to the image.
        x, y, w, h = union_rect(boxes)
        x0, y0 = max(0, int(x) - PATCH_MARGIN_PX), max(0, int(y) - PATCH_MARGIN_PX)
        x1, y1 = min(w_px, int(x + w) + PATCH_MARGIN_PX + 1), min(
            h_px, int(y + h) + PATCH_MARGIN_PX + 1
        )
        return [x0, y0, x1 - x0, y1 - y0]

    def _describe_unbound(self) -> None:
        """Boxes of top-level figure artists that no target names (suptitles, unnamed axes,
        legends...)."""
        # Every visible top-level artist that no target names and the layout does not own.
        renderer = self.fig.canvas.get_renderer()
        bound = {id(a) for a in self.targets.values()}
        self.unbound = []
        # Skip the background patch, named targets, hidden artists and the layout's own.
        for a in self.fig.get_children():
            if (
                a is self.fig.patch
                or id(a) in bound
                or not a.get_visible()
                or (a.get_gid() or "").startswith(OWNED_GID)
            ):
                continue
            # The tight box where the artist has one (an Axes with its labels), else its plain
            # extent.
            try:
                bb = (
                    a.get_tightbbox(renderer)
                    if hasattr(a, "get_tightbbox")
                    else a.get_window_extent(renderer)
                )
            except (
                Exception
            ):  # noqa: BLE001 - artists without an extent cannot overlap anything we draw
                continue
            # Stored as page pixels from the top-left.
            if bb is not None and bb.width > 0 and bb.height > 0:
                self.unbound.append([bb.x0, self.fig.bbox.height - bb.y1, bb.width, bb.height])
        own = self.fig.__dict__.get(
            "_panelist_content", {}
        )  # the script's own texts, before the layout's
        # Each figure text by kind key: its text now, the script's own text, and its box when it
        # shows.
        self.figure_texts = []
        for key, t in runtime()._figure_texts(self.fig).items():
            bb = t.get_window_extent(renderer) if t.get_visible() and t.get_text() else None
            self.figure_texts.append(
                {
                    "key": key,
                    "text": t.get_text(),
                    "own": own.get((id(t), "text"), (None, None, t.get_text()))[2],
                    "box": (
                        [bb.x0, self.fig.bbox.height - bb.y1, bb.width, bb.height]
                        if bb is not None
                        else None
                    ),
                }
            )

    def _describe(self, doc: dict, names) -> None:
        """Update the geometry of `names` (the artists just drawn); keep the others from the last
        draw."""
        renderer = self.fig.canvas.get_renderer()
        # Targets the layout hides are still measured, so the editor can show them again where they
        # were.
        hidden = set(doc.get("hidden", []))
        # Each target just drawn: its kind, whether hidden, z-order, then what its kind needs.
        for name in names:
            artist = self.targets[name]
            kind = doc["targets"][name]["type"]
            info = {"kind": kind, "hidden": name in hidden, "zorder": artist.get_zorder()}
            if kind == "Axes":  # its lines, for the Series section
                info["series"] = self._series_info(artist)
            # A 3D plot: its z axis has ticks too.
            if kind == "Axes" and hasattr(artist, "zaxis"):
                info["three_d"] = True  # a 3D plot: its z axis has ticks too
            info["box"] = self._target_box(artist, kind, name in hidden, renderer)
            self._describe_texts(info, artist, kind)
            # An Axes' allocated rect and drawn frame in mm, whether its aspect is fixed, its limits
            # and scales for crops and the readout, and the limits the script set before any crop.
            if kind == "Axes":
                self._describe_frame(doc, name, artist, info)
            self.info[name] = info

    def _page_px(self, bb):
        """A display box as [x, y, w, h] page pixels from the top-left, to 0.1 px; None for an empty
        one."""
        # One scale for everything: the renderer's own (texts and boxes come from it in display
        # pixels), never the buffer's integer size, which can be a pixel short of the figure and
        # would make frames and texts disagree.
        fig_h = self.fig.bbox.height
        # No box, or one with no area: nothing to show.
        if bb is None or not (bb.width > 0 and bb.height > 0):
            return None
        return [
            round(bb.x0, 1),
            round(fig_h - bb.y1, 1),
            round(bb.width, 1),
            round(bb.height, 1),
        ]

    @staticmethod
    def _series_info(ax) -> list[dict]:
        """The lines of a plot as the Series section shows them: key, colour, style, width and
        marker."""
        # matplotlib's short line styles by the names the inspector uses; one entry per line key.
        styles = {"-": "solid", "--": "dashed", ":": "dotted", "-.": "dashdot"}
        return [
            {
                "key": k,
                "color": matplotlib.colors.to_hex(ln.get_color()),
                "linestyle": styles.get(ln.get_linestyle(), "solid"),
                "linewidth": round(float(ln.get_linewidth()), 2),
                "marker": (
                    ln.get_marker() if ln.get_marker() not in ("", "None", None) else "none"
                ),
                "markersize": round(float(ln.get_markersize()), 2),
            }
            for k, ln in runtime()._lines_by_key(ax).items()
        ]

    def _target_box(self, artist, kind: str, hidden: bool, renderer):
        """A target's box in page pixels: the tight box of an Axes (labels and ticks included), the
        plain extent of anything else; None when it has none."""
        # a hidden target is measured as if drawn: the editor lists it (to show it again) where it
        # would be
        if hidden:
            artist.set_visible(True)
        # The tight box of an Axes (labels and ticks included), the plain extent of anything else.
        try:
            return self._page_px(
                artist.get_tightbbox(renderer)
                if kind == "Axes"
                else artist.get_window_extent(renderer)
            )
        except Exception:  # noqa: BLE001 - an artist without an extent simply gets no box
            return None
        # A hidden target is hidden again, whatever happened.
        finally:
            if hidden:
                artist.set_visible(False)

    def _describe_texts(self, info: dict, artist, kind: str) -> None:
        """Add to `info` a Text target's string, or an Axes' title and labels, each now and as the
        script wrote it (which an empty box in the editor gives back)."""
        own = self.fig.__dict__.get(
            "_panelist_content", {}
        )  # the script's own texts, before the layout's
        # A text's string now and the script's own, which an empty box in the editor gives back.
        if kind == "Text":
            info["text"] = artist.get_text()
            info["own_text"] = own.get((id(artist), "text"), (None, None, info["text"]))[2]
        # An Axes' title and labels now, and the script's own.
        if kind == "Axes":
            info["labels"] = {
                "title": artist.get_title(),
                "xlabel": artist.get_xlabel(),
                "ylabel": artist.get_ylabel(),
            }
            info["own_labels"] = {
                k: own.get((id(artist), k), (None, None, v))[2] for k, v in info["labels"].items()
            }

    def _describe_frame(self, doc: dict, name: str, artist, info: dict) -> None:
        """Add to `info` an Axes' allocated rect and drawn frame in mm, whether its aspect is fixed,
        its limits and scales for crops and the readout, and the limits the script set before any
        crop."""
        # The page size now, for turning figure fractions into mm.
        fig_w_mm, fig_h_mm = (v * MM_PER_INCH for v in self.fig.get_size_inches())

        def to_mm(
            bounds,
        ):  # figure fraction (left, bottom, w, h) -> mm from the page's top-left (x, y, w, h)
            """Figure fractions to page mm, at the figure's size now."""
            return rect_fraction_to_mm(bounds, fig_w_mm, fig_h_mm)

        # The allocated rect (what `place` sets) and the drawn frame, which is smaller for a fixed
        # aspect.
        info["rect_mm"] = to_mm(runtime()._on_page(artist, runtime()._allocated(artist)))
        info["drawn_mm"] = to_mm(
            runtime()._on_page(artist, artist.get_position(original=False).bounds)
        )
        info["fixed_aspect"] = artist.get_aspect() != "auto"
        info["xlim"], info["ylim"] = [float(v) for v in artist.get_xlim()], [
            float(v) for v in artist.get_ylim()
        ]
        info["typed_view"] = bool(
            doc.get("views", {}).get(name, {}).get("typed")
        )  # limits typed, frame kept
        info["xscale"], info["yscale"] = (
            artist.get_xscale(),
            artist.get_yscale(),
        )  # for crops (log: crop in log space)
        info["xscale_params"], info["yscale_params"] = (
            _scale_params(a) for a in (artist.xaxis, artist.yaxis)
        )
        own = self.fig.__dict__.get("_panelist_uncropped", {}).get(
            id(artist)
        )  # the limits before the layout's crop, in the layout's scales (runtime _view)
        info["own_xlim"], info["own_ylim"] = (
            ([float(v) for v in own[1]], [float(v) for v in own[2]])
            if own
            else (info["xlim"], info["ylim"])
        )

    def _relate(self, doc: dict) -> None:
        """Each target's group, from the layout alone: said again on every render, also one that
        draws nothing."""
        # Every target known so far gets its group from the current layout.
        member_of = group_owners(doc)
        for name, info in self.info.items():
            info["group"] = member_of.get(name)

    def _per_scope(self, doc: dict, count) -> dict[str, int]:
        """`count(axes)` for every scope a look can be set on: the figure (all its plots), each
        plot, each group."""
        # The figure's plots, each Axes target alone, and each group's Axes targets.
        rt = runtime()
        axes = {
            n: a for n, a in self.targets.items() if doc["targets"].get(n, {}).get("type") == "Axes"
        }
        # The figure's count, then each plot's, then each group's.
        out = {"figure": count(rt._plots(self.fig))}
        out.update({n: count([a]) for n, a in axes.items()})
        out.update(
            {
                g: count([axes[n] for n in descendants(doc, g) if n in axes])
                for g in doc.get("groups", {})
            }
        )
        return out

    def _series(self, doc: dict) -> dict[str, int]:
        """How many series colours the figure, each plot and each group has (the script's own
        colours, as the palette sees them): the number of colours a gradient palette is sampled
        for."""
        return self._per_scope(doc, lambda axes: len(runtime()._series_keys(self.fig, axes)))

    def _mapped(self, doc: dict) -> dict[str, int]:
        """How many colour-mapped artists (images, value-coloured collections) the figure, each plot
        and each group draws: the Look section offers a colour map only where there is one."""
        return self._per_scope(doc, lambda axes: sum(len(runtime()._mapped(a)) for a in axes))

    def _owned(self, doc: dict, drawn_now: frozenset | None) -> list[dict]:
        """The shapes and texts the layout owns, as drawn: id, kind ("text" or the shape's kind),
        box (page px), and what they follow (an anchored text its plot, a shape or placed text its
        `follow`), or None. `drawn_now`: the gids just drawn (None: all). The others keep the box of
        their last draw: they have not moved, and the generated code makes them anew on every apply,
        so until the next full draw they are artists that were never drawn (an arrow's head, sized
        at draw, would be measured wrong)."""
        renderer, out = self.fig.canvas.get_renderer(), []
        drawn, pieces = self._owned_artists()
        # Each owned text and shape of the layout that is drawn: its box, what it follows and how
        # far following moves it.
        for item, kind in [
            *((tx, "text") for tx in doc.get("texts", [])),
            *((s, s["kind"]) for s in doc.get("shapes", [])),
        ]:
            # Listed in the layout but not drawn (yet): nothing to report.
            artist = drawn.get(item["id"])
            if artist is None:
                continue
            gid = OWNED_GID + item["id"]
            # Not drawn this time: keep its last box. Drawn: the union of its pieces' extents, with
            # a text's box frame.
            if drawn_now is not None and gid not in drawn_now and gid in self.owned_boxes:
                box = self.owned_boxes[gid]
            else:
                box = self._owned_box(artist, pieces[item["id"]], renderer)
            # What it follows, and how far following moves it.
            follows = item.get("anchor", {}).get("target") or item.get("follow")
            shift = follow_translation(doc, item["follow"]) if "follow" in item else (0.0, 0.0)
            out.append(
                {
                    "id": item["id"],
                    "kind": kind,
                    "box": box,
                    "follows": follows,
                    "spec": item,
                    "zorder": artist.get_zorder(),
                    "shift_mm": [round(v, 4) for v in shift],
                }
            )  # spec: its layout entry; shift: what following adds
        # Keep the boxes for the next partial render.
        self.owned_boxes = {OWNED_GID + o["id"]: o["box"] for o in out}
        return out

    def _owned_artists(self) -> tuple[dict, dict]:
        """The layout's own artists on the figure now, by id: (the first piece of each id, every
        piece of each id). An inset connector is several artists under one id: its box is their
        union."""
        drawn, pieces = {}, {}
        # The layout's own artists on the figure now, by id; one id can have several pieces.
        for a in [*self.fig.texts, *self.fig.artists]:
            # Only the layout's own artists; the first piece of an id stands for it.
            if (a.get_gid() or "").startswith(OWNED_GID):
                key = a.get_gid()[len(OWNED_GID) :]
                drawn.setdefault(key, a)
                pieces.setdefault(key, []).append(a)
        return drawn, pieces

    def _owned_box(self, artist, pieces: list, renderer):
        """The box in page pixels of an owned item just drawn: the union of its pieces' extents and,
        for a text in a box, that box; None when it covers nothing."""
        # Page pixels count down from the figure's top edge.
        fig_h = self.fig.bbox.height
        # All pieces of the item, and a text's box frame when it has one.
        bb = Bbox.union([p.get_window_extent(renderer) for p in pieces])
        patch = artist.get_bbox_patch() if hasattr(artist, "get_bbox_patch") else None
        if patch is not None:  # a text in a box: the box (fill, edge, padding) is what it covers
            bb = Bbox.union([bb, patch.get_window_extent(renderer)])
        return (
            [
                round(bb.x0, 1),
                round(fig_h - bb.y1, 1),
                round(bb.width, 1),
                round(bb.height, 1),
            ]
            if bb.width > 0 or bb.height > 0
            else None
        )

    def _groups(self, doc: dict, owned: list[dict]) -> list[dict]:
        """Each group: its direct members (targets or groups), its parent group, every target inside
        it at any depth, and the box around what those draw, with the shapes and texts that follow
        them or the group.
        """
        out, parent_of, groups = [], group_owners(doc), doc.get("groups", {})
        # Each group: what is inside it (targets, nested groups) and the box around what it draws.
        for g, spec in groups.items():
            # What the group holds: its targets at any depth, itself, and the groups inside it.
            inside = descendants(doc, g)
            holds = set(inside) | {g} | {x for x in groups if g in ancestors(doc, x)}
            # hidden targets (Delete) give their room back: the box is what is still drawn. A group
            # with nothing left keeps the box of its hidden targets, so Layers can still list it
            # (and show it again)
            hidden = set(doc.get("hidden", []))
            shown = [m for m in inside if m not in hidden]
            bs = [self.info[m]["box"] for m in (shown or inside) if self.info.get(m, {}).get("box")]
            bs += [
                o["box"]
                for o in owned
                if o["follows"] in holds and o["box"] and (shown or not inside)
            ]
            # A group with nothing drawn at all is left out.
            if bs:
                out.append(
                    {
                        "name": g,
                        "members": spec["members"],
                        "group": parent_of.get(g),
                        "targets": inside,
                        # To 0.1 px like its members' boxes: the union adds and subtracts
                        # them, which is not exact (a group of one item must have that item's box).
                        "box": [round(v, 1) for v in union_rect(bs)],
                        "translate_mm": spec.get("translate_mm", [0, 0]),
                        "plots": self._plots(doc, g),
                    }
                )
        return out

    def _plots(self, doc: dict, g: str) -> list[list[str]] | bool:
        """The plot level the editor makes when panel `g` is first entered (plots.plot_units), or
        False when the panel has its plot level switched off. Only for a panel of targets (no groups
        inside yet).
        """
        spec = doc["groups"][g]
        # Plot level switched off: the editor makes no plots for this panel.
        if spec.get("plots") is False:
            return False
        # Groups inside already: the plots were made, nothing to propose.
        if any(m in doc["groups"] for m in spec["members"]):
            return []
        # Each member's drawn frame, box and allocated rect, all in mm, for the plot rules.
        k = MM_PER_INCH / self.fig.dpi
        # Frames of the Axes members; boxes of every drawn member, turned from pixels to mm.
        frames = {
            m: tuple(self.info[m]["drawn_mm"])
            for m in spec["members"]
            if "drawn_mm" in self.info.get(m, {})
        }
        boxes = {
            m: tuple(v * k for v in self.info[m]["box"])
            for m in spec["members"]
            if self.info.get(m, {}).get("box")
        }
        rects = {m: tuple(self.info[m]["rect_mm"]) for m in frames}
        return plot_units(spec["members"], self.targets, frames, boxes, rects)


def axes_and_groups(doc: dict) -> list[str]:
    """The names a look can be set on: every Axes target and every group."""
    return [n for n, t in doc["targets"].items() if t["type"] == "Axes"] + list(
        doc.get("groups", {})
    )


def _scale_params(axis) -> dict:
    """What the canvas needs to invert an axis's scale (crop.ts): symlog's linear range, its scale
    and the log base."""
    # Only symlog has parameters the canvas needs; other scales need none.
    t = axis.get_transform()
    return (
        {k: float(getattr(t, k)) for k in ("linthresh", "linscale", "base") if hasattr(t, k)}
        if axis.get_scale() == "symlog"
        else {}
    )


def _dependents(fig, targets: dict) -> dict[str, set[str]]:
    """For each bound Axes, what else moves whenever it moves: the bound legends and texts it draws,
    the Axes twinned with it together with what those draw (matplotlib gives twins one position),
    the bound Axes that a locator keeps beside or on it, and UNNAMED when Axes no target names move
    with it (only a full draw shows those). Read from the live figure, never from names."""
    rt, by_artist = runtime(), {id(a): n for n, a in targets.items()}
    drawn = _drawn_by(targets)
    out = {name: set(carried) for name, carried in drawn.items()}
    plots = {n: a for n, a in targets.items() if isinstance(a, Axes)}
    # The Axes a locator keeps with another one: nudge each bound plot and see which follow. An
    # unnamed inset that the plot itself draws needs nothing: it is drawn with the plot.
    followers = [
        (ax, rt._located(ax)) for ax, _, follows in rt._own_locators(fig).values() if follows
    ]
    for name, plot in plots.items():
        for ax, rect in followers:
            other = by_artist.get(id(ax)) or (UNNAMED if ax not in plot.child_axes else None)
            if ax is not plot and other and rt._moves_with(ax, plot, rect):
                out.setdefault(name, set()).add(other)
    # Twins carry each other, and each carries what the other draws.
    for name, twins in _twins(targets).items():
        for twin in twins:
            out.setdefault(name, set()).update({twin}, drawn.get(twin, ()))
    # What a library drew inside a plot it was given goes with that plot.
    for _, plot in rt._held(fig, targets):
        out.setdefault(by_artist[id(plot)], set()).add(UNNAMED)
    return out


def _drawn_by(targets: dict) -> dict[str, set[str]]:
    """For each bound Axes, the bound legends and texts it draws."""
    # Each bound artist's owner: a legend's parent, a text's Axes; when that owner is another bound
    # target, record it.
    by_artist = {id(a): n for n, a in targets.items()}
    out: dict[str, set[str]] = {}
    for name, artist in targets.items():
        owner = (
            getattr(artist, "parent", None)
            if hasattr(artist, "get_bbox_to_anchor")
            else getattr(artist, "axes", None)
        )
        if owner is not None and id(owner) in by_artist and by_artist[id(owner)] != name:
            out.setdefault(by_artist[id(owner)], set()).add(name)
    return out


def _twins(targets: dict) -> dict[str, set[str]]:
    """For each bound Axes that has bound twins, their names (the runtime's `_twinned` says which
    Axes are twinned)."""
    by_artist = {id(a): n for n, a in targets.items()}
    out: dict[str, set[str]] = {}
    for name, artist in targets.items():
        # The twins that are targets too, itself left out (an artist without twins is alone).
        twins = {by_artist[id(a)] for a in runtime()._twinned(artist) if id(a) in by_artist}
        if twins - {name}:
            out[name] = twins - {name}
    return out


def render_figure(fig, doc: dict, targets: dict, width_px: int = DEFAULT_WIDTH_PX) -> dict:
    """One full draw of `fig` (no partial-redraw state): for scripts and tests."""
    return Renderer(fig, targets).render(doc, width_px)
