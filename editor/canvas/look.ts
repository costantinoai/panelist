// The figure's look in the Look panel: which scope a selection edits, the set_look edits it sends, and the palette
// picker's grouping. Pure functions only, so they are tested without a page. The edit itself is applied by
// panelist.edits (the only implementation); what each scope inherits comes from the render (document.effective_look).
import type { Edit, Look, LookChange, LookSpec, PaletteEntry, ServerLook } from "./protocol";
import type { Item } from "./state";

/** What a selection's look edits: the figure (nothing selected), or the one selected panel or plot; null otherwise. */
export function lookScope(sel: Item[]): string | null {
  if (!sel.length) return "figure";
  return sel.length === 1 && !sel[0].owned && (sel[0].kind === "group" || sel[0].kind === "Axes") ? sel[0].name : null;
}

/** The look a scope sets itself (empty: all of it comes from the figure or its panel). */
export const ownSpec = (look: Look, scope: string): LookSpec =>
  (scope === "figure" ? look.figure : look.panels?.[scope]) ?? {};

/** The one edit each change in the Look panel sends; change null clears the scope. */
export const lookEdit = (scope: string, change: LookChange | null): Edit => ({ op: "set_look", scope, change });

/** A catalogue palette for `n` series (a gradient is sampled for them; a categorical one is used whole), maybe reversed. */
export const paletteChange = (name: string, reversed: boolean, n: number): LookChange => ({
  palette: { name: reversed ? `${name}_r` : name, n: Math.max(1, n) },
});

/** A catalogue colour map for colour-mapped plots, maybe reversed (the backend stores its stops). */
export const colormapChange = (name: string, reversed: boolean): LookChange => ({
  colormap: { name: reversed ? `${name}_r` : name },
});

/** A palette of your own colours. */
export const customChange = (colors: string[]): LookChange => ({ palette: { name: "Custom", colors } });

/** The catalogue grouped by kind, groups and palettes in the catalogue's order. */
export function paletteGroups(entries: PaletteEntry[]): Map<string, PaletteEntry[]> {
  const out = new Map<string, PaletteEntry[]>();
  for (const p of entries) out.set(p.group, [...(out.get(p.group) ?? []), p]);
  return out;
}

/**
 * More colour groups than the scope's palette has colours: they repeat (the compiled figure warns too). For a gradient
 * from the catalogue the same palette can be sampled again for the current count (`resample`, its stored name).
 */
export function repeats(
  sl: ServerLook,
  scope: string,
  catalogue: PaletteEntry[],
): { groups: number; colors: number; resample: string | null } | null {
  // the palette in use and the number of colour groups; enough colours: no warning
  const pal = sl.effective[scope]?.palette,
    groups = sl.series[scope] ?? 0;
  if (!pal || groups <= pal.colors.length) return null;
  // a reversed gradient is found by its base name; a gradient can be sampled again, a fixed palette cannot
  const base = pal.name.endsWith("_r") ? pal.name.slice(0, -2) : pal.name;
  const entry = catalogue.find((p) => p.name === base);
  return { groups, colors: pal.colors.length, resample: entry && !entry.discrete ? pal.name : null };
}

/** A show/hide setting as the panel's three-way choice: as drawn (""), shown or hidden. */
export const showState = (v: boolean | undefined): "" | "show" | "hide" => (v === undefined ? "" : v ? "show" : "hide");

/** A swatch background: the colours side by side as a gradient (one colour: plain). */
export const gradient = (colors: string[]): string =>
  colors.length === 1
    ? colors[0]
    : `linear-gradient(to right, ${colors.map((c, i) => `${c} ${Math.round((i / (colors.length - 1)) * 100)}%`).join(", ")})`;
