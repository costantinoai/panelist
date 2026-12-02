// Draw one frame of the canvas from `state`. Pure drawing: no state changes, no messages.
// The page image comes from matplotlib; everything else (outlines, handles, guides, marquee, previews
// of moves and arrangements) is drawn here so that interaction never waits for Python.
import { HANDLES, HANDLE_AT, offset, rect, toScreen, union, type View } from "./geometry";
import type { Rect } from "./protocol";
import { cellRect, gridBoxes, tracks, DEFAULT_GAP, type Grids, type LayoutGrid } from "./grids";
import { liveGrids } from "./gridtool";
import { cropTarget } from "./crop";
import { endpoints } from "./owned";
import { handleRect, state, type Item, type Model } from "./state";
import { mmGridStep, rulerTicks, RULER_PX } from "./rulers";

export const HANDLE_PX = 8; // handle square, screen pixels
const css = (name: string, fallback: string) =>
  getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;

/** How far an item is shown moved right now (by a drag of the selection or a pending nudge). */
function liveOffset(it: Item): [number, number] {
  const g = state.gesture,
    n = state.nudge;
  // the item is part of the selection being dragged: it is shown where the drag has taken it so far
  if (g?.kind === "move" && g.items.includes(it)) return [g.dx, g.dy];
  // arrow keys were pressed and their burst is not sent yet: the item is shown nudged already
  if (n && n.items.includes(it)) return [n.dx, n.dy];
  // otherwise it is shown where the last render put it
  return [0, 0];
}

/** The rect where an item is shown right now. */
export function shownRect(it: Item, r: Rect): Rect {
  const [dx, dy] = liveOffset(it);
  return offset(r, dx, dy);
}

/** Draw one frame: the pasteboard, the page and its rendered figure, then every overlay the editor draws on top of
 *  it, from the back (grids, previews) to the front (selection, guides, rulers). */
export function paint(ctx: CanvasRenderingContext2D, width: number, height: number): void {
  const m = state.model,
    v = state.view;
  const accent = css("--accent", "#3b6cff"),
    guide = css("--guide", "#d026c8");
  // the pasteboard behind the page fills the whole canvas
  ctx.fillStyle = css("--pasteboard", "#eceef2");
  ctx.fillRect(0, 0, width, height);
  // nothing rendered yet: only the empty pasteboard is shown
  if (!m) return;

  // the page with the figure, the fade outside an entered group, and the optional mm grid
  const page = paintPage(ctx, m, v);
  paintEnteredFade(ctx, m, v, page);
  if (state.mmGrid) paintMmGrid(ctx, page);
  // the previews of what is being changed, under the outlines that describe it
  paintFitPreview(ctx, m, v);
  paintGrids(ctx, accent);
  paintPagePreview(ctx, v, page, accent);
  // a moved selection is shown at its new place before the render arrives
  paintMovePreview(ctx, m, v);
  // outlines of what the pointer is over and of what is selected
  paintHover(ctx, v, accent);
  paintSelection(ctx, v, accent);
  paintCropMarks(ctx, m, v, accent);
  // what a gesture or a dialog is about to make
  paintDrawing(ctx, v, accent);
  paintArrangePreview(ctx, v, accent);
  paintMarquee(ctx, v, accent);
  // the guides and rulers stay on top of everything
  paintRulerGuides(ctx, width, height);
  paintSnapGuides(ctx, v, guide);
  if (state.rulers) paintRulers(ctx, width, height, accent);
}

/** The page: a white sheet with a soft shadow, then the rendered figure on it. Returns the page's screen rect. */
function paintPage(ctx: CanvasRenderingContext2D, m: Model, v: View): Rect {
  // the sheet, with a shadow so it stands off the pasteboard
  const page = toScreen(v, m.page);
  ctx.save();
  ctx.shadowColor = "rgba(0,0,0,0.18)";
  ctx.shadowBlur = 18;
  ctx.shadowOffsetY = 4;
  // the white sheet itself
  ctx.fillStyle = "#fff";
  ctx.fillRect(page.x, page.y, page.w, page.h);
  ctx.restore();
  // the figure as matplotlib rendered it, scaled smoothly to the current zoom
  ctx.imageSmoothingQuality = "high";
  const img = toScreen(v, m.image); // at its true size: geometry and pixels agree
  ctx.drawImage(m.bitmap, img.x, img.y, img.w, img.h);
  return page;
}

/** Inside a group: fade everything else on the page so the group's objects stand out. */
function paintEnteredFade(ctx: CanvasRenderingContext2D, m: Model, v: View, page: Rect): void {
  // at the top level nothing is faded
  if (state.entered) {
    const g = m.groups.find((x) => x.name === state.entered);
    // a group that no longer exists (it was just ungrouped) fades nothing
    if (g) {
      // a white veil over the page with a hole where the group is (the even-odd rule leaves the inner rect clear)
      const s = toScreen(v, g.box);
      ctx.save();
      // the veil colour: white, half transparent
      ctx.fillStyle = "rgba(255,255,255,0.55)";
      ctx.beginPath();
      // the page, then the group's box: filled with the even-odd rule, only the page outside the box is veiled
      ctx.rect(page.x, page.y, page.w, page.h);
      ctx.rect(s.x, s.y, s.w, s.h);
      ctx.fill("evenodd");
      // put the canvas settings back
      ctx.restore();
    }
  }
}

