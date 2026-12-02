// Layout grids: pure geometry, the only implementation (Python only validates and stores grids).
// A grid's box comes from its parent: the page (rect_mm), an edge of another grid (anchor: same width or
// height, follows it), or one cell of another grid (in: a nested split). Rows and columns are weights,
// so a grid line moves between two neighbours and every other track keeps its size.
import { contain, rect } from "./geometry";
import type { Rect } from "./protocol";

export type Side = "below" | "above" | "left" | "right";
export type Cell = [number, number, number, number]; // row, col, rowspan, colspan

export interface LayoutGrid {
  rows: number[];
  cols: number[];
  gap_mm?: [number, number];
  cells?: Record<string, Cell>;
  place?: Record<string, [number, number]>; // where each item sits in its cell: fractions of the free room (missing: centred)
  rect_mm?: [number, number, number, number];
  anchor?: { to: string; side: Side; size_mm: number; gap_mm?: number };
  in?: { grid: string; cell: [number, number] };
  comment?: string;
}
export type Grids = Record<string, LayoutGrid>;

export const MIN_TRACK_MM = 4; // preferred track minimum; smaller grids share the available space
export const DEFAULT_GAP: [number, number] = [3, 3];
const gapOf = (g: LayoutGrid): [number, number] => g.gap_mm ?? DEFAULT_GAP;

/** [start, size] of each track along one axis: weights share what the gaps leave. */
export function tracks(start: number, length: number, weights: number[], gap: number): [number, number][] {
  const free = Math.max(0, length - gap * (weights.length - 1)),
    total = weights.reduce((a, b) => a + b, 0);
  let at = start;
  return weights.map((w) => {
    const size = (free * w) / total,
      t: [number, number] = [at, size];
    at += size + gap;
    return t;
  });
}

/** The box of every grid, resolving parents (each grid once; a broken parent leaves the grid out). */
export function gridBoxes(grids: Grids): Map<string, Rect> {
  const out = new Map<string, Rect>(),
    busy = new Set<string>();
  /** The box of one grid, resolving what it hangs on first; each box is computed once. */
  const box = (name: string): Rect | null => {
    // already resolved: reuse it
    if (out.has(name)) return out.get(name)!;
    const g = grids[name];
    if (!g || busy.has(name)) return null; // unknown or a cycle (validation refuses both)
    busy.add(name);
    // a grid on the page has its own rect; an anchored grid sits beside its parent's box; a split cell is that cell
    let r: Rect | null = null;
    // on the page: its own rect
    if (g.rect_mm) r = rect(...g.rect_mm);
    else if (g.anchor) {
      // anchored: the parent's box, the gap toward it, and the grid's size away from it
      const axis = g.anchor.side === "left" || g.anchor.side === "right" ? 0 : 1;
      const p = box(g.anchor.to),
        gap = g.anchor.gap_mm ?? gapOf(grids[g.anchor.to] ?? g)[axis],
        s = g.anchor.size_mm;
      // below or above takes the parent's width; right or left its height
      if (p)
        r =
          g.anchor.side === "below"
            ? rect(p.x, p.y + p.h + gap, p.w, s)
            : g.anchor.side === "above"
              ? rect(p.x, p.y - gap - s, p.w, s)
              : g.anchor.side === "right"
                ? rect(p.x + p.w + gap, p.y, s, p.h)
                : rect(p.x - gap - s, p.y, s, p.h);
    } else if (g.in) {
      // a split cell: that cell of the parent grid
      const p = box(g.in.grid),
        pg = grids[g.in.grid];
      if (p && pg) r = cellRect(p, pg, [g.in.cell[0], g.in.cell[1], 1, 1]);
    }
    // a grid whose parent could not be resolved has no box
    busy.delete(name);
    // each resolved box is kept
    if (r) out.set(name, r);
    return r;
  };
  // resolve every grid
  Object.keys(grids).forEach(box);
  return out;
}

/** The rect of a (spanning) cell inside a grid's box. */
export function cellRect(box: Rect, g: LayoutGrid, [r, c, rs, cs]: Cell): Rect {
  // the gaps and every track's start and size along both axes
  const [gx, gy] = gapOf(g);
  const xs = tracks(box.x, box.w, g.cols, gx),
    ys = tracks(box.y, box.h, g.rows, gy);
  // from the first spanned track's start to the last one's end, on each axis
  const [x0] = xs[c],
    [x1, w1] = xs[c + cs - 1],
    [y0] = ys[r],
    [y1, h1] = ys[r + rs - 1];
  return rect(x0, y0, x1 + w1 - x0, y1 + h1 - y0);
}

