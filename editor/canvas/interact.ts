// Pointer, wheel and keyboard handling. Turns gestures into state changes and, when a gesture ends,
// into one Edit for the host. Nothing here talks to Python directly or re-implements an edit.
import {
  HANDLES,
  HANDLE_AT,
  equalGaps,
  offset,
  pick,
  rect,
  resize,
  snapMovePreferring,
  snapResize,
  withEqualGaps,
  toMm,
  toScreen,
  union,
  zoomAt,
  type Handle,
} from "./geometry";
import { DEFAULT_GAP, dragLine, gridBoxes, type Grids } from "./grids";
import {
  boxAfter,
  cellBox,
  cellLeak,
  clampToCell,
  drawnGrid,
  gridAt,
  heldCell,
  inGrid,
  lineLimits,
  liveGrids,
  newGridName,
  placeFrom,
  previewRects,
  roomProblems,
  withGrid,
  withoutCells,
} from "./gridtool";
import { cropEdit, cropTarget } from "./crop";
import { endpointEdit, endpoints, newShapeEdit, newTextEdit, ownedRectEdit } from "./owned";
import { later } from "./later";
import type { Rect } from "./protocol";
import type { Actions } from "./panels";
import { guideAt, guideRects, rulerAt, snapGuide, RULER_PX } from "./rulers";
import { figureTextLabel } from "./textstyles";
import { HANDLE_PX } from "./paint";
import {
  arrangeEdit,
  arrangeRect,
  childrenIn,
  groupNamed,
  handleRect,
  invalidate,
  isSelected,
  panelItems,
  placeEdit,
  selectable,
  state,
  type Gesture,
  type Item,
  type Model,
} from "./state";

const SNAP_PX = 6; // snap distance on screen; converted to mm with the current zoom
const LINE_PX = 5; // how near a grid line the pointer must be to drag it (screen pixels)
const MIN_GRID_MM = 5; // a drawn grid smaller than this is a click, not a grid
const NUDGE_COMMIT_MS = 250; // a burst of arrow keys becomes one edit (one undo step, one render)
const CURSOR: Record<Handle, string> = {
  nw: "nwse-resize",
  se: "nwse-resize",
  ne: "nesw-resize",
  sw: "nesw-resize",
  n: "ns-resize",
  s: "ns-resize",
  e: "ew-resize",
  w: "ew-resize",
};

export interface Hooks extends Actions {
  onView(): void;
  setSelection(items: Item[]): void;
  contextMenu(clientX: number, clientY: number): void;
}

/** A grid change during a gesture: shown at once (grid and scaled item pixels), sent on release. */
function setDraft(draft: Grids, base: Grids): void {
  // the changed grids, the panels' pixels scaled into their new cells, and the cells that would be too small
  state.gridDraft = draft;
  state.fitPreview = state.model ? previewRects(state.model, base, draft) : null;
  state.roomProblems = state.model ? roomProblems(state.model, base, draft) : null;
  // redraw with the preview
  invalidate();
}

/** The grids after dropping `it` on a cell: an occupant swaps into the item's old cell, or leaves the grid. */
function dropGrids(it: Item, drop: { grid: string; cell: [number, number] }): Grids {
  // work on a copy; the item first leaves the cell it held
  const after: Grids = structuredClone(liveGrids()),
    old = inGrid(after, it.name);
  if (old) delete after[old.grid].cells![it.name];
  const target = after[drop.grid],
    cells = (target.cells ??= {});
  // whatever holds the target cell now (a spanning item counts too)
  const [r, c] = drop.cell;
  const occupant = Object.entries(cells).find(
    ([, [r2, c2, rs, cs]]) => r >= r2 && r < r2 + rs && c >= c2 && c < c2 + cs,
  );
  // an occupant is swapped into the item's old cell, or leaves the grid when the item came from outside it
  if (occupant) {
    delete cells[occupant[0]];
    if (old) (after[old.grid].cells ??= {})[occupant[0]] = old.cell;
  }
  // the item takes the target cell, one track wide and high
  cells[it.name] = [r, c, 1, 1];
  return after;
}

/** Is (grid, cell) inside the cell span the item already holds? Dropping there just shifts it. */
function ownCell(it: Item, grid: string, [r, c]: [number, number]): boolean {
  // an item outside this grid holds no cell in it
  const at = inGrid(liveGrids(), it.name);
  if (!at || at.grid !== grid) return false;
  // inside its cell's rows and columns, spans included
  const [r0, c0, rs, cs] = at.cell;
  return r >= r0 && r < r0 + rs && c >= c0 && c < c0 + cs;
}

/** The grids with these items taken out of their cells (they were dragged away, not within their own cell). */
function releaseGrids(items: Item[], x: number, y: number): Grids | null {
  // an item let go inside its own cell keeps it; the others leave their cells
  const hit = gridAt(x, y, 0);
  return withoutCells(
    liveGrids(),
    items.filter((it) => !(hit?.cell && ownCell(it, hit.grid, hit.cell))).map((it) => it.name),
  );
}

/** Move every item by (dx, dy): one edit (a batch for several items). */
export function moveItemsEdit(items: Item[], dx: number, dy: number) {
  return arrangeEdit(
    items,
    items.map((it) => {
      // each item keeps its size and shifts by the same amount
      const r = arrangeRect(it);
      return rect(r.x + dx, r.y + dy, r.w, r.h);
    }),
  );
}

/** The other selectable items: neighbours for equal gaps. */
const neighbours = (moving: Item[]): Rect[] =>
  selectable(state.model!)
    .filter((o) => !moving.includes(o))
    .map((it) => arrangeRect(it));
