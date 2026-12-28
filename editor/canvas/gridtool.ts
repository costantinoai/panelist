// Layout grids in the editor: fitting items into cells, turning a grid change into one edit, and what
// the pointer is over. Geometry comes from grids.ts; drawing is in paint.ts; gestures are in interact.ts.
// Every grid change is one batch: the grid specs plus the place/translate edits that fit their items,
// so the published figure keeps plain numbers and needs no grid code.
import { addedOverhang, mm2, offset, rect, sidesOut, toScreen, union } from "./geometry";
import {
  DEFAULT_GAP,
  cellAt,
  cellFree,
  cellRect,
  clipCells,
  compactTracks,
  fitPanel,
  gridBoxes,
  hugTracks,
  lineAt,
  resizeTracks,
  spanOf,
  tracks,
  type Cell,
  type Grids,
  type LayoutGrid,
} from "./grids";
import type { Edit, Rect } from "./protocol";
import { scaleOwnedEdit } from "./owned";
import { arrangeRect, moveEdit, placeEdit, state, topPanel, type Item, type Model } from "./state";

const same = (a: Rect, b: Rect, eps = 0.01) =>
  Math.abs(a.x - b.x) < eps && Math.abs(a.y - b.y) < eps && Math.abs(a.w - b.w) < eps && Math.abs(a.h - b.h) < eps;
const r2 = mm2;

/** The grids as shown now: the live draft of a gesture or stepper, else what the last render stored. */
export const liveGrids = (): Grids => state.gridDraft ?? state.model?.grids ?? {};

/** Any group or target by name, hidden ones too (names are taken either way). */
const anyNamed = (m: Model, name: string): Item | null =>
  m.groups.find((g) => g.name === name) ?? m.targets.find((t) => t.name === name) ?? null;

/** A grid's occupant by name, as fitting and room checks see it: a hidden (deleted) panel keeps its cell, so the eye
 *  puts it back there, but takes no room and is never fitted while hidden. */
const itemNamed = (m: Model, name: string): Item | null => {
  const it = anyNamed(m, name);
  return it && !it.hidden ? it : null;
};

/** One cell of a grid as a page rect (where a drop would land), or null. */
export function cellBox(grids: Grids, grid: string, [r, c]: [number, number]): Rect | null {
  const box = gridBoxes(grids).get(grid),
    g = grids[grid];
  return box && g ? cellRect(box, g, [r, c, 1, 1]) : null;
}

/** Each item's cell rect in a set of grids. */
function cellRects(grids: Grids): Map<string, Rect> {
  const boxes = gridBoxes(grids),
    out = new Map<string, Rect>();
  // each grid's cells, measured inside its resolved box; a grid without a box has no cells to report
  for (const [name, g] of Object.entries(grids)) {
    const box = boxes.get(name);
    if (box) for (const [item, cell] of Object.entries(g.cells ?? {})) out.set(item, cellRect(box, g, cell));
  }
  // by item name, the rect of the cell it holds
  return out;
}

/** How an ungrouped item fits a cell. Groups use only their shared translation. */
function fitOf(it: Item, cell: Rect) {
  // the object on its own, its plots, and how they scale and move to fit the cell
  const parts = [it];
  const axes = parts.filter((p) => p.kind === "Axes" && p.frame);
  // plots fitted together, so their gaps and sizes keep their proportions
  const fit = fitPanel(
    it.box,
    axes.map((a) => a.frame!),
    cell,
    axes.map((a) => !!a.fixedAspect),
  );
  return { parts, axes, fit };
}

/** Fit an ungrouped object into a cell (panels are moved intact: see `targets`). */
function fitEdits(it: Item, cell: Rect): Edit[] {
  const { parts, axes, fit } = fitOf(it, cell);
  const edits: Edit[] = axes.map((a, i) => placeEdit(a, fit.frames[i]));
  for (const p of parts.filter((q) => !axes.includes(q))) {
    // texts and legends follow, unscaled
    // each text or legend keeps its size and moves with the point it sat at
    const cx = p.box.x + p.box.w / 2,
      cy = p.box.y + p.box.h / 2;
    const [nx, ny] = axes.length ? fit.map(cx, cy) : [cell.x + cell.w / 2, cell.y + cell.h / 2];
    // only a real move becomes an edit
    if (Math.abs(nx - cx) + Math.abs(ny - cy) > 0.01)
      edits.push({ op: "translate_target", target: p.name, dx_mm: r2(nx - cx), dy_mm: r2(ny - cy) });
  }
  return edits;
}

/**
 * Where a rigid panel sits in a cell: at fractions (fx, fy) of the cell's free room,
 * 0 at the left or top, 0.5 centred, 1 at the right or bottom. The fractions are stored in the grid (`place`,
 * missing: centred), so the panels of a row share a vertical centre and those of a column a horizontal one, a grid
 * change never pulls a panel to a corner, and a panel whose size changes goes back to its place. The one rule for
 * cell positions: edits and live previews both use it.
 */
function placeInCell(box: Rect, cell: Rect, [fx, fy]: [number, number]): Rect {
  return rect(r2(cell.x + (cell.w - box.w) * fx), r2(cell.y + (cell.h - box.h) * fy), box.w, box.h);
}

const CENTRED: [number, number] = [0.5, 0.5];

/** An item's stored place in its cell (centred when none is stored). */
export function placeOf(grids: Grids, item: string): [number, number] {
  for (const g of Object.values(grids)) if (g.cells?.[item]) return g.place?.[item] ?? CENTRED;
  return CENTRED;
}

/** The place a box at `box` has in `cell`: fractions of the free room, inside the cell; centred without room. */
function fracIn(box: Rect, cell: Rect): [number, number] {
  const f = (pos: number, start: number, room: number) =>
    room > ROOM_TOL_MM ? Math.round(Math.min(1, Math.max(0, (pos - start) / room)) * 1e4) / 1e4 : 0.5;
  return [f(box.x, cell.x, cell.w - box.w), f(box.y, cell.y, cell.h - box.h)];
}

/** The grids with `item`'s place set to where `box` sits in its cell (a drop, or a move inside the cell). */
export function placeFrom(grids: Grids, item: string, box: Rect): Grids {
  const at = inGrid(grids, item),
    cell = cellRects(grids).get(item);
  if (!at || !cell) return grids;
  const frac = fracIn(box, cell),
    g = grids[at.grid],
    { [item]: _old, ...rest } = g.place ?? {};
  const place = frac[0] === 0.5 && frac[1] === 0.5 ? rest : { ...rest, [item]: frac }; // centred is the default
  const spec: LayoutGrid = { ...g, place };
  if (!Object.keys(place).length) delete spec.place;
  return { ...grids, [at.grid]: spec };
}

/**
 * A move of panels that sit in grid cells, as new places in those cells (null when the edit is anything else).
 * Every way of moving a panel (drag, nudge, typed offset, align) goes through the canvas's one commit, which
 * turns such an edit into a place change: the grid edit then makes the move, and the place is remembered.
 */
export function placedByEdit(m: Model, grids: Grids, edit: Edit): Grids | null {
  const list = edit.op === "batch" ? edit.edits : [edit];
  // go through every move of the edit; anything else in it means it is not a move inside a cell
  let out = grids;
  for (const e of list) {
    if (e.op !== "translate_group" && e.op !== "set_group_translate") return null;
    // only a panel that sits in a grid has a place to update
    const it = m.groups.find((g) => g.name === e.group);
    if (!it || !inGrid(grids, it.name)) return null;
    // where the panel's box will be after this move
    const [tx, ty] = it.translate ?? [0, 0];
    const to = e.op === "translate_group" ? offset(it.box, e.dx_mm, e.dy_mm) : offset(it.box, e.x_mm - tx, e.y_mm - ty);
    // that box, as the panel's new place in its cell
    out = placeFrom(out, it.name, to);
  }
  return out;
}

/** Panels in cells whose drawn size changed since the last render (text styles, a resized plot), moved back to
 *  their stored place; null when none moved. Unchanged panels are left alone, so opening a layout changes nothing. */
export function settleEdit(m: Model, grids: Grids, prevSize: Map<string, [number, number]>): Edit | null {
  const edits: Edit[] = [];
  // every item in a cell whose size changed since the edit was sent
  for (const [name, cell] of cellRects(grids)) {
    const it = itemNamed(m, name),
      was = prevSize.get(name);
    // only panels with a known earlier size; one of the same size (within the tolerance) is never moved
    if (!it || it.kind !== "group" || !was) continue;
    if (Math.abs(was[0] - it.box.w) <= ROOM_TOL_MM && Math.abs(was[1] - it.box.h) <= ROOM_TOL_MM) continue;
    // where its stored place in the cell puts it at its new size
    const to = placeInCell(it.box, cell, placeOf(grids, name));
    if (Math.abs(to.x - it.box.x) <= ROOM_TOL_MM && Math.abs(to.y - it.box.y) <= ROOM_TOL_MM) continue; // there already (render noise)
    edits.push(...moveEdits(it, to));
  }
  return edits.length === 0 ? null : edits.length === 1 ? edits[0] : { op: "batch", edits };
}

/** Show a hidden item again (the eye in Layers): a panel that kept its cell goes back to its place there, as grids
 *  may have changed while it was hidden (and were never fitted to it). One edit, one undo step. */