/** Copy the pixels of a page rect (mm) onto a screen rect: bitmap rows start at m.image.y on the page. */
function blit(ctx: CanvasRenderingContext2D, m: Model, src: Rect, dst: Rect): void {
  const k = m.pxPerMm;
  ctx.drawImage(m.bitmap, src.x * k, (src.y - m.image.y) * k, src.w * k, src.h * k, dst.x, dst.y, dst.w, dst.h);
}

/** A grid being changed: each panel's pixels scaled into its new cell (the exact picture follows on release). */
function paintFitPreview(ctx: CanvasRenderingContext2D, m: Model, v: View): void {
  // only while a grid gesture or dialog has a preview to show
  if (state.fitPreview) {
    // first blank each panel where it is now, so it does not show twice
    ctx.fillStyle = "rgba(255,255,255,0.85)";
    for (const it of state.fitPreview.keys()) {
      const o = toScreen(v, it.box);
      ctx.fillRect(o.x, o.y, o.w, o.h);
    }
    // then draw its own pixels where it would go
    for (const [it, r] of state.fitPreview) {
      const src = it.box,
        dst = toScreen(v, r);
      blit(ctx, m, src, dst);
    }
  }
}

/** The page size being considered (a trim or a new size): the rest of the page is dimmed, the new outline drawn with
 *  its size, and with handles when the user can drag it to crop elsewhere. */
function paintPagePreview(ctx: CanvasRenderingContext2D, v: View, page: Rect, accent: string): void {
  // only while a page change is being previewed
  if (state.pagePreview) {
    // the page size being considered: the rest is dimmed
    // dim the page outside the new outline (the even-odd rule leaves the inside clear)
    const s = toScreen(v, state.pagePreview);
    ctx.save();
    // the dimming colour, close to the pasteboard
    ctx.fillStyle = "rgba(236,238,242,0.78)";
    ctx.beginPath();
    // the page, then the new outline: only the part outside the outline is dimmed
    ctx.rect(page.x, page.y, page.w, page.h);
    ctx.rect(s.x, s.y, s.w, s.h);
    ctx.fill("evenodd");
    // put the canvas settings back
    ctx.restore();
    // the new outline, its handles and its size below it
    outline(ctx, s, accent, 2, [8, 5]);
    if (state.pageCropping) handles(ctx, s, accent); // the trim outline: drag its handles to crop elsewhere
    label(
      ctx,
      `${+state.pagePreview.w.toFixed(1)} × ${+state.pagePreview.h.toFixed(1)} mm`,
      s.x + s.w / 2,
      s.y + s.h + 16,
      accent,
    );
  }
}

/** Move preview: blank where the moving items were, then their own pixels where they are going. */
function paintMovePreview(ctx: CanvasRenderingContext2D, m: Model, v: View): void {
  // what moves: the items being dragged, else those with a pending nudge, else nothing
  const moving = state.gesture?.kind === "move" ? state.gesture.items : (state.nudge?.items ?? []);
  // blank every moving item first, so one item's new place is never painted over by another's blank
  ctx.fillStyle = "rgba(255,255,255,0.7)";
  // each moving item's old place
  for (const it of moving) {
    const old = toScreen(v, it.box);
    ctx.fillRect(old.x, old.y, old.w, old.h);
  }
  // then copy each item's pixels to where it is shown now
  for (const it of moving) {
    const src = it.box,
      dst = toScreen(v, shownRect(it, src));
    blit(ctx, m, src, dst);
  }
}

/** The item under the pointer: a dashed outline and its name, unless it is selected or a gesture is running. */
function paintHover(ctx: CanvasRenderingContext2D, v: View, accent: string): void {
  if (state.hover && !state.selection.includes(state.hover) && !state.gesture) {
    // a dashed outline and the item's name above its top-left corner
    const h = toScreen(v, state.hover.box);
    outline(ctx, h, accent, 1, [4, 3]);
    label(ctx, state.hover.name, h.x, h.y - 14, css("--chip-muted", "#64748b"), "left");
  }
}

/** The selection: the rect being resized with its size, or else each selected item's outline, a chip with its name,
 *  size or the current move, and the handles of a single selected item. */
