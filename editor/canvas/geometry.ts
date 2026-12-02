// Pure geometry for the canvas: no DOM, no state. Everything is in page millimetres except the
// view transform, which maps millimetres to screen (CSS) pixels. Tested in geometry.test.ts.
import type { PxBox, Rect } from "./protocol";

// --- rectangles -------------------------------------------------------------------------------------------------
export const rect = (x: number, y: number, w: number, h: number): Rect => ({ x, y, w, h });
export const fromPx = (b: PxBox, pxPerMm: number): Rect =>
  rect(b[0] / pxPerMm, b[1] / pxPerMm, b[2] / pxPerMm, b[3] / pxPerMm);
export const offset = (r: Rect, dx: number, dy: number): Rect => rect(r.x + dx, r.y + dy, r.w, r.h);
/** How far `r` sticks out of `outer` on each side (left, top, right, bottom), in mm; 0 where it lies inside. */
export const sidesOut = (outer: Rect, r: Rect): number[] =>
  [outer.x - r.x, outer.y - r.y, r.x + r.w - (outer.x + outer.w), r.y + r.h - (outer.y + outer.h)].map((v) =>
    Math.max(0, v),
  );
/**
 * How much further `after` sticks out of `outer` than `before` did, on its worst side. Sides are separate: an
 * existing overhang on one edge (labels past the right margin) never excuses a new one on another.
 */
export const addedOverhang = (outer: Rect, before: Rect, after: Rect): number => {
  const b = sidesOut(outer, before);
  return Math.max(0, ...sidesOut(outer, after).map((v, i) => v - b[i]));
};
export const MM_PER_INCH = 25.4;
/** A length in mm as stored in a layout: to 0.01 mm. */
export const mm2 = (v: number): number => Math.round(v * 100) / 100;
export const contains = (r: Rect, x: number, y: number): boolean =>
  x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h;
/** The smallest rect that holds all of these rects. */
export const union = (rs: Rect[]): Rect => {
  const x0 = Math.min(...rs.map((r) => r.x)),
    y0 = Math.min(...rs.map((r) => r.y));
  const x1 = Math.max(...rs.map((r) => r.x + r.w)),
    y1 = Math.max(...rs.map((r) => r.y + r.h));
  return rect(x0, y0, x1 - x0, y1 - y0);
};

/** The smallest item whose rect contains the point: the most specific thing under the pointer. */
export function pick<T>(items: T[], rectOf: (t: T) => Rect | null, x: number, y: number): T | null {
  // the smallest rect holding the point wins: the innermost item
  let best: T | null = null,
    area = Infinity;
  for (const it of items) {
    // its rect, if it has one
    const r = rectOf(it);
    if (r && contains(r, x, y) && r.w * r.h < area) {
      best = it;
      area = r.w * r.h;
    }
  }
  return best;
}

// --- view transform ---------------------------------------------------------------------------------------------
/** screen = mm * zoom + (ox, oy); zoom is screen pixels per millimetre. */
export interface View {
  zoom: number;
  ox: number;
  oy: number;
}

export const toScreen = (v: View, r: Rect): Rect =>
  rect(r.x * v.zoom + v.ox, r.y * v.zoom + v.oy, r.w * v.zoom, r.h * v.zoom);
export const toMm = (v: View, sx: number, sy: number): [number, number] => [(sx - v.ox) / v.zoom, (sy - v.oy) / v.zoom];

/** Fit a page into a viewport with a margin, centred. */
export function fit(pageW: number, pageH: number, viewW: number, viewH: number, margin = 24): View {
  const zoom = Math.max(0.05, Math.min((viewW - 2 * margin) / pageW, (viewH - 2 * margin) / pageH));
  return { zoom, ox: (viewW - pageW * zoom) / 2, oy: (viewH - pageH * zoom) / 2 };
}