export function showEdit(m: Model, grids: Grids, it: Item): Edit {
  const shown: Edit = { op: "set_hidden", names: it.kind === "group" ? (it.targets ?? []) : [it.name], hidden: false };
  // a hidden panel that no longer fits its cell: grow the grid (and the page) to hold it, when that can be done
  const cell = cellRects(grids).get(it.name);
  if (cell && (it.box.w > cell.w + ROOM_TOL_MM || it.box.h > cell.h + ROOM_TOL_MM)) {
    // grow when it can; else it is shown at its place, sticking out
    const grown = growToHold(m, grids, it, shown);
    if (grown) return grown;
  }
  // else it goes back at its stored place in its cell
  const moves = cell ? moveEdits(it, placeInCell(it.box, cell, placeOf(grids, it.name))) : [];
  return moves.length ? { op: "batch", edits: [shown, ...moves] } : shown;
}

/**
 * A panel shown again whose cell is too small for it (a rearranged page left it an empty cell): its page grid's
 * tracks grow to hold it, never shrink, the grid grows from its top-left corner, and the page grows below by as much
 * as the grid passes its old bottom (keeping the bottom margin); every panel is put back at its place in its cell.
 * Null for a cell that is not in a page grid of its own (nested or anchored grids keep the plain show).
 */
function growToHold(m: Model, grids: Grids, it: Item, shown: Edit): Edit | null {
  // the grid that holds the item; only a grid on the page with no grids hanging on it can grow
  const name = Object.keys(grids).find((n) => grids[n].cells?.[it.name]);
  const g = name ? grids[name] : undefined;
  if (!name || !g?.rect_mm || Object.values(grids).some((x) => x.in?.grid === name || x.anchor?.to === name))
    return null;
  // its gap and its rect on the page
  const [gx, gy] = g.gap_mm ?? DEFAULT_GAP,
    [x, y, w, h] = g.rect_mm;
  /** Track weights turned into millimetres: the length less the gaps, shared in proportion. */
  const inMm = (ws: number[], span: number, gap: number) => {
    const sum = ws.reduce((a, b) => a + b, 0),
      free = span - gap * (ws.length - 1);
    return ws.map((v) => (v / sum) * free);
  };
  // what every panel of the grid needs, the shown item at its full size
  const sizes: Record<string, [number, number]> = {};
  for (const n of Object.keys(g.cells ?? {})) {
    const o = n === it.name ? it : itemNamed(m, n);
    // the shown item itself, else the panel by name
    if (o) sizes[n] = [o.box.w, o.box.h];
  }
  // each track keeps its size, or grows to hold its panels, never shrinks
  const hug = hugTracks(g, sizes);
  const cols = inMm(g.cols, w, gx).map((v, i) => r2(Math.max(v, hug.cols[i]))),
    rows = inMm(g.rows, h, gy).map((v, i) => r2(Math.max(v, hug.rows[i])));
  // the grid's new rect, and how much taller it got
  const grid: LayoutGrid = { ...g, cols, rows, rect_mm: [x, y, r2(spanOf(cols, gx)), r2(spanOf(rows, gy))] };
  const grow = r2(y + grid.rect_mm![3] - (y + h));
  // the item is shown again; a grid that got taller makes the page taller by as much, plots pinned at their size
  const extra: Edit[] = [shown];
  if (grow > ROOM_TOL_MM) extra.push({ op: "set_page", height_mm: r2(m.page.h + grow) }, ...pinPlots(m));
  // the model as it will be with the item shown, so the room check counts it
  const mShown = {
    ...m,
    groups: m.groups.map((x) => (x === it ? { ...x, hidden: false } : x)),
    targets: m.targets.map((x) => (x === it ? { ...x, hidden: false } : x)),
  } as Model;
  // one edit: the grown grid, the page and the shown item together
  return gridsEdit(mShown, grids, { ...grids, [name]: grid }, extra);
}

/** The edits that move an item (a panel or one object) to `to` at its current size. */
function moveEdits(it: Item, to: Rect): Edit[] {
  // how far the item has to move; a move under 0.01 mm is no move
  const dx = r2(to.x - it.box.x),
    dy = r2(to.y - it.box.y);
  if (Math.abs(dx) + Math.abs(dy) <= 0.01) return [];
  // the item's own move edit, when it can move
  const edit = moveEdit(it, dx, dy);
  return edit ? [edit] : [];
}

/** The cell holding this item's top-level panel, if any: whatever moves or resizes the item, or a part of it, must
 *  keep it inside (panels are rigid; a cell never holds a panel larger than itself). */
export function heldCell(m: Model, grids: Grids, it: Item): Rect | null {
  return cellRects(grids).get(topPanel(m, it).name) ?? null;
}

/**
 * A shift of items inside the cell their top-level panel holds, limited so they stay inside it (a small drag or
 * nudge moves a panel, or parts of it, but never pokes out). Along an axis where they are larger than the cell
 * they do not move. Unchanged when the items are not all in the same held panel.
 */
export function clampToCell(m: Model, grids: Grids, items: Item[], dx: number, dy: number): [number, number] {
  // the cell the first item sits in; items from different panels are not held by one cell
  const cell = items.length ? heldCell(m, grids, items[0]) : null;
  if (!cell || items.some((it) => topPanel(m, it) !== topPanel(m, items[0]))) return [dx, dy];
  // the box around the moving items, and the move kept within the cell on each axis
  const box = union(items.map((it) => it.box));
  // a box bigger than the cell cannot move at all on that axis
  const clamp = (v: number, lo: number, hi: number) => (lo > hi ? 0 : Math.min(hi, Math.max(lo, v)));
  return [
    clamp(dx, cell.x - box.x, cell.x + cell.w - (box.x + box.w)),
    clamp(dy, cell.y - box.y, cell.y + cell.h - (box.y + box.h)),
  ];
}

/** Where an item's drawn box goes when its frame (or offset) goes from `from` to `to`: moved and grown alike. */
export const boxAfter = (it: Item, from: Rect, to: Rect): Rect =>
  rect(it.box.x + to.x - from.x, it.box.y + to.y - from.y, it.box.w + to.w - from.w, it.box.h + to.h - from.h);

/** Why an item drawn at `box` would not fit the cell its top-level panel holds: an edge further out of the cell
 *  than it already is. Null when it fits. The check for typed positions and resize handles (drags are clamped). */
export function cellLeak(m: Model, grids: Grids, it: Item, box: Rect): RoomProblem | null {
  // an item in no cell can stick out of nothing
  const cell = heldCell(m, grids, it);
  if (!cell) return null;
  // how much further out of its cell the new box reaches than the old one did, on its worst side
  const was = sidesOut(cell, it.box),
    by = Math.max(...sidesOut(cell, box).map((v, i) => v - was[i]));
  if (by <= ROOM_TOL_MM) return null;
  // the panel to name: the item's own, or the item when it is the panel
  const top = topPanel(m, it).name;
  return {
    rect: cell,
    text: `${it.name} would stick out of ${top === it.name ? "its" : `${top}'s`} cell by ${r2(by)} mm; take ${top} out of the cell first`,
  };
}

/** Items whose cell moved or resized from `before` to `after`, or whose stored place changed, with their new cell. */
function movedCells(m: Model, before: Grids, after: Grids): Map<Item, Rect> {
  // compare every item's cell before and after
  const old = cellRects(before),
    out = new Map<Item, Rect>();
  for (const [name, r] of cellRects(after)) {
    // an item counts when its cell is new, has moved or resized, or its place in the cell changed
    const it = itemNamed(m, name),
      o = old.get(name);
    // did its place in the cell change?
    const placed = String(placeOf(before, name)) !== String(placeOf(after, name));
    if (it && (!o || !same(o, r) || placed)) out.set(it, r);
  }
  return out;
}

/** Where each moved item will be drawn, and whether it moves intact (panels, and every item when `move`) or is
 *  fitted into its cell (loose Axes). Shared by the edit and the live preview, so the preview is what is stored. */
function targets(
  m: Model,
  before: Grids,
  after: Grids,
  move: boolean,
): Map<Item, { to: Rect; cell: Rect; intact: boolean }> {
  return new Map(
    [...movedCells(m, before, after)].map(([it, cell]) => {
      const intact = move || it.kind === "group";
      return [
        it,
        { cell, intact, to: intact ? placeInCell(it.box, cell, placeOf(after, it.name)) : fitOf(it, cell).fit.box },
      ];
    }),
  );
}

/** Where each of those items will be drawn: for live previews (its pixels scaled into this box). */
export function previewRects(m: Model, before: Grids, after: Grids, move = false): Map<Item, Rect> {
  return new Map([...targets(m, before, after, move)].map(([it, { to }]) => [it, to]));
}

/**
 * One edit from `before` to `after`: changed grid specs, deleted grids, and the fitting of every item
 * whose cell moved or resized (items whose cell did not change are not touched, so they never drift).
 * `move`: every item moves intact and keeps its size (Fit grid to panels); panels always do (placeInCell).
 */
