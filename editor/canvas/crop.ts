// True crops of a plot: the plot gets smaller, its data scale stays, the cut-away data
// disappear. One edit: the plot's new frame (place_axes) and its limits (set_view); log axes crop in log space.
import { mm2, rect } from "./geometry";
import type { Edit, Rect, ScaleParams } from "./protocol";
import type { Item, Model } from "./state";

type Lim = [number, number];
type View = NonNullable<Item["view"]>;
const r4 = (v: number) => +v.toPrecision(10);

/** The scales a crop and the readout can invert, as matplotlib transforms them: on the transformed axis the data
 *  are spread evenly, so positions interpolate there. Others (function, asinh) have no inverse here. */
export const SCALES = ["linear", "log", "symlog", "logit"];

/** An axis's forward and inverse transform (matplotlib's: log; symlog with its linthresh, linscale and base; logit). */
export function transformOf(scale: string, p: ScaleParams = {}): [(v: number) => number, (v: number) => number] {
  // log: base-10 log and back; logit: log odds and back
  if (scale === "log") return [Math.log10, (v) => 10 ** v];
  if (scale === "logit") return [(v) => Math.log10(v / (1 - v)), (v) => 1 / (1 + 10 ** -v)];
  if (scale === "symlog") {
    // symlog: linear inside the threshold, logarithmic beyond, as matplotlib computes it
    const t = p.linthresh ?? 2,
      base = p.base ?? 10,
      k = (p.linscale ?? 1) / (1 - 1 / base),
      lb = Math.log(base);
    const f = (v: number) => (Math.abs(v) <= t ? v * k : Math.sign(v) * t * (k + Math.log(Math.abs(v) / t) / lb));
    const b = (u: number) => (Math.abs(u) <= t * k ? u / k : Math.sign(u) * t * Math.exp((Math.abs(u) / t - k) * lb));
    return [f, b];
  }
  // anything else: linear
  return [(v) => v, (v) => v];
}
const axis = (v: View, a: "x" | "y") =>
  transformOf(a === "x" ? v.xscale : v.yscale, (a === "x" ? v.xparams : v.yparams) ?? {});
const fwd = (v: View, a: "x" | "y") => axis(v, a)[0];
const back = (v: View, a: "x" | "y") => (u: number) => r4(axis(v, a)[1](u));
/** Can the canvas crop this plot and read its data out? Only on scales it can invert. */
const invertible = (v: View) => SCALES.includes(v.xscale) && SCALES.includes(v.yscale);

/** The plot a crop acts on: the selected Axes, or the only Axes of a selected panel; null otherwise. */
export function cropTarget(m: Model, sel: Item[]): Item | null {
  // exactly one item
  if (sel.length !== 1) return null;
  const it = sel[0];
  // a plot whose scales can be inverted
  if (it.kind === "Axes" && it.view && it.frame) return invertible(it.view) ? it : null;
  // a panel with exactly one such plot stands for it
  if (it.kind !== "group") return null;
  const plots = m.targets.filter(
    (t) => t.kind === "Axes" && t.view && invertible(t.view) && t.frame && it.targets?.includes(t.name),
  );
  return plots.length === 1 ? plots[0] : null;
}

/** The limits shown in the part `r` of the drawn plot `d` (page mm, y down). */
function limitsIn(it: Item, d: Rect, r: Rect): { xlim: Lim; ylim: Lim } {
  const v = it.view!,
    fx = fwd(v, "x"),
    fy = fwd(v, "y"),
    bx = back(v, "x"),
    by = back(v, "y");
  const [x0, x1] = v.xlim.map(fx),
    [y0, y1] = v.ylim.map(fy);
  const atX = (px: number) => bx(x0 + ((px - d.x) / d.w) * (x1 - x0));
  const atY = (py: number) => by(y0 + ((d.y + d.h - py) / d.h) * (y1 - y0)); // y0 at the bottom edge
  return { xlim: [atX(r.x), atX(r.x + r.w)], ylim: [atY(r.y + r.h), atY(r.y)] };
}

/** Crop the plot to `r` (page mm, inside or around its drawn area): its frame becomes `r`, its limits what `r` shows. */
export function cropEdit(it: Item, r: Rect): Edit {
  const { xlim, ylim } = limitsIn(it, it.drawn ?? it.frame!, r);
  const place: Edit = {
    op: "place_axes",
    target: it.name,
    rect_mm: [r.x, r.y, r.w, r.h].map(mm2) as [number, number, number, number],
  };
  return { op: "batch", edits: [place, { op: "set_view", target: it.name, xlim, ylim, typed: null }] }; // a true crop
}

