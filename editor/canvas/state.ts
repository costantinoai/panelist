// Canvas state: the current render as a model in millimetres, the view, selection and gesture.
// Changes go through `invalidate()`, which repaints at most once per animation frame.
import { contain, fromPx, offset, rect, union, type Guide, type Handle, type View } from "./geometry";
import type { Grids } from "./grids";
import { ownedItems, ownedMoveEdit, ownedRect } from "./owned";
import type { RulerGuide } from "./rulers";
import type {
  AxesLabels,
  Edit,
  Preset,
  Rect,
  ServerRender,
  ShapeKind,
  ShapeSpec,
  TextSpec,
  TextStyles,
  ServerLook,
  PaletteEntry,
  TickSpec,
  ExportFormat,
  Preflight,
  Override,
  DrawnLine,
  SeriesStyle,
  ScaleParams,
} from "./protocol";

/** A selectable thing: a group (panel) or one of its targets. */
export interface Item {
  name: string;
  kind: "group" | "Axes" | "Text" | "Legend" | "Shape" | "Note"; // Shape, Note: owned by the layout (shapes, texts)
  group: string | null; // owning group (targets only)
  box: Rect; // drawn extent, mm
  frame?: Rect; // Axes: allocated rect, mm (what place_axes sets)
  drawn?: Rect; // Axes: drawn frame, mm (inside frame when the aspect is fixed)
  fixedAspect?: boolean; // Axes that keep their aspect (images, RDMs): resized proportionally
  members?: string[]; // groups only: direct members (objects or groups)
  targets?: string[]; // groups only: every object inside, at any depth
  plots?: string[][] | false; // groups only: the plots proposed for its plot level, or false (switched off)
  translate?: [number, number];
  hidden?: boolean; // a target the layout hides (Delete); a group whose every target is hidden
  text?: { now: string; own: string }; // Text: its string, and the script's own (before the layout's)
  threeD?: boolean; // Axes: a 3D plot
  zorder?: number; // drawing order of a target or an owned item (higher is in front)
  series?: DrawnLine[]; // Axes: its lines as drawn
  labels?: { now: AxesLabels; own: AxesLabels }; // Axes: title and axis labels, and the script's own
  owned?: { kind: ShapeKind | "text"; spec: ShapeSpec | TextSpec; shift: [number, number]; follows: string | null };
  view?: {
    xlim: [number, number];
    ylim: [number, number];
    own_xlim: [number, number];
    own_ylim: [number, number];
    xscale: string;
    yscale: string;
    xparams?: ScaleParams;
    yparams?: ScaleParams;
    typed?: boolean;
  };
}

export interface Model {
  page: Rect;
  pxPerMm: number;
  image: Rect; // where the rendered bitmap lies on the page, mm (its true size, not stretched)
  bitmap: HTMLCanvasElement; // the rendered page (full renders replace it, partial renders patch it)
  groups: Item[];
  targets: Item[];
  owned: Item[]; // shapes and texts the layout owns: selectable at the top level
  unbound: Rect[]; // what the script draws that no target names (an unnamed suptitle): content, not selectable
  figureTexts?: { key: string; text: string; own: string; box: Rect | null }[]; // their texts by kind key (Page section)
  grids: Grids; // layout grids as stored; their boxes are resolved by grids.ts
  timing: Record<string, number>;
}

export type Gesture =
  | { kind: "move"; items: Item[]; base: Rect; dx: number; dy: number } // moves the whole selection
  | { kind: "resize"; item: Item; handle: Handle; base: Rect; rect: Rect }
  | { kind: "marquee"; x0: number; y0: number; x1: number; y1: number; add: boolean } // mm
  // layout grids: the draft is in state.gridDraft while the gesture runs, `base` is the grids before it
  | { kind: "gridDraw"; x0: number; y0: number; x1: number; y1: number }
  | { kind: "gridLine"; grid: string; axis: "col" | "row"; index: number; base: Grids }
  | { kind: "gridBox"; grid: string; handle: Handle; base: Grids; rect: Rect }
  | { kind: "gridMove"; grid: string; base: Grids }
  | { kind: "draw"; tool: ShapeKind | "text"; x0: number; y0: number; x1: number; y1: number } // a new shape, mm
  | { kind: "point"; item: Item; index: 0 | 1; x: number; y: number } // a line's end, mm
  | { kind: "crop"; item: Item; handle: Handle; base: Rect; rect: Rect } // the kept part, mm
  | { kind: "pageCrop"; handle: Handle; base: Rect } // the trim outline, mm
  // a ruler guide dragged out of a ruler (index -1) or moved; `remove`: let go over its ruler, which deletes it
  | { kind: "guide"; axis: "x" | "y"; at: number; index: number; remove: boolean };