export function gridsEdit(m: Model, before: Grids, after: Grids, extra: Edit[] = [], move = false): Edit | null {
  const edits: Edit[] = [...extra];
  for (const [name, g] of Object.entries(after)) {
    if (JSON.stringify(before[name]) !== JSON.stringify(g)) edits.push({ op: "set_grid", grid: name, spec: tidy(g) });
  }
  // Detach surviving children before deleting their parent: the backend checks each deletion.
  const removed = new Set(Object.keys(before).filter((name) => !(name in after))),
    deleted = new Set<string>();
  /** Delete one grid, after any removed grid that hangs on it, each exactly once. */
  const remove = (name: string) => {
    // each grid is deleted once
    if (deleted.has(name)) return;
    // its removed children go first
    for (const child of childrenOf(before, name)) if (removed.has(child)) remove(child);
    edits.push({ op: "delete_grid", grid: name });
    deleted.add(name);
  };
  // every removed grid, children first
  removed.forEach(remove);
  // then the items: a panel moves intact to its place, a loose object is fitted into its cell
  for (const [it, { to, cell, intact }] of targets(m, before, after, move))
    edits.push(...(intact ? moveEdits(it, to) : fitEdits(it, cell)));
  // no edit, one edit, or a batch of all of them
  return edits.length === 0 ? null : edits.length === 1 ? edits[0] : { op: "batch", edits };
}

/**
 * Weights rounded for storage (0.01) without losing their ratio, never to zero, and stable: weights summing under 10
 * are first scaled by a power of ten to a sum of at least 100, which a second pass leaves alone.
 */
const tidyWeights = (ws: number[]): number[] => {
  // Decided on the rounded weights, so the result is a fixed point: kept when they still sum to 10 or more, else
  // scaled to sum 100 or more first (which rounding to 0.01 cannot bring back under 10).
  const scaled = (k: number) => ws.map((w) => Math.max(0.01, r2(w * k)));
  const sum = (v: number[]) => v.reduce((x, y) => x + y, 0),
    once = scaled(1);
  return sum(once) >= 10 ? once : scaled(10 ** Math.ceil(Math.log10(100 / sum(ws))));
};

/** The grids exactly as they will be stored (grids equal to `unchanged` are left as they are): the room check
 *  and the edit both use this, so what was checked is what is stored. */
export const canonical = (grids: Grids, unchanged: Grids = {}): Grids =>
  Object.fromEntries(
    Object.entries(grids).map(([n, g]) => [n, JSON.stringify(unchanged[n]) === JSON.stringify(g) ? g : tidy(g)]),
  );

/** Rounded numbers, so the stored JSON stays readable; idempotent. */
function tidy(g: LayoutGrid): LayoutGrid {
  const out: LayoutGrid = { ...g, rows: tidyWeights(g.rows), cols: tidyWeights(g.cols) };
  const place = Object.entries(g.place ?? {}).filter(([n]) => g.cells?.[n]); // only items still in a cell
  // keep the places of items still in a cell, and drop the key when none is left
  if (place.length) out.place = Object.fromEntries(place);
  else delete out.place;
  // round the rect and an anchor's size the same way
  if (g.rect_mm) out.rect_mm = g.rect_mm.map(r2) as LayoutGrid["rect_mm"];
  if (g.anchor) out.anchor = { ...g.anchor, size_mm: r2(g.anchor.size_mm) };
  return out;
}

// --- room for intact panels ---------------------------------------------------------------------------------------
// Panels are rigid: a grid never resizes one, so every cell must hold its panel and every
// grid must stay on the page. One check serves every grid command; an edit that adds or worsens a conflict is
// refused with a message, so nothing is ever clipped, overlapped or pushed off the page in silence.
const ROOM_TOL_MM = 0.05;

export interface Conflict {
  key: string;
  missing: number;
  text: string;
}

/**
 * Every place where `grids` cannot hold what they hold: a cell smaller than its (rigid) panel, or an item its cell
 * would put further off the page than it already is, on any edge. Only content counts: an empty part of a grid
 * past the page edge holds nothing (whatever is later put there is checked then).
 */
export function conflicts(m: Model, grids: Grids): Conflict[] {
  const out: Conflict[] = [],
    boxes = gridBoxes(grids);
  /** Record a shortage worth naming: more than the tolerance; a page overhang names how far, a cell what is missing. */
  const add = (key: string, missing: number, text: string) => {
    if (missing > ROOM_TOL_MM)
      out.push({
        key,
        missing,
        text: key.endsWith(":page") ? `${text} by ${r2(missing)} mm` : `${text} (${r2(missing)} mm short)`,
      });
  };
  // every grid with a box, every item in its cells
  for (const [name, g] of Object.entries(grids)) {
    const b = boxes.get(name);
    // a grid with no box has nothing to check
    if (!b) continue;
    for (const [item, cell] of Object.entries(g.cells ?? {})) {
      // an item that no longer exists has nothing to check
      const it = itemNamed(m, item);
      if (!it) continue;
      const c = cellRect(b, g, cell),
        panel = it.kind === "group";
      if (panel) {
        // a loose axes fills whatever cell it gets
        add(`${item}:w`, it.box.w - c.w, `${item} needs a wider cell`);
        add(`${item}:h`, it.box.h - c.h, `${item} needs a taller cell`);
      }
      // where placement puts it (the one rule), as far as the cell holds it: what a too-small cell cannot hold is its :w/:h conflict
      // the panel as far as its cell holds it, at the place the cell puts it
      const held = rect(it.box.x, it.box.y, Math.min(it.box.w, c.w), Math.min(it.box.h, c.h));
      const lands = panel ? placeInCell(held, c, placeOf(grids, item)) : c;
      // does that place push it off the page?
      add(
        `${item}:page`,
        addedOverhang(m.page, panel ? rect(it.box.x, it.box.y, held.w, held.h) : arrangeRect(it, "frame"), lands),
        `${item} would leave the page`,
      );
    }
  }
  return out;
}

/** Conflicts that going from `before` to `after` adds or worsens (an edit may leave old ones, never add one). */
export function newConflicts(m: Model, before: Grids, after: Grids): Conflict[] {
  const old = new Map(conflicts(m, before).map((c) => [c.key, c.missing]));
  return conflicts(m, after).filter((c) => c.missing > (old.get(c.key) ?? 0) + ROOM_TOL_MM);
}

export interface RoomProblem {
  rect: Rect;
  text: string;
}

/** What a grid change would have no room for, and where: the cells of the items it would squeeze or push off the
 *  page. The same check as the refusal on release, shown while the change is still being made. */
export function roomProblems(m: Model, before: Grids, after: Grids): RoomProblem[] {
  const stored = canonical(after, before),
    cells = cellRects(stored);
  // the grids as they will be stored, and the conflicts the change adds
  return newConflicts(m, before, stored).flatMap((c) => {
    // each one shown on the cell of the item it names
    const r = cells.get(c.key.slice(0, c.key.lastIndexOf(":")));
    return r ? [{ rect: r, text: c.text }] : [];
  });
}

/**
 * While the line after track `index` is dragged, the smallest sizes tracks `index` and `index + 1` may take.
 * Only what spans one of the two and not the other limits the drag (a panel spanning both keeps its room);
 * a nested grid counts with the room its own panels need.
 */
export function lineLimits(m: Model, grids: Grids, name: string, axis: "col" | "row", index: number): [number, number] {
  const g = grids[name],
    box = gridBoxes(grids).get(name);
  // no grid or no box: the line can go anywhere
  if (!g || !box) return [0, 0];
  // the gap and each track's size along the line's axis
  const cols = axis === "col",
    gap = (g.gap_mm ?? DEFAULT_GAP)[cols ? 0 : 1];
  const sizes = tracks(0, cols ? box.w : box.h, cols ? g.cols : g.rows, gap).map(([, s]) => s);
  // a cell's start and span along that axis
  const along = (c: Cell): [number, number] => (cols ? [c[1], c[3]] : [c[0], c[2]]);
  // what each occupied cell needs: a panel's size, a split cell's nested grid's smallest size
  const occupants: [Cell, number][] = panels(m, g).map(([it, c]) => [c, cols ? it.box.w : it.box.h]);
  for (const child of childrenOf(grids, name)) {
    // a split cell's nested grid needs its own smallest size
    const i = grids[child].in;
    if (i) occupants.push([[i.cell[0], i.cell[1], 1, 1], minExtent(m, grids, child, axis)]);
  }
  // the smallest size each of the two tracks beside the line can take
  const lim: [number, number] = [0, 0];
  for (const [cell, need] of occupants) {
    // only an occupant that covers one of the two tracks and not the other limits the line
    const [at, len] = along(cell),
      hasA = at <= index && index < at + len,
      hasB = at <= index + 1 && index + 1 < at + len;
    if (hasA === hasB) continue;
    // what the occupant's other tracks and gaps already give it; the track beside the line must give the rest
    let rest = gap * (len - 1);
    for (let k = at; k < at + len; k++) if (k !== index && k !== index + 1) rest += sizes[k];
    lim[hasA ? 0 : 1] = Math.max(lim[hasA ? 0 : 1], need - rest + ROOM_TOL_MM); // a hair over: panel sizes are
  } // measured to 0.1 px per render
  return lim;
}

/** Intact panels of a grid, with their cells (loose objects fill their cells and need no room). */
const panels = (m: Model, g: LayoutGrid) =>
  Object.entries(g.cells ?? {})
    .map(([n, cell]) => [itemNamed(m, n), cell] as const)
    .filter((p): p is readonly [Item, Cell] => p[0]?.kind === "group");

