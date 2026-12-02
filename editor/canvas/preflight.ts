// The Check section's report: each issue with the item to select for it (a target, a panel that holds it, or a
// shape or text the layout owns). Pure, so it is tested without a page.
import type { Preflight } from "./protocol";
import type { Item, Model } from "./state";

export interface Row {
  level: "error" | "warning";
  text: string;
  item: Item | null;
}

/** The check's issues as rows, each with the target or owned item it names (to select it), or none. */
export function preflightRows(m: Model, r: Preflight): Row[] {
  // an issue names its item by name, among the targets and the items the layout owns
  const all = [...m.targets, ...(m.owned ?? [])];
  return r.issues.map((i) => ({
    level: i.level,
    text: i.text,
    item: (i.select && all.find((it) => it.name === i.select)) || null,
  }));
}

/** The presets a figure can be checked against: those with page widths or rules. */
export const checkable = <P extends { page?: unknown; rules?: unknown }>(presets: P[]): P[] =>
  presets.filter((p) => p.page || p.rules);