export const state = {
  model: null as Model | null,
  view: { zoom: 1, ox: 0, oy: 0 } as View,
  fitted: false,
  hover: null as Item | null,
  sel: null as Item | null, // the primary (last clicked) item of the selection
  selection: [] as Item[], // everything selected; sel is in it
  preview: null as Map<Item, Rect> | null, // arrange-in-grid preview (outlines only, nothing sent)
  entered: null as string | null, // group whose targets are selectable (double-click to enter)
  gesture: null as Gesture | null,
  nudge: null as { items: Item[]; dx: number; dy: number } | null,
  guides: [] as Guide[],
  snap: true,
  // a typed page width or height: which edge moves (near: left/top, far: right/bottom, both) or "scale" (pagePlan)
  pageFrom: { x: "scale", y: "scale" } as {
    x: "near" | "far" | "both" | "scale";
    y: "near" | "far" | "both" | "scale";
  },
  // editor aids, never stored in the layout: rulers along the top and left, guides dragged out of them, the mm grid
  rulers: false,
  mmGrid: false,
  rulerGuides: [] as RulerGuide[],
  guideMenu: -1, // the guide right-clicked (its context menu), or -1
  pointer: null as [number, number] | null, // the pointer on the page (mm), marked on the rulers
  // pan also while Space is held; grid: drag to draw a layout grid; line ... text: draw a shape or place a text box
  tool: "select" as "select" | "pan" | "grid" | ShapeKind | "text",
  grid: null as string | null, // the selected layout grid (its bar and handles show)
  gridDraft: null as Grids | null, // grids as changed by a gesture or a stepper, until the render arrives
  fitPreview: null as Map<Item, Rect> | null, // where items go while a grid changes (scaled pixels)
  pagePreview: null as Rect | null,
  pageCropping: false, // the trim preview is open: its outline (pagePreview) has handles to drag
  cropping: false, // crop mode (C): the selected plot shows crop marks; dragging them crops it // a page size being considered (the explain-first popover), drawn as an outline
  roomProblems: null as { rect: Rect; text: string }[] | null, // cells that would not fit, shown before release
  dropCell: null as { grid: string; cell: [number, number] } | null, // cell under a dragged item
  gridCell: null as { grid: string; cell: [number, number] } | null, // cell right-clicked (context menu)
  alignBy: "frame" as "frame" | "outer", // axes align by their frame (spines) or by everything drawn (labels too)
  spaceDown: false,
  busy: false, // an edit was sent and its render has not arrived yet
  engine: null as { version: string; source: string } | null, // which panelist answered the open
  status: "Starting…",
  // the Text panel: the layout's role styles (every render), presets and installed fonts (read on open)
  text: { styles: null as TextStyles | null, presets: [] as Preset[], errors: [] as string[], fonts: [] as string[] },
  // the Look panel: the layout's look with series counts and effective specs (every render), palettes (read on open)
  look: { server: null as ServerLook | null, palettes: [] as PaletteEntry[] },
  overrides: [] as Override[],
  series: {} as Record<string, Record<string, SeriesStyle>>, // the layout's per-line settings, last render   // the layout's per-object text styles, last render
  legends: {} as Record<string, { ncols?: number; frame?: boolean; title?: string; loc?: string }>, // the layout's, last render
  preflight: { preset: "", result: null as Preflight | null }, // the Check section: chosen preset and its report
  exporting: { format: "pdf" as ExportFormat, dpi: 300, replace: null as string | null }, // the Export section
  ticks: {} as Record<string, { x?: TickSpec; y?: TickSpec; z?: TickSpec }>, // the layout's ticks per plot, from the last render
};

