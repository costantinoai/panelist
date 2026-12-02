// The command registry: every editor action is defined once here. The toolbar, keyboard shortcuts,
// the command palette (Ctrl+K) and the shortcuts overlay (?) all read this list, so a button, its
// tooltip, its key and its palette entry can never disagree.
import type { IconName } from "./icons";
import { later } from "./later";
import { state } from "./state";

export interface Command {
  id: string;
  title: string;
  icon?: IconName;
  keys?: string[]; // shown to the user, e.g. "Ctrl+K"; also what handleKey matches
  enabled?: () => boolean;
  active?: () => boolean; // toggles and tools: shown pressed
  anytime?: boolean; // changes no layout (a view, a tool, a panel): runs also while an edit is rendered
  run: () => void;
}

const registry = new Map<string, Command>();
let listeners: Array<{ sync: () => void; owner?: HTMLElement }> = [];

export function register(cmds: Command[]): void {
  for (const c of cmds) registry.set(c.id, c);
}

/** The registered command with this id; an unknown id is a programming error and throws. */
export const command = (id: string): Command => {
  const c = registry.get(id);
  if (!c) throw new Error(`no command ${id}`);
  return c;
};

/** A command's title as a short name and its explanation: "Delete the selection (what ... again)" → the part before
 *  the first ": " or " (" and the rest. Menus show the name and keep the whole title as the tooltip. */
export function splitTitle(title: string): [string, string] {
  const m = /^(.+?)(?:: | \()(.+)$/.exec(title);
  if (!m) return [title, ""];
  return [m[1], m[2].replace(/\)$/, "")];
}

export const allCommands = (): Command[] => [...registry.values()];
export const isEnabled = (c: Command): boolean => c.enabled?.() ?? true;

/** While an edit is being rendered, a command that changes the layout waits for the new picture (later.ts) and is
 *  then checked and computed against it. A command marked `anytime` changes no layout and runs at once. */
const waits = (c: Command): boolean => !c.anytime && state.busy;

/** Run a command now, if it is enabled, and tell the controls that show its state. */
const start = (c: Command): void => {
  if (isEnabled(c)) {
    c.run();
    changed();
  }
};

/** Run a command by id: at once, or after the render in flight when it changes the layout. */
export function run(id: string): void {
  const c = command(id);
  if (waits(c)) later(() => start(c));
  else start(c);
}

/** Buttons re-read enabled/active state when anything changes. */
export const onCommandsChanged = (sync: () => void, owner?: HTMLElement): void => {
  listeners.push({ sync, owner });
};
/** Something a command depends on changed: every live button and menu re-reads its enabled and active state. */
export function changed(): void {
  // Inspector/menu controls are recreated. Detached controls must release their callbacks,
  // otherwise every selection retains old DOM and makes later command updates slower.
  listeners = listeners.filter(({ owner }) => !owner || owner.isConnected);
  for (const { sync } of listeners) sync();
}

/** Whether this is an Apple system: there the command key (Cmd) stands where Ctrl does elsewhere. */
export const isMac = /Mac|iPhone|iPad/.test(navigator.platform);

/** "Ctrl+Shift+Z" style key spec for a keyboard event (Ctrl means Cmd on macOS). */
function specOf(e: KeyboardEvent): string {
  const parts: string[] = [];
  if (isMac ? e.metaKey : e.ctrlKey) parts.push("Ctrl");
  if (e.altKey) parts.push("Alt");
  // Shift counts for named keys and letters ("Ctrl+Shift+Z"); symbols like "?" already include it
  if (e.shiftKey && (e.key.length > 1 || /^[a-z]$/i.test(e.key))) parts.push("Shift");
  // the key itself: Space by name, a letter in upper case; + as =, its unshifted key
  const k = e.key === " " ? "Space" : e.key.length === 1 ? e.key.toUpperCase() : e.key;
  parts.push(k === "+" ? "=" : k);
  return parts.join("+");
}

/** Run the command bound to this key; returns true when one ran (the caller then prevents the default). */
export function handleKey(e: KeyboardEvent): boolean {
  const spec = specOf(e).toUpperCase();
  const bound = [...registry.values()].filter((c) => c.keys?.some((k) => k.toUpperCase() === spec));
  /** Run the first enabled command on this key; true when one ran. */
  const fire = (): boolean => {
    // the first one that can run now
    const c = bound.find(isEnabled);
    if (c) start(c);
    return !!c;
  };
  // a key of a command that changes the layout, pressed while an edit is rendered: it waits for the new picture
  // (which of the commands on that key is enabled is decided then)
  if (bound.some(waits) && !bound.some((c) => c.anytime && isEnabled(c))) {
    later(fire);
    return true;
  }
  return fire();
}

/** Keys as shown in the UI (Cmd on macOS). */
export const showKeys = (c: Command): string => (c.keys?.[0] ?? "").replace("Ctrl", isMac ? "⌘" : "Ctrl");