/** What the moving items can snap to: the other selectable items, the ruler guides (but `skipGuide`) and the page. */
const others = (moving: Item[], skipGuide = -1): Rect[] => [
  ...neighbours(moving),
  ...guideRects(
    state.rulerGuides.filter((_, i) => i !== skipGuide),
    state.model!.page,
  ),
  state.model!.page,
];
/** The plot frames that move along (inside a moving item) and all the others: frames snap to frames too. */
const frames = (moving: Item[]): [Rect[], Rect[]] => {
  const m = state.model!,
    names = new Set(moving.map((it) => it.name)),
    along: Rect[] = [],
    rest: Rect[] = [];
  /** Is this target inside a moving item: the item itself, or any of its enclosing groups (bounded, in case of a cycle)? */
  const carried = (t: Item) => {
    // walk up from the target through its enclosing groups, stopping at the first moving one
    for (let g: string | null = t.name, depth = 0; g && depth <= m.groups.length; depth++) {
      // a moving group, or one inside it: this target moves along
      if (names.has(g)) return true;
      // one level up: from the target to its group, then from group to parent group
      g = g === t.name ? t.group : (groupNamed(m, g)?.group ?? null);
    }
    return false;
  };
  // every plot frame goes to one of the two lists
  for (const t of m.targets) if (t.kind === "Axes" && t.frame) (carried(t) ? along : rest).push(t.frame);
  return [along, rest];
};

/** Where a pointer move is: page mm and screen px, the event (modifiers), the snap tolerance, whether to snap, where the
 *  gesture began and the canvas. */
interface At {
  x: number;
  y: number;
  sx: number;
  sy: number;
  e: PointerEvent;
  tol: number;
  snapping: boolean;
  start: [number, number]; // where the gesture began (page mm)
  view: HTMLCanvasElement;
}
/** Onto edges and centres of panels and the page */
const dragGuide = (g: Extract<Gesture, { kind: "guide" }>, { x, y, sx, sy, tol, snapping, view }: At): void => {
  // the guide snaps to the edges and centres of the other items, guides and the page; else it lands on 0.01 mm
  const raw = g.axis === "x" ? x : y,
    rects = others([], g.index);
  const lines = rects.flatMap((r) =>
    g.axis === "x" ? [r.x, r.x + r.w / 2, r.x + r.w] : [r.y, r.y + r.h / 2, r.y + r.h],
  );
  g.at = snapping ? snapGuide(raw, lines, tol) : Math.round(raw * 100) / 100;
  // dragged back over its own ruler: it will be removed on release
  g.remove = state.rulers && (g.axis === "x" ? sx < RULER_PX : sy < RULER_PX);
  view.style.cursor = g.axis === "x" ? "col-resize" : "row-resize";
  return invalidate();
};

/** One step of moving the selection: Shift keeps the move straight; snapping prefers the cell's lines, then other
 *  items, guides and the page, then equal gaps; a panel in a cell stays inside it; the cell it would drop into is
 *  marked, with a warning when the panel would not fit there. */
const dragMove = (g: Extract<Gesture, { kind: "move" }>, { x, y, e, tol, snapping, start }: At): void => {
  let dx = x - start[0],
    dy = y - start[1];
  // Shift: only along the axis the pointer has moved most on
  if (e.shiftKey) {
    if (Math.abs(dx) > Math.abs(dy)) dy = 0;
    else dx = 0;
  }
  const rest = others(g.items),
    [mineFrames, otherFrames] = frames(g.items);
  const drop = g.items.length === 1 && !state.entered ? gridAt(x, y, 0) : null; // a cell to drop a panel in
  // the cell the panel sits in, or the one it would drop into: its edges and centre are snap lines too
  const cell = drop?.cell
    ? cellBox(liveGrids(), drop.grid, drop.cell)
    : g.items.length === 1
      ? heldCell(state.model!, liveGrids(), g.items[0])
      : null;
  let s = snapping
    ? snapMovePreferring(g.base, dx, dy, cell ? [cell] : [], rest, tol, { moving: mineFrames, others: otherFrames })
    : { dx, dy, guides: [] };
  if (snapping) {
    // equal spacing between neighbours
    s = withEqualGaps(
      s,
      equalGaps(rect(g.base.x + s.dx, g.base.y + s.dy, g.base.w, g.base.h), neighbours(g.items), tol),
    );
  }
  // within its own cell, or parts of a panel that holds a cell: stay inside it
  if (g.items.every((it) => it.group) || (drop?.cell && ownCell(g.items[0], drop.grid, drop.cell))) {
    [s.dx, s.dy] = clampToCell(state.model!, liveGrids(), g.items, s.dx, s.dy);
  }
  // keep the result for the release and the paint, and the snap lines for the paint
  g.dx = s.dx;
  g.dy = s.dy;
  state.guides = s.guides;
  // a cell other than its own is a drop target; its room is checked now, so the warning shows before release
  state.dropCell =
    drop?.cell && !ownCell(g.items[0], drop.grid, drop.cell) ? { grid: drop.grid, cell: drop.cell } : null;
  state.roomProblems =
    state.dropCell && state.model // would it fit there?
      ? roomProblems(state.model, liveGrids(), dropGrids(g.items[0], state.dropCell))
      : null;
  return invalidate();
};

/** One step of drawing a new grid: its far corner follows the pointer. */
const dragGridDraw = (g: Extract<Gesture, { kind: "gridDraw" }>, { x, y }: At): void => {
  g.x1 = x;
  g.y1 = y;
  return invalidate();
};

/** Shift: lines at 45° steps, boxes square */
const dragDraw = (g: Extract<Gesture, { kind: "draw" }>, { x, y, e }: At): void => {
  // without Shift, the far corner is where the pointer is
  let [x1, y1] = [x, y];
  if (e.shiftKey) {
    const dx = x - g.x0,
      dy = y - g.y0;
    // a line or arrow turns to the nearest 45-degree direction, keeping its length; a box becomes a square
    if (g.tool === "line" || g.tool === "arrow") {
      const a = Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) * (Math.PI / 4),
        r = Math.hypot(dx, dy);
      // the end at that angle, at the same distance from the start
      [x1, y1] = [g.x0 + r * Math.cos(a), g.y0 + r * Math.sin(a)];
    } else {
      const s = Math.max(Math.abs(dx), Math.abs(dy));
      [x1, y1] = [g.x0 + Math.sign(dx || 1) * s, g.y0 + Math.sign(dy || 1) * s];
    }
  }
  // the second corner, then redraw
  g.x1 = x1;
  g.y1 = y1;
  return invalidate();
};

/** One step of cropping a plot: the kept part is resized by the dragged crop mark (Shift keeps its proportions). */
const dragCrop = (g: Extract<Gesture, { kind: "crop" }>, { x, y, e, start }: At): void => {
  g.rect = resize(g.base, g.handle, x - start[0], y - start[1], 1, e.shiftKey);
  return invalidate();
};

