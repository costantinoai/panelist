// A plot's lines one by one in the inspector (the layout's `series`) and the set_series edits the Series section sends.
// Pure, so they are tested without a page; the edit itself is panelist.edits.set_series.
import type { Edit } from "./protocol";

export const LINE_STYLES: Array<[string, string]> = [
  ["solid", "Solid"],
  ["dashed", "Dashed"],
  ["dotted", "Dotted"],
  ["dashdot", "Dash-dot"],
];
export const MARKERS: Array<[string, string]> = [
  ["none", "No marker"],
  ["o", "● circle"],
  ["s", "■ square"],
  ["^", "▲ up"],
  ["v", "▼ down"],
  ["D", "◆ diamond"],
  ["x", "× cross"],
  ["+", "+ plus"],
  [".", "· point"],
];

export const seriesEdit = (target: string, key: string, change: Record<string, unknown> | null): Edit =>
  ({ op: "set_series", target, key, change }) as Edit;

/** A typed size in points: a number >= 0, or empty (the script's). Null: nothing to send. */
export function sizeChange(field: "linewidth_pt" | "markersize_pt", text: string): Record<string, unknown> | null {
  if (text.trim() === "") return { [field]: null };
  const v = Number(text);
  return Number.isFinite(v) && v >= 0 ? { [field]: v } : null;
}