function paintSelection(ctx: CanvasRenderingContext2D, v: View, accent: string): void {
  const sel = state.selection,
    g = state.gesture;
  if (g?.kind === "resize") {
    // a resize is running: show the new rect, its handles and its size in mm below it
    const s = toScreen(v, g.rect);
    // its outline and handles
    outline(ctx, s, accent, 1.5);
    handles(ctx, s, accent);
    // its size in mm below it
    label(ctx, `${g.rect.w.toFixed(1)} × ${g.rect.h.toFixed(1)} mm`, s.x + s.w / 2, s.y + s.h + 16, accent);
  } else if (sel.length) {
    // every selected item where it is shown now; several also get a dashed box around them all
    for (const it of sel) outline(ctx, toScreen(v, shownRect(it, it.box)), accent, sel.length > 1 ? 1 : 1.5);
    // the box around the whole selection
    const bounds = union(sel.map((it) => shownRect(it, it.box)));
    const b = toScreen(v, bounds);
    if (sel.length > 1) outline(ctx, b, accent, 1, [6, 4]);
    // the chip above the selection: the move so far while moving, else the count or the name, and the size
    const [dx, dy] = liveOffset(sel[0]);
    // a selection of several: their count and the size of the box around them; one item: its name and size
    const chip =
      dx || dy
        ? `${dx >= 0 ? "+" : ""}${dx.toFixed(1)}, ${dy >= 0 ? "+" : ""}${dy.toFixed(1)} mm`
        : sel.length > 1
          ? `${sel.length} items  ${bounds.w.toFixed(1)} × ${bounds.h.toFixed(1)} mm`
          : `${sel[0].name}  ${sel[0].box.w.toFixed(1)} × ${sel[0].box.h.toFixed(1)} mm`;
    // the chip sits above the selection's top-left corner
    label(ctx, chip, b.x, b.y - 14, accent, "left");
    // one resizable item, with no gesture running: its frame and its resize handles
    const hr = sel.length === 1 ? handleRect(sel[0]) : undefined;
    if (hr && !g) {
      const it = sel[0];
      if (it.frame && hr !== it.frame) outline(ctx, toScreen(v, shownRect(it, it.frame)), accent, 1, [2, 3]); // reserved space
      const f = toScreen(v, shownRect(it, hr));
      outline(ctx, f, accent, 1, hr === it.frame ? [2, 2] : []);
      handles(ctx, f, accent);
    }
    const ends = sel.length === 1 && !g ? endpoints(sel[0]) : null; // a line or arrow: its two ends are the handles
    if (ends) for (const [ex, ey] of ends) dot(ctx, toScreen(v, rect(ex, ey, 0, 0)), accent);
  }
}

/** Crop mode: crop marks on the plot; while dragging, the cut-away part is dimmed. */
function paintCropMarks(ctx: CanvasRenderingContext2D, m: Model, v: View, accent: string): void {
  const g = state.gesture;
  const ct = state.cropping ? cropTarget(m, state.selection) : null;
  // only in crop mode, with a plot to crop
  if (ct) {
    // d: the plot's drawn frame; k: the part kept (the dragged rect while cropping, else the whole frame)
    const d = toScreen(v, ct.drawn ?? ct.frame!),
      k = g?.kind === "crop" ? toScreen(v, g.rect) : d;
    if (g?.kind === "crop") {
      // dim what the crop cuts away: the frame minus the kept part
      ctx.save();
      // the dark tint used for the part cut away
      ctx.fillStyle = "rgba(20,22,28,0.45)";
      ctx.beginPath();
      // the frame, then the kept part: only the frame outside the kept part is tinted
      ctx.rect(d.x, d.y, d.w, d.h);
      ctx.rect(k.x, k.y, k.w, k.h);
      ctx.fill("evenodd");
      // put the canvas settings back
      ctx.restore();
    }
    // the kept part's outline
    outline(ctx, k, accent, 1.5);
    // a thick L at each corner of the kept part, like the crop marks on a print
    ctx.save();
    // thick lines in the accent colour, each arm 10 px long
    ctx.strokeStyle = accent;
    ctx.lineWidth = 3;
    const L = 10;
    // each corner with the directions its two arms point in
    for (const [cx, cy, sx, sy] of [
      [k.x, k.y, 1, 1],
      [k.x + k.w, k.y, -1, 1],
      [k.x, k.y + k.h, 1, -1],
      [k.x + k.w, k.y + k.h, -1, -1],
    ]) {
      ctx.beginPath();
      ctx.moveTo(cx + sx * L, cy);
      ctx.lineTo(cx, cy);
      ctx.lineTo(cx, cy + sy * L);
      ctx.stroke();
    }
    ctx.restore();
    // a reminder of how to use crop mode and how to leave it
    label(ctx, "Crop: drag an edge or corner · Esc: done", k.x, k.y - 14, accent, "left");
  }
}