/** Edges snap to panels, guides and the page */
const dragPageCrop = (g: Extract<Gesture, { kind: "pageCrop" }>, { x, y, e, tol, snapping, start }: At): void => {
  // resize the outline by the handle, snap its edges, and round the result to 0.1 mm for the page size
  const r = resize(g.base, g.handle, x - start[0], y - start[1], 5, e.shiftKey);
  const s = snapping ? snapResize(r, g.handle, others([]), tol) : { rect: r, guides: [] };
  state.pagePreview = {
    x: Math.round(s.rect.x * 10) / 10,
    y: Math.round(s.rect.y * 10) / 10,
    w: Math.round(s.rect.w * 10) / 10,
    h: Math.round(s.rect.h * 10) / 10,
  };
  // snap lines shown while dragging, then redraw
  state.guides = s.guides;
  return invalidate();
};

/** An end snaps to other panels' edges and centres */
const dragPoint = (g: Extract<Gesture, { kind: "point" }>, { x, y, tol, snapping }: At): void => {
  // the end is a zero-size box, so it snaps by its point only
  const s = snapping
    ? snapMovePreferring(rect(g.x, g.y, 0, 0), x - g.x, y - g.y, [], others([g.item]), tol)
    : { dx: x - g.x, dy: y - g.y, guides: [] };
  g.x += s.dx;
  g.y += s.dy;
  state.guides = s.guides;
  return invalidate();
};

/** One step of dragging the line between two tracks: the tracks either side change size, within limits that keep
 *  every panel in them fitting. Shown as a draft; sent on release. */
const dragGridLine = (g: Extract<Gesture, { kind: "gridLine" }>, { x, y, start }: At): void => {
  // all from the grids as they were when the drag began, so the drag is measured from its start
  const spec = g.base[g.grid],
    box = gridBoxes(g.base).get(g.grid)!,
    [gx, gy] = spec.gap_mm ?? DEFAULT_GAP;
  const cols = g.axis === "col",
    key = cols ? "cols" : "rows";
  const lim = state.model ? lineLimits(state.model, g.base, g.grid, g.axis, g.index) : ([0, 0] as [number, number]);
  // the new track weights; the grid is shown with them at once
  const weights = dragLine(
    spec[key],
    g.index,
    cols ? x - start[0] : y - start[1],
    cols ? box.w : box.h,
    cols ? gx : gy,
    lim,
  );
  setDraft(
    withGrid(g.base, g.grid, (s) => ({ ...s, [key]: weights })),
    g.base,
  );
  return;
};

/** One step of resizing a grid by a handle of its box: a grid on the page changes its rect, an anchored grid only its
 *  size away from what it hangs on. Shown as a draft; sent on release. */
const dragGridBox = (g: Extract<Gesture, { kind: "gridBox" }>, { x, y, e, start }: At): void => {
  const spec = g.base[g.grid],
    dx = x - start[0],
    dy = y - start[1];
  setDraft(
    withGrid(g.base, g.grid, (s) => {
      if (s.anchor) {
        // an anchored grid: only its size
        const d = { below: dy, above: -dy, right: dx, left: -dx }[s.anchor.side];
        return { ...s, anchor: { ...s.anchor, size_mm: Math.max(MIN_GRID_MM, spec.anchor!.size_mm + d) } };
      }
      // a grid on the page: its rect resized by the handle, never below the smallest grid
      const r = resize(g.rect, g.handle, dx, dy, MIN_GRID_MM, e.shiftKey);
      // the grid's new rect on the page
      return { ...s, rect_mm: [r.x, r.y, r.w, r.h] };
    }),
    g.base,
  );
  return;
};

/** One step of moving a grid on the page by dragging an empty cell. Shown as a draft; sent on release. */
const dragGridMove = (g: Extract<Gesture, { kind: "gridMove" }>, { x, y, start }: At): void => {
  const [x0, y0, w, h] = g.base[g.grid].rect_mm!;
  setDraft(
    withGrid(g.base, g.grid, (s) => ({ ...s, rect_mm: [x0 + x - start[0], y0 + y - start[1], w, h] })),
    g.base,
  );
  return;
};

/** One step of resizing the selected item by a handle: snapped to other items, and for a plot to the size of any
 *  other plot; a cell with no room for the new size is marked red at once. */
const dragResize = (g: Extract<Gesture, { kind: "resize" }>, { x, y, e, tol, snapping, start }: At): void => {
  const keep = !!g.item.fixedAspect || e.shiftKey; // images and RDMs keep proportions
  const r = resize(g.base, g.handle, x - start[0], y - start[1], 2, keep);
  const plotFrames =
    g.item.kind === "Axes" // a plot matches the size of any other plot in the figure
      ? state
          .model!.targets.filter((t) => t.kind === "Axes" && t !== g.item && !t.hidden && t.frame)
          .map((t) => t.drawn ?? t.frame!)
      : undefined;
  // a resize that keeps its proportions is not snapped, since snapping one edge would break them
  const s = snapping && !keep ? snapResize(r, g.handle, others([g.item]), tol, plotFrames) : { rect: r, guides: [] };
  g.rect = s.rect;
  state.guides = s.guides;
  // will the item still fit its cell at this size?
  const leak = state.model ? cellLeak(state.model, liveGrids(), g.item, boxAfter(g.item, g.base, g.rect)) : null;
  state.roomProblems = leak ? [leak] : null; // its cell has no room for that: shown red now
  return invalidate();
};

/** One step of a selection box: its far corner follows the pointer. */
const dragMarquee = (g: Extract<Gesture, { kind: "marquee" }>, { x, y }: At): void => {
  g.x1 = x;
  g.y1 = y;
  return invalidate();
};
/** One pointer move of each drag gesture (state.gesture), by kind. */
const drags: { [K in Gesture["kind"]]?: (g: Extract<Gesture, { kind: K }>, at: At) => void } = {
  guide: dragGuide,
  move: dragMove,
  gridDraw: dragGridDraw,
  draw: dragDraw,
  crop: dragCrop,
  pageCrop: dragPageCrop,
  point: dragPoint,
  gridLine: dragGridLine,
  gridBox: dragGridBox,
  gridMove: dragGridMove,
  resize: dragResize,
  marquee: dragMarquee,
};