/** Zoom by factor k keeping the screen point (sx, sy) fixed. */
export function zoomAt(v: View, sx: number, sy: number, k: number): View {
  const zoom = Math.min(80, Math.max(0.05, v.zoom * k));
  const kk = zoom / v.zoom;
  return { zoom, ox: sx - (sx - v.ox) * kk, oy: sy - (sy - v.oy) * kk };
}

// --- snapping ---------------------------------------------------------------------------------------------------
/** A guide line to draw while snapping: vertical (axis "x", at = x) or horizontal (axis "y", at = y). */
/** A guide line: drawn along `axis` at `at`, from..to. An equal-gap guide also names the axis its correction moves
 *  (`corrects`), which is the other one: a horizontal correction draws horizontal gap lines. */
export interface Guide {
  axis: "x" | "y";
  at: number;
  from: number;
  to: number;
  label?: string;
  corrects?: "x" | "y";
}

const xLines = (r: Rect) => [r.x, r.x + r.w / 2, r.x + r.w];
const yLines = (r: Rect) => [r.y, r.y + r.h / 2, r.y + r.h];

/** Best correction along one axis: the smallest |candidate - line| within tol, or null. */
function nearest(lines: number[], candidates: number[], tol: number): { delta: number; at: number } | null {
  let best: { delta: number; at: number } | null = null;
  // every pair of a fixed line and a moving candidate
  for (const l of lines)
    for (const c of candidates) {
      const d = c - l;
      // within reach and closer than the best so far
      if (Math.abs(d) <= tol && (!best || Math.abs(d) < Math.abs(best.delta))) best = { delta: d, at: c };
    }
  return best;
}

/** Guides spanning the moved rect and every other rect that shares the snapped line. */
function guidesFor(axis: "x" | "y", at: number, moved: Rect, others: Rect[]): Guide {
  // the moved rect and every other rect with a line at this position
  const lines = axis === "x" ? xLines : yLines;
  const span = [moved, ...others.filter((o) => lines(o).some((l) => Math.abs(l - at) < 1e-6))];
  // the guide reaches from the first of them to the last, across the snap line
  return axis === "x"
    ? { axis, at, from: Math.min(...span.map((r) => r.y)), to: Math.max(...span.map((r) => r.y + r.h)) }
    : { axis, at, from: Math.min(...span.map((r) => r.x)), to: Math.max(...span.map((r) => r.x + r.w)) };
}

/** Plot frames in a snap: the frames moving with `base`, and the other frames they may line up with. */
export interface FrameSnap {
  moving: Rect[];
  others: Rect[];
}

/**
 * Snap a move of `base` by (dx, dy): its edges and centre to those of `others` (other panels, a cell, the page),
 * and the plot frames moving with it to other plot frames. Lines pair by kind: a frame never snaps to a box or a
 * cell, so it is always the panel box that centres in a cell. Returns the corrected offset and the guides to draw.
 * `tol` is in mm (the caller converts screen pixels).
 */
export function snapMove(
  base: Rect,
  dx: number,
  dy: number,
  others: Rect[],
  tol: number,
  frames?: FrameSnap,
): { dx: number; dy: number; guides: Guide[] } {
  // the moved box and its plot frames at the new place; the other frames stay
  const moved = offset(base, dx, dy),
    mf = (frames?.moving ?? []).map((r) => offset(r, dx, dy)),
    of = frames?.others ?? [];
  // of two snaps, the one with the smaller correction
  const best = (a: ReturnType<typeof nearest>, b: ReturnType<typeof nearest>) =>
    !a ? b : !b ? a : Math.abs(b.delta) < Math.abs(a.delta) ? b : a;
  // on each axis: the box's lines against other boxes, or the frames' lines against other frames
  const sx = best(
    nearest(xLines(moved), others.flatMap(xLines), tol),
    nearest(mf.flatMap(xLines), of.flatMap(xLines), tol),
  );
  const sy = best(
    nearest(yLines(moved), others.flatMap(yLines), tol),
    nearest(mf.flatMap(yLines), of.flatMap(yLines), tol),
  );
  // the box after snapping, and every rect a guide can reach
  const out = offset(moved, sx?.delta ?? 0, sy?.delta ?? 0),
    all = [...others, ...of];
  // a guide for each axis that snapped
  const guides: Guide[] = [];
  if (sx) guides.push(guidesFor("x", sx.at, out, all));
  if (sy) guides.push(guidesFor("y", sy.at, out, all));
  // the move with the snap corrections added
  return { dx: dx + (sx?.delta ?? 0), dy: dy + (sy?.delta ?? 0), guides };
}