/** Build the millimetre model from a server render (boxes arrive in image pixels). */
export function toModel(r: ServerRender, bitmap: HTMLCanvasElement): Model {
  // pixels per mm of this render
  const k = r.px_per_mm;
  // every group with its box in mm
  const groups: Item[] = r.groups.map((g) => ({
    name: g.name,
    kind: "group",
    group: g.group ?? null,
    box: fromPx(g.box, k),
    members: g.members,
    targets: g.targets ?? g.members,
    translate: g.translate_mm,
    plots: g.plots ?? [],
  }));
  // every target the render drew, with its box, frame, drawn area, text, limits and lines in editor terms
  const targets: Item[] = Object.entries(r.targets)
    .filter(([, t]) => t.box)
    .map(([name, t]) => targetItem(name, t, k));
  // a group is hidden when all its targets are
  const gone = new Set(targets.filter((t) => t.hidden).map((t) => t.name));
  for (const g of groups) g.hidden = !!g.targets?.length && g.targets.every((n) => gone.has(n));
  // the model: the page, the picture, the items, figure texts and the image's place
  return {
    page: rect(0, 0, r.page_mm[0], r.page_mm[1]),
    pxPerMm: k,
    bitmap,
    groups,
    targets,
    owned: ownedItems(r.owned ?? [], k),
    unbound: (r.unbound ?? []).map((b) => fromPx(b, k)),
    grids: r.grids ?? {},
    figureTexts: (r.figure_texts ?? []).map((t) => ({ ...t, box: t.box ? fromPx(t.box, k) : null })),
    image: rect(0, (r.top_px ?? 0) / k, r.size_px[0] / k, r.size_px[1] / k),
    timing: r.timing_ms,
  };
}

/** One drawn target of a render in editor terms: its box (from image pixels at `k` px per mm), frame, drawn area,
 *  text, labels, limits and lines. */
function targetItem(name: string, t: ServerRender["targets"][string], k: number): Item {
  return {
    name,
    kind: t.kind,
    group: t.group,
    box: fromPx(t.box!, k),
    frame: t.rect_mm ? rect(...t.rect_mm) : undefined,
    drawn: t.drawn_mm ? rect(...t.drawn_mm) : undefined,
    fixedAspect: t.fixed_aspect ?? false,
    hidden: t.hidden ?? false,
    text: t.text !== undefined ? { now: t.text, own: t.own_text ?? t.text } : undefined,
    labels: t.labels ? { now: t.labels, own: t.own_labels ?? t.labels } : undefined,
    threeD: t.three_d || undefined,
    zorder: t.zorder,
    series: t.series,
    view: viewOf(t),
  };
}

/** A drawn plot's view (its limits, its own limits from before any crop, scales and their parameters), or nothing
 *  for a target without both limits. */
function viewOf(t: ServerRender["targets"][string]): Item["view"] {
  return t.xlim && t.ylim
    ? {
        xlim: t.xlim,
        ylim: t.ylim,
        own_xlim: t.own_xlim ?? t.xlim,
        own_ylim: t.own_ylim ?? t.ylim,
        xscale: t.xscale ?? "linear",
        yscale: t.yscale ?? "linear",
        xparams: t.xscale_params,
        yparams: t.yscale_params,
        typed: t.typed_view || undefined,
      }
    : undefined;
}

/** The same item in a new model (selection survives re-renders). */
export const find = (m: Model, it: Item | null): Item | null =>
  !it
    ? null
    : ((it.kind === "group" ? m.groups : it.owned ? m.owned : m.targets).find((x) => x.name === it.name) ?? null);

// --- ownership: groups nest; every item knows the group holding it directly (`group`), from the server ----------
export const groupNamed = (m: Model, name: string | null): Item | null =>
  name === null ? null : (m.groups.find((g) => g.name === name) ?? null);

/** The direct children of a group (null: the top level): its groups first, then its objects. */
export const childrenIn = (m: Model, parent: string | null): Item[] => [
  ...m.groups.filter((g) => (g.group ?? null) === parent),
  ...m.targets.filter((t) => (t.group ?? null) === parent),
  ...(parent === null ? (m.owned ?? []) : []),
];

/** What can be selected now: one level at a time, the top level or the children of the entered group. */
export const selectable = (m: Model): Item[] => childrenIn(m, state.entered).filter((it) => !it.hidden); // hidden: in Layers only

/** The edit that deletes these items: shapes and texts the layout owns go; what the script draws is hidden (a group:
 *  every target inside it), never taken out of the script, and the shapes and texts that follow it (a panel's letter)
 *  go with it. Null when there is nothing to delete. */
