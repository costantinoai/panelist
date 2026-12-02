// The layouts of the figure shown, as the host lists them (layouts.py), and the pure rules of the switcher: which
// layout a flip shows, the label, valid names. No DOM here (unit-tested in node).
import type { LayoutsInfo } from "./protocol";

export const layouts = { info: null as LayoutsInfo | null, previous: null as string | null };

const NAME = /^[A-Za-z0-9_-]+$/; // as layouts.py: one word, so file and module names stay plain
export const validName = (s: string): boolean => NAME.test(s);

/** The layout a flip shows: the one shown before this one, else the next in the list (null: there is no other). */
export function flipTarget(info: LayoutsInfo, previous: string | null): string | null {
  // the layout shown before, while it is still there
  if (previous && previous !== info.current && info.layouts.some((l) => l.path === previous)) return previous;
  // else the next one in the list, round to the first
  if (info.layouts.length < 2) return null;
  const i = info.layouts.findIndex((l) => l.path === info.current);
  return info.layouts[(i + 1) % info.layouts.length].path;
}

/** The name shown for the current layout, with a dot when it has unsaved changes. */
export function currentLabel(info: LayoutsInfo): string {
  const cur = info.layouts.find((l) => l.path === info.current);
  return `${cur?.name ?? "layout"}${info.unsaved.includes(info.current) ? " ●" : ""}`;
}