/**
 * snapMove with priorities, axis by axis: the panel box against `preferred` (the cell a panel sits in or is dropped
 * into) wins whenever a line is in reach; otherwise the nearest of `others` and the frames. Many candidate lines
 * make plain "nearest wins" catch incidental ones; a cell's centre and edges are what a move inside it is about.
 */
export function snapMovePreferring(
  base: Rect,
  dx: number,
  dy: number,
  preferred: Rect[],
  others: Rect[],
  tol: number,
  frames?: FrameSnap,
): { dx: number; dy: number; guides: Guide[] } {
  // snap against the preferred rects (a cell) and against all the others
  const first = snapMove(base, dx, dy, preferred, tol),
    rest = snapMove(base, dx, dy, others, tol, frames);
  // on each axis, a snap to the preferred rects wins
  const pick = (axis: "x" | "y") => (first.guides.some((g) => g.axis === axis) ? first : rest);
  const gx = pick("x"),
    gy = pick("y");
  // each axis's move and guide from the result it took
  return {
    dx: gx.dx,
    dy: gy.dy,
    guides: [...gx.guides.filter((g) => g.axis === "x"), ...gy.guides.filter((g) => g.axis === "y")],
  };
}

type Snap = { dx: number; dy: number; guides: Guide[] };

/** Equal-gap corrections added only on an axis that did not snap to a line: a line snap is never undone by one. */
export function withEqualGaps(line: Snap, gaps: Snap | null): Snap {
  // no equal gaps: the line snap as it is
  if (!gaps) return line;
  // the equal gaps apply only on an axis with no line snap
  const snapped = (axis: "x" | "y") => line.guides.some((g) => g.axis === axis);
  return {
    dx: line.dx + (snapped("x") ? 0 : gaps.dx),
    dy: line.dy + (snapped("y") ? 0 : gaps.dy),
    guides: [...line.guides, ...gaps.guides.filter((g) => !snapped(g.corrects ?? g.axis))], // a refused correction draws no gaps
  };
}

// --- resizing ---------------------------------------------------------------------------------------------------
export type Handle = "nw" | "n" | "ne" | "e" | "se" | "s" | "sw" | "w";
export const HANDLES: Handle[] = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];

/** Where each handle sits on a rect (fractions of width and height). */
export const HANDLE_AT: Record<Handle, [number, number]> = {
  nw: [0, 0],
  n: [0.5, 0],
  ne: [1, 0],
  e: [1, 0.5],
  se: [1, 1],
  s: [0.5, 1],
  sw: [0, 1],
  w: [0, 0.5],
};

/**
 * The rect after dragging `handle` by (dx, dy) mm, never smaller than `min` mm on a side.
 * With `keepRatio` the proportions of `r` are kept: a corner follows the larger relative change and
 * stays anchored at the opposite corner; an edge scales the other side around its centre.
 */