/** A shape being drawn, or a line's end being dragged: its dashed outline, and the size of a new shape. */
function paintDrawing(ctx: CanvasRenderingContext2D, v: View, accent: string): void {
  const g = state.gesture;
  if (g?.kind === "draw" || g?.kind === "point") {
    // the two corners (or ends): the drawn ones, or the line's fixed end and the end being dragged
    const [x0, y0, x1, y1] =
      g.kind === "draw" ? [g.x0, g.y0, g.x1, g.y1] : [...endpoints(g.item)![1 - g.index], g.x, g.y];
    // both ends on screen, and what kind of outline to draw
    const a = toScreen(v, rect(x0, y0, 0, 0)),
      b = toScreen(v, rect(x1, y1, 0, 0));
    const kind = g.kind === "draw" ? g.tool : "line";
    // a dashed outline in the accent colour
    ctx.save();
    ctx.strokeStyle = accent;
    ctx.lineWidth = 1.5;
    // dashes of 5 px with 4 px gaps
    ctx.setLineDash([5, 4]);
    ctx.beginPath();
    // a box (a text box gets a small one until dragged), an ellipse, or a straight line for lines and arrows
    if (kind === "rect" || kind === "text")
      ctx.rect(Math.min(a.x, b.x), Math.min(a.y, b.y), Math.abs(b.x - a.x) || 24, Math.abs(b.y - a.y) || 12);
    else if (kind === "ellipse")
      ctx.ellipse(
        (a.x + b.x) / 2,
        (a.y + b.y) / 2,
        Math.abs(b.x - a.x) / 2,
        Math.abs(b.y - a.y) / 2,
        0,
        0,
        2 * Math.PI,
      );
    else {
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
    }
    // draw it and put the canvas settings back
    ctx.stroke();
    ctx.restore();
    // a new shape's size in mm next to the pointer (a text box has no size yet)
    if (g.kind === "draw" && kind !== "text")
      label(ctx, `${Math.abs(x1 - x0).toFixed(1)} × ${Math.abs(y1 - y0).toFixed(1)} mm`, b.x, b.y + 16, accent);
  }
}

/** Arrange-in-grid preview: where each item will go, shaded and named. */
function paintArrangePreview(ctx: CanvasRenderingContext2D, v: View, accent: string): void {
  // only while the Arrange in grid dialog is open
  if (state.preview) {
    for (const [it, r] of state.preview) {
      // each item's future box, faintly filled, dashed, with its name
      const s = toScreen(v, r);
      ctx.fillStyle = "rgba(59,108,255,0.08)";
      ctx.fillRect(s.x, s.y, s.w, s.h);
      // dashed outline, then its name at the top-left
      outline(ctx, s, accent, 1.5, [5, 3]);
      label(ctx, it.name, s.x, s.y + 12, accent, "left");
    }
  }
}

/** The selection box being dragged: a faint fill and its outline. */
function paintMarquee(ctx: CanvasRenderingContext2D, v: View, accent: string): void {
  const g = state.gesture;
  if (g?.kind === "marquee") {
    // the box between where the drag began and where the pointer is, whichever way it was dragged
    const s = toScreen(
      v,
      rect(Math.min(g.x0, g.x1), Math.min(g.y0, g.y1), Math.abs(g.x1 - g.x0), Math.abs(g.y1 - g.y0)),
    );
    // a faint fill and a thin outline
    ctx.fillStyle = "rgba(59,108,255,0.10)";
    ctx.fillRect(s.x, s.y, s.w, s.h);
    outline(ctx, s, accent, 1);
  }
}

/** Snapping guides (dashed) and spacing guides (solid, with the gap in mm). */
function paintSnapGuides(ctx: CanvasRenderingContext2D, v: View, guide: string): void {
  ctx.save();
  ctx.strokeStyle = guide;
  ctx.lineWidth = 1;
  for (const gd of state.guides) {
    // a spacing guide carries a label and is drawn solid; a snap line is dashed and reaches a little past its ends
    ctx.setLineDash(gd.label ? [] : [5, 3]);
    ctx.beginPath();
    // the label goes at the line's middle; snap lines reach 8 px past their ends
    let mx: number, my: number;
    const reach = gd.label ? 0 : 8;
    if (gd.axis === "x") {
      // a vertical line at x, from `from` to `to` down the page; its label goes at its middle
      const x = Math.round(gd.at * v.zoom + v.ox) + 0.5,
        y0 = gd.from * v.zoom + v.oy,
        y1 = gd.to * v.zoom + v.oy;
      ctx.moveTo(x, y0 - reach);
      ctx.lineTo(x, y1 + reach);
      // where its label will go
      mx = x;
      my = (y0 + y1) / 2;
    } else {
      // a horizontal line at y, from `from` to `to` across the page; its label goes at its middle
      const y = Math.round(gd.at * v.zoom + v.oy) + 0.5,
        x0 = gd.from * v.zoom + v.ox,
        x1 = gd.to * v.zoom + v.ox;
      ctx.moveTo(x0 - reach, y);
      ctx.lineTo(x1 + reach, y);
      mx = (x0 + x1) / 2;
      my = y;
    }
    // draw it, and the gap in mm on a spacing guide
    ctx.stroke();
    if (gd.label) label(ctx, gd.label, mx, my, guide);
  }
  ctx.restore();
}