/**
 * The smallest length of a grid along an axis that still holds its panels and nested grids, keeping its own track
 * weights: a track of weight w out of W gets (length - gaps) * w / W, so each occupant (one cell or a span) needs
 * length >= gaps + (need - its inner gaps) * W / (its weights).
 */
function minExtent(m: Model, grids: Grids, name: string, axis: "col" | "row", seen = new Set<string>()): number {
  // a grid not there, or one already being measured (a cycle), needs nothing
  const g = grids[name];
  if (!g || seen.has(name)) return 0;
  seen.add(name);
  // its track weights along the axis, their total, and the gaps
  const cols = axis === "col",
    ws = cols ? g.cols : g.rows,
    total = ws.reduce((x, y) => x + y, 0);
  const gap = (g.gap_mm ?? DEFAULT_GAP)[cols ? 0 : 1],
    gaps = gap * (ws.length - 1);
  // what each occupant needs: a panel its size, a split cell its nested grid's smallest size
  const occupants: [number, number, number][] = panels(m, g).map(([it, c]) =>
    cols ? [c[1], c[3], it.box.w] : [c[0], c[2], it.box.h],
  );
  for (const child of childrenOf(grids, name)) {
    // a split cell's nested grid needs its own smallest size
    const i = grids[child].in;
    if (i) occupants.push([cols ? i.cell[1] : i.cell[0], 1, minExtent(m, grids, child, axis, seen)]);
  }
  // the length whose weighted share gives every occupant what it needs
  let need = 0;
  for (const [at, len, size] of occupants) {
    // the weight its span gets; with it, the length it needs after its own gaps
    const w = ws.slice(at, at + len).reduce((x, y) => x + y, 0);
    if (w > 0) need = Math.max(need, ((size - gap * (len - 1)) * total) / w);
  }
  // the gaps come on top, when anything needs room at all
  let extent = need > 0 ? need + gaps : 0;
  // a grid attached below or above takes this grid's width (left or right: its height), so it needs that too
  for (const child of childrenOf(grids, name)) {
    const side = grids[child].anchor?.side;
    // an attached grid along this axis
    if (side && (cols ? side === "below" || side === "above" : side === "left" || side === "right")) {
      extent = Math.max(extent, minExtent(m, grids, child, axis, seen));
    }
  }
  return extent;
}

// --- building grids -----------------------------------------------------------------------------------------------
export function newGridName(grids: Grids, m: Model): string {
  // a name is used when a grid or any item already has it
  const used = (n: string) => n in grids || !!anyNamed(m, n);
  // the first free grid_1, grid_2, ...
  let k = 1;
  while (used(`grid_${k}`)) k++;
  return `grid_${k}`;
}

/**
 * Rows of items as they sit on the page: items whose heights overlap by more than half share a row;
 * each row is ordered left to right. This is how a drawn grid keeps the arrangement it was drawn over.
 */
export function bands(items: Item[]): Item[][] {
  const rows: Item[][] = [];
  // items from top to bottom; each joins the first row it overlaps by more than half the smaller height
  for (const it of [...items].sort((a, b) => a.box.y - b.box.y)) {
    const row = rows.find((r) =>
      r.some((o) => {
        // how much the item and the row's member overlap vertically
        const overlap = Math.min(o.box.y + o.box.h, it.box.y + it.box.h) - Math.max(o.box.y, it.box.y);
        return overlap > 0.5 * Math.min(o.box.h, it.box.h);
      }),
    );
    // else it starts a new row
    if (row) row.push(it);
    else rows.push([it]);
  }
  // each row ordered from left to right
  return rows.map((r) => r.sort((a, b) => a.box.x - b.box.x));
}

/**
 * A grid drawn over the page. The panels (groups) and loose axes whose centre lies inside it fill its
 * cells, keeping their arrangement (rows as they sit, left to right); with none, an empty 2 x 2 grid.
 */
export function drawnGrid(r: Rect, items: Item[]): LayoutGrid {
  // the panels and plots whose centre is inside the drawn box and that are not in a grid yet
  const inside = items.filter((it) => {
    const cx = it.box.x + it.box.w / 2,
      cy = it.box.y + it.box.h / 2;
    // only panels and plots count
    return (
      (it.kind === "group" || it.kind === "Axes") &&
      cx > r.x &&
      cx < r.x + r.w &&
      cy > r.y &&
      cy < r.y + r.h &&
      !inGrid(liveGrids(), it.name)
    );
  });
  // rows of items as they sit; an empty box gets a 2 x 2 grid
  const rows = inside.length ? bands(inside) : [[], []];
  const cols = Math.max(2 - Math.min(1, inside.length), ...rows.map((b) => b.length));
  // each item takes its cell in its row; an item alone in its row spans all columns
  const cells: Record<string, Cell> = {};
  rows.forEach((band, i) =>
    band.forEach((it, j) => {
      cells[it.name] = [i, j, 1, band.length === 1 ? cols : 1];
    }),
  );
  const g: LayoutGrid = {
    rect_mm: [r.x, r.y, r.w, r.h],
    rows: Array(rows.length).fill(1),
    cols: Array(cols).fill(1),
    gap_mm: [...DEFAULT_GAP],
    cells,
  };
  // Start with room for intact panels, including their labels, instead of shrinking them to the drag box.
  const sizes = Object.fromEntries(inside.map((it) => [it.name, [it.box.w, it.box.h] as [number, number]]));
  const min = hugTracks(g, sizes);
  return {
    ...g,
    ...min,
    rect_mm: [
      r.x,
      r.y,
      Math.max(r.w, spanOf(min.cols, DEFAULT_GAP[0])),
      Math.max(r.h, spanOf(min.rows, DEFAULT_GAP[1])),
    ],
  };
}

/** The grids with these items taken out of their cells (they stay where they are on the page); null when none
 *  of them sat in a grid. Shared by every move that takes panels away from their cells. */
export function withoutCells(grids: Grids, names: string[]): Grids | null {
  // only names that hold a cell; none: nothing changes
  const held = names.filter((n) => inGrid(grids, n));
  if (!held.length) return null;
  // every grid without those items' cells
  return Object.fromEntries(
    Object.entries(grids).map(([n, g]) => [
      n,
      !held.some((h) => g.cells?.[h])
        ? g
        : { ...g, cells: Object.fromEntries(Object.entries(g.cells ?? {}).filter(([c]) => !held.includes(c))) },
    ]),
  );
}

/** The grid (and cell) holding an item, if any. */
export const inGrid = (grids: Grids, item: string): { grid: string; cell: Cell } | null => {
  for (const [name, g] of Object.entries(grids)) if (g.cells?.[item]) return { grid: name, cell: g.cells[item] };
  return null;
};

/** A copy of the grids with one grid changed by `f`. */
export const withGrid = (grids: Grids, name: string, f: (g: LayoutGrid) => LayoutGrid): Grids => ({
  ...grids,
  [name]: f(structuredClone(grids[name])),
});

/** Change track counts; released items stay put, and a nested grid whose cell disappears detaches. */
export const setTracks = (grids: Grids, name: string, rows: number, cols: number): Grids => {
  // the new track counts, and the cells clipped to them
  const g = grids[name];
  const out = { ...g, rows: resizeTracks(g.rows, rows), cols: resizeTracks(g.cols, cols) };
  out.cells = clipCells(g.cells ?? {}, out.rows.length, out.cols.length);
  // split cells that fall outside the new tracks: their nested grids are detached
  const removed = childrenOf(grids, name).filter((n) => {
    // the cell a split grid sits in
    const cell = grids[n].in?.cell;
    return cell && (cell[0] >= out.rows.length || cell[1] >= out.cols.length);
  });
  return { ...detachGrids(grids, removed), [name]: out };
};

/**
 * Add or remove rows and columns. Adding splits the grid's space, unless that would squeeze a panel: then the
 * tracks keep their size in mm and the grid grows by the new ones (a split cell cannot grow; the room check
 * then refuses the edit as usual).
 */
export function changeTracks(m: Model, grids: Grids, name: string, rows: number, cols: number): Grids {
  const split = setTracks(grids, name, rows, cols),
    g = grids[name],
    box = gridBoxes(grids).get(name);
  if (!newConflicts(m, grids, split).length || g.in || !box) return split;
  const [gx, gy] = g.gap_mm ?? DEFAULT_GAP;
  /** The current track sizes in mm, cut to `n` tracks or extended to `n` with tracks of the average size. */
  const mm = (ws: number[], length: number, gap: number, n: number) => {
    // each track's size now, and their average for new tracks
    const sizes = tracks(0, length, ws, gap).map(([, s]) => r2(s)),
      avg = r2(sizes.reduce((a, b) => a + b, 0) / sizes.length);
    return n <= sizes.length ? sizes.slice(0, Math.max(1, n)) : [...sizes, ...Array(n - sizes.length).fill(avg)];
  };
  // the grid with those track sizes in mm, and its new width and height
  const out = split[name],
    cs = mm(g.cols, box.w, gx, cols),
    rs = mm(g.rows, box.h, gy, rows),
    w = spanOf(cs, gx),
    h = spanOf(rs, gy);
  const grown: LayoutGrid = { ...out, rows: rs, cols: cs };
  // a grid on the page gets the new size as its rect; an anchored grid as its size away from its parent
  if (g.rect_mm) grown.rect_mm = [g.rect_mm[0], g.rect_mm[1], w, h];
  else if (g.anchor)
    grown.anchor = { ...g.anchor, size_mm: g.anchor.side === "below" || g.anchor.side === "above" ? h : w };
  return { ...split, [name]: grown };
}