/** What one attached canvas keeps between events: the canvas, the host's hooks, where the current gesture began,
 *  a pan in progress, the timer that sends a burst of nudges, and a press held while an edit was being rendered. */
interface Session {
  view: HTMLCanvasElement;
  a: Hooks;
  start: [number, number];
  pan: { sx: number; sy: number; ox: number; oy: number } | null;
  nudgeTimer: number;
  /** A press made while an edit was being rendered (and its release, when that came too): started once the render is
   *  shown, as if made on the new picture. The drag then goes on from where the pointer is by now. */
  held: { down: PointerEvent; up: PointerEvent | null } | null;
}

/** A pointer position relative to the canvas's top-left corner, in screen pixels. */
const local = (view: HTMLCanvasElement, e: { clientX: number; clientY: number }): [number, number] => {
  // the canvas may sit anywhere in the window: measure it at each event
  const r = view.getBoundingClientRect();
  return [e.clientX - r.left, e.clientY - r.top];
};

/** The resize handle of the selected grid's box under a screen point: all eight for a grid on the page,
 *  the far edge for an anchored one (its size), none for a split cell (its parent decides). */
const gridHandleAt = (sx: number, sy: number): { handle: Handle; box: Rect } | null => {
  // no grid selected, or a split cell: no handles
  const spec = state.grid ? liveGrids()[state.grid] : undefined,
    box = state.grid ? gridBoxes(liveGrids()).get(state.grid) : undefined;
  if (!spec || !box || spec.in) return null;
  // the handles this grid has, then the one within reach of the point, if any
  const allowed: Handle[] = spec.rect_mm
    ? HANDLES
    : [({ below: "s", above: "n", right: "e", left: "w" } as const)[spec.anchor!.side]];
  // the box on screen
  const f = toScreen(state.view, box);
  // the handle whose point is within reach
  const handle = allowed.find((h) => {
    // the handle's point on screen, and whether the press is within reach of it on both axes
    const [fx, fy] = HANDLE_AT[h];
    return Math.abs(sx - (f.x + fx * f.w)) <= HANDLE_PX && Math.abs(sy - (f.y + fy * f.h)) <= HANDLE_PX;
  });
  return handle ? { handle, box } : null;
};

/** The resize handle of the selected Axes under a screen point (single selection only). */
const handleAt = (sx: number, sy: number): Handle | null => {
  // only a single selection with a resizable rect has handles
  const hr = state.selection.length === 1 && state.sel ? handleRect(state.sel) : undefined;
  if (!hr) return null;
  const f = toScreen(state.view, hr);
  // the first handle within reach of the point, if any
  return (
    HANDLES.find((h) => {
      // the handle's point on the rect, and how near the press is to it
      const [fx, fy] = HANDLE_AT[h];
      return Math.abs(sx - (f.x + fx * f.w)) <= HANDLE_PX && Math.abs(sy - (f.y + fy * f.h)) <= HANDLE_PX;
    }) ?? null
  );
};

/** Start the press that waited for a render (and its release, when that came too). */
const replayHeld = (s: Session): void => {
  // forget it first, so a release arriving meanwhile is handled as a new one
  const h = s.held;
  s.held = null;
  if (h) {
    down(s, h.down);
    if (h.up) up(s, h.up);
  }
};

/** The presses that need no item under the pointer: panning, a guide dragged out of a ruler, buttons other than
 *  the left one, and a press made while an edit is rendered (held until the render is shown). True when handled. */
function pressBeforeItems(s: Session, e: PointerEvent, sx: number, sy: number): boolean {
  const { view } = s;
  // the middle button, or the left one with the pan tool or Space held, pans the view
  const panning = e.button === 1 || (e.button === 0 && (state.tool === "pan" || state.spaceDown));
  if (panning) {
    s.pan = { sx, sy, ox: state.view.ox, oy: state.view.oy };
    view.style.cursor = "grabbing";
    return true;
  }
  const ruler = state.rulers && e.button === 0 ? rulerAt(sx, sy) : null;
  if (ruler) {
    // drag a guide out of a ruler (guides are not edits)
    if (ruler === "corner") return true;
    // the press point in mm starts the new guide on that ruler's axis; dropping it back removes it
    const [x, y] = toMm(state.view, sx, sy);
    state.gesture = { kind: "guide", axis: ruler, at: ruler === "x" ? x : y, index: -1, remove: true };
    // redraw; the press is taken
    invalidate();
    return true;
  }
  // other buttons do nothing on the canvas
  if (e.button !== 0) return true;
  if (state.busy) {
    // wait for the picture this press is about
    // keep the press; it runs again once the picture is in
    s.held = { down: e, up: null };
    // the press is taken for now
    later(() => replayHeld(s));
    return true;
  }
  // no ruler and not busy: the next handler decides
  return false;
}

/** A press with a drawing tool: draw a layout grid, draw a shape or place a text box. True when handled. */
function pressTool(start: [number, number]): boolean {
  // the grid tool draws a layout grid from this point
  if (state.tool === "grid") {
    // draw a layout grid
    state.gesture = { kind: "gridDraw", x0: start[0], y0: start[1], x1: start[0], y1: start[1] };
    invalidate();
    return true;
  }
  // a shape or text tool draws from this point
  if (state.tool !== "select" && state.tool !== "pan") {
    // draw a shape, or place a text box
    // the shape starts and ends at the press; the drag moves its far end
    state.gesture = { kind: "draw", tool: state.tool, x0: start[0], y0: start[1], x1: start[0], y1: start[1] };
    // redraw; the press is taken
    invalidate();
    return true;
  }
  // selecting or panning: the next handler decides
  return false;
}

/** A press in a mode that owns the canvas: the page's trim outline (its handles crop the page, anything else waits
 *  for the trim choice) and crop mode (a crop mark drags the kept part; a click elsewhere ends crop mode). True when
 *  handled. */