/** The mm grid over the figure: grey lines every 1 mm (5 or 10 mm when zoomed out), every 10 mm stronger. */
function paintMmGrid(ctx: CanvasRenderingContext2D, page: Rect): void {
  const v = state.view,
    m = state.model!,
    step = mmGridStep(v.zoom);
  // zoomed out too far for any spacing to be readable: no grid
  if (!step) return;
  // the grid stays on the page
  ctx.save();
  // clip to the page rect
  ctx.beginPath();
  ctx.rect(page.x, page.y, page.w, page.h);
  ctx.clip();
  // thin lines for both passes
  ctx.lineWidth = 1;
  // two passes: the faint lines first, then the stronger 10 mm lines over them
  for (const strong of [false, true]) {
    ctx.strokeStyle = strong ? "rgba(90,94,104,0.38)" : "rgba(90,94,104,0.16)";
    ctx.beginPath();
    // the vertical lines across the page's width, only those of this pass's strength
    for (let i = 0; i * step <= m.page.w + 1e-9; i++) {
      // skip the lines of the other pass's strength
      if ((Math.round(i * step) % 10 === 0) !== strong) continue;
      // one vertical line at this mm, on whole pixels
      const x = Math.round(i * step * v.zoom + v.ox) + 0.5;
      ctx.moveTo(x, page.y);
      ctx.lineTo(x, page.y + page.h);
    }
    // the horizontal lines down the page's height, the same way
    for (let i = 0; i * step <= m.page.h + 1e-9; i++) {
      // skip the lines of the other pass's strength
      if ((Math.round(i * step) % 10 === 0) !== strong) continue;
      // one horizontal line at this mm, on whole pixels
      const y = Math.round(i * step * v.zoom + v.oy) + 0.5;
      ctx.moveTo(page.x, y);
      ctx.lineTo(page.x + page.w, y);
    }
    // one stroke per pass draws all its lines
    ctx.stroke();
  }
  ctx.restore();
}

/** Ruler guides across the whole canvas; the one being dragged with its position (faded over its ruler: removed). */
function paintRulerGuides(ctx: CanvasRenderingContext2D, width: number, height: number): void {
  const v = state.view,
    g = state.gesture,
    color = css("--ruler-guide", "#00a3c4");
  const all = state.rulerGuides.map((x, i) => ({ ...x, i }));
  const drag = g?.kind === "guide" ? g : null;
  // the guide being dragged is drawn where the pointer has it, not where it was (index -2 marks it)
  if (drag) {
    if (drag.index >= 0) all.splice(drag.index, 1);
    all.push({ axis: drag.axis, at: drag.at, i: -2 });
  }
  // thin lines; each guide its own colour and opacity
  ctx.save();
  ctx.lineWidth = 1;
  for (const gd of all) {
    // a guide about to be removed (dragged back over its ruler) is drawn faint
    ctx.strokeStyle = color;
    ctx.globalAlpha = gd.i === -2 && drag?.remove ? 0.3 : 1;
    ctx.beginPath();
    // a guide crosses the whole canvas, vertical for an x guide and horizontal for a y guide
    if (gd.axis === "x") {
      const x = Math.round(gd.at * v.zoom + v.ox) + 0.5;
      ctx.moveTo(x, 0);
      ctx.lineTo(x, height);
    } else {
      const y = Math.round(gd.at * v.zoom + v.oy) + 0.5;
      ctx.moveTo(0, y);
      ctx.lineTo(width, y);
    }
    // draw it
    ctx.stroke();
  }
  ctx.restore();
  // the dragged guide's position in mm, next to it and clear of the ruler
  if (drag && !drag.remove) {
    // its axis and position, e.g. "x 42.5 mm"
    const text = `${drag.axis === "x" ? "x" : "y"} ${+drag.at.toFixed(1)} mm`;
    // beside a vertical guide, under the top ruler; beside a horizontal guide, right of the left ruler
    if (drag.axis === "x")
      label(ctx, text, drag.at * v.zoom + v.ox + 6, (state.rulers ? RULER_PX : 0) + 22, color, "left");
    else label(ctx, text, (state.rulers ? RULER_PX : 0) + 8, drag.at * v.zoom + v.oy - 14, color, "left");
  }
}

/** Rulers along the top and the left edge, in mm from the page's top-left corner: the page's extent and the
 *  selection's shaded, the pointer marked. */