/**
 * A new grid on one edge of `parent`, following it: one row (or column) the length of that edge, sized
 * to the room left on the page (at most 40 mm, at least 10 mm).
 */
export function stackedGrid(grids: Grids, parent: string, side: "below" | "right", page: Rect): LayoutGrid {
  // the parent's box, the gap, and the room left to the page's edge
  const p = gridBoxes(grids).get(parent)!,
    gap = DEFAULT_GAP[side === "right" ? 0 : 1];
  const room = side === "below" ? page.y + page.h - (p.y + p.h) - gap : page.x + page.w - (p.x + p.w) - gap;
  // between 10 and 40 mm, as much as the room allows
  const size = Math.round(Math.max(10, Math.min(40, room)) * 100) / 100;
  // a one-row, two-column grid below; a two-row, one-column grid to the right; no panels yet
  return side === "below"
    ? {
        anchor: { to: parent, side, size_mm: size, gap_mm: gap },
        rows: [1],
        cols: [1, 1],
        gap_mm: [...DEFAULT_GAP],
        cells: {},
      }
    : {
        anchor: { to: parent, side, size_mm: size, gap_mm: gap },
        rows: [1, 1],
        cols: [1],
        gap_mm: [...DEFAULT_GAP],
        cells: {},
      };
}

/** Grids whose box depends on `name` (anchored to it or inside one of its cells). */
const childrenOf = (grids: Grids, name: string): string[] =>
  Object.keys(grids).filter((g) => grids[g].anchor?.to === name || grids[g].in?.grid === name);

/** Nested grids reserve their containing cell just as panels do. Share this check across grid commands. */
export function freeCell(grids: Grids, name: string, cell: Cell, except?: string): boolean {
  const children = Object.fromEntries(
    childrenOf(grids, name)
      .filter((n) => grids[n].in)
      .map((n) => [n, [...grids[n].in!.cell, 1, 1] as Cell]),
  );
  return cellFree({ ...grids[name], cells: { ...grids[name].cells, ...children } }, cell, except);
}

/** Remove a grid; grids that depended on it keep their current box on the page. */
export function deleteGrid(grids: Grids, name: string): Grids {
  const out = detachGrids(grids, childrenOf(grids, name));
  delete out[name];
  return out;
}

/** Preserve child grids and their contents when their parent or containing cell disappears. */
function detachGrids(grids: Grids, names: string[]): Grids {
  const boxes = gridBoxes(grids),
    out = { ...grids };
  // each detached grid keeps its box, now as its own rect on the page, with no parent
  for (const c of names) {
    // the box it had, without its anchor or parent cell
    const b = boxes.get(c)!,
      { anchor: _a, in: _i, ...rest } = out[c];
    out[c] = { ...rest, rect_mm: [b.x, b.y, b.w, b.h] };
  }
  return out;
}

/**
 * Fit a grid to its panels: rows and columns with nothing in them go, tracks hug the items at their current
 * size and the grid shrinks to them (top-left kept); commit it with `gridsEdit(…, move = true)` so the
 * panels move into their cells without being rescaled. An anchored grid keeps the length of
 * its parent's edge and fits its own size; a split cell keeps its box and only redistributes its tracks.
 */
export function fitGridToItems(m: Model, grids: Grids, name: string): Grids {
  // the split cells of this grid; dropping empty tracks renumbers them, so they are moved along
  const kids = Object.entries(grids).filter(([, x]) => x.in?.grid === name);
  const {
    grid: g,
    rowMap,
    colMap,
  } = compactTracks(
    grids[name],
    kids.map(([, x]) => x.in!.cell),
  );
  // the grid sized to its panels
  const out = { ...grids, [name]: hugGrid(m, g) };
  // each split cell's new row and column after the empty tracks are gone
  for (const [k, x] of kids)
    out[k] = { ...x, in: { grid: name, cell: [rowMap[x.in!.cell[0]], colMap[x.in!.cell[1]]] } };
  return out;
}

/** Tracks hugging the grid's items at their current size; the grid's box shrinks to them. */
function hugGrid(m: Model, g: LayoutGrid): LayoutGrid {
  // what each panel in the grid needs
  const sizes: Record<string, [number, number]> = {};
  for (const n of Object.keys(g.cells ?? {})) {
    const it = itemNamed(m, n);
    if (it) sizes[n] = [it.box.w, it.box.h];
  }
  // tracks that just hold their panels, and the grid's size from them
  const { rows, cols } = hugTracks(g, sizes),
    [gx, gy] = g.gap_mm ?? DEFAULT_GAP;
  const w = spanOf(cols, gx),
    h = spanOf(rows, gy),
    out: LayoutGrid = { ...g, rows, cols };
  // the new size goes into the rect, or for an anchored grid into its size away from its parent
  if (g.rect_mm) out.rect_mm = [g.rect_mm[0], g.rect_mm[1], w, h];
  else if (g.anchor)
    out.anchor = { ...g.anchor, size_mm: g.anchor.side === "below" || g.anchor.side === "above" ? h : w };
  return out;
}

// --- what the pointer is over ------------------------------------------------------------------------------------
interface GridHit {
  grid: string;
  box: Rect;
  line?: { axis: "col" | "row"; index: number };
  cell?: [number, number];
}

/** The innermost grid under a point, with the inner line (within `tol` mm) or the cell there. */
export function gridAt(x: number, y: number, tol: number): GridHit | null {
  // every grid with a box; the smallest one under the point wins (a nested grid over its parent)
  const grids = liveGrids(),
    boxes = gridBoxes(grids);
  let best: GridHit | null = null;
  for (const [name, box] of boxes) {
    // is the point on a line or in a cell of this grid?
    const g = grids[name];
    // the line between tracks near the point, or the cell under it
    const line = lineAt(box, g, x, y, tol),
      cell = cellAt(box, g, x, y);
    // the point is not on this grid
    if (!line && !cell) continue;
    // smaller than the best so far: a grid inside the one already found
    if (!best || box.w * box.h < best.box.w * best.box.h)
      best = { grid: name, box, line: line ?? undefined, cell: cell ?? undefined };
  }
  return best;
}

/** Screen rect of the selected grid's floating bar anchor (its top-left corner, above the grid). */
export function gridScreenBox(name: string): Rect | null {
  const b = gridBoxes(liveGrids()).get(name);
  return b ? toScreen(state.view, b) : null;
}

// --- a new page size (journal widths) -------------------------------------------------------------------------------
/** What changing the page to w x h mm means, worked out before anything is sent. */
export interface PagePlan {
  page: Rect;
  grids: Grids; // page grids rescaled with the page (their margins kept in proportion)
  moves: Edit[]; // panels outside grids, moved in proportion
  pins: Edit[]; // every plot placed at its frame first (pinPlots)
  freeTo: Record<string, Rect>; // where each panel outside grids goes (unscaled)
  problems: Conflict[]; // what would not fit (rigid panels), with the mm missing
  scale: number; // the plot scale (to 0.01) at which every panel fits; 1 when all fit (a reflow: below 1 only when one column is too wide)
}

/**
 * Every plot placed where it is now, in mm (place_axes at its frame). Sent first in a page change: a plot the script
 * placed has no stored placement and sits at fractions of the page, so it would grow or shrink with it. Moves and plot
 * scaling come after, so a group's translation still applies once.
 */
const pinPlots = (m: Model): Edit[] =>
  m.targets.filter((t) => t.kind === "Axes" && t.frame).map((t) => placeEdit(t, t.frame!));

const sideOut = (page: Rect, r: Rect) =>
  Math.max(0, page.x - r.x, page.y - r.y, r.x + r.w - (page.x + page.w), r.y + r.h - (page.y + page.h));

/** The Axes inside a top-level item (itself when it is an Axes). */
const axesOf = (m: Model, it: Item): Item[] =>
  it.kind === "Axes" && it.frame
    ? [it]
    : m.targets.filter((t) => t.kind === "Axes" && t.frame && t.group && topPanel(m, t) === it);

/** What those plots draw: a fixed-aspect plot (an image) draws less than its allocated frame. For measuring. */
const framesOf = (m: Model, it: Item): Rect[] => axesOf(m, it).map((t) => t.drawn ?? t.frame!);

/** The names a panel is made of (itself, the groups and targets inside): what its followers may follow. */
const panelNames = (m: Model, it: Item): Set<string> =>
  new Set([
    it.name,
    ...m.targets.filter((t) => t.group && topPanel(m, t) === it).map((t) => t.name),
    ...m.groups.filter((g) => g !== it && topPanel(m, g) === it).map((g) => g.name),
  ]);