export function resize(r: Rect, handle: Handle, dx: number, dy: number, min = 2, keepRatio = false): Rect {
  // the rect's edges; each handle moves its own edges, never closer than min
  let x0 = r.x,
    y0 = r.y,
    x1 = r.x + r.w,
    y1 = r.y + r.h;
  if (handle.includes("w")) x0 = Math.min(x0 + dx, x1 - min);
  if (handle.includes("e")) x1 = Math.max(x1 + dx, x0 + min);
  // top and bottom handles the same way
  if (handle.includes("n")) y0 = Math.min(y0 + dy, y1 - min);
  if (handle.includes("s")) y1 = Math.max(y1 + dy, y0 + min);
  // free resize: the new edges as they are
  if (!keepRatio) return rect(x0, y0, x1 - x0, y1 - y0);
  // keep the ratio: the size from the side that moved, or from the bigger change for a corner
  const ratio = r.w / r.h;
  // the size the edges give now, and whether a side handle was used
  let w = x1 - x0,
    h = y1 - y0;
  const horizontal = handle === "e" || handle === "w",
    vertical = handle === "n" || handle === "s";
  // a side handle, or a corner whose width changed more: the height follows the width; else the width follows the height
  if (horizontal || (!vertical && Math.abs(w / r.w - 1) >= Math.abs(h / r.h - 1))) h = w / ratio;
  else w = h * ratio;
  // still at least min on both sides
  if (h < min) {
    h = min;
    w = h * ratio;
  }
  if (w < min) {
    w = min;
    h = w / ratio;
  }
  // the opposite edge stays put; a side handle keeps the rect centred across
  const cx = r.x + r.w / 2,
    cy = r.y + r.h / 2;
  // across from a left or right handle, centred; else from the edge that stays
  const nx = handle.includes("w") ? r.x + r.w - w : handle.includes("e") ? r.x : cx - w / 2;
  const ny = handle.includes("n") ? r.y + r.h - h : handle.includes("s") ? r.y : cy - h / 2;
  return rect(nx, ny, w, h);
}