/** Undo a crop: the plot grows back to the script's own limits at the same data scale, and the limits go back. */
export function uncropEdit(it: Item): Edit {
  if (it.view?.typed) return { op: "set_view", target: it.name, xlim: null, ylim: null, typed: null }; // the frame never shrank
  const v = it.view!,
    d = it.drawn ?? it.frame!,
    fx = fwd(v, "x"),
    fy = fwd(v, "y");
  const [x0, x1] = v.xlim.map(fx),
    [y0, y1] = v.ylim.map(fy),
    [ox0, ox1] = v.own_xlim.map(fx),
    [oy0, oy1] = v.own_ylim.map(fy);
  const kx = d.w / (x1 - x0),
    ky = d.h / (y1 - y0); // mm per (transformed) unit; signs follow direction
  // the new frame's edges: the kept part grown by the cut data at the same mm per unit
  const left = d.x - (x0 - ox0) * kx,
    right = d.x + d.w + (ox1 - x1) * kx;
  const top = d.y - (oy1 - y1) * ky,
    bottom = d.y + d.h + (y0 - oy0) * ky;
  // the edges in order (inverted axes swap them); then the frame placed and the limits cleared
  const g = rect(Math.min(left, right), Math.min(top, bottom), Math.abs(right - left), Math.abs(bottom - top));
  const place: Edit = {
    op: "place_axes",
    target: it.name,
    rect_mm: [g.x, g.y, g.w, g.h].map(mm2) as [number, number, number, number],
  };
  return { op: "batch", edits: [place, { op: "set_view", target: it.name, xlim: null, ylim: null }] };
}

/** Limits typed in the inspector for one axis: the plot keeps its frame and shows `lo` to `hi` (data units; a flipped
 *  axis keeps its direction). Both empty gives the script's own back; an empty or bad end keeps the shown one. */
export function limitsEdit(it: Item, axis: "x" | "y", lo: string, hi: string): Edit | null {
  const v = it.view!,
    now = axis === "x" ? v.xlim : v.ylim,
    key = axis === "x" ? "xlim" : "ylim";
  if (lo.trim() === "" && hi.trim() === "") return { op: "set_view", target: it.name, [key]: null } as Edit; // no limits left: the flag goes too
  // the shown limits in their direction, and how a typed end is read
  const flipped = now[0] > now[1];
  /** A typed limit as a number; an empty or unreadable field keeps the value shown. */
  const num = (s: string, keep: number) => {
    const x = Number(s);
    return s.trim() === "" || !Number.isFinite(x) ? keep : x;
  };
  // the typed ends; equal ends are no limits
  let a = num(lo, Math.min(...now)),
    b = num(hi, Math.max(...now));
  if (a === b) return null;
  // in order, then flipped back for a flipped axis
  if (a > b) [a, b] = [b, a];
  const lim: [number, number] = flipped ? [b, a] : [a, b];
  return { op: "set_view", target: it.name, [key]: lim, typed: true } as Edit;
}

/** The data coordinates at page point (x, y) mm inside a plot's drawn frame (log axes and flipped axes too); null
 *  outside it or for a plot without a view. */
export function dataAt(it: Item, x: number, y: number): [number, number] | null {
  // the plot's limits and drawn area; a point outside it has no data value
  const v = it.view,
    d = it.drawn ?? it.frame;
  if (!v || !d || !invertible(v) || x < d.x || x > d.x + d.w || y < d.y || y > d.y + d.h) return null;
  // each axis in its transformed scale, so log axes map linearly
  const fx = fwd(v, "x"),
    fy = fwd(v, "y");
  const [x0, x1] = v.xlim.map(fx),
    [y0, y1] = v.ylim.map(fy);
  // the fraction across the drawn area, mapped back to data (y counts up from the bottom)
  return [back(v, "x")(x0 + ((x - d.x) / d.w) * (x1 - x0)), back(v, "y")(y0 + ((d.y + d.h - y) / d.h) * (y1 - y0))];
}

const short = (v: number) =>
  Math.abs(v) >= 1e4 || (v !== 0 && Math.abs(v) < 1e-3) ? v.toExponential(2) : String(+v.toPrecision(4));

/** The readout for the pointer at (x, y) page mm: the position, and over a plot (the smallest frame there) its data. */
export function readout(m: Model, x: number, y: number): string {
  // the point in mm
  const at = `${x.toFixed(1)}, ${y.toFixed(1)} mm`;
  // the plots under the point, the smallest first
  const plots = m.targets
    .filter((t) => t.kind === "Axes" && !t.hidden && dataAt(t, x, y))
    .sort(
      (a, b) => (a.drawn ?? a.frame)!.w * (a.drawn ?? a.frame)!.h - (b.drawn ?? b.frame)!.w * (b.drawn ?? b.frame)!.h,
    );
  // none: the mm alone; else the smallest plot's data coordinates too
  if (!plots.length) return at;
  const [dx, dy] = dataAt(plots[0], x, y)!;
  return `${at} · ${plots[0].name}: ${short(dx)}, ${short(dy)}`;
}