function paintRulers(ctx: CanvasRenderingContext2D, width: number, height: number, accent: string): void {
  const v = state.view,
    m = state.model!,
    R = RULER_PX;
  const bg = css("--surface-solid", "#ffffff"),
    ink = css("--muted", "#6b6f7b"),
    edge = css("--line", "rgba(15,18,30,0.1)");
  // the two ruler strips
  ctx.save();
  ctx.fillStyle = bg;
  // the top strip and the left strip
  ctx.fillRect(0, 0, width, R);
  ctx.fillRect(0, 0, R, height);
  /** Mark the span of a rect on both rulers. */
  const bands = (r: Rect, color: string) => {
    // a span marked on both rulers
    ctx.fillStyle = color;
    ctx.fillRect(r.x * v.zoom + v.ox, 0, r.w * v.zoom, R);
    ctx.fillRect(0, r.y * v.zoom + v.oy, R, r.h * v.zoom);
  };
  // where the page lies, and where the selection lies on it
  bands(m.page, "rgba(127,127,127,0.10)");
  const sel = state.selection;
  if (sel.length) bands(union(sel.map((it) => shownRect(it, it.box))), "rgba(59,108,255,0.18)");
  // the ticks and numbers are drawn in the muted ink, numbers 10 px
  ctx.strokeStyle = ink;
  ctx.fillStyle = ink;
  // thin ticks
  ctx.lineWidth = 1;
  ctx.font = "10px Inter, system-ui, sans-serif";
  // numbers hang from the top of the ruler
  ctx.textBaseline = "top";
  // all ticks go into one path, stroked once below
  ctx.beginPath();
  // the top ruler's ticks, then the left ruler's, numbered at the major ones
  rulerTickPath(ctx, width, height);
  ctx.stroke();
  // a mark on each ruler where the pointer is
  if (state.pointer) pointerMarks(ctx, state.pointer, accent);
  ctx.strokeStyle = edge; // the rulers' inner edges and the corner
  // one line along the inside of each ruler
  ctx.beginPath();
  ctx.moveTo(R, R + 0.5);
  ctx.lineTo(width, R + 0.5);
  ctx.moveTo(R + 0.5, R);
  ctx.lineTo(R + 0.5, height);
  // draw both
  ctx.stroke();
  // the corner square covers the ends of both rulers
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, R, R);
  ctx.restore();
}

/** Add the rulers' ticks to the current path (stroked by the caller): the top ruler's, then the left ruler's, the
 *  major ones numbered (the left ruler's numbers read bottom to top); ticks under the corner square are skipped. */
function rulerTickPath(ctx: CanvasRenderingContext2D, width: number, height: number): void {
  const v = state.view,
    R = RULER_PX;
  // the top ruler's ticks, numbered at the major ones; ticks under the corner square are skipped
  for (const t of rulerTicks(v.zoom, v.ox, width)) {
    // ticks under the corner square are hidden by it
    if (t.px < R) continue;
    // a major tick spans the ruler, a minor one 5 px; major ticks get their mm number
    const x = Math.round(t.px) + 0.5,
      len = t.major ? R : 5;
    ctx.moveTo(x, R - len);
    ctx.lineTo(x, R);
    if (t.major) ctx.fillText(String(t.mm), x + 3, 2);
  }
  // the left ruler's ticks, the same way
  for (const t of rulerTicks(v.zoom, v.oy, height)) {
    // ticks under the corner square are hidden by it
    if (t.px < R) continue;
    // a major tick spans the ruler, a minor one 5 px
    const y = Math.round(t.px) + 0.5,
      len = t.major ? R : 5;
    ctx.moveTo(R - len, y);
    ctx.lineTo(R, y);
    if (t.major) {
      // numbers read bottom to top, as on a ruler
      ctx.save();
      ctx.translate(2, y + 3);
      ctx.rotate(Math.PI / 2);
      ctx.textBaseline = "bottom";
      ctx.fillText(String(t.mm), 0, 0);
      ctx.restore();
    }
  }
}

/** A mark on each ruler where the pointer is (in mm), in the accent colour, unless the pointer is over the rulers
 *  themselves. */
function pointerMarks(ctx: CanvasRenderingContext2D, [px, py]: [number, number], accent: string): void {
  const v = state.view,
    R = RULER_PX;
  // a mark on each ruler where the pointer is, in the accent colour
  ctx.strokeStyle = accent;
  ctx.beginPath();
  // a mark on each ruler, unless the pointer is over the rulers themselves
  const sx = Math.round(px * v.zoom + v.ox) + 0.5,
    sy = Math.round(py * v.zoom + v.oy) + 0.5;
  if (sx > R) {
    ctx.moveTo(sx, 0);
    ctx.lineTo(sx, R);
  }
  if (sy > R) {
    ctx.moveTo(0, sy);
    ctx.lineTo(R, sy);
  }
  // one stroke for both marks
  ctx.stroke();
}

/**
 * Layout grids: every grid's cells faintly; the selected one with solid lines, shaded gaps and its
 * handles; the cell under a dragged panel; a grid being drawn; track sizes while a line is dragged.
 */
function paintGrids(ctx: CanvasRenderingContext2D, accent: string): void {
  const v = state.view,
    grids = liveGrids(),
    boxes = gridBoxes(grids);
  // every grid in the layout (as changed by a running gesture), each with its cells
  for (const [name, box] of boxes) paintGrid(ctx, v, grids[name], box, state.grid === name, accent);
  // the cell a dragged panel will land in, and cells with no room
  paintDropCell(ctx, v, grids, boxes, accent);
  paintRoomProblems(ctx, v);
  // a grid being drawn, and track sizes while a line is dragged
  paintGridDraft(ctx, v, accent);
  paintTrackSizes(ctx, v, grids, boxes, accent);
}

