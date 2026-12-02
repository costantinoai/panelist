// Levels: panel > plot > element. A panel is entered one level at a time; its plot level is made of nested groups,
// made from the server's proposal (plots.py) the first time the panel is entered and then saved, so they never drift.
// Everything here is pure: the edits that make, redo, switch off or change the plot level, and the path for the
// breadcrumb.
import type { Edit } from "./protocol";
import { groupNamed, type Item, type Model } from "./state";

/** The groups directly inside `g` (its plots, once made). */
export const childGroups = (m: Model, g: string): Item[] => m.groups.filter((x) => x.group === g);

/** What a panel's plot level is: "none" (fewer than two plots, or groups inside it made by hand), "pending" (two or
 *  more plots proposed, made when the panel is first entered), "made" (it holds groups) or "off" (switched off). */
export function plotLevel(m: Model, g: Item): "none" | "pending" | "made" | "off" {
  if (g.plots === false) return "off";
  if (childGroups(m, g.name).length) return "made";
  return g.plots && g.plots.length >= 2 ? "pending" : "none";
}

/** Names for `n` new plots of panel `g`: g.plot1, g.plot2, ... skipping names already used. */
export function plotNames(m: Model, g: string, n: number): string[] {
  // names already taken
  const used = new Set([...m.groups.map((x) => x.name), ...m.targets.map((x) => x.name)]);
  const out: string[] = [];
  // the first n free names <group>.plot1, .plot2, ...
  for (let k = 1; out.length < n; k++) if (!used.has(`${g}.plot${k}`)) out.push(`${g}.plot${k}`);
  return out;
}

/** The edit that makes panel `g`'s proposed plots (one group each, one undo step), or null when there is none. */
export function makePlotsEdit(m: Model, g: Item): Edit | null {
  if (plotLevel(m, g) !== "pending" || !g.plots) return null;
  const names = plotNames(m, g.name, g.plots.length);
  return { op: "batch", edits: g.plots.map((items, i) => ({ op: "group", items, name: names[i] })) };
}

/** Switch the plot level off: its groups are dissolved, nothing moves, and the panel is not grouped again. */
export const plotsOffEdit = (g: Item): Edit => ({ op: "plot_level", group: g.name, on: false });

/** Group again automatically, step one: the groups inside go and the mark is cleared; the render that follows
 *  carries a fresh proposal, which `makePlotsEdit` turns into plots (sent as part of the same undo step). */
export function plotsAgainEdit(m: Model, g: Item): Edit {
  return {
    op: "batch",
    edits: [
      ...childGroups(m, g.name).map((c): Edit => ({ op: "ungroup", group: c.name })),
      { op: "plot_level", group: g.name, on: true },
    ],
  };
}

/** Where an element can go without leaving its panel: into a plot of the group it is in, or, from a plot, back to
 *  the group around it or into a sibling plot. Groups are never moved this way (only elements). */
export function moveTargets(m: Model, it: Item): Item[] {
  // an element in a group; groups themselves and top-level items cannot move this way
  const g = groupNamed(m, it.group);
  if (!g || it.kind === "group") return [];
  // its group's sibling plots, or, in a panel without plots, the panel above and its plots
  const up = groupNamed(m, g.group);
  const out = [
    ...childGroups(m, g.name),
    ...(up && !childGroups(m, g.name).length ? [up, ...childGroups(m, up.name)] : []),
  ];
  // never its own group
  return out.filter((x) => x.name !== g.name);
}

/** Put an element into another plot or back to its panel (nothing moves on the page). */
export const moveToEdit = (it: Item, to: Item): Edit => ({ op: "move_to", item: it.name, group: to.name });

/** The breadcrumb: the groups from the top level down to the entered one. */
export function levelPath(m: Model, entered: string | null): Item[] {
  const out: Item[] = [];
  for (let g = groupNamed(m, entered); g && !out.includes(g); g = groupNamed(m, g.group)) out.unshift(g);
  return out;
}