function pressCropping(m: Model, sx: number, sy: number): boolean {
  if (state.pageCropping && state.pagePreview) {
    // the trim outline: a handle crops the page there
    const s = toScreen(state.view, state.pagePreview);
    const ph = HANDLES.find(
      (h) =>
        Math.abs(sx - (s.x + HANDLE_AT[h][0] * s.w)) <= HANDLE_PX &&
        Math.abs(sy - (s.y + HANDLE_AT[h][1] * s.h)) <= HANDLE_PX,
    );
    if (ph) {
      state.gesture = { kind: "pageCrop", handle: ph, base: state.pagePreview };
      invalidate();
    }
    return true; // the page waits for the trim choice
  }
  // crop mode: the crop marks sit at the plot's corners and edge midpoints, with a wider reach than handles
  const ct = state.cropping ? cropTarget(m, state.selection) : null;
  if (ct) {
    // crop mode: a crop mark drags the kept part
    const d = ct.drawn ?? ct.frame!,
      s = toScreen(state.view, d);
    // the crop mark under the press, with a bit more reach than a resize handle
    const ch = HANDLES.find(
      (h) =>
        Math.abs(sx - (s.x + HANDLE_AT[h][0] * s.w)) <= HANDLE_PX * 1.5 &&
        Math.abs(sy - (s.y + HANDLE_AT[h][1] * s.h)) <= HANDLE_PX * 1.5,
    );
    if (ch) {
      // drag that mark, starting from the plot's drawn rect
      state.gesture = { kind: "crop", item: ct, handle: ch, base: d, rect: d };
      invalidate();
      return true;
    }
    state.cropping = false; // a click elsewhere ends crop mode
  }
  return false;
}

/** A press on a handle: a line's end, the selected item's resize handle, a ruler guide or the selected grid's box
 *  handle. True when one was hit and its drag started. */
function pressHandle(sx: number, sy: number): boolean {
  // a single selected line or arrow: is the press on one of its two ends?
  const ends = state.selection.length === 1 && state.sel ? endpoints(state.sel) : null;
  const end = ends?.findIndex(([ex, ey]) => {
    const s = toScreen(state.view, rect(ex, ey, 0, 0));
    return Math.hypot(s.x - sx, s.y - sy) <= HANDLE_PX;
  });
  if (ends && end !== undefined && end >= 0) {
    // drag one end of a line or arrow
    state.gesture = { kind: "point", item: state.sel!, index: end as 0 | 1, x: ends[end][0], y: ends[end][1] };
    invalidate();
    return true;
  }
  // a resize handle of the selected item starts a resize from its current rect
  const h = handleAt(sx, sy);
  const hr = state.sel ? handleRect(state.sel) : undefined;
  if (h && state.sel && hr) {
    // drag that handle
    state.gesture = { kind: "resize", item: state.sel, handle: h, base: hr, rect: hr };
    // redraw; the press is taken
    invalidate();
    return true;
  }
  // a ruler guide under the press
  const gi = guideAt(state.rulerGuides, state.view, sx, sy);
  if (gi >= 0) {
    // move a guide (back onto its ruler: remove it)
    const gd = state.rulerGuides[gi];
    // drag it from where it is now
    state.gesture = { kind: "guide", axis: gd.axis, at: gd.at, index: gi, remove: false };
    invalidate();
    return true;
  }
  // a handle of the selected grid's box starts resizing the grid
  const gh = gridHandleAt(sx, sy);
  if (gh && state.grid) {
    // drag that handle from the grid's box
    state.gesture = { kind: "gridBox", grid: state.grid, handle: gh.handle, base: liveGrids(), rect: gh.box };
    // redraw; the press is taken
    invalidate();
    return true;
  }
  // no handle under the press
  return false;
}

/** A press on no item: leave the entered group when outside it, select (and move) the grid of an empty cell, or
 *  start a selection box (which clears the selection unless a modifier adds to it). */
function pressNothing(s: Session, m: Model, hit: ReturnType<typeof gridAt>, additive: boolean): void {
  const { a, start } = s;
  if (state.entered && !additive) {
    // outside the entered group: leave it
    const g = m.groups.find((x) => x.name === state.entered);
    if (!g || !pick([g], (i) => i.box, start[0], start[1])) {
      a.enter(null);
      return;
    }
  }
  // a press on an empty cell, without a modifier
  if (hit?.cell && !additive) {
    // an empty cell: select (and move) its grid
    // no item stays selected; the grid is, and a grid on the page can be dragged
    a.setSelection([]);
    a.selectGrid(hit.grid);
    // a grid on the page can be dragged as a whole
    if (liveGrids()[hit.grid].rect_mm) state.gesture = { kind: "gridMove", grid: hit.grid, base: liveGrids() };
    return invalidate();
  }
  // anywhere else: a selection box starts here
  state.gesture = { kind: "marquee", x0: start[0], y0: start[1], x1: start[0], y1: start[1], add: additive };
  if (!additive) {
    a.setSelection([]);
    a.selectGrid(null);
  }
  return invalidate();
}

/** A press on the page itself, once no tool, mode or handle took it: the line between two grid cells, an item
 *  (select it, toggle it with a modifier, or start moving the selection) or nothing. */
function pressItems(s: Session, m: Model, e: PointerEvent): void {
  const { a, start } = s;
  // inside a group, grids are out of reach: only the group's items can be pressed
  const hit = state.entered ? null : gridAt(start[0], start[1], LINE_PX / state.view.zoom);
  if (hit?.line) {
    // the gap between two cells: resize them
    a.selectGrid(hit.grid);
    state.gesture = { kind: "gridLine", grid: hit.grid, axis: hit.line.axis, index: hit.line.index, base: liveGrids() };
    return invalidate();
  }
  // the topmost selectable item under the press; Shift, Ctrl or Cmd add to the selection instead
  const it = pick(selectable(m), (i) => i.box, start[0], start[1]);
  const additive = e.shiftKey || e.ctrlKey || e.metaKey;
  if (!it) return pressNothing(s, m, hit, additive);
  if (additive) {
    // toggle membership, no drag
    a.setSelection(isSelected(it) ? state.selection.filter((x) => x !== it) : [...state.selection, it]);
    return;
  }
  if (!isSelected(it)) a.setSelection([it]); // clicking inside a selection keeps it
  a.selectGrid(inGrid(liveGrids(), it.name)?.grid ?? null); // a panel in a grid shows its grid's bar
  // the whole selection starts moving from where its items are now
  const items = state.selection;
  state.gesture = { kind: "move", items, base: union(items.map((it) => arrangeRect(it))), dx: 0, dy: 0 };
  invalidate();
}