export function deleteEdit(items: Item[], owned: Item[] = []): Edit | null {
  // the targets to hide: an item's own name, or a group's targets; owned items are deleted instead
  const names = [
    ...new Set(items.filter((it) => !it.owned).flatMap((it) => (it.kind === "group" ? (it.targets ?? []) : [it.name]))),
  ];
  // what goes away, and the owned items that follow it
  const gone = new Set([...names, ...items.filter((it) => it.kind === "group").map((it) => it.name)]);
  const followers = owned.filter((o) => o.owned?.follows && gone.has(o.owned.follows));
  // delete owned items and their followers once; hide the targets
  const edits: Edit[] = [...new Set([...items.filter((it) => it.owned), ...followers])].map((it) => ({
    op: "delete_owned",
    id: it.name,
  }));
  if (names.length) edits.push({ op: "set_hidden", names, hidden: true });
  // no edit, one edit, or a batch
  return !edits.length ? null : edits.length === 1 ? edits[0] : { op: "batch", edits };
}

/** The top-level panel that holds an item (the item itself at the top level). */
export function topPanel(m: Model, it: Item): Item {
  // climb to the top-level group; a missing parent or a cycle is an error
  let cur = it;
  for (let depth = 0; cur.group; depth++) {
    const parent = groupNamed(m, cur.group);
    // one level up per step
    if (!parent || depth > m.groups.length) throw new Error(`Missing parent group ${cur.group} for ${cur.name}`);
    cur = parent;
  }
  return cur;
}

/** A selection without items something else selected already moves: members of a selected group (at any depth),
 *  and shapes and texts carried by a selected panel or plot (what they follow, or a group around it). A move or
 *  arrangement would otherwise apply twice. Siblings and unrelated items stay. */
export function withoutCovered(m: Model, items: Item[]): Item[] {
  const chosen = new Set(items.map((it) => it.name));
  /** Is this group, or any group around it, among the chosen items? (Bounded, in case of a cycle.) */
  const inChosen = (g: string | null) => {
    // climb from g through its parents; any chosen group means yes
    for (let depth = 0; g && depth <= m.groups.length; g = groupNamed(m, g)?.group ?? null, depth++) {
      if (chosen.has(g) && groupNamed(m, g)) return true;
    }
    return false;
  };
  /** Does something chosen already move this item: a group around it, or for an owned item what it follows? */
  const covered = (it: Item) => {
    // an item that follows nothing moves with its own groups
    const carrier = it.owned?.follows;
    if (!carrier) return inChosen(it.group);
    if (chosen.has(carrier)) return true; // its panel, or the plot it is anchored to
    return inChosen(groupNamed(m, carrier)?.group ?? m.targets.find((t) => t.name === carrier)?.group ?? null);
  };
  return items.filter((it) => !covered(it));
}

/**
 * `f` run one call at a time, in the order of the calls, each after the last one finished (or failed). Renders are
 * applied this way: decoding is asynchronous, and an older image finishing last must not replace a newer one (a
 * partial patch is also only right on the image before it).
 */
export function inOrder<A extends unknown[]>(f: (...a: A) => Promise<void>): (...a: A) => Promise<void> {
  let last: Promise<void> = Promise.resolve();
  return (...a) =>
    (last = last.then(
      () => f(...a),
      () => f(...a),
    ));
}

/** The selection after a render: the same items in the new model (deleted ones dropped), without anything a
 *  selected group now holds (a render can reparent: undo, a text edit). */
export const restoreSelection = (m: Model, items: Item[]): Item[] =>
  withoutCovered(
    m,
    items.map((it) => find(m, it)).filter((x): x is Item => x !== null),
  );

/** Grid operations arrange whole panels, even when their children (at any depth) were selected in Layers.
 *  The backend supplies ownership; names and proximity never establish a relationship. */
export const panelItems = (m: Model, items: Item[]): Item[] => [...new Set(items.map((it) => topPanel(m, it)))];

export const isSelected = (it: Item): boolean => state.selection.includes(it);

/**
 * The rect an item aligns, snaps and arranges with. An Axes uses its frame (spines line up) unless the
 * user chose "outer edge" (labels line up); everything else uses its drawn box. Resizing (match size,
 * fill cells) always works on frames: `by = "frame"`.
 */
