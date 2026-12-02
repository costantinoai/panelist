// A plot axis's ticks in the inspector: what the layout sets (`ticks`), and the set_ticks edits the Ticks section sends.
// Pure functions only, so they are tested without a page; the edit itself is panelist.edits.set_ticks.
import type { Edit, TickSpec } from "./protocol";

export type TickAxis = "x" | "y" | "z";
export type Where = "script" | "max_n" | "step" | "at";
export type Format = "script" | "decimals" | "percent" | "fraction_percent" | "sci" | "thousands";

/** The sides whose tick labels an axis has: x bottom and top, y left and right. */
export const TICK_SIDES: Record<TickAxis, string[]> = { x: ["bottom", "top"], y: ["left", "right"], z: [] }; // z: a 3D plot, no sides

/** How many ticks "At most" starts with when it is first chosen. */
export const DEFAULT_MAX_N = 5;

/** The edit that changes one axis's ticks of a plot (`change` null: back to the script's own). */
export const tickEdit = (
  target: string,
  axis: TickAxis,
  change: Partial<Record<keyof TickSpec, unknown>> | null,
): Edit => ({ op: "set_ticks", target, axis, change }) as Edit;

/** Where the layout puts the ticks: its values, every step, at most N, or the script's own. */
export const whereOf = (s: TickSpec | undefined): Where =>
  s?.at ? "at" : s?.step !== undefined ? "step" : s?.max_n !== undefined ? "max_n" : "script";

/** The number format the layout sets (decimals alone count as "decimals"). */
export const formatOf = (s: TickSpec | undefined): Format =>
  s?.format ?? (s?.decimals !== undefined ? "decimals" : "script");

/** The change for a chosen place: the script's own removes them all; At most starts at DEFAULT_MAX_N. Every and
 *  Values need a number first (null: nothing to send until one is typed). */
export function whereChange(where: Where, s: TickSpec | undefined): Partial<TickSpec> | Record<string, null> | null {
  if (where === "script") return { at: null, step: null, max_n: null } as Record<string, null>;
  if (where === "max_n") return { max_n: s?.max_n ?? DEFAULT_MAX_N };
  return null;
}

/** "0, 0.5, 1" (commas, spaces or semicolons) as numbers, or null when any part is not a number. */
export function parseValues(text: string): number[] | null {
  // split on commas, spaces or semicolons; nothing typed: null
  const parts = text.split(/[\s,;]+/).filter(Boolean);
  if (!parts.length) return null;
  // every part must be a number
  const vs = parts.map(Number);
  return vs.every(Number.isFinite) ? vs : null;
}

/** The change for a chosen format; decimals stay as they are unless the format has none (the script's own). */
export function formatChange(f: Format, s: TickSpec | undefined): Record<string, unknown> {
  if (f === "script") return { format: null, decimals: null };
  if (f === "decimals") return { format: null, decimals: s?.decimals ?? 1 };
  return { format: f };
}

/** Tick labels on one side: the script's own (null), shown or hidden. */
export const sideChange = (side: string, v: "script" | "show" | "hide"): Record<string, unknown> => ({
  labels: { [side]: v === "script" ? null : v === "show" },
});

export const sideOf = (s: TickSpec | undefined, side: string): "script" | "show" | "hide" =>
  s?.labels?.[side] === undefined ? "script" : s.labels[side] ? "show" : "hide";

export const minorOf = (s: TickSpec | undefined): "script" | "on" | "off" =>
  s?.minor === undefined ? "script" : s.minor ? "on" : "off";