/** A pointer press: decides which gesture starts, trying in turn what is drawn on top (pan, rulers, tools, modes,
 *  handles, grid lines) before the items themselves. */
function down(s: Session, e: PointerEvent): void {
  const { view } = s;
  const m = state.model;
  // nothing to press on before the first render
  if (!m || e.button === 2) return; // right clicks: the context menu
  const [sx, sy] = local(view, e);
  // keep receiving this pointer's moves when it leaves the canvas during a drag
  try {
    view.setPointerCapture(e.pointerId);
  } catch {
    /* a held press replayed after its release */
  }
  if (pressBeforeItems(s, e, sx, sy)) return;
  // a press sends any pending nudge first, then marks where this gesture began in page millimetres
  commitNudge(s);
  s.start = toMm(state.view, sx, sy);
  // the first of these that takes the press decides the gesture
  if (pressTool(s.start)) return;
  if (pressCropping(m, sx, sy)) return;
  // then a handle, then whatever item lies under the press
  if (pressHandle(sx, sy)) return;
  pressItems(s, m, e);
}

/** A pointer move: pans, runs one step of the current drag gesture, or else sets the cursor for what is under the
 *  pointer and marks the hovered item. */
function move(s: Session, e: PointerEvent): void {
  const { view, pan } = s;
  const [sx, sy] = local(view, e);
  // panning: the view follows the pointer
  if (pan) {
    state.view = { ...state.view, ox: pan.ox + sx - pan.sx, oy: pan.oy + sy - pan.sy };
    return invalidate();
  }
  // the pointer in page mm, and the snap reach in mm at this zoom; Alt turns snapping off
  const g = state.gesture;
  const [x, y] = toMm(state.view, sx, sy);
  const tol = SNAP_PX / state.view.zoom;
  // is snapping on for this move?
  const snapping = state.snap && !e.altKey;
  if (state.rulers) {
    state.pointer = [x, y];
    if (!g) invalidate();
  } // marked on the rulers
  // a running gesture takes the move
  if (g && drags[g.kind]) {
    (drags[g.kind] as (g: Gesture, at: At) => void)(g, { x, y, sx, sy, e, tol, snapping, start: s.start, view });
    return;
  }
  // no gesture: the cursor tells what a press here would do, the most specific target first
  if (state.tool === "pan" || state.spaceDown) {
    view.style.cursor = "grab";
    return;
  }
  if (state.tool === "grid") {
    view.style.cursor = "crosshair";
    return;
  }
  if (state.rulers && rulerAt(sx, sy)) {
    view.style.cursor = "default";
    return;
  }
  // a ruler guide can be dragged sideways
  const gi = guideAt(state.rulerGuides, state.view, sx, sy);
  if (gi >= 0) {
    view.style.cursor = state.rulerGuides[gi].axis === "x" ? "col-resize" : "row-resize";
    return;
  }
  // a line between grid tracks, or a grid handle, can be dragged
  const gl = !state.entered && state.model ? gridAt(x, y, LINE_PX / state.view.zoom)?.line : null;
  const gh = gridHandleAt(sx, sy)?.handle;
  if (gl || gh) {
    view.style.cursor = gh ? CURSOR[gh] : gl!.axis === "col" ? "col-resize" : "row-resize";
    return;
  }
  // a resize handle, an item to move, or nothing; the hovered item is outlined
  const h = handleAt(sx, sy);
  const it = state.model ? pick(selectable(state.model), (i) => i.box, x, y) : null;
  // the cursor for what is under the pointer
  view.style.cursor = h ? CURSOR[h] : it ? "move" : "default";
  // the hovered item changes: redraw its outline
  if (it !== state.hover) {
    state.hover = it;
    invalidate();
  }
}

/** The end of a grid drawn with the grid tool: a grid big enough becomes a new layout grid holding the panels under
 *  it, and is selected when it was not refused. The tool goes back to select either way. */
function finishGridDraw(a: Hooks, g: Extract<Gesture, { kind: "gridDraw" }>, m: Model): void {
  state.tool = "select";
  // the box between the press and the release, whichever way it was drawn; a tiny one was a click
  const r = rect(Math.min(g.x0, g.x1), Math.min(g.y0, g.y1), Math.abs(g.x1 - g.x0), Math.abs(g.y1 - g.y0));
  if (r.w > MIN_GRID_MM && r.h > MIN_GRID_MM) {
    // big enough to be a grid: a new grid named grid_N, holding the panels and plots inside the box
    const before = liveGrids(),
      name = newGridName(before, m);
    if (a.commitGrids({ ...before, [name]: drawnGrid(r, panelItems(m, selectable(m))) })) {
      // the new grid is selected
      a.setSelection([]);
      a.selectGrid(name); // only a grid that exists (a refused one does not)
    }
  }
}

/** The end of a shape or text box drawn with a tool: a text box is placed at the press, a shape only when dragged
 *  far enough; the new item is selected once drawn. The tool goes back to select either way. */
function finishDraw(a: Hooks, g: Extract<Gesture, { kind: "draw" }>, m: Model): void {
  state.tool = "select";
  // a drag under 1 mm is a click: it places a text box but makes no shape
  const big = Math.abs(g.x1 - g.x0) + Math.abs(g.y1 - g.y0) > 1;
  // a text box at the press, or a shape between press and release
  const edit =
    g.tool === "text" ? newTextEdit(m, g.x0, g.y0) : big ? newShapeEdit(m, g.tool, g.x0, g.y0, g.x1, g.y1) : null;
  // the new item is selected once drawn
  if (edit) {
    a.selectWhenDrawn(edit.op === "set_text" ? edit.text.id : edit.op === "set_shape" ? edit.shape.id : "");
    a.commit(edit);
  }
}

