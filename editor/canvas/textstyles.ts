// Text styles by role: what the Text panel shows and the set_styles edits it sends. Pure functions only, so
// they are tested without a page. The edit itself is applied by panelist.edits (the only implementation).
import type { Edit, LookChange, Preset, Role, RoleStyles, Style, TextStyles } from "./protocol";

/** The one edit the Text panel sends. */
export type StyleEdit = Extract<Edit, { op: "set_styles" }>;

/** The roles in the order the panel lists them, with the label shown for each. */
export const ROLES: Array<[Role, string]> = [
  ["panel_letter", "Panel letters"],
  ["title", "Titles"],
  ["axis_label", "Axis labels"],
  ["tick_label", "Tick labels"],
  ["legend", "Legends"],
  ["legend_title", "Legend titles"],
  ["annotation", "Annotations"],
];

/** Tick labels are styled through the axis (so ticks made later keep the style): size and font only. */
export const SIZE_AND_FONT_ONLY: ReadonlySet<Role> = new Set(["tick_label"]);

/** The size step of the "all text" buttons, in points. */
export const SIZE_STEP_PT = 0.5;

/** Reach every text when nothing chose otherwise yet (a first style); a chosen reach is kept. */
const reach = (s: TextStyles) => (s.apply_to.length || s.all_text ? {} : { apply_to: "all" as const });

/** Picking a preset: the layout follows it by reference (`preset`, resolved at compile, so a change to the preset
 *  reaches every layout that names it). The layout's own role styles go, so the preset's show, and every text is
 *  reached; the look keys the preset sets are cleared from the layout's figure look, so the preset's apply. One step. */
export function presetEdit(p: Preset): Edit {
  // the preset is followed by reference
  const edits: Edit[] = [{ op: "set_preset", id: p.id } as Edit];
  // its roles replace the layout's own, reaching all text
  if (p.roles) edits.push({ op: "set_styles", roles: {}, replace: true, apply_to: "all" });
  // the look keys it sets are cleared from the figure's own look, so the preset's apply
  if (p.look && Object.keys(p.look).length) {
    edits.push({
      op: "set_look",
      scope: "figure",
      change: Object.fromEntries(Object.keys(p.look).map((k) => [k, null])) as LookChange,
    });
  }
  // one undo step
  return { op: "batch", edits };
}

/** Presets the Text styles menu offers: those with text styles or a look (a journal preset may carry only page widths). */
export const textPresets = (presets: Preset[]): Preset[] => presets.filter((p) => p.roles || p.look);

/** One role changed: the keys in `change` are set, a key set to undefined is removed (the script's own value). */
export function roleEdit(s: TextStyles, role: Role, change: Partial<Style>): StyleEdit {
  // the role's style now; an undefined value removes that key, any other sets it
  const next: Record<string, unknown> = { ...(s.roles[role] ?? {}) };
  // each changed key
  for (const [k, v] of Object.entries(change)) {
    if (v === undefined) delete next[k];
    else next[k] = v;
  }
  // an empty style is removed altogether
  return { op: "set_styles", roles: { [role]: Object.keys(next).length ? (next as Style) : null }, ...reach(s) };
}

/** Every role that has a size grows or shrinks by `delta` points (never below 1 pt); weights and fonts stay. */
export function scaleEdit(s: TextStyles, delta: number): StyleEdit | null {
  // every role with a size grows or shrinks by delta, at least 1 pt, to 0.1 pt
  const roles: RoleStyles = {};
  for (const [role, st] of Object.entries(s.roles) as Array<[Role, Style]>) {
    if (st.size !== undefined) roles[role] = { ...st, size: Math.max(1, Math.round((st.size + delta) * 10) / 10) };
  }
  // no sizes set: nothing to change
  return Object.keys(roles).length ? { op: "set_styles", roles, ...reach(s) } : null;
}

/** One font for every role shown in the panel (undefined: each text keeps the script's font). */
export function fontEdit(s: TextStyles, family: string[] | undefined): StyleEdit {
  // every role gets the family, or loses it; a role left empty is removed
  const roles: Record<string, Style | null> = {};
  for (const [role] of ROLES) {
    // each role, with the family set or removed
    const next: Style = { ...(s.roles[role] ?? {}) };
    if (family) next.family = family;
    else delete next.family;
    roles[role] = Object.keys(next).length ? next : null;
  }
  // one edit for all roles
  return { op: "set_styles", roles, ...reach(s) };
}

/** The font every styled role shares, "" when they differ or none sets one. */
export function sharedFont(s: TextStyles): string[] | "" {
  const fams = Object.values(s.roles).map((st) => st.family);
  const first = fams[0];
  return first && fams.every((f) => JSON.stringify(f) === JSON.stringify(first)) ? first : "";
}

/** Role styles as text with keys in a fixed order, so two equal sets compare equal. */
const canon = (r: RoleStyles) =>
  JSON.stringify(
    Object.keys(r)
      .sort()
      .map((k) => [k, Object.entries(r[k as Role]!).sort()]),
  );

/** The preset the layout's roles equal exactly, if any (the menu shows it as chosen). */
export const matchingPreset = (s: TextStyles, presets: Preset[]): Preset | null =>
  s.preset
    ? (presets.find((p) => p.id === s.preset) ?? null)
    : (textPresets(presets).find((p) => p.roles && canon(p.roles) === canon(s.roles)) ?? null);

/** What the styles reach: every text in the figure, or this many of the named objects that can take a style. */
export const coverage = (s: TextStyles): { all: boolean; styled: number; reachable: number } => ({
  all: !!s.all_text,
  styled: s.reachable.filter((n) => s.apply_to.includes(n)).length,
  reachable: s.reachable.length,
});

/** The inspector's name for a figure text's kind key (runtime _figure_texts): fig:suptitle, fig:sub1:supxlabel, fig:text0. */
export function figureTextLabel(key: string): string {
  // the human names of the figure text kinds; which kind of key this is
  const kinds: Record<string, string> = { suptitle: "Title", supxlabel: "X label", supylabel: "Y label" };
  const sub = /^fig:sub(\d+):(\w+)$/.exec(key),
    top = /^fig:(suptitle|supxlabel|supylabel)$/.exec(key),
    text = /^fig:text(\d+)$/.exec(key);
  // the figure's own title or label, a subfigure's, or another figure text by number
  if (top) return `Figure ${kinds[top[1]].toLowerCase()}`;
  if (sub) return `Subfigure ${Number(sub[1]) + 1} ${kinds[sub[2]]?.toLowerCase() ?? sub[2]}`;
  if (text) return `Figure text ${Number(text[1]) + 1}`;
  // unknown: the key itself
  return key;
}

/** One object's text style over the roles (a Text target, or an Axes' texts of a role): the set_override edit. */
export const overrideEdit = (target: string, role: Role | null, change: Record<string, unknown> | null): Edit =>
  ({ op: "set_override", target, ...(role ? { role } : {}), change }) as Edit;

/** The override the layout has for this target (and role), if any. */
export const overrideOf = <O extends { target: string; role?: string }>(
  ovs: O[],
  target: string,
  role: Role | null,
): O | undefined => ovs.find((o) => o.target === target && (o.role ?? null) === role);