/** The cell [row, col] under a point (gaps belong to the nearer track), or null outside the box. */
export function cellAt(box: Rect, g: LayoutGrid, x: number, y: number): [number, number] | null {
  if (x < box.x || x > box.x + box.w || y < box.y || y > box.y + box.h) return null;
  const [gx, gy] = gapOf(g);
  /** The track a coordinate falls in, counting half of each gap to the track before it; past the end: the last. */
  const find = (ts: [number, number][], v: number, gap: number) => {
    // the first track whose end plus half a gap reaches the coordinate
    const i = ts.findIndex(([s, size]) => v <= s + size + gap / 2);
    return i < 0 ? ts.length - 1 : i;
  };
  // the row from y, the column from x
  return [find(tracks(box.y, box.h, g.rows, gy), y, gy), find(tracks(box.x, box.w, g.cols, gx), x, gx)];
}

/** The inner grid line near a point: "col" i is the line between columns i and i+1. */
export function lineAt(
  box: Rect,
  g: LayoutGrid,
  x: number,
  y: number,
  tol: number,
): { axis: "col" | "row"; index: number } | null {
  // outside the box plus the reach: no line
  if (x < box.x - tol || x > box.x + box.w + tol || y < box.y - tol || y > box.y + box.h + tol) return null;
  const [gx, gy] = gapOf(g);
  // the line after a track sits at its end plus half the gap; the last track has no line after it
  const near = (ts: [number, number][], v: number, gap: number) =>
    ts.slice(0, -1).findIndex(([s, size]) => Math.abs(v - (s + size + gap / 2)) <= tol + gap / 2);
  // column lines first, then row lines
  const c = near(tracks(box.x, box.w, g.cols, gx), x, gx);
  if (c >= 0) return { axis: "col", index: c };
  // no column line near: a row line, or none
  const r = near(tracks(box.y, box.h, g.rows, gy), y, gy);
  return r >= 0 ? { axis: "row", index: r } : null;
}

/**
 * New weights after dragging the line after track `i` by `delta` mm: only tracks i and i+1 change, and
 * use MIN_TRACK_MM where it fits, otherwise half the available pair. `mins` = the smallest size each of
 * the two tracks may take (what its intact panels need): the line stops there. Weights come back in mm.
 */
export function dragLine(
  weights: number[],
  i: number,
  delta: number,
  length: number,
  gap: number,
  mins: [number, number] = [0, 0],
): number[] {
  const sizes = tracks(0, length, weights, gap).map(([, s]) => s);
  // Gaps can leave less than the usual minimum. Below storage precision there is no useful edit.
  if (sizes.some((s) => s < 0.01)) return [...weights];
  const pair = sizes[i] + sizes[i + 1];
  const minimum = Math.min(MIN_TRACK_MM, pair / 2),
    lo = Math.max(minimum, mins[0]),
    hi = pair - Math.max(minimum, mins[1]);
  if (lo > hi) return [...weights]; // the panels already need more than the pair holds
  const a = Math.min(hi, Math.max(lo, sizes[i] + delta));
  // stored at 0.01 mm: round so a track stopped at its limit never ends up below it
  const up = (v: number) => Math.ceil(v * 100 - 1e-6) / 100,
    near = (v: number) => Math.round(v * 100) / 100;
  // a track at its lower limit rounds up, at its upper limit rounds down, else to the nearest 0.01 mm
  const ra = a === lo ? up(a) : a === hi ? Math.floor(a * 100 + 1e-6) / 100 : near(a);
  // the other track gets the rest of the pair, rounded the same way
  sizes[i] = ra;
  sizes[i + 1] = a === hi || a === lo ? up(pair - ra - 1e-9) : near(pair - a);
  // other tracks only rounded
  return sizes.map((s, k) => (k === i || k === i + 1 ? s : near(s)));
}

/** Change the number of tracks: new tracks get the average weight; removed ones drop from the end. */
export function resizeTracks(weights: number[], n: number): number[] {
  const avg = weights.reduce((a, b) => a + b, 0) / weights.length;
  return n <= weights.length ? weights.slice(0, Math.max(1, n)) : [...weights, ...Array(n - weights.length).fill(avg)];
}