/** Turn the gesture that just ended into its edit (or its selection or guide change), by kind. */
function finishGesture(s: Session, e: PointerEvent, g: Gesture | null, drop: typeof state.dropCell): void {
  const { a, view } = s;
  // a ruler guide: removed when let go over its ruler, else kept where it is (guides are not edits)
  if (g?.kind === "guide") {
    // the guides without this one; it comes back at its new place unless dropped on its ruler
    const guides = state.rulerGuides.filter((_, i) => i !== g.index);
    state.rulerGuides = g.remove ? guides : [...guides, { axis: g.axis, at: g.at }];
    // the cursor goes back to normal
    view.style.cursor = "default";
  } else if (g?.kind === "move" && drop && Math.abs(g.dx) + Math.abs(g.dy) > 0.01) {
    const it = g.items[0]; // dropped on a cell: it stays where it was let go
    a.commitGrids(placeFrom(dropGrids(it, drop), it.name, offset(it.box, g.dx, g.dy)));
  } else if (g?.kind === "move" && Math.abs(g.dx) + Math.abs(g.dy) > 0.01) {
    const edit = moveItemsEdit(g.items, g.dx, g.dy),
      released = releaseGrids(g.items, ...toMm(state.view, ...local(view, e))); // dragged out of a grid
    // released over no cell: the item leaves its grid as it moves; else a plain move
    if (released) a.commitGrids(released, edit ? [edit] : []);
    else if (edit) a.commit(edit);
  } else if (g?.kind === "gridDraw" && state.model) {
    // a drawn grid becomes a new grid
    finishGridDraw(a, g, state.model);
  } else if (g?.kind === "gridLine" || g?.kind === "gridBox" || g?.kind === "gridMove") {
    // a dragged grid line, box or grid is stored as the draft shows it
    a.commitGrids(state.gridDraft ?? g.base);
  } else if (g?.kind === "draw" && state.model) {
    // a drawn shape or text box is made
    finishDraw(a, g, state.model);
  } else if (g?.kind === "point") {
    // a dragged line end is stored
    a.commit(endpointEdit(g.item, g.index, g.x, g.y));
  } else if (g?.kind === "crop" && JSON.stringify(g.rect) !== JSON.stringify(g.base)) {
    // a changed crop is stored
    a.commit(cropEdit(g.item, g.rect));
  } else if (g?.kind === "resize" && g.item.owned && JSON.stringify(g.rect) !== JSON.stringify(g.base)) {
    // a resized shape or text box keeps its new rect
    a.commit(ownedRectEdit(g.item, g.rect));
  } else if (g?.kind === "resize" && JSON.stringify(g.rect) !== JSON.stringify(g.base)) {
    // a resized plot is placed at its new rect, its panel kept in its cell
    a.commitPlaced(g.item, placeEdit(g.item, g.rect), boxAfter(g.item, g.base, g.rect));
  } else if (g?.kind === "marquee" && state.model) {
    // a marquee selects what it touches; a tiny one is a click on nothing
    const box = rect(Math.min(g.x0, g.x1), Math.min(g.y0, g.y1), Math.abs(g.x1 - g.x0), Math.abs(g.y1 - g.y0));
    const hit = selectable(state.model).filter((it) => intersects(it.box, box));
    if (box.w > 0.3 || box.h > 0.3) a.setSelection(g.add ? [...new Set([...state.selection, ...hit])] : hit);
  }
}

/** A pointer release: kept with a press that still waits for a render, ends a pan, or ends the current gesture
 *  (clearing its live feedback first) and sends what it made. */
function up(s: Session, e: PointerEvent): void {
  const { view, a, held } = s;
  if (held && !held.up && state.busy) {
    held.up = e;
    return;
  } // the release of a press that is still waiting
  // the end of a pan: the cursor goes back and the host hears of the new view
  if (s.pan) {
    s.pan = null;
    view.style.cursor = state.tool === "pan" || state.spaceDown ? "grab" : "default";
    a.onView();
    return;
  }
  // end the gesture and clear its live feedback before sending what it made
  const g = state.gesture,
    drop = state.dropCell;
  state.gesture = null;
  // no snap lines or drop cell once the gesture is over
  state.roomProblems = null;
  state.guides = [];
  // then commit what the gesture made, and redraw
  state.dropCell = null;
  finishGesture(s, e, g, drop);
  invalidate();
}

/** Bring the inspector's text box that matches `selector` into view and select its text, once the inspector has been
 *  rebuilt for the new selection. */
function focusTextBox(selector: string): void {
  requestAnimationFrame(() => {
    // the inspector's text box: its section opened, focused and its text selected for typing over
    const box = document.querySelector<HTMLTextAreaElement>(selector);
    box?.closest(".sec")?.classList.remove("shut");
    // so typing replaces it
    box?.focus();
    box?.select();
  });
}

/** A double-click: enters a group one level down, or selects a text or a plot and puts the cursor in its text box
 *  in the inspector; a figure text no target names gets its box in the Page section. */
function doubleClick(s: Session, e: MouseEvent): void {
  const { a, view } = s;
  // the point in page mm; nothing to do before the first render
  const m = state.model;
  if (!m) return;
  const [x, y] = toMm(state.view, ...local(view, e));
  const g = pick(
    selectable(m).filter((i) => i.kind === "group"),
    (i) => i.box,
    x,
    y,
  ); // a group at this level
  if (g) return a.goInto(g, [x, y]); // one level down
  // a text (the script's or the layout's) or a plot: select it and type into its text box in the inspector
  const t = pick(
    selectable(m).filter((i) => i.kind === "Text" || i.kind === "Axes" || i.owned?.kind === "text"),
    (i) => i.box,
    x,
    y,
  );
  if (!t) {
    // a figure text no target names: its box in the Page
    const f = (m.figureTexts ?? []).find(
      (ft) => ft.box && x >= ft.box.x && x <= ft.box.x + ft.box.w && y >= ft.box.y && y <= ft.box.y + ft.box.h,
    );
    if (!f) return;
    a.setSelection([]);
    a.selectGrid(null); // the Page section shows only with no grid chosen
    focusTextBox(`.card.right .textedit[aria-label="${figureTextLabel(f.key)}"]`);
    return;
  }
  // a target: select it and focus its text box
  a.setSelection([t]);
  focusTextBox(".card.right .textedit");
}

/** A right-click: a guide's own menu on a guide; elsewhere it selects the item under the pointer when it is not
 *  selected yet, notes the grid cell under it and opens the context menu. */