/** One grid: its cells' outlines (solid and strong when it is the selected grid `on`, dashed and faint otherwise);
 *  the selected grid also gets shaded gaps, its own box and its resize handles. */
function paintGrid(
  ctx: CanvasRenderingContext2D,
  v: View,
  spec: LayoutGrid,
  box: Rect,
  on: boolean,
  accent: string,
): void {
  // the grid's box on screen, its gap and its tracks along both axes
  const b = toScreen(v, box);
  ctx.save();
  // the gaps between cells and the tracks along each axis
  const [gx, gy] = spec.gap_mm ?? DEFAULT_GAP;
  const xs = tracks(box.x, box.w, spec.cols, gx),
    ys = tracks(box.y, box.h, spec.rows, gy);
  if (on) {
    // gaps shaded: they are what you drag
    ctx.fillStyle = accent;
    ctx.globalAlpha = 0.12;
    for (const [s, size] of xs.slice(0, -1)) ctx.fillRect((s + size) * v.zoom + v.ox, b.y, gx * v.zoom, b.h);
    for (const [s, size] of ys.slice(0, -1)) ctx.fillRect(b.x, (s + size) * v.zoom + v.oy, b.w, gy * v.zoom);
  }
  // each cell's outline: solid and strong for the selected grid, dashed and faint for the others
  ctx.globalAlpha = on ? 0.9 : 0.35;
  for (let r = 0; r < spec.rows.length; r++) {
    // every cell, row by row
    for (let c = 0; c < spec.cols.length; c++) {
      outline(ctx, toScreen(v, cellRect(box, spec, [r, c, 1, 1])), accent, 1, on ? [] : [3, 3]);
    }
  }
  // settings back for the box and its handles
  ctx.restore();
  // the selected grid's own box, with the handles it can be resized by: all eight on the page, the far edge of an
  // anchored grid, none for a split cell (its parent decides its size)
  if (on) {
    // the box, a little thicker than the cells
    outline(ctx, b, accent, 1.5);
    if (!spec.in) {
      const sides = spec.rect_mm
        ? HANDLES
        : [({ below: "s", above: "n", right: "e", left: "w" } as const)[spec.anchor!.side]];
      // the handles that apply to this grid
      handles(ctx, b, accent, sides);
    }
  }
}

/** The cell a dragged panel will land in, shaded and outlined. */
function paintDropCell(
  ctx: CanvasRenderingContext2D,
  v: View,
  grids: Grids,
  boxes: Map<string, Rect>,
  accent: string,
): void {
  const d = state.dropCell,
    dg = d ? grids[d.grid] : undefined,
    db = d ? boxes.get(d.grid) : undefined;
  if (d && dg && db) {
    // where a dragged panel will land
    // the cell on screen, faintly filled with the accent colour
    const s = toScreen(v, cellRect(db, dg, [d.cell[0], d.cell[1], 1, 1]));
    ctx.save();
    ctx.fillStyle = accent;
    ctx.globalAlpha = 0.18;
    // filled at 18 % opacity
    ctx.fillRect(s.x, s.y, s.w, s.h);
    ctx.restore();
    // then a strong outline
    outline(ctx, s, accent, 2);
  }
}

/** No room: the cells that would not fit, in the warning colour, each with the reason written in it. */
function paintRoomProblems(ctx: CanvasRenderingContext2D, v: View): void {
  if (state.roomProblems?.length) {
    // no room: the cells that would not fit, and why
    const danger = css("--danger", "#e5484d");
    for (const p of state.roomProblems) {
      // a red wash over the cell, a red outline and the reason written in it
      // the problem cell on screen, washed in red
      const s = toScreen(v, p.rect);
      ctx.save();
      ctx.fillStyle = danger;
      ctx.globalAlpha = 0.14;
      // filled at 14 % opacity
      ctx.fillRect(s.x, s.y, s.w, s.h);
      ctx.restore();
      // a red outline and the reason, near the top of the cell
      outline(ctx, s, danger, 2);
      label(ctx, p.text, s.x + s.w / 2, s.y + Math.min(s.h / 2, 18), danger);
    }
  }
}

/** A grid being drawn with the grid tool: its box, a 2 x 2 hint and its size. */
function paintGridDraft(ctx: CanvasRenderingContext2D, v: View, accent: string): void {
  const g = state.gesture;
  if (g?.kind === "gridDraw") {
    // drawing a new grid: its box and a 2 x 2 hint
    // the box between the press and the pointer, on screen
    const r = rect(Math.min(g.x0, g.x1), Math.min(g.y0, g.y1), Math.abs(g.x1 - g.x0), Math.abs(g.y1 - g.y0));
    const s = toScreen(v, r);
    // a faint fill and its outline
    ctx.save();
    ctx.fillStyle = accent;
    ctx.globalAlpha = 0.08;
    // filled at 8 % opacity
    ctx.fillRect(s.x, s.y, s.w, s.h);
    ctx.restore();
    outline(ctx, s, accent, 1.5);
    // a dashed cross through the middle hints at the cells the grid will get
    outline(ctx, rect(s.x + s.w / 2, s.y, 0, s.h), accent, 1, [4, 3]);
    outline(ctx, rect(s.x, s.y + s.h / 2, s.w, 0), accent, 1, [4, 3]);
    label(ctx, `${r.w.toFixed(1)} × ${r.h.toFixed(1)} mm`, s.x + s.w / 2, s.y + s.h + 16, accent);
  }
}