/** What does not scale with a panel's plots: its own artists and its anchored letters (followers scale with them). */
function ownBox(m: Model, it: Item): Rect {
  // anything but a panel: its drawn box
  if (it.kind !== "group") return it.box;
  // a panel: the boxes of its targets and of the texts anchored to its plots
  const names = panelNames(m, it);
  const boxes = [
    ...m.targets.filter((t) => names.has(t.name)).map((t) => t.box),
    ...(m.owned ?? [])
      .filter((o) => o.owned?.follows && names.has(o.owned.follows) && (o.owned.spec as { anchor?: unknown }).anchor)
      .map((o) => o.box),
  ];
  // a panel with none of those keeps its group box
  return boxes.length ? union(boxes) : it.box;
}

/**
 * An item's box with its plots scaled by `s` (scaleItemPlots): its own artists shrink by their plots only (label
 * margins and text keep their size), and the shapes and placed texts that follow it move about the same corner, the
 * shapes scaling with it (a text keeps its size). The one prediction of a scaled panel: fit, preview and refit use it.
 */
function scaledBox(m: Model, it: Item, s: number): Rect {
  // no plots: nothing scales
  const fr = framesOf(m, it);
  if (!fr.length) return it.box;
  // the panel's own box shrinks by what its plots lose; their top-left corner stays, for owned items too
  const own = ownBox(m, it),
    f = union(fr);
  const parts = [rect(own.x, own.y, own.w - f.w * (1 - s), own.h - f.h * (1 - s))];
  // shapes and free texts that follow the panel move toward that point; shapes shrink, texts keep their size
  if (it.kind === "group") {
    const names = panelNames(m, it);
    // only shapes and texts that follow it without an anchor (anchored texts move with their plot)
    for (const x of (m.owned ?? []).filter(
      (x) => x.owned?.follows && names.has(x.owned.follows) && !(x.owned.spec as { anchor?: unknown }).anchor,
    )) {
      const b = x.box,
        k = x.owned!.kind === "text" ? 1 : s;
      parts.push(rect(f.x + (b.x - f.x) * s, f.y + (b.y - f.y) * s, b.w * k, b.h * k));
    }
  }
  // the box around all of it
  return union(parts);
}

/** How far an item's plots may be scaled (0..1) so its scaled box (scaledBox) fits `room` (w, h) mm. The box grows with
 *  the scale, so the largest scale that fits is found by halving. */
function fitScale(m: Model, it: Item, roomW: number, roomH: number): number {
  /** Does the item, scaled by `s`, fit the room (within `tol` mm)? */
  const fits = (s: number, tol = 0) => {
    const b = scaledBox(m, it, s);
    return b.w <= roomW + tol && b.h <= roomH + tol;
  };
  if (fits(1, ROOM_TOL_MM)) return 1; // fits as it is (within rounding)
  // no plots: scaling cannot help
  if (!framesOf(m, it).length) return 0;
  // halve the range 30 times: the largest scale that still fits
  let lo = 0,
    hi = 1;
  for (let i = 0; i < 30; i++) {
    const mid = (lo + hi) / 2;
    if (fits(mid)) lo = mid;
    else hi = mid;
  }
  return lo;
}

/**
 * The page at w x h mm: page grids (rect_mm) keep their position and size in proportion to the page, so their
 * margins scale too; anchored and nested grids follow them; panels keep their place in their cells. Panels outside
 * grids move in proportion. Panels are rigid, so what no longer fits is listed, with the plot scale that would fit.
 */
export function pagePlan(m: Model, grids: Grids, w: number, h: number): PagePlan {
  // the page grows or shrinks by these factors on each axis
  const kx = w / m.page.w,
    ky = h / m.page.h;
  // grids on the page keep their position and size in proportion; other grids follow them
  const after: Grids = Object.fromEntries(
    Object.entries(grids).map(([n, g]) => {
      if (!g.rect_mm) return [n, g];
      // a grid not on the page follows its parent
      const [x, y, gw, gh] = g.rect_mm;
      return [n, { ...g, rect_mm: [r2(x * kx), r2(y * ky), r2(gw * kx), r2(gh * ky)] as LayoutGrid["rect_mm"] }];
    }),
  );
  // then plan the panels on that page, panels outside grids moving in proportion
  return planOn(m, after, rect(0, 0, w, h), (it) => rect(it.box.x * kx, it.box.y * ky, it.box.w, it.box.h));
}

/** The top-level items a page change places: panels and loose plots. */
const topItems = (m: Model): Item[] =>
  [...m.groups.filter((g) => !g.group), ...m.targets.filter((t) => !t.group && t.kind === "Axes")].filter(
    (it) => !it.hidden,
  ); // hidden (deleted) items take no room

/** A page change as planned: `after` the grids on the new `page`, `free(it)` where a panel outside grids goes. What
 *  would not fit is listed, with the plot scale that fits; the one check for every way of changing the page. */
function planOn(m: Model, after: Grids, page: Rect, free: (it: Item) => Rect): PagePlan {
  // the conflicts of the new grids, apart from page overhangs (counted below, per item)
  const problems = conflicts({ ...m, page }, after).filter((c) => !c.key.endsWith(":page"));
  const cells = cellRects(after),
    moves: Edit[] = [],
    freeTo: Record<string, Rect> = {};
  // the largest plot scale at which every item fits
  let scale = 1;
  // every top-level item, in a cell or free on the page
  for (const it of topItems(m)) {
    const cell = cells.get(it.name);
    if (cell) {
      // in a cell: where its place puts it; does that leave the page? A panel may need its plots scaled to fit its cell
      const to = placeInCell(it.box, cell, placeOf(after, it.name)),
        out = sideOut(page, to);
      if (out > ROOM_TOL_MM)
        problems.push({
          key: `${it.name}:page`,
          missing: out,
          text: `${it.name} would leave the page by ${r2(out)} mm`,
        });
      // a panel too big for its cell lowers the scale
      if (it.kind === "group") scale = Math.min(scale, fitScale(m, it, cell.w, cell.h));
      continue;
    }
    // free: where the plan moves it, and whether it then fits on the page
    const to = free(it),
      out = sideOut(page, to);
    freeTo[it.name] = to;
    // a real move becomes an edit
    const e = moveEdit(it, r2(to.x - it.box.x), r2(to.y - it.box.y));
    if (e && Math.abs(to.x - it.box.x) + Math.abs(to.y - it.box.y) > 0.01) moves.push(e);
    if (out > ROOM_TOL_MM)
      problems.push({ key: `${it.name}:page`, missing: out, text: `${it.name} would leave the page by ${r2(out)} mm` });
    // the scale at which it fits between its new place and the page's far edges
    scale = Math.min(scale, fitScale(m, it, page.w - to.x, page.h - to.y));
  }
  // the plan, with plots pinned at their size and the scale rounded down to whole percent
  return {
    page,
    grids: after,
    moves,
    freeTo,
    pins: pinPlots(m),
    problems,
    scale: Math.floor(scale * 100 + 1e-9) / 100,
  };
}

/** Scales this close to 1 change nothing. */
export const SAME_SCALE = 0.005;

/** The least room a rearranged grid keeps from the page's edges (print resolution measures text a little larger). */
const REFLOW_MARGIN_MM = 1;

export interface ReflowPlan extends PagePlan {
  arrangement: { grid: string; cols: number; rows: number };
}

/**
 * A page the grid no longer fits, with the grid rearranged: the page grid's panels
 * go into as many columns as fit the page's width (less 1 mm each side) at their own size, in reading order, rows and
 * columns hugging the panels; only the grid's width decides, so a panel outside the grid never costs a column. When
 * even one column is too wide, the plots are scaled down until it fits (text keeps its size). The grid is centred
 * across the page and keeps its top; the page's height holds it, the grids anchored to it (with the old bottom margin)
 * and the panels below them. A panel outside the grids moves in proportion across the page, but not out of it while it
 * fits; one wider than the page starts at the left margin and is named in the popover (offPage). Null when the grid as it is already fits, or there is nothing to rearrange: one page grid of single cells,
 * with more than one column, and no grids nested in its cells.
 */