function contextMenu(s: Session, e: MouseEvent): void {
  const { a, view } = s;
  // the canvas has its own menu, never the browser's
  e.preventDefault();
  // no figure, no menu
  const m = state.model;
  if (!m) return;
  // a guide under the pointer gets its own menu
  const [sx, sy] = local(view, e);
  state.guideMenu = guideAt(state.rulerGuides, state.view, sx, sy);
  if (state.guideMenu >= 0) {
    a.contextMenu(e.clientX, e.clientY);
    return;
  } // on a guide: its own menu
  // elsewhere: the menu works on the selection, so the item under it joins or becomes the selection
  const [x, y] = toMm(state.view, sx, sy);
  const it = pick(selectable(m), (i) => i.box, x, y);
  if (it && !isSelected(it)) a.setSelection([it]); // right-click outside the selection selects that item
  const hit = state.entered ? null : gridAt(x, y, 0); // the grid and cell under the menu
  state.gridCell = hit?.cell ? { grid: hit.grid, cell: hit.cell } : null;
  if (hit) a.selectGrid(hit.grid);
  a.contextMenu(e.clientX, e.clientY);
}

/** The wheel: zooms about the pointer with Ctrl or Cmd, otherwise pans (a trackpad's two-finger scroll). */
function wheel(s: Session, e: WheelEvent): void {
  // the page itself never scrolls: the wheel moves the view
  e.preventDefault();
  const [sx, sy] = local(s.view, e);
  if (e.ctrlKey || e.metaKey) state.view = zoomAt(state.view, sx, sy, Math.exp(-e.deltaY * 0.0015));
  else state.view = { ...state.view, ox: state.view.ox - e.deltaX, oy: state.view.oy - e.deltaY }; // trackpad pan
  invalidate();
  s.a.onView();
}

/** Send the selection's pending nudge as one edit; while another edit is being rendered, right after it. */
function commitNudge(s: Session): void {
  // the burst ends now: no timer should send it a second time
  window.clearTimeout(s.nudgeTimer);
  const n = state.nudge;
  if (n && state.busy) return later(() => commitNudge(s)); // another edit is being rendered: right after it
  // the nudge is taken; one that came back to zero sends nothing
  state.nudge = null;
  if (!n || !(n.dx || n.dy)) return;
  // the move as one edit; nothing to move: nothing to send
  const edit = moveItemsEdit(n.items, n.dx, n.dy);
  if (!edit) return;
  // one panel nudges inside its cell (clamped as it is nudged); several leave their cells, as an arrangement does
  const released =
    n.items.length > 1
      ? withoutCells(
          liveGrids(),
          n.items.map((it) => it.name),
        )
      : null;
  if (released) s.a.commitGrids(released, [edit]);
  else s.a.commit(edit);
}

/** One arrow key: the selection's pending nudge grows by a step; a burst is sent as one edit. */
function nudge(s: Session, [ux, uy]: [number, number], step: number): void {
  // a new selection starts a new burst; the old one is sent first
  if (!state.selection.length) return;
  if (!state.nudge || state.nudge.items !== state.selection) {
    commitNudge(s);
    state.nudge = { items: state.selection, dx: 0, dy: 0 };
  }
  // add the step, rounded to 0.01 mm so repeated steps do not drift
  state.nudge.dx = Math.round((state.nudge.dx + ux * step) * 100) / 100;
  state.nudge.dy = Math.round((state.nudge.dy + uy * step) * 100) / 100;
  const n = state.nudge.items; // one panel in its cell, or parts of a panel:
  if (state.model && ((n.length === 1 && inGrid(liveGrids(), n[0].name)) || n.every((it) => it.group))) {
    // kept inside
    [state.nudge.dx, state.nudge.dy] = clampToCell(state.model, liveGrids(), n, state.nudge.dx, state.nudge.dy);
  }
  // the burst is sent once the keys rest for a moment
  window.clearTimeout(s.nudgeTimer);
  s.nudgeTimer = window.setTimeout(() => commitNudge(s), NUDGE_COMMIT_MS);
  invalidate();
}

/** A key press outside a text field: Space starts panning, an arrow key nudges the selection (on the new picture
 *  when an edit is being rendered). */
function keyDown(s: Session, e: KeyboardEvent): void {
  if ((e.target as HTMLElement)?.closest?.("input, textarea, select")) return; // typing in a field
  if (e.key === " " && !state.spaceDown) {
    state.spaceDown = true;
    s.view.style.cursor = "grab";
    e.preventDefault();
    return;
  }
  // arrow keys without Ctrl, Cmd or Alt nudge the selection (those modifiers belong to commands)
  const arrows: Record<string, [number, number]> = {
    ArrowLeft: [-1, 0],
    ArrowRight: [1, 0],
    ArrowUp: [0, -1],
    ArrowDown: [0, 1],
  };
  if (e.key in arrows && state.selection.length && !e.ctrlKey && !e.metaKey && !e.altKey) {
    e.preventDefault();
    later(() => nudge(s, arrows[e.key], e.shiftKey ? 1 : 0.1)); // while an edit is rendered: on the new picture
  }
}

/** Wire the canvas's pointer, wheel and keyboard events to the gestures above. Keyboard here: only what needs key
 *  repeat or key-up (nudges, Space-to-pan); the rest is in commands.ts. */
export function attach(view: HTMLCanvasElement, a: Hooks): void {
  // one session per canvas; each listener passes its event to the handler above
  const s: Session = { view, a, start: [0, 0], pan: null, nudgeTimer: 0, held: null };
  // pointer presses, moves and releases drive the gestures
  view.addEventListener("pointerdown", (e) => down(s, e));
  view.addEventListener("pointermove", (e) => move(s, e));
  view.addEventListener("pointerup", (e) => up(s, e));
  // the pointer left: the readout is cleared
  view.addEventListener("pointerleave", () => {
    if (state.pointer) {
      state.pointer = null;
      invalidate();
    }
  });
  // double-click enters, right-click opens the menu, the wheel zooms or pans
  view.addEventListener("dblclick", (e) => doubleClick(s, e));
  view.addEventListener("contextmenu", (e) => contextMenu(s, e));
  view.addEventListener("wheel", (e) => wheel(s, e), { passive: false });
  // keys work anywhere in the window
  window.addEventListener("keydown", (e) => keyDown(s, e));
  window.addEventListener("keyup", (e) => {
    // letting go of Space ends Space-to-pan
    if (e.key === " ") {
      state.spaceDown = false;
      view.style.cursor = state.tool === "pan" ? "grab" : "default";
    }
  });
}

function intersects(a: Rect, b: Rect): boolean {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}