/** While the line between two tracks is dragged: the size of the track on either side of it. */
function paintTrackSizes(
  ctx: CanvasRenderingContext2D,
  v: View,
  grids: Grids,
  boxes: Map<string, Rect>,
  accent: string,
): void {
  const g = state.gesture;
  if (g?.kind === "gridLine") {
    // the two track sizes either side of the line
    const spec = grids[g.grid],
      box = boxes.get(g.grid);
    // the grid may have gone away under the gesture: then there is nothing to label
    if (spec && box) {
      const cols = g.axis === "col",
        [gx, gy] = spec.gap_mm ?? DEFAULT_GAP;
      const ts = cols ? tracks(box.x, box.w, spec.cols, gx) : tracks(box.y, box.h, spec.rows, gy);
      // each of the two tracks gets its size, above the grid for columns and left of it for rows
      for (const i of [g.index, g.index + 1]) {
        // where the track starts and how big it is
        const [s0, size] = ts[i];
        // its label at the track's middle, outside the grid's edge
        const sx = cols ? (s0 + size / 2) * v.zoom + v.ox : box.x * v.zoom + v.ox - 34;
        const sy = cols ? box.y * v.zoom + v.oy - 14 : (s0 + size / 2) * v.zoom + v.oy;
        label(ctx, `${size.toFixed(1)} mm`, sx, sy, accent);
      }
    }
  }
}

/** A round handle (the ends of a line or arrow). */
function dot(ctx: CanvasRenderingContext2D, s: Rect, color: string): void {
  // a white disc with a coloured ring, so it shows on any figure
  ctx.save();
  // white inside, coloured ring
  ctx.fillStyle = "#fff";
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.5;
  // a circle of radius 4.5 px at the point
  ctx.beginPath();
  ctx.arc(s.x, s.y, 4.5, 0, 2 * Math.PI);
  // white inside, coloured ring
  ctx.fill();
  ctx.stroke();
  ctx.restore();
}

/** A rect's outline, solid or dashed, snapped to whole pixels so a thin line stays sharp. */
function outline(ctx: CanvasRenderingContext2D, s: Rect, color: string, width: number, dash: number[] = []): void {
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.setLineDash(dash);
  // rounded to the pixel grid, half a pixel out, so the line covers whole pixels around the rect
  ctx.strokeRect(Math.round(s.x) - 0.5, Math.round(s.y) - 0.5, Math.round(s.w) + 1, Math.round(s.h) + 1);
  ctx.restore();
}

/** The square resize handles on a rect's corners and edge midpoints (all eight unless `which` names fewer). */
function handles(
  ctx: CanvasRenderingContext2D,
  s: Rect,
  color: string,
  which: readonly (typeof HANDLES)[number][] = HANDLES,
): void {
  ctx.save();
  ctx.fillStyle = "#fff";
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.5;
  for (const h of which) {
    // each handle is a white square centred on its point of the rect (a corner or an edge's middle)
    const [fx, fy] = HANDLE_AT[h];
    // the square's top-left corner, on whole pixels
    const x = Math.round(s.x + fx * s.w - HANDLE_PX / 2) + 0.5,
      y = Math.round(s.y + fy * s.h - HANDLE_PX / 2) + 0.5;
    // white square with a coloured edge
    ctx.fillRect(x, y, HANDLE_PX, HANDLE_PX);
    ctx.strokeRect(x, y, HANDLE_PX, HANDLE_PX);
  }
  ctx.restore();
}

/** A rounded label on the canvas; `x` is its centre ("center") or left edge ("left"). */
function label(
  ctx: CanvasRenderingContext2D,
  text: string,
  x: number,
  y: number,
  color: string,
  align: "center" | "left" = "center",
): void {
  ctx.save();
  // the pill is as wide as the text plus a margin, and placed by its centre or its left edge
  ctx.font = "600 11px Inter, system-ui, sans-serif";
  // the text's width plus 7 px on each side
  const w = ctx.measureText(text).width + 14;
  const x0 = align === "center" ? x - w / 2 : x;
  // a rounded pill in the label's colour
  ctx.fillStyle = color;
  ctx.beginPath();
  // its rounded rect, 20 px high, corners of 6 px
  ctx.roundRect(Math.round(x0), Math.round(y - 10), Math.round(w), 20, 6);
  ctx.fill();
  // the text in white on the pill
  ctx.fillStyle = "#fff";
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(text, Math.round(x0 + 7), Math.round(y) + 0.5);
  ctx.restore();
}
