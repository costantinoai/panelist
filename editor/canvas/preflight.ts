// The Check section's report: each issue with the item to select for it (a target, a panel that holds it, or a
// shape or text the layout owns). Pure, so it is tested without a page.
import type { Preflight, Preset } from "./protocol";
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

/** How tall a page may be, and whose limit that is. */
export type Depth = { name: string; max: number };

/** The page depth a new page size is held against: of the journal its width was picked from, else of the preset the
 *  layout follows (its id); nothing when that sets none. */
export function depthOf(
  presets: Preset[],
  followed: string | null | undefined,
  journal?: { name: string; maxHeight?: number },
): Depth | undefined {
  const own = presets.find((p) => p.id === followed),
    [name, max] = journal ? [journal.name, journal.maxHeight] : [own?.name, own?.page?.max_height_mm];
  return name && max ? { name, max } : undefined;
}

/** The page-size popover's warning for a page of `height` mm that is taller than that, else nothing. */
export const deep = (depth: Depth | undefined, height: number): string =>
  depth && height > depth.max + 0.05 ? ` That is taller than ${depth.name}'s ${depth.max} mm page depth.` : "";
