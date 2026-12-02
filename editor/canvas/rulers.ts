// Rulers, ruler guides and the mm grid: pure rules, no DOM. Guides are editor aids (like Photoshop's): they live in
// the canvas state, never in the layout, and items snap to them like to other panels' edges.
import { rect, type View } from "./geometry";
import type { Rect } from "./protocol";

export const RULER_PX = 20; // ruler thickness, screen pixels
const GUIDE_HIT_PX = 4; // how near a guide the pointer must be to drag it

/** A ruler guide: axis "x" is a vertical line at x = at (mm), axis "y" a horizontal line at y = at. */
export interface RulerGuide {
  axis: "x" | "y";
  at: number;
}

const MAJORS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000];

/** Ruler tick spacing (mm) for a zoom (px per mm): numbered ticks at least 50 px apart, minor ones at least 5 px. */
export function rulerSteps(zoom: number): { major: number; minor: number } {
  const major = MAJORS.find((s) => s * zoom >= 50) ?? MAJORS[MAJORS.length - 1];
  const parts = [10, 5, 2, 1].find((n) => (major / n) * zoom >= 5) ?? 1;
  return { major, minor: major / parts };
}

/** The ticks along one ruler: screen position, value in mm (0 at the page's top-left corner), numbered or not.
 *  `origin` is the view offset on that axis (ox or oy), `length` the ruler's length in pixels. */
export function rulerTicks(zoom: number, origin: number, length: number): { px: number; mm: number; major: boolean }[] {
  // the steps at this zoom, and how many minor steps make a major one
  const { major, minor } = rulerSteps(zoom),
    every = Math.round(major / minor);
  // the first and last minor tick on screen
  const first = Math.ceil((0 - origin) / zoom / minor),
    last = Math.floor((length - origin) / zoom / minor);
  const out: { px: number; mm: number; major: boolean }[] = [];
  // each tick's screen position, its mm, and whether it is major
  for (let i = first; i <= last; i++) {
    const mm = Math.round(i * minor * 1000) / 1000; // integer steps: no drift over a long ruler
    out.push({ px: mm * zoom + origin, mm, major: i % every === 0 });
  }
  return out;
}

/** Which ruler a screen point is on: "x" (top ruler: drags out a horizontal guide), "y" (left ruler: a vertical one),
 *  "corner" or null. Named by the guide's axis: the top ruler makes guides at a y, the left one at an x. */
export function rulerAt(sx: number, sy: number): "x" | "y" | "corner" | null {
  // the corner square, the top ruler, the left ruler, or neither
  if (sx < RULER_PX && sy < RULER_PX) return "corner";
  // the top strip is the y ruler (it measures x positions but is dragged down for a y guide)
  if (sy < RULER_PX) return "y";
  if (sx < RULER_PX) return "x";
  return null;
}

/** The index of the guide within GUIDE_HIT_PX of a screen point (the nearest), or -1. */
export function guideAt(guides: RulerGuide[], v: View, sx: number, sy: number): number {
  // the guide nearest the point on screen, within reach; -1 when none
  let best = -1,
    dist: number = GUIDE_HIT_PX;
  guides.forEach((g, i) => {
    // the guide line on screen, and how far the point is from it
    const d = Math.abs(g.axis === "x" ? g.at * v.zoom + v.ox - sx : g.at * v.zoom + v.oy - sy);
    if (d <= dist) {
      best = i;
      dist = d;
    }
  });
  return best;
}

/** Guides as snap targets: lines with no width (or height) across the page. Their other-axis lines are the page's
 *  own edges and centre, which the page already offers, so they add only their own line. */
export const guideRects = (guides: RulerGuide[], page: Rect): Rect[] =>
  guides.map((g) => (g.axis === "x" ? rect(g.at, page.y, 0, page.h) : rect(page.x, g.at, page.w, 0)));

/** Where a dragged guide lands: on the nearest line within `tol` mm (an edge or centre of a panel, the page), else
 *  at the pointer rounded to 0.1 mm. */
export function snapGuide(at: number, lines: number[], tol: number): number {
  let best: number | null = null;
  for (const l of lines)
    if (Math.abs(l - at) <= tol && (best === null || Math.abs(l - at) < Math.abs(best - at))) best = l;
  return best ?? Math.round(at * 10) / 10;
}

/** The mm grid's spacing for a zoom: 1 mm when its lines are at least 4 px apart, else 5 or 10 mm (every 10 mm
 *  drawn stronger); null when even 10 mm lines would be closer than that. */
export function mmGridStep(zoom: number): number | null {
  return [1, 5, 10].find((s) => s * zoom >= 4) ?? null;
}