/**
 * Weights that give track `index` exactly `size` mm, the other tracks sharing what is left in their own proportions
 * (the grid's box keeps its size). Null when nothing would be left for the others, or the grid has one track.
 */
export function withTrackSize(
  weights: number[],
  index: number,
  size: number,
  length: number,
  gap: number,
): number[] | null {
  // the free length, and each track's size now
  const free = Math.max(0, length - gap * (weights.length - 1)),
    sizes = tracks(0, length, weights, gap).map((t) => t[1]);
  // what is left for the other tracks, before and after
  const rest = free - size,
    oldRest = free - sizes[index];
  // one track alone, a size that is not positive, or no room left: refused
  if (weights.length < 2 || !(size > 0) || rest <= 0 || oldRest <= 0) return null;
  // the new size, and the others scaled to share the rest
  return sizes.map((s, i) => Math.round((i === index ? size : (s * rest) / oldRest) * 1e4) / 1e4);
}

/** Cells still inside a rows x cols grid: spans are clipped, items whose cell is gone leave the grid. */
export function clipCells(cells: Record<string, Cell>, rows: number, cols: number): Record<string, Cell> {
  // cells that start outside the new grid go; the others are cut to its edge
  const out: Record<string, Cell> = {};
  for (const [name, [r, c, rs, cs]] of Object.entries(cells)) {
    // kept only when it starts inside; its span clipped to the last row and column
    if (r < rows && c < cols) out[name] = [r, c, Math.min(rs, rows - r), Math.min(cs, cols - c)];
  }
  return out;
}

/** Is a cell free (no item covers it), ignoring `except`? */
export function cellFree(g: LayoutGrid, cell: Cell, except?: string): boolean {
  const [r, c, rs, cs] = cell;
  return Object.entries(g.cells ?? {}).every(
    ([n, [r2, c2, rs2, cs2]]) => n === except || r + rs <= r2 || r2 + rs2 <= r || c + cs <= c2 || c2 + cs2 <= c,
  );
}

/**
 * Fit a panel into a cell, labels included: the space its labels take outside the frames stays the same
 * (fonts do not scale), and the frames scale into what remains. `keep` (multi-axes panels): one scale for
 * both directions, placed top-left, so plots are never stretched and panel letters line up; otherwise the
 * frames fill the cell. `drawn` = everything the panel draws; `frames` = its axes' frames. Returns each
 * frame's new rect (fixed-aspect frames keep their proportions, centred), the map for points (texts,
 * legends) and the panel's new drawn box.
 */
export function fitPanel(
  drawn: Rect,
  frames: Rect[],
  cell: Rect,
  fixed: boolean[] = [],
  keep = false,
): { frames: Rect[]; map: (x: number, y: number) => [number, number]; box: Rect } {
  // the plots' frames together, or the drawn box when there are none
  const u = frames.length
    ? frames.reduce((a, f) =>
        rect(
          Math.min(a.x, f.x),
          Math.min(a.y, f.y),
          Math.max(a.x + a.w, f.x + f.w) - Math.min(a.x, f.x),
          Math.max(a.y + a.h, f.y + f.h) - Math.min(a.y, f.y),
        ),
      )
    : drawn;
  // the margins of text and labels around the frames, on each side
  const ml = u.x - drawn.x,
    mt = u.y - drawn.y;
  const mr = drawn.x + drawn.w - (u.x + u.w),
    mb = drawn.y + drawn.h - (u.y + u.h);
  // the frames go where the cell leaves room for those margins
  const target = rect(cell.x + ml, cell.y + mt, Math.max(1, cell.w - ml - mr), Math.max(1, cell.h - mt - mb));
  // the scale on each axis; with keep (fixed aspect) the smaller one on both
  const fx = target.w / u.w,
    fy = target.h / u.h,
    s = Math.min(fx, fy);
  const sx = keep ? s : fx,
    sy = keep ? s : fy;
  // a point maps from the frames' old box to the new one
  const map = (x: number, y: number): [number, number] => [target.x + (x - u.x) * sx, target.y + (y - u.y) * sy];
  return {
    // each frame mapped; one with a fixed aspect is shrunk to keep it
    frames: frames.map((f, i) => {
      const [x, y] = map(f.x, f.y),
        r = rect(x, y, f.w * sx, f.h * sy);
      return fixed[i] ? contain(r, f.w / f.h) : r;
    }),
    map,
    // the new box: the scaled frames plus the margins, at the cell's corner
    box: rect(cell.x, cell.y, ml + mr + u.w * sx, mt + mb + u.h * sy),
  };
}

