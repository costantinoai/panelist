// What is drawn in front: the selection's z-order moves (front, forward, backward, back) as one set_zorder edit.
// Figure-level plots, texts, legends and the layout's own shapes and texts share one drawing order in matplotlib,
// so they are compared together. Pure functions only, so they are tested without a page.
import type { Edit } from "./protocol";
import type { Item, Model } from "./state";

export type ZMove = "front" | "forward" | "backward" | "back";

/** Do the boxes of two items overlap? Only overlapping items can hide one another. */
const overlaps = (a: Item, b: Item) =>
  a.box.x < b.box.x + b.box.w &&
  b.box.x < a.box.x + a.box.w &&
  a.box.y < b.box.y + b.box.h &&
  b.box.y < a.box.y + a.box.h;

/** Everything with a z-order: the targets and the shapes and texts the layout owns. */
const stacked = (m: Model): Item[] =>
  [...m.targets, ...(m.owned ?? [])].filter((it) => it.zorder !== undefined && !it.hidden);

/** What the selection moves: a target or owned item itself; a panel its targets and what follows it. */
export function zItems(m: Model, sel: Item[]): Item[] {
  const out = new Set<Item>();
  // a selected item with a z-order, or for a panel every target and follower it holds
  for (const it of sel) {
    // an item: itself, when it has a z-order
    if (it.kind !== "group") {
      if (it.zorder !== undefined) out.add(it);
      continue;
    }
    // a panel: what it holds and what follows it or its targets
    for (const t of stacked(m)) {
      if (
        (it.targets ?? []).includes(t.name) ||
        (t.owned?.follows && (t.owned.follows === it.name || (it.targets ?? []).includes(t.owned.follows)))
      )
        out.add(t);
    }
  }
  // each once
  return [...out];
}

/** The set_zorder edit for a move, keeping the selection's order among itself; null when nothing would change.
 *  Forward and backward pass the nearest overlapping item; front and back pass everything. */
export function zorderEdit(m: Model, sel: Item[], move: ZMove): Edit | null {
  const S = zItems(m, sel);
  // nothing that can be ordered: no edit
  if (!S.length) return null;
  // the selection's lowest and highest z, the other items, and those that overlap the selection
  const inS = new Set(S),
    zs = S.map((it) => it.zorder!),
    lo = Math.min(...zs),
    hi = Math.max(...zs);
  const others = stacked(m).filter((it) => !inS.has(it));
  const near = others.filter((o) => S.some((s) => overlaps(s, o)));
  // how far the whole selection moves, keeping its own order
  let shift = 0;
  // front and back pass everything; forward and backward pass the nearest overlapping item
  if (move === "front") {
    const top = Math.max(-Infinity, ...others.map((o) => o.zorder!));
    if (top >= lo) shift = top + 1 - lo;
  }
  if (move === "back") {
    const bottom = Math.min(Infinity, ...others.map((o) => o.zorder!));
    if (bottom <= hi) shift = bottom - 1 - hi;
  }
  // forward and backward: just past the nearest overlapping item
  if (move === "forward") {
    const above = near.map((o) => o.zorder!).filter((z) => z >= lo);
    if (above.length) shift = Math.min(...above) + 1 - lo;
  }
  if (move === "backward") {
    const below = near.map((o) => o.zorder!).filter((z) => z <= hi);
    if (below.length) shift = Math.max(...below) - 1 - hi;
  }
  // already there: no edit
  if (!shift) return null;
  return {
    op: "set_zorder",
    names: Object.fromEntries(S.map((it) => [it.name, Math.round((it.zorder! + shift) * 100) / 100])),
  };
}