export const arrangeRect = (it: Item, by: "frame" | "outer" = state.alignBy): Rect =>
  it.kind === "Axes" && it.frame && by === "frame" ? it.frame : it.box;

/** The edit that moving `it` by (dx, dy) mm means; one place decides it for drag, nudge, fields and arrange. */
export function moveEdit(it: Item, dx: number, dy: number): Edit | null {
  // each kind moves its own way: an owned item by its spec, a group by its translation
  if (it.owned) return ownedMoveEdit(it, dx, dy);
  if (it.kind === "group") return { op: "translate_group", group: it.name, dx_mm: dx, dy_mm: dy };
  // a plot by its frame, any other target by its offset
  if (it.kind === "Axes" && it.frame) return placeEdit(it, offset(it.frame, dx, dy));
  return { op: "translate_target", target: it.name, dx_mm: dx, dy_mm: dy };
}

/**
 * The edit that brings `it` to `r` (its arrangeRect's new place). Only an Axes can change size; a
 * fixed-aspect Axes (image, RDM) is fitted inside `r` keeping its proportions.
 */
function rectEdit(it: Item, r: Rect, by: "frame" | "outer" = state.alignBy): Edit | null {
  // the item's rect now, and whether the new rect has a new size
  const cur = arrangeRect(it, by);
  const resized = Math.abs(r.w - cur.w) > 1e-6 || Math.abs(r.h - cur.h) > 1e-6;
  // a plot that changes size gets a new frame (keeping its aspect when it has one)
  if (it.kind === "Axes" && it.frame && resized) {
    const shape = it.fixedAspect && it.drawn ? it.drawn : it.frame;
    return placeEdit(it, it.fixedAspect ? contain(r, shape.w / shape.h) : r);
  }
  // else it moves, when it moves at all
  const dx = r.x - cur.x,
    dy = r.y - cur.y;
  return Math.abs(dx) + Math.abs(dy) > 1e-6 ? moveEdit(it, dx, dy) : null;
}

/** One edit (a batch when needed) that moves every item to its new rect; null when nothing changes. */
export function arrangeEdit(items: Item[], rects: Rect[], by: "frame" | "outer" = state.alignBy): Edit | null {
  const edits = items.map((it, i) => rectEdit(it, rects[i], by)).filter((e): e is Edit => e !== null);
  return edits.length === 0 ? null : edits.length === 1 ? edits[0] : { op: "batch", edits };
}

/** Bounds of the selection (arrange rects). */
export const selectionBounds = (): Rect | null =>
  state.selection.length ? union(state.selection.map((it) => arrangeRect(it))) : null;

/**
 * The rect the resize handles act on. A fixed-aspect Axes is resized from what is drawn, and the result
 * becomes its new allocated rect, so the picture fills it (no empty slack beside a square RDM).
 */
export const handleRect = (it: Item): Rect | undefined =>
  it.owned
    ? (ownedRect(it) ?? undefined)
    : it.kind !== "Axes"
      ? undefined
      : it.fixedAspect && it.drawn
        ? it.drawn
        : it.frame;

/** The targets an edit of these items can move: what the server should prepare for a partial redraw. */
export const focusNames = (items: Item[]): string[] => [
  ...new Set(items.flatMap((it) => (it.kind === "group" ? (it.targets ?? it.members ?? []) : [it.name]))),
];

/** The edit that places a plot at a rect on the page, rounded to 0.01 mm. */
export const placeEdit = (it: Item, r: Rect): Edit => ({
  op: "place_axes",
  target: it.name,
  rect_mm: [r.x, r.y, r.w, r.h].map((v) => Math.round(v * 100) / 100) as [number, number, number, number],
});

// --- repaint scheduling -----------------------------------------------------------------------------------------
const painters: Array<() => void> = [];
let scheduled = false;
export const onPaint = (f: () => void): void => {
  painters.push(f);
};
/** Ask for a repaint: every painter runs once on the next animation frame, however often this is called before it. */
export function invalidate(): void {
  // a frame is already booked: it will paint this change too
  if (scheduled) return;
  scheduled = true;
  requestAnimationFrame(() => {
    scheduled = false;
    painters.forEach((f) => f());
  });
}
