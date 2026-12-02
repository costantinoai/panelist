// Shapes and texts the layout owns (its `shapes` and `texts`): the canvas items for them, and the edits that move,
// resize and create them. Pure functions: the edits are applied by panelist.edits (set_shape, set_text). A shape or
// text that follows a panel is stored without that panel's translation (`shift`), which the compiler adds back, so
// it moves with the panel through moves, grids and scaling.
import { fromPx, offset, rect } from "./geometry";
import type { Edit, Rect, ServerOwned, ShapeKind, ShapeSpec, TextSpec } from "./protocol";
import type { Item, Model } from "./state";

type Pt = [number, number];
const r2 = (v: number) => Math.round(v * 100) / 100;
const shiftOf = (it: Item): Pt => it.owned?.shift ?? [0, 0];
const shape = (it: Item) => it.owned!.spec as ShapeSpec;
const text = (it: Item) => it.owned!.spec as TextSpec;

/** Model items for the owned shapes and texts of a render (boxes arrive in image pixels). */
export const ownedItems = (owned: ServerOwned[], pxPerMm: number): Item[] =>
  owned
    .filter((o) => o.box)
    .map((o) => ({
      name: o.id,
      kind: o.kind === "text" ? "Note" : "Shape",
      group: null,
      box: fromPx(o.box!, pxPerMm),
      zorder: o.zorder,
      owned: { kind: o.kind, spec: o.spec, shift: o.shift_mm, follows: o.follows },
    }));

/** Moving an owned item changes its own coordinates (never what it follows). */
export function ownedMoveEdit(it: Item, dx: number, dy: number): Edit | null {
  // only shapes and texts the layout owns
  if (!it.owned) return null;
  // a point moved by (dx, dy), rounded to 0.01 mm
  const mv = ([x, y]: Pt): Pt => [r2(x + dx), r2(y + dy)];
  if (it.owned.kind === "text") {
    // an anchored text moves its offset from the plot; a free text its own position
    const t = text(it);
    if (t.anchor)
      return { op: "set_text", text: { ...t, anchor: { ...t.anchor, offset_mm: mv(t.anchor.offset_mm ?? [0, 0]) } } };
    return { op: "set_text", text: { ...t, at_mm: mv(t.at_mm ?? [0, 0]) } };
  }
  // a line moves both ends; a box keeps its size and moves its corner
  const s = shape(it);
  if (s.kind === "inset") return null; // drawn from its two plots: it moves with them
  if (s.points_mm) return { op: "set_shape", shape: { ...s, points_mm: [mv(s.points_mm[0]), mv(s.points_mm[1])] } };
  const [x, y, w, h] = s.rect_mm!;
  return { op: "set_shape", shape: { ...s, rect_mm: [...mv([x, y]), w, h] } };
}

/** A box's or ellipse's rect on the page (its resize handles), or null for other items. */
export function ownedRect(it: Item): Rect | null {
  // a box or ellipse's rect, shifted by the panel it follows
  const s = it.owned && it.owned.kind !== "text" ? shape(it) : null;
  // the shift of the panel it follows, added to the stored rect
  if (!s?.rect_mm) return null;
  const [sx, sy] = shiftOf(it);
  return offset(rect(...s.rect_mm), sx, sy);
}

/** The box or ellipse resized to `r` on the page. */
export function ownedRectEdit(it: Item, r: Rect): Edit {
  const [sx, sy] = shiftOf(it);
  return { op: "set_shape", shape: { ...shape(it), rect_mm: [r2(r.x - sx), r2(r.y - sy), r2(r.w), r2(r.h)] } };
}

/** A line's or arrow's two ends on the page, or null for other items. */
export function endpoints(it: Item): [Pt, Pt] | null {
  // a line or arrow's ends, shifted by the panel it follows
  const s = it.owned && it.owned.kind !== "text" ? shape(it) : null;
  // the shift of the panel it follows, added to both stored ends
  if (!s?.points_mm) return null;
  const [sx, sy] = shiftOf(it);
  return [
    [s.points_mm[0][0] + sx, s.points_mm[0][1] + sy],
    [s.points_mm[1][0] + sx, s.points_mm[1][1] + sy],
  ];
}

