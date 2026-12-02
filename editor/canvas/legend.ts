// A legend's settings in the inspector (the layout's `legends`) and the set_legend edits the Legend section sends.
// Pure, so they are tested without a page; the edit itself is panelist.edits.set_legend.
import type { Edit } from "./protocol";

export interface LegendSpec {
  ncols?: number;
  frame?: boolean;
  title?: string;
  loc?: string;
}

/** matplotlib's legend corners, in the order the menu lists them. */
export const LEGEND_LOCS = [
  "best",
  "upper right",
  "upper left",
  "lower left",
  "lower right",
  "right",
  "center left",
  "center right",
  "lower center",
  "upper center",
  "center",
];

export const legendEdit = (target: string, change: Record<string, unknown> | null): Edit =>
  ({ op: "set_legend", target, change }) as Edit;

/** Columns typed: a whole number 1-10, or empty (the script's). Null: nothing to send. */
export function columnsChange(text: string): Record<string, unknown> | null {
  if (text.trim() === "") return { ncols: null };
  const n = Number(text);
  return Number.isInteger(n) && n >= 1 && n <= 10 ? { ncols: n } : null;
}

export const frameOf = (s: LegendSpec | undefined): "script" | "on" | "off" =>
  s?.frame === undefined ? "script" : s.frame ? "on" : "off";
