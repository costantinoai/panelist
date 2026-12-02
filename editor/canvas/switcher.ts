// The layout switcher: the layouts of this figure (each its own file, layouts.py), the one shown, a new one from it,
// and a key to flip between the last two, so two layouts can be compared in place. The host does the switching: the
// standalone window re-renders the same figure, VS Code opens the other file.
import { currentLabel, flipTarget, layouts, validName } from "./layoutlist";
import type { ToHost } from "./protocol";
import { el } from "./ui";

export { flipTarget, layouts } from "./layoutlist";

/** The switcher button (in the brand pill) and its menu; `sync()` after the host sends the list. */
export function switcher(post: (m: ToHost) => void): HTMLButtonElement & { sync(): void } {
  // a plain button with a tooltip, hidden until the host sends the list
  const b = el("button", "layoutpill") as HTMLButtonElement & { sync(): void };
  b.type = "button";
  // the tooltip lists what the menu offers
  b.title = "Layouts of this figure: switch, compare (Ctrl+Shift+L flips), or make a new one";
  b.hidden = true;
  /** Open another layout of this figure, remembering the current one for the flip. */
  const go = (path: string) => {
    // the one already open: nothing to do
    if (!layouts.info || path === layouts.info.current) return;
    // remember the open one, for the flip, and ask the host to switch
    layouts.previous = layouts.info.current;
    post({ type: "switchLayout", path });
  };
  // a click opens the menu
  b.onclick = () => menu(b, go, post);
  // shown only once the host has sent the list; its label names the open layout
  b.sync = () => {
    const info = layouts.info;
    // no list: hidden
    b.hidden = !info;
    if (!info) return;
    // the host may say which layout was open before
    if (info.previous) layouts.previous = info.previous;
    // the open layout's name and a caret
    b.replaceChildren(el("span", "", currentLabel(info)), el("span", "caret", "▾"));
  };
  return b;
}

/** Flip to the other layout of the last two (the command behind Ctrl+Shift+L). */
export function flip(post: (m: ToHost) => void): void {
  // the layout to flip to; none: nothing to do
  const info = layouts.info,
    to = info && flipTarget(info, layouts.previous);
  if (!info || !to) return;
  // remember the open one, so flipping again comes back
  layouts.previous = info.current;
  post({ type: "switchLayout", path: to });
}

/** The switcher's menu under its button: every layout (the open one ticked, unsaved ones marked), the flip to the
 *  last one, and a form that makes a new layout from this one under a name. Closes on a choice, Escape or a click
 *  outside. */
function menu(anchor: HTMLElement, go: (path: string) => void, post: (m: ToHost) => void): void {
  // only one menu at a time
  document.querySelector(".layoutmenu")?.remove();
  // a floating menu, announced as one
  const info = layouts.info!;
  const box = el("div", "float ctxmenu layoutmenu");
  box.setAttribute("role", "menu");
  // closing removes the menu and its two handlers: a press outside it and Escape both close it
  const close = () => {
    box.remove();
    document.removeEventListener("pointerdown", outside, true);
    window.removeEventListener("keydown", keys, true);
  };
  const outside = (e: Event) => {
    if (!box.contains(e.target as Node) && e.target !== anchor) close();
  };
  /** Escape closes the menu, and goes no further. */
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      close();
    }
  };
  /** One menu entry, with a hint on its right; choosing it closes the menu first. */
  const item = (label: string, hint: string, run: () => void, on = false) =>
    box.append(menuItem(label, hint, close, run, on));
  // the layouts, then the flip when there is a layout to flip to
  for (const l of info.layouts) {
    // each layout, ticked when open, marked unsaved when it has unsaved changes
    item(
      `${l.path === info.current ? "✓ " : ""}${l.name}`,
      info.unsaved.includes(l.path) ? "unsaved" : "",
      () => go(l.path),
      l.path === info.current,
    );
  }
  // a separator, then the flip
  box.append(el("div", "menusep"));
  const to = flipTarget(info, layouts.previous);
  if (to) item(`Flip to ${info.layouts.find((l) => l.path === to)?.name}`, "Ctrl+Shift+L", () => go(to));
  // a new layout: a copy of this one as it is now, under a name; then it is the one shown
  box.append(...newLayoutForm(info, close, post));
  // placed just under the switcher button
  document.body.append(box);
  // left-aligned with the button, 6 px below it
  const r = anchor.getBoundingClientRect();
  box.style.left = `${r.left}px`;
  box.style.top = `${r.bottom + 6}px`;
  // a click outside or Escape closes it
  document.addEventListener("pointerdown", outside, true);
  window.addEventListener("keydown", keys, true);
}

/** One entry of the switcher's menu, with a hint on its right; choosing it closes the menu first, then runs it. */
function menuItem(label: string, hint: string, close: () => void, run: () => void, on: boolean): HTMLButtonElement {
  // a plain button announced as a menu item; the open layout is marked on
  const i = el("button", "menuitem" + (on ? " on" : ""));
  i.type = "button";
  i.setAttribute("role", "menuitem");
  // the label on the left, the hint on the right
  i.append(el("span", "mtitle", label), el("kbd", "", hint));
  // a click closes the menu and runs it
  i.onclick = () => {
    close();
    run();
  };
  return i;
}

/** The switcher menu's form for a new layout: a name field and a button (Enter does the same) that ask the host for a
 *  copy of this layout under that name, and a hint below; a name that is not one word is refused in the hint. */
function newLayoutForm(
  info: NonNullable<typeof layouts.info>,
  close: () => void,
  post: (m: ToHost) => void,
): [HTMLElement, HTMLElement] {
  // a name field
  const form = el("div", "newlayout");
  const input = el("input");
  // an example name as hint, named for screen readers
  input.placeholder = "name, e.g. compact";
  input.setAttribute("aria-label", "New layout name");
  // the button that makes it, and a hint below
  const make = el("button", "action", "New layout");
  make.type = "button";
  const hint = el("div", "hint tight", "A copy of this layout as it is now, saved as a new file next to it.");
  /** Ask the host for a new layout under the typed name; a name that is not one word is refused with a hint. */
  const create = () => {
    // the name must be one word
    const name = input.value.trim();
    if (!validName(name)) {
      hint.textContent = "One word: letters, digits, _ or -.";
      hint.classList.add("warn");
      return;
    }
    // close, remember the open one, and ask the host for the new file
    close();
    layouts.previous = info.current;
    post({ type: "newLayout", name });
  };
  // the button and Enter both make it
  make.onclick = create;
  input.onkeydown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      create();
    }
  };
  // the field and button, then the hint
  form.append(input, make);
  return [form, hint];
}