/** One end of a line or arrow moved to (x, y) on the page. */
export function endpointEdit(it: Item, i: 0 | 1, x: number, y: number): Edit {
  const s = shape(it),
    [sx, sy] = shiftOf(it),
    pts = [...s.points_mm!] as [Pt, Pt];
  pts[i] = [r2(x - sx), r2(y - sy)];
  return { op: "set_shape", shape: { ...s, points_mm: pts } };
}

/** The next free id for a new item: `<prefix><n>`. */
export function nextId(m: Model, prefix: string): string {
  const used = new Set([
    ...m.owned.map((o) => o.name),
    ...m.targets.map((t) => t.name),
    ...m.groups.map((g) => g.name),
  ]);
  for (let n = 1; ; n++) if (!used.has(`${prefix}${n}`)) return `${prefix}${n}`;
}

/** The top-level panel at (x, y): what a new shape or text drawn there follows. */
export const followAt = (m: Model, x: number, y: number): Item | null =>
  m.groups.find((g) => !g.group && x >= g.box.x && x <= g.box.x + g.box.w && y >= g.box.y && y <= g.box.y + g.box.h) ??
  null;

/** Where a followed panel's translation puts things (top-level panels: their own translation). */
const shiftFor = (p: Item | null): Pt => (p?.translate ?? [0, 0]) as Pt;

/** A new line, arrow, box or ellipse drawn from (x0, y0) to (x1, y1) on the page; it follows the panel it is on. */
export function newShapeEdit(m: Model, kind: ShapeKind, x0: number, y0: number, x1: number, y1: number): Edit {
  // the panel under the middle of the drawing, which the shape will follow, and its shift
  const p = followAt(m, (x0 + x1) / 2, (y0 + y1) / 2),
    [sx, sy] = shiftFor(p);
  // a new id for the kind
  const base: ShapeSpec = { id: nextId(m, kind), kind };
  // a line or arrow by its two ends; a box or ellipse by its rect, both stored relative to the panel
  const s: ShapeSpec =
    kind === "line" || kind === "arrow"
      ? {
          ...base,
          points_mm: [
            [r2(x0 - sx), r2(y0 - sy)],
            [r2(x1 - sx), r2(y1 - sy)],
          ],
        }
      : {
          ...base,
          rect_mm: [r2(Math.min(x0, x1) - sx), r2(Math.min(y0, y1) - sy), r2(Math.abs(x1 - x0)), r2(Math.abs(y1 - y0))],
        };
  // it follows that panel when there is one
  return { op: "set_shape", shape: p ? { ...s, follow: p.name } : s };
}

/** A new text box at (x, y) on the page (white, thin black edge); it follows the panel it is on. */
export function newTextEdit(m: Model, x: number, y: number): Edit {
  const p = followAt(m, x, y),
    [sx, sy] = shiftFor(p);
  const t: TextSpec = {
    id: nextId(m, "text"),
    text: "Text",
    at_mm: [r2(x - sx), r2(y - sy)],
    box: { fill: "#ffffff", edge: "#000000", pad_mm: 1 },
  };
  return { op: "set_text", text: p ? { ...t, follow: p.name } : t };
}

/** The shape's style with `change` merged in; a key set to undefined goes back to the default. */
export function ownedStyleEdit(it: Item, change: Partial<NonNullable<ShapeSpec["style"]>>): Edit {
  const s = shape(it),
    style: Record<string, unknown> = { ...(s.style ?? {}) };
  for (const [k, v] of Object.entries(change))
    if (v === undefined) delete style[k];
    else style[k] = v;
  return { op: "set_shape", shape: { ...s, style } };
}

/** A text's words or box changed (box set to undefined: no box). */
export function textEdit(it: Item, change: Partial<TextSpec>): Edit {
  // a copy of the text spec; unset keys are removed, set ones written over
  const t: Record<string, unknown> = { ...text(it) };
  for (const [k, v] of Object.entries(change))
    if (v === undefined) delete t[k];
    else t[k] = v;
  return { op: "set_text", text: t as unknown as TextSpec };
}