/** A rect's four edges while a resize snaps them: left, top, right, bottom in mm. */
interface Edges {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

/** Snap only the edges a handle moves to the other rects' edges and centres; returns rect and guides. */
/** `sizes`: the rects whose width or height a resize may match (default `others`; a plot: every other plot frame). */
export function snapResize(
  r: Rect,
  handle: Handle,
  others: Rect[],
  tol: number,
  sizes: Rect[] = others,
): { rect: Rect; guides: Guide[] } {
  // the rect's edges, the guides to show, and every other rect's lines
  const e: Edges = { x0: r.x, y0: r.y, x1: r.x + r.w, y1: r.y + r.h };
  const guides: Guide[] = [];
  const xs = others.flatMap(xLines),
    ys = others.flatMap(yLines);
  // the edges the handle moves snap to the nearest line within reach
  const { sx, sy } = snapMovedEdges(e, handle, xs, ys, tol);
  // an axis with no edge snap may match a width or height; the edge the handle moves takes it
  const { sw, sh } = matchMovedSizes(e, handle, sizes, tol, !sx, !sy);
  // the result, with a guide for each snap and a labelled guide for each matched size
  const out = rect(e.x0, e.y0, e.x1 - e.x0, e.y1 - e.y0);
  // edge snaps get their snap line
  if (sx) guides.push(guidesFor("x", sx.at, out, others));
  if (sy) guides.push(guidesFor("y", sy.at, out, others));
  // matched sizes get a guide along the moved edge
  guides.push(...sizeGuides(e, handle, sw, sh));
  return { rect: out, guides };
}

/** Snap the edges a handle moves to the nearest line within reach (a snapped edge takes the line's position);
 *  returns the snap along x and along y, null where there was none. */
function snapMovedEdges(e: Edges, handle: Handle, xs: number[], ys: number[], tol: number) {
  // the edges the handle moves snap to the nearest line within reach
  const snapEdge = (v: number, cands: number[]) => nearest([v], cands, tol);
  const sx = handle.includes("w") ? snapEdge(e.x0, xs) : handle.includes("e") ? snapEdge(e.x1, xs) : null;
  const sy = handle.includes("n") ? snapEdge(e.y0, ys) : handle.includes("s") ? snapEdge(e.y1, ys) : null;
  // a snapped edge takes the line's position
  if (sx) {
    if (handle.includes("w")) e.x0 = sx.at;
    else e.x1 = sx.at;
  }
  if (sy) {
    if (handle.includes("n")) e.y0 = sy.at;
    else e.y1 = sy.at;
  }
  return { sx, sy };
}

/** Where an axis had no edge to snap to (`freeX`, `freeY`), give the rect the same width (height) as another rect,
 *  measured from the edge that stays; returns the matched width and height, null where none. */
function matchMovedSizes(e: Edges, handle: Handle, sizes: Rect[], tol: number, freeX: boolean, freeY: boolean) {
  // no edge to snap to along an axis: the same width (height) as another rect, from the edge that stays
  const same = (v: number, sizes: number[]) => {
    // the closest size within reach, if any
    const near = sizes.filter((s) => s > 0 && Math.abs(s - v) <= tol).sort((a, b) => Math.abs(a - v) - Math.abs(b - v));
    return near.length ? near[0] : null;
  };
  // an axis with no edge snap may match a width or height; the edge the handle moves takes it
  const sw =
    freeX && (handle.includes("e") || handle.includes("w"))
      ? same(
          e.x1 - e.x0,
          sizes.map((o) => o.w),
        )
      : null;
  const sh =
    freeY && (handle.includes("n") || handle.includes("s"))
      ? same(
          e.y1 - e.y0,
          sizes.map((o) => o.h),
        )
      : null;
  // the matched size, measured from the edge that stays
  if (sw !== null) {
    if (handle.includes("w")) e.x0 = e.x1 - sw;
    else e.x1 = e.x0 + sw;
  }
  if (sh !== null) {
    if (handle.includes("n")) e.y0 = e.y1 - sh;
    else e.y1 = e.y0 + sh;
  }
  return { sw, sh };
}

/** The labelled guides of a resize's matched sizes, each along the edge the handle moved ("= 70.0 mm wide"). */
function sizeGuides(e: Edges, handle: Handle, sw: number | null, sh: number | null): Guide[] {
  // none, one or two guides
  const guides: Guide[] = [];
  // a matched width: a guide along the moved left or right edge
  if (sw !== null)
    guides.push({
      axis: "x",
      at: handle.includes("w") ? e.x0 : e.x1,
      from: e.y0,
      to: e.y1,
      label: `= ${sw.toFixed(1)} mm wide`,
    });
  // a matched height: a guide along the moved top or bottom edge
  if (sh !== null)
    guides.push({
      axis: "y",
      at: handle.includes("n") ? e.y0 : e.y1,
      from: e.x0,
      to: e.x1,
      label: `= ${sh.toFixed(1)} mm tall`,
    });
  return guides;
}

// --- arranging (Photoshop/Canva-style align, distribute, match size, grid) ---------------------------------------
// All take the rects of the items being arranged and return their new rects, in the same order.

export type AlignMode = "left" | "hcenter" | "right" | "top" | "vcenter" | "bottom";

/** Align every rect to `ref` (the selection's bounds, or the page for a single item). */
export function align(rs: Rect[], mode: AlignMode, ref: Rect): Rect[] {
  return rs.map((r) => {
    // each rect moves to the reference's edge or centre, keeping its size
    switch (mode) {
      // horizontal: left edge, centre, right edge
      case "left":
        return rect(ref.x, r.y, r.w, r.h);
      case "hcenter":
        return rect(ref.x + (ref.w - r.w) / 2, r.y, r.w, r.h);
      case "right":
        return rect(ref.x + ref.w - r.w, r.y, r.w, r.h);
      // vertical: top edge, centre, bottom edge
      case "top":
        return rect(r.x, ref.y, r.w, r.h);
      case "vcenter":
        return rect(r.x, ref.y + (ref.h - r.h) / 2, r.w, r.h);
      case "bottom":
        return rect(r.x, ref.y + ref.h - r.h, r.w, r.h);
    }
  });
}

/**
 * Space rects along an axis. Without `gap`, the outermost two stay and the gaps between neighbours
 * become equal; with `gap` (mm), the first stays and the others follow at that gap.
 */
export function distribute(rs: Rect[], axis: "x" | "y", gap?: number): Rect[] {
  // positions and sizes along the axis, and the items in position order
  const pos = (r: Rect) => (axis === "x" ? r.x : r.y),
    size = (r: Rect) => (axis === "x" ? r.w : r.h);
  const order = rs.map((_, i) => i).sort((a, b) => pos(rs[a]) - pos(rs[b]));
  // the first and last stay; the gap is the given one, or the free room shared equally
  const first = rs[order[0]],
    last = rs[order[order.length - 1]];
  const total = order.reduce((s, i) => s + size(rs[i]), 0);
  const g = gap ?? (order.length > 1 ? (pos(last) + size(last) - pos(first) - total) / (order.length - 1) : 0);
  // each item in order, starting at the first one's position, then its size and the gap
  const out = rs.slice();
  let at = pos(first);
  for (const i of order) {
    // the item at the running position, then past it and the gap
    const r = rs[i];
    // placed at the running position along the axis
    out[i] = axis === "x" ? rect(at, r.y, r.w, r.h) : rect(r.x, at, r.w, r.h);
    at += size(r) + g;
  }
  return out;
}

/** Give every rect the width and/or height of the largest one (top-left corners stay). */
export function matchSize(rs: Rect[], which: "w" | "h" | "both"): Rect[] {
  const W = Math.max(...rs.map((r) => r.w)),
    H = Math.max(...rs.map((r) => r.h));
  return rs.map((r) => rect(r.x, r.y, which === "h" ? r.w : W, which === "w" ? r.h : H));
}

/** Reading order (rows top to bottom, left to right within a row): rows group rects whose centres are close. */
export function readingOrder(rs: Rect[]): number[] {
  // items by vertical centre
  const idx = rs.map((_, i) => i).sort((a, b) => rs[a].y + rs[a].h / 2 - (rs[b].y + rs[b].h / 2));
  const rows: number[][] = [];
  // an item joins the current row when its centre is within half a height of the row's first item; else a new row
  for (const i of idx) {
    // its centre, and the current row's first item
    const cy = rs[i].y + rs[i].h / 2,
      row = rows[rows.length - 1];
    // close enough to the row's centre: same row
    const ref = row ? rs[row[0]] : null;
    if (ref && Math.abs(cy - (ref.y + ref.h / 2)) <= Math.max(ref.h, rs[i].h) / 2) row.push(i);
    else rows.push([i]);
  }
  // each row from left to right
  return rows.flatMap((row) => row.sort((a, b) => rs[a].x - rs[b].x));
}

/** Fit a rect of the given aspect (w/h) inside a cell, centred: for images and RDMs. */
export function contain(cell: Rect, aspect: number): Rect {
  const w = Math.min(cell.w, cell.h * aspect),
    h = w / aspect;
  return rect(cell.x + (cell.w - w) / 2, cell.y + (cell.h - h) / 2, w, h);
}

export interface GridSpec {
  rows: number;
  cols: number;
  gapX: number;
  gapY: number;
  fill: boolean;
  cellW?: number;
  cellH?: number;
}

/**
 * Arrange rects in reading order into a rows x cols grid starting at their bounds' top-left corner.
 * Cells are as large as the largest item (or cellW/cellH); with `fill` items take the cell's size,
 * otherwise they keep their size at the cell's top-left.
 */
export function gridArrange(rs: Rect[], g: GridSpec): Rect[] {
  // the selection's box, and cells as big as the biggest item unless given
  const b = union(rs);
  const cw = g.cellW ?? Math.max(...rs.map((r) => r.w)),
    ch = g.cellH ?? Math.max(...rs.map((r) => r.h));
  const out = rs.slice();
  // items in reading order, cell by cell, row by row
  readingOrder(rs).forEach((i, k) => {
    const row = Math.floor(k / g.cols),
      col = k % g.cols;
    if (row >= g.rows) return; // more items than cells: the rest stay put
    const cell = rect(b.x + col * (cw + g.gapX), b.y + row * (ch + g.gapY), cw, ch);
    out[i] = g.fill ? cell : rect(cell.x, cell.y, rs[i].w, rs[i].h);
  });
  return out;
}

/** The smallest square-ish grid for n items: cols = ceil(sqrt(n)). */
export const autoGrid = (n: number): { rows: number; cols: number } => {
  const cols = Math.max(1, Math.ceil(Math.sqrt(n)));
  return { rows: Math.ceil(n / cols), cols };
};

// --- equal spacing (Figma-style smart spacing) ----------------------------------------------------------------------
/** Nearest rect on each side of `m` along an axis, among those overlapping it on the other axis. */
function neighbours(m: Rect, others: Rect[], axis: "x" | "y"): [Rect | null, Rect | null] {
  // only rects that overlap the item across the axis are neighbours
  const overlap = (o: Rect) => (axis === "x" ? o.y < m.y + m.h && m.y < o.y + o.h : o.x < m.x + m.w && m.x < o.x + o.w);
  let before: Rect | null = null,
    after: Rect | null = null;
  // the closest one before and the closest one after the item
  for (const o of others.filter(overlap)) {
    if (axis === "x") {
      // left of the item and the nearest so far; right of it and the nearest so far
      if (o.x + o.w <= m.x && (!before || o.x + o.w > before.x + before.w)) before = o;
      if (o.x >= m.x + m.w && (!after || o.x < after.x)) after = o;
    } else {
      // above and below, the same way
      if (o.y + o.h <= m.y && (!before || o.y + o.h > before.y + before.h)) before = o;
      if (o.y >= m.y + m.h && (!after || o.y < after.y)) after = o;
    }
  }
  return [before, after];
}

/**
 * When `m` sits nearly centred between its two nearest neighbours on an axis, the offset that makes
 * both gaps equal, and labelled gap guides to draw; null when no axis qualifies within `tol` mm.
 */
export function equalGaps(m: Rect, others: Rect[], tol: number): { dx: number; dy: number; guides: Guide[] } | null {
  // the corrections on each axis and their guides
  let dx = 0,
    dy = 0;
  const guides: Guide[] = [];
  // on each axis, between its nearest neighbour on each side
  for (const axis of ["x", "y"] as const) {
    const [a, b] = neighbours(m, others, axis);
    // needs a neighbour on both sides
    if (!a || !b) continue;
    // the gaps before and after the item
    const g1 = axis === "x" ? m.x - (a.x + a.w) : m.y - (a.y + a.h);
    const g2 = axis === "x" ? b.x - (m.x + m.w) : b.y - (m.y + m.h);
    const d = (g2 - g1) / 2; // move by d to make both gaps (g1 + g2) / 2
    // only when the correction is within reach
    if (Math.abs(d) > tol) continue;
    // the gap both sides will have, as the guides' label
    const gap = (g1 + g2) / 2,
      label = `${gap.toFixed(1)} mm`;
    if (axis === "x") {
      // horizontal: two labelled guides across the gaps, at the item's middle height
      dx = d;
      // the guides meet the item where it will be after the correction
      const y = m.y + m.h / 2,
        x = m.x + d;
      guides.push(
        { axis: "y", at: y, from: a.x + a.w, to: x, label, corrects: "x" },
        { axis: "y", at: y, from: x + m.w, to: b.x, label, corrects: "x" },
      );
    } else {
      // vertical: two labelled guides along the gaps, at the item's middle
      dy = d;
      const x = m.x + m.w / 2,
        y = m.y + d;
      guides.push(
        { axis: "x", at: x, from: a.y + a.h, to: y, label, corrects: "y" },
        { axis: "x", at: x, from: y + m.h, to: b.y, label, corrects: "y" },
      );
    }
  }
  // no gaps to equalise: no snap
  return guides.length ? { dx, dy, guides } : null;
}