export function reflowPlan(m: Model, grids: Grids, w: number, h: number): ReflowPlan | null {
  // only when panels would not fit as they are
  if (!pagePlan(m, grids, w, h).problems.length) return null;
  // the one page grid there is to rearrange, if any
  const found = reflowable(grids);
  if (!found) return null;
  const { name, g, cells, used } = found;
  // hidden (deleted) panels keep a cell, so the eye can put them back in the grid: the cells after the visible
  // panels, in reading order, with no size (they take no room, and take no slot among the visible panels)
  const sorted = cells.sort(([, a], [, b]) => a[0] - b[0] || a[1] - b[1]).map(([n]) => n);
  const order = sorted.filter((n) => itemNamed(m, n)),
    hidden = sorted.filter((n) => !itemNamed(m, n));
  /** Each visible panel's width and height when its plots are scaled by `s`. */
  const sizesAt = (s: number) => panelSizesAt(m, order, s);
  // the grid's gaps and top, the page's width factor, and the room across the page
  const [gx, gy] = g.gap_mm ?? DEFAULT_GAP,
    y0 = g.rect_mm![1],
    kx = w / m.page.w,
    room = w - 2 * REFLOW_MARGIN_MM;
  // the grid's gaps and top, the page's width factor, the room across the page, and the lowest grid's bottom
  const was = lowestBottom(grids);
  // try the most columns first, then fewer, until the panels fit across the page
  for (let k = used; k >= 1; k--) {
    // the hidden ones fill the last row's free cells first; only more of them than that add rows (empty-track size)
    const all = [...order, ...hidden],
      rows = Math.ceil(all.length / k);
    // k columns, as many rows as needed, filled in reading order
    const arranged = arrangedGrid(g, all, k, rows);
    const widthAt = (s: number) => spanOf(hugTracks(arranged, sizesAt(s)).cols, gx);
    // the grid's width at plot scale s
    let s = 1;
    if (widthAt(1) > room + ROOM_TOL_MM) {
      // too wide at full size
      if (k > 1) continue; // fewer columns, panels at their own size
      s = scaleToFit(widthAt, room); // one column too wide: the plot scale that fits
    }
    // tracks that hold the panels at that scale
    const t = hugTracks(arranged, sizesAt(s));
    arranged.rows = t.rows;
    arranged.cols = t.cols;
    // the grid centred across the page, below the top margin
    const gw = spanOf(t.cols, gx); // centred across the page
    arranged.rect_mm = [r2((w - gw) / 2), r2(Math.max(y0, REFLOW_MARGIN_MM)), r2(gw), r2(spanOf(t.rows, gy))];
    const after = { ...grids, [name]: arranged },
      now = lowestBottom(after),
      grow = now - was;
    /** Where a panel outside the grids goes: what was below the grid moves down with it, and it stays inside the page's
     *  right margin as long as it fits between the margins. */
    const free = (it: Item) =>
      rect(
        Math.min(it.box.x * kx, Math.max(REFLOW_MARGIN_MM, w - REFLOW_MARGIN_MM - scaledBox(m, it, s).w)),
        it.box.y >= was - ROOM_TOL_MM ? it.box.y + grow : it.box.y,
        it.box.w,
        it.box.h,
      );
    // the page ends below the grid by the old bottom margin (at least 1 mm), and below every panel outside it
    const inCell = cellRects(after),
      ends = topItems(m)
        .filter((it) => !inCell.has(it.name))
        .map((it) => free(it).y + scaledBox(m, it, s).h + REFLOW_MARGIN_MM);
    const page = rect(0, 0, w, r2(Math.max(now + Math.max(REFLOW_MARGIN_MM, h - was), ...ends)));
    // plan the rest on that page
    const plan = planOn(m, after, page, free);
    return { ...plan, scale: s, arrangement: { grid: name, cols: k, rows } };
  }
  return null;
}

/** Each named panel's width and height when its plots are scaled by `s` (text keeps its size). */
function panelSizesAt(m: Model, names: string[], s: number): Record<string, [number, number]> {
  return Object.fromEntries(
    names.map((n) => {
      // the panel's box at that plot scale
      const b = scaledBox(m, itemNamed(m, n)!, s);
      return [n, [b.w, b.h] as [number, number]];
    }),
  );
}

/** The bottom edge of the lowest grid, in mm from the page's top. */
const lowestBottom = (gs: Grids) => Math.max(...[...gridBoxes(gs).values()].map((b) => b.y + b.h));

/** The grid a new page may rearrange: exactly one grid on the page that holds panels, of single cells only, with no
 *  grid nested in it and at least two columns in use; null when there is none. */
function reflowable(grids: Grids) {
  // rearranging needs exactly one grid on the page that holds panels
  const pageGrids = Object.entries(grids).filter(([, g]) => g.rect_mm && Object.keys(g.cells ?? {}).length);
  if (pageGrids.length !== 1) return null;
  // of single cells only, with no grid nested in it
  const [name, g] = pageGrids[0];
  const cells = Object.entries(g.cells!);
  if (cells.some(([, [, , rs, cs]]) => rs !== 1 || cs !== 1) || Object.values(grids).some((x) => x.in?.grid === name))
    return null;
  // and at least two columns in use, else there is nothing to rearrange
  const used = new Set(cells.map(([, [, c]]) => c)).size;
  if (used < 2) return null;
  return { name, g, cells, used };
}

/** The grid with `k` columns and `rows` rows of equal weight, the items filled in reading order, each centred in its
 *  new cell. */
function arrangedGrid(g: LayoutGrid, all: string[], k: number, rows: number): LayoutGrid {
  // k columns, as many rows as needed, filled in reading order
  const arranged: LayoutGrid = {
    ...g,
    rows: Array(rows).fill(1),
    cols: Array(k).fill(1),
    cells: Object.fromEntries(all.map((n, i) => [n, [Math.floor(i / k), i % k, 1, 1] as Cell])),
  };
  delete arranged.place; // centred in their new cells
  return arranged;
}

/** The largest plot scale (to 0.01, by bisection) at which the grid's width fits the room across the page. */
function scaleToFit(widthAt: (s: number) => number, room: number): number {
  let lo = 0,
    hi = 1;
  // halve the interval 30 times: the scale that fits stays in lo
  for (let i = 0; i < 30; i++) {
    const mid = (lo + hi) / 2;
    if (widthAt(mid) <= room) lo = mid;
    else hi = mid;
  }
  // rounded down to 0.01, so it still fits
  return Math.floor(lo * 100 + 1e-9) / 100;
}

/** Where the panels would be drawn on the new page at plot scale `s` (text keeps its size: a box shrinks by its plots
 *  only), centred or kept in their cells, or moved with the page: for the outline preview before anything is sent. */
export function pagePreviewRects(m: Model, plan: PagePlan, s: number): Map<Item, Rect> {
  // every top-level item, at plot scale s
  const cells = cellRects(plan.grids),
    out = new Map<Item, Rect>();
  for (const it of topItems(m)) {
    // its box at that scale, kept at its corner
    const sb = scaledBox(m, it, s),
      box = rect(it.box.x, it.box.y, sb.w, sb.h);
    const cell = cells.get(it.name),
      free = plan.freeTo[it.name];
    // in a cell: where its place puts it; free: where the plan moves it
    out.set(
      it,
      cell ? placeInCell(box, cell, placeOf(plan.grids, it.name)) : rect(r2(free.x), r2(free.y), r2(box.w), r2(box.h)),
    );
  }
  return out;
}

/** A panel outside the grids that a page plan leaves partly off the page: the mm that stick out, and the scale of its own
 *  plots (whole percent) at which it fits between its new place and the page's margins; 0 when none does. */
export interface OffPage {
  name: string;
  out: number;
  scale: number;
}

/** The panels outside the grids that a page plan, its plots scaled by `s`, still leaves partly off the page. */
export function offPage(m: Model, plan: PagePlan, s: number): OffPage[] {
  return [...pagePreviewRects(m, plan, s)]
    .filter(([it, r]) => plan.freeTo[it.name] && r2(sideOut(plan.page, r)) > ROOM_TOL_MM)
    .map(([it, r]) => {
      const room = (from: number, size: number) => size - REFLOW_MARGIN_MM - from,
        fits = fitScale(m, it, room(r.x, plan.page.w), room(r.y, plan.page.h));
      return { name: it.name, out: r2(sideOut(plan.page, r)), scale: Math.floor(fits * 100 + 1e-9) / 100 };
    });
}

/** One top-level item's plots scaled by `f` about its top-left plot corner (label margins and text keep their size).
 *  `to`: where the item was moved just before, since a plot is placed at a point of the page. */
function scaleItemPlots(m: Model, it: Item, f: number, to: { x: number; y: number } = it.box): Edit[] {
  const axes = axesOf(m, it);
  if (!axes.length) return [];
  // the allocated frames scale about the corner of what is drawn in them (an image keeps its aspect inside its frame), so
  // the panel's own top-left corner stays, as scaledBox predicts
  const o = union(framesOf(m, it));
  const plots = axes.map((ax) => {
    const r = ax.frame!;
    const at = rect(o.x + (r.x - o.x) * f, o.y + (r.y - o.y) * f, r.w * f, r.h * f);
    return placeEdit(ax, offset(at, to.x - it.box.x, to.y - it.box.y));
  });
  const names = it.kind === "group" ? panelNames(m, it) : new Set([it.name]); // shapes on the panel scale with it
  const followers = (m.owned ?? [])
    .filter((x) => x.owned?.follows && names.has(x.owned.follows))
    .map((x) => scaleOwnedEdit(x, o.x, o.y, f))
    .filter((e): e is Edit => !!e);
  return [...plots, ...followers];
}

/**
 * The measured second pass of "scale plots to fit": text and legends keep their point size while plots shrink, so a
 * panel's box shrinks less than its plots. After the render, a panel still larger than its cell gets its plots scaled
 * a little more, from its measured box, leaving `slack` mm for rendering differences; null when every panel fits.
 */
export function refitEdit(m: Model, grids: Grids, slack: number): Edit | null {
  // every panel in a cell that still overflows its cell
  const edits: Edit[] = [];
  for (const [name, cell] of cellRects(grids)) {
    const it = itemNamed(m, name);
    // panels that fit, and loose objects, are left alone
    if (!it || it.kind !== "group" || (it.box.w <= cell.w + ROOM_TOL_MM && it.box.h <= cell.h + ROOM_TOL_MM)) continue;
    // the scale that fits it with a little slack, rounded down to 0.1 %
    const f = Math.floor(fitScale(m, it, cell.w - slack, cell.h - slack) * 1000) / 1000;
    // only a real shrink is sent
    if (f > 0 && f < 1) edits.push(...scaleItemPlots(m, it, f));
  }
  // no edit, one edit, or a batch of all of them
  return edits.length === 0 ? null : edits.length === 1 ? edits[0] : { op: "batch", edits };
}