/** Follow `panel` (null: the page) from now on, staying where it is on the page. */
export function followEdit(it: Item, panel: Item | null): Edit {
  const [ox, oy] = shiftOf(it),
    [nx, ny] = shiftFor(panel),
    dx = ox - nx,
    dy = oy - ny;
  const mv = ([x, y]: Pt): Pt => [r2(x + dx), r2(y + dy)];
  /** A copy of the spec that follows the new panel, or nothing (the page). */
  const withFollow = <T extends { follow?: string }>(spec: T): T => {
    // follow the panel, or no panel (the page)
    const out = { ...spec };
    if (panel) out.follow = panel.name;
    else delete out.follow;
    return out;
  };
  // a text moves its position by the shift between the two panels
  if (it.owned!.kind === "text") {
    const t = text(it);
    return { op: "set_text", text: withFollow({ ...t, at_mm: mv(t.at_mm ?? [0, 0]) }) };
  }
  // a line moves both ends, a box its corner; both then follow the new panel
  const s = shape(it);
  if (s.kind === "inset") return { op: "set_shape", shape: s }; // follows its two plots, never a panel
  if (s.points_mm)
    return { op: "set_shape", shape: withFollow({ ...s, points_mm: [mv(s.points_mm[0]), mv(s.points_mm[1])] }) };
  const [x, y, w, h] = s.rect_mm!;
  return { op: "set_shape", shape: withFollow({ ...s, rect_mm: [...mv([x, y]), w, h] }) };
}

/** A follower's coordinates scaled by `f` about the page point (ox, oy), as its panel's plots are ("scale plots"):
 *  an arrow keeps pointing at the same data. Null for anchored texts (they follow their plot's corner already). */
export function scaleOwnedEdit(it: Item, ox: number, oy: number, f: number): Edit | null {
  // anchored texts follow their plot already
  if (!it.owned || (it.owned.kind === "text" && text(it).anchor)) return null;
  const [sx, sy] = shiftOf(it);
  // a point scaled about (ox, oy) on the page, in the item's own coordinates
  const sc = ([x, y]: Pt): Pt => [r2(ox + (x + sx - ox) * f - sx), r2(oy + (y + sy - oy) * f - sy)];
  // a text moves; it keeps its size
  if (it.owned.kind === "text") return { op: "set_text", text: { ...text(it), at_mm: sc(text(it).at_mm ?? [0, 0]) } };
  // a line scales both ends, a box its corner and size
  const s = shape(it);
  if (s.kind === "inset") return null; // its plots scale; it is drawn from them
  if (s.points_mm) return { op: "set_shape", shape: { ...s, points_mm: [sc(s.points_mm[0]), sc(s.points_mm[1])] } };
  const [x, y, w, h] = s.rect_mm!;
  return { op: "set_shape", shape: { ...s, rect_mm: [...sc([x, y]), r2(w * f), r2(h * f)] } };
}

/** "Connect inset": with two plots selected, the smaller frame is the inset, the other its parent (a region box on
 *  the parent around the inset's limits, two lines to the inset). Null unless exactly two plots are selected. */
export function insetEdit(m: Model, sel: Item[]): Edit | null {
  // a selected panel stands for its only plot (the crop's rule)
  const plots = sel
    .map((it) => (it.kind === "Axes" ? it : m.targets.filter((t) => t.kind === "Axes" && it.targets?.includes(t.name))))
    .map((x) => (Array.isArray(x) ? (x.length === 1 ? x[0] : null) : x));
  // exactly two different plots, each with a frame
  if (plots.length !== 2 || plots.some((p) => !p?.frame) || plots[0] === plots[1]) return null;
  // the smaller frame is the inset
  const area = (it: Item) => it.frame!.w * it.frame!.h;
  const [inset, parent] = [...(plots as Item[])].sort((a, b) => area(a) - area(b));
  return {
    op: "set_shape",
    shape: { id: nextId(m, "inset"), kind: "inset", inset: inset.name, parent: parent.name } as ShapeSpec,
  };
}