/**
 * The smallest tracks that hold every item at its own size (w, h in mm): a column is as wide as its widest
 * item, a row as tall as its tallest; an item spanning tracks widens the last one it spans if they are too
 * small together; empty tracks shrink to MIN_TRACK_MM. Returns track sizes in mm (usable as weights).
 */
export function hugTracks(g: LayoutGrid, sizes: Record<string, [number, number]>): { rows: number[]; cols: number[] } {
  const [gx, gy] = gapOf(g);
  const cols = g.cols.map(() => 0),
    rows = g.rows.map(() => 0);
  const cells = Object.entries(g.cells ?? {}).filter(([n]) => sizes[n]);
  /** Make the tracks from `at` over `span` hold `need` mm: a single track grows to it, a span grows its last track by
   *  what is missing. */
  const fit = (ts: number[], at: number, span: number, need: number, gap: number) => {
    if (span === 1) {
      ts[at] = Math.max(ts[at], need);
      return;
    }
    // a span: grow its last track by what the span is missing
    const have = ts.slice(at, at + span).reduce((a, b) => a + b, 0) + gap * (span - 1);
    if (have < need) ts[at + span - 1] += need - have;
  };
  for (const pass of [1, 2]) {
    // single cells first, then spans on top of them
    // columns, then rows, each from its cells' widths or heights
    for (const [n, [r, c, rs, cs]] of cells) {
      if ((pass === 1) !== (cs === 1)) continue;
      // the columns it covers grow to hold its width (single cells in pass 1, spans in pass 2)
      fit(cols, c, cs, sizes[n][0], gx);
    }
    for (const [n, [r, , rs]] of cells) {
      if ((pass === 1) !== (rs === 1)) continue;
      // the rows it covers grow to hold its height, the same way
      fit(rows, r, rs, sizes[n][1], gy);
    }
  }
  // at least the smallest track, rounded to 0.01 mm
  const tidy = (ts: number[]) => ts.map((t) => Math.round(Math.max(MIN_TRACK_MM, t) * 100) / 100);
  return { rows: tidy(rows), cols: tidy(cols) };
}

/** Length of tracks of these sizes with gaps between them. */
export const spanOf = (sizes: number[], gap: number): number =>
  sizes.reduce((a, b) => a + b, 0) + gap * (sizes.length - 1);

/**
 * Drop the rows and columns no item covers (cells are renumbered). `keep` = cells [row, col] that must
 * stay (a nested grid splits them). At least one row and one column remain.
 */
export function compactTracks(
  g: LayoutGrid,
  keep: [number, number][] = [],
): { grid: LayoutGrid; rowMap: number[]; colMap: number[] } {
  // which rows and columns hold a cell, or a split cell to keep
  const cells = Object.values(g.cells ?? {});
  const usedR = g.rows.map((_, i) => cells.some(([r, , rs]) => i >= r && i < r + rs) || keep.some(([r]) => r === i));
  const usedC = g.cols.map(
    (_, j) => cells.some(([, c, , cs]) => j >= c && j < c + cs) || keep.some(([, c]) => c === j),
  );
  // an empty grid keeps one row and one column
  if (!usedR.some(Boolean)) usedR[0] = true;
  if (!usedC.some(Boolean)) usedC[0] = true;
  // each kept track's new index; dropped tracks get -1
  const index = (used: boolean[]) => {
    let k = 0;
    return used.map((u) => (u ? k++ : -1));
  };
  const rowMap = index(usedR),
    colMap = index(usedC);
  // each cell moved to the new indices, its span counting only kept tracks
  const out: Record<string, Cell> = {};
  for (const [n, [r, c, rs, cs]] of Object.entries(g.cells ?? {})) {
    // how many kept tracks a span covers
    const span = (map: number[], at: number, len: number) => map.slice(at, at + len).filter((x) => x >= 0).length;
    out[n] = [rowMap[r], colMap[c], span(rowMap, r, rs), span(colMap, c, cs)];
  }
  // the grid without the empty tracks, and the index maps
  return {
    grid: { ...g, rows: g.rows.filter((_, i) => usedR[i]), cols: g.cols.filter((_, j) => usedC[j]), cells: out },
    rowMap,
    colMap,
  };
}