/** Every plot scaled by `f` (a panel in `own` by its own scale) about its panel's top-left plot corner: the plots inside a
 *  panel keep their arrangement, label margins and text keep their size (the panels are then re-placed in their cells
 *  after the render). A panel at its own size is left out. `freeTo`: where the same edit moves the panels outside the
 *  grids first (PagePlan), so their plots are scaled there. */
export function scalePlotsEdit(
  m: Model,
  f: number,
  own: Record<string, number> = {},
  freeTo: Record<string, Rect> = {},
): Edit | null {
  const edits = [
    ...m.groups.filter((g) => !g.group),
    ...m.targets.filter((t) => !t.group && t.kind === "Axes" && t.frame),
  ]
    .filter((it) => !it.hidden && Math.abs((own[it.name] ?? f) - 1) > SAME_SCALE)
    .flatMap((it) => scaleItemPlots(m, it, own[it.name] ?? f, freeTo[it.name]));
  return edits.length === 0 ? null : edits.length === 1 ? edits[0] : { op: "batch", edits };
}

// --- panel letters ------------------------------------------------------------------------------------------------------
/**
 * Panel letters a, b, c… (lowercase) in reading order (rows as they sit, left to right), each
 * anchored to its panel's top-left plot so that it sits at the panel's top-left corner and follows it; letters made
 * before (texts with the panel_letter role) are replaced. One edit, one undo step; null when there are no panels.
 */
export function lettersEdit(m: Model): Edit | null {
  const panels = m.groups.filter((g) => !g.group && !g.hidden); // hidden (deleted) panels and plots get no letter
  /** A panel's first plot in reading order (top, then left): the plot its letter is anchored to. */
  const plotOf = (p: Item) =>
    m.targets
      .filter((t) => t.kind === "Axes" && t.frame && !t.hidden && t.group && topPanel(m, t) === p)
      .map((t) => ({ t, r: t.drawn ?? t.frame! }))
      .sort((a, b) => a.r.y - b.r.y || a.r.x - b.r.x)[0];
  // panels in reading order (rows from top, then left to right), each with a plot to anchor its letter to
  const order = bands(panels)
    .flat()
    .filter((p) => plotOf(p));
  // no panel with a plot: no letters
  if (!order.length) return null;
  // old letters are deleted
  const edits: Edit[] = (m.owned ?? [])
    .filter((o) => o.owned?.kind === "text" && (o.owned.spec as { role?: string }).role === "panel_letter")
    .map((o) => ({ op: "delete_owned", id: o.name }));
  // each panel's letter a, b, ... z, then aa, ab, ...: anchored to the top-left of its top-left plot, at the panel's corner
  order.forEach((p, i) => {
    const { t, r } = plotOf(p)!,
      letter =
        i < 26
          ? String.fromCharCode(97 + i)
          : `${String.fromCharCode(97 + Math.floor(i / 26) - 1)}${String.fromCharCode(97 + (i % 26))}`;
    // each letter anchored to its plot's top-left corner, offset to the panel's corner
    edits.push({
      op: "set_text",
      text: {
        id: `letter_${letter}`,
        text: letter,
        role: "panel_letter",
        anchor: { target: t.name, point: [0, 1], offset_mm: [r2(p.box.x - r.x), r2(p.box.y - r.y)] },
      },
    });
  });
  return { op: "batch", edits };
}

// --- trim the page ------------------------------------------------------------------------------------------------------
export interface TrimPlan {
  page: Rect;
  dx: number;
  dy: number;
  grids: Grids;
  moves: Edit[];
  pins: Edit[];
  content: Rect;
}

/** Which way a page edit goes on one axis: the near edge (left, top) moves, the far one (right, bottom), both
 *  (the content stays centred), or "scale": panels and grids keep their place in proportion (pagePlan). */
export type PageFrom = "near" | "far" | "both" | "scale";

/** What a page holds and takes room: panels, loose plots, shapes and texts (hidden items take none). */
const pageContent = (m: Model) => {
  const top = [...m.groups.filter((g) => !g.group), ...m.targets.filter((t) => !t.group)].filter((it) => !it.hidden);
  return { top, boxes: [...[...top, ...(m.owned ?? [])].map((it) => it.box), ...(m.unbound ?? [])] };
};

/**
 * A page of `w` x `h` mm with everything on it shifted by (dx, dy): page grids shift (each panel keeps exactly where it
 * sits in its cell), free panels and free annotations move, followers and anchored letters come along with what they
 * follow. Plots are pinned at their frames, so they keep their size in mm. The one rule for trimming and for moving
 * one page edge.
 */
function shiftPlan(m: Model, grids: Grids, w: number, h: number, dx: number, dy: number, content: Rect): TrimPlan {
  // the top-level items, and the shapes and texts that follow nothing
  const { top } = pageContent(m),
    free = (m.owned ?? []).filter((o) => !o.owned?.follows);
  // first pin every panel in a cell to where it sits, so shifting the grids keeps it exactly there
  let kept = grids;
  for (const name of Object.values(grids).flatMap((g) => Object.keys(g.cells ?? {}))) {
    // each panel's place, taken from where it sits now
    const it = itemNamed(m, name);
    if (it) kept = placeFrom(kept, name, it.box);
  }
  // grids on the page shift by (dx, dy); the others follow them
  const after: Grids =
    !dx && !dy
      ? grids
      : Object.fromEntries(
          Object.entries(kept).map(([n, g]) => [
            n,
            !g.rect_mm
              ? g
              : {
                  ...g,
                  rect_mm: [
                    r2(g.rect_mm[0] + dx),
                    r2(g.rect_mm[1] + dy),
                    g.rect_mm[2],
                    g.rect_mm[3],
                  ] as LayoutGrid["rect_mm"],
                },
          ]),
        );
  // items outside grids, and free shapes and texts, shift too
  const held = new Set(Object.values(grids).flatMap((g) => Object.keys(g.cells ?? {})));
  const moves =
    !dx && !dy
      ? []
      : [...top.filter((it) => !held.has(it.name)), ...free]
          .map((it) => moveEdit(it, dx, dy))
          .filter((e): e is Edit => !!e);
  if (dx || dy) moves.push({ op: "move_frame", dx_mm: dx, dy_mm: dy }); // what no target names shifts along too
  return { page: rect(0, 0, r2(w), r2(h)), dx, dy, grids: after, moves, pins: pinPlots(m), content };
}

/** The page cropped to `r` (page mm, any size, may reach past the page): the page becomes r's size and everything
 *  shifts so r's top-left corner is the new origin. What the trim preview's handles make. */
export function cropPagePlan(m: Model, grids: Grids, r: Rect): TrimPlan {
  const { boxes } = pageContent(m);
  return shiftPlan(m, grids, r.w, r.h, r2(-r.x), r2(-r.y), boxes.length ? union(boxes) : r);
}

/**
 * The page trimmed to its content plus `margin` mm, on both axes or one (`axes`: "x" trims the width only, "y" the
 * height only; the other axis keeps its size and nothing moves along it). Null without content.
 */
export function trimPlan(m: Model, grids: Grids, margin: number, axes: "both" | "x" | "y" = "both"): TrimPlan | null {
  // nothing drawn: nothing to trim to
  const { boxes } = pageContent(m);
  if (!boxes.length) return null;
  // the content's box; only the axes asked for are trimmed
  const u = union(boxes),
    tx = axes !== "y",
    ty = axes !== "x";
  // the page becomes the content plus the margin, and everything shifts so the content starts at the margin
  return shiftPlan(
    m,
    grids,
    tx ? u.w + 2 * margin : m.page.w,
    ty ? u.h + 2 * margin : m.page.h,
    tx ? r2(margin - u.x) : 0,
    ty ? r2(margin - u.y) : 0,
    u,
  );
}

/**
 * A new page size made by moving edges, nothing scaled: `fromX` says which vertical edge moves (near: the left one,
 * far: the right one, both: half each, the content staying centred), `fromY` the same for top and bottom.
 * `overhang`: how far the content then sticks out of the page, worst side, in mm (0 when it fits).
 */
export function edgePlan(
  m: Model,
  grids: Grids,
  w: number,
  h: number,
  fromX: PageFrom,
  fromY: PageFrom,
): TrimPlan & { overhang: number } {
  // how far content shifts: the whole change when the near edge moves, half when both do, none when the far edge does
  const shift = (d: number, from: PageFrom) => r2(from === "near" ? d : from === "both" ? d / 2 : 0);
  const dx = shift(w - m.page.w, fromX),
    dy = shift(h - m.page.h, fromY),
    { boxes } = pageContent(m);
  // the content's box, shifted with everything else
  const u = boxes.length ? union(boxes) : rect(0, 0, 0, 0);
  const plan = shiftPlan(m, grids, w, h, dx, dy, u);
  // how much further the content now reaches past the page than it did before
  const moved = offset(u, dx, dy),
    page = rect(0, 0, w, h);
  const overhang = boxes.length ? Math.max(0, ...sidesOut(page, moved).map((v, i) => v - sidesOut(m.page, u)[i])) : 0;
  return { ...plan, overhang: r2(overhang) };
}
