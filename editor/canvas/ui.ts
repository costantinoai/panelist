// Floating UI components: command buttons, toolbar, zoom pill, collapsible cards, toasts, the command
// palette and the shortcuts overlay. All built with DOM APIs and textContent; all buttons are real
// <button>s with aria-labels; everything a button does comes from the command registry.
import {
  allCommands,
  command,
  isEnabled,
  onCommandsChanged,
  run,
  showKeys,
  splitTitle,
  type Command,
} from "./commands";
import { icon, type IconName } from "./icons";

/** A new element with an optional class and text (set as textContent, so names from files are never parsed as HTML). */
export function el<K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text = ""): HTMLElementTagNameMap[K] {
  // the element, with its class and text when given
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  // text is set as plain text, never as HTML
  if (text) e.textContent = text;
  return e;
}

// --- buttons and toolbars ----------------------------------------------------------------------------------------
/** An icon button for a registered command, with a tooltip that shows its shortcut. */
export function commandButton(id: string): HTMLButtonElement {
  // the command, and a plain icon button for it
  const c = command(id);
  const b = el("button", "ib");
  b.type = "button";
  // named for screen readers; its tooltip shows the title and the shortcut
  b.setAttribute("aria-label", c.title);
  b.dataset.tip = c.keys ? `${c.title}  ${showKeys(c)}` : c.title;
  // its icon; a click runs the command
  if (c.icon) b.append(icon(c.icon));
  b.onclick = () => run(id);
  /** Re-read the command's enabled and active state onto the button. */
  const sync = () => {
    b.disabled = !isEnabled(c);
    const on = c.active?.() ?? false;
    // a toggle command shows on or off, and says so to screen readers
    b.classList.toggle("on", on);
    if (c.active) b.setAttribute("aria-pressed", String(on));
  };
  // in sync now, and whenever the commands' state changes (until the button leaves the page)
  sync();
  onCommandsChanged(sync, b);
  return b;
}

/** A floating pill of command buttons; "|" separates groups. */
export function toolbar(ids: string[], cls: string): HTMLDivElement {
  // a floating pill, announced as a toolbar
  const bar = el("div", `float pill ${cls}`);
  bar.setAttribute("role", "toolbar");
  // a separator for "|", else a button per command
  for (const id of ids) bar.append(id === "|" ? el("span", "sep") : commandButton(id));
  return bar;
}

// --- zoom pill ---------------------------------------------------------------------------------------------------
export function zoomPill(label: () => string, presets: Array<[string, () => void]>): HTMLDivElement {
  // the pill, and the value button that opens the presets menu
  const pill = el("div", "float pill zoom");
  const value = el("button", "zoomvalue");
  value.type = "button";
  // named for screen readers as the button that opens a menu
  value.setAttribute("aria-label", "Zoom presets");
  value.setAttribute("aria-haspopup", "menu");
  // the menu, hidden until the value is clicked
  const menu = el("div", "menu");
  menu.setAttribute("role", "menu");
  menu.hidden = true;
  // one menu item per preset; choosing one closes the menu and zooms
  for (const [text, act] of presets) {
    const item = el("button", "menuitem", text);
    // a plain button announced as a menu item
    item.type = "button";
    item.setAttribute("role", "menuitem");
    // a click closes the menu and runs the preset
    item.onclick = () => {
      menu.hidden = true;
      act();
    };
    menu.append(item);
  }
  // the value toggles the menu; a press anywhere else closes it
  value.onclick = () => {
    menu.hidden = !menu.hidden;
  };
  document.addEventListener("pointerdown", (e) => {
    if (!pill.contains(e.target as Node)) menu.hidden = true;
  });
  // zoom out, the value with its menu, zoom in
  pill.append(commandButton("zoomOut"), value, commandButton("zoomIn"), menu);
  // the value shows the current zoom, now and after every change; the canvas can also sync it after a zoom
  const sync = () => {
    value.textContent = label();
  };
  sync();
  // the canvas calls sync after an animated zoom
  onCommandsChanged(sync, pill);
  (pill as HTMLDivElement & { sync: () => void }).sync = sync;
  return pill;
}

// --- floating cards ----------------------------------------------------------------------------------------------
export interface Card {
  root: HTMLElement;
  body: HTMLElement;
  setOpen(open: boolean): void;
  isOpen(): boolean;
}

/** A floating, collapsible panel (Layers, Inspector). */
export function card(title: string, iconName: IconName, cls: string): Card {
  // a floating section, named for screen readers
  const root = el("section", `float card ${cls}`);
  root.setAttribute("aria-label", title);
  // its head is a button: icon, title and a chevron; it starts open
  const head = el("button", "cardhead");
  head.type = "button";
  head.setAttribute("aria-expanded", "true");
  // the chevron turns when folded
  const chev = icon("chevron", 16);
  chev.classList.add("chev");
  head.append(icon(iconName, 16), el("span", "", title), chev);
  // the body holds the card's content
  const body = el("div", "cardbody");
  root.append(head, body);
  let open = true;
  /** Open or fold the card, and tell screen readers which it is. */
  const setOpen = (o: boolean) => {
    open = o;
    // the class folds it; aria-expanded says so
    root.classList.toggle("closed", !o);
    head.setAttribute("aria-expanded", String(o));
  };
  // a click on the head opens or folds it
  head.onclick = () => setOpen(!open);
  return { root, body, setOpen, isOpen: () => open };
}

// --- toasts ------------------------------------------------------------------------------------------------------
const toasts = el("div", "toasts");
toasts.setAttribute("role", "status");
toasts.setAttribute("aria-live", "polite");

/** A short floating message; errors stay until dismissed. */
export function toast(text: string, kind: "info" | "error" = "info"): void {
  // the toast stack is added to the page on first use
  if (!toasts.isConnected) document.body.append(toasts);
  // the message, with a close button
  const t = el("div", `toast ${kind}`);
  t.append(el("span", "", text));
  const close = el("button", "ib small");
  // a plain button named Dismiss, with a cross
  close.type = "button";
  close.setAttribute("aria-label", "Dismiss");
  close.append(icon("close", 14));
  // a click removes the toast
  close.onclick = () => t.remove();
  // newest at the bottom; at most three stay
  t.append(close);
  toasts.append(t);
  while (toasts.children.length > 3) toasts.firstElementChild!.remove();
  // an info toast goes by itself; an error stays until closed
  if (kind === "info") setTimeout(() => t.remove(), 3500);
}

// --- command palette ---------------------------------------------------------------------------------------------
export interface PaletteItem {
  title: string;
  hint?: string;
  icon?: IconName;
  run: () => void;
}

/** Subsequence match with a score that prefers starts of words: "fp" finds "Fit page". */
function score(query: string, text: string): number {
  // the typed letters must appear in order in the text
  const q = query.toLowerCase(),
    t = text.toLowerCase();
  let i = 0,
    s = 0,
    prev = -2;
  // each letter found scores 1, 3 when it follows the previous one, 4 more at the start of a word
  for (let j = 0; j < t.length && i < q.length; j++) {
    if (t[j] === q[i]) {
      s += (j === prev + 1 ? 3 : 1) + (j === 0 || t[j - 1] === " " ? 4 : 0);
      prev = j;
      i++;
    }
  }
  // not all letters found: no match
  return i === q.length ? s : -1;
}

/** Ctrl+K: search commands and anything else the caller lists (panels to jump to, ...). */
export function openPalette(extra: () => PaletteItem[]): void {
  // only one palette at a time
  if (document.querySelector(".palette")) return;
  // the items to search, then the dialog that lists them
  const items = paletteItems(extra);
  const { overlay, input, list } = paletteDialog();
  // which items are listed, and which row Enter runs
  let shown: PaletteItem[] = [],
    active = 0;
  const close = () => overlay.remove();
  /** List the commands that match the typed text, best match first (at most 50), the active row marked. */
  const render = () => {
    // the matches ranked by score; an empty search lists everything
    shown = paletteMatches(items, input.value.trim());
    // the active row stays within the list
    active = Math.min(active, Math.max(0, shown.length - 1));
    list.replaceChildren(...shown.slice(0, 50).map((it, i) => paletteRow(it, i === active, close)));
  };
  // typing starts from the best match again
  input.oninput = () => {
    active = 0;
    render();
  };
  input.onkeydown = (e) => {
    // arrows move the active row, Enter runs it, Escape closes; the canvas never sees these keys
    if (e.key === "ArrowDown") {
      active = Math.min(active + 1, shown.length - 1);
      render();
      e.preventDefault();
    } else if (e.key === "ArrowUp") {
      active = Math.max(active - 1, 0);
      render();
      e.preventDefault();
    } else if (e.key === "Enter" && shown[active]) {
      const it = shown[active];
      close();
      it.run();
    } else if (e.key === "Escape") close();
    // the editor's own keys never see what is typed here
    e.stopPropagation();
  };
  // a click outside the box closes it
  overlay.onpointerdown = (e) => {
    if (e.target === overlay) close();
  };
  // the full list, with the cursor in the search field
  render();
  input.focus();
}

/** What the palette searches: every enabled command (but the palette itself), then the caller's extra items. */
function paletteItems(extra: () => PaletteItem[]): PaletteItem[] {
  // every enabled command (but the palette itself), then the extra items
  const fromCommands = allCommands()
    .filter(isEnabled)
    .filter((c) => c.id !== "palette")
    .map((c: Command): PaletteItem => ({ title: c.title, hint: showKeys(c), icon: c.icon, run: () => run(c.id) }));
  return [...fromCommands, ...extra()];
}

/** The palette's dialog, shown on a dimmed overlay: a search field above an empty list of matches. */
function paletteDialog(): { overlay: HTMLElement; input: HTMLInputElement; list: HTMLElement } {
  // a dimmed overlay with a dialog box in it
  const overlay = el("div", "overlay");
  const box = el("div", "float palette");
  // named for screen readers as the command palette
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-label", "Command palette");
  // the search field and the list of matches
  const input = el("input", "paletteinput");
  input.placeholder = "Type a command or a panel name…";
  input.setAttribute("aria-label", "Search commands");
  // the list is announced as a list of options
  const list = el("div", "palettelist");
  list.setAttribute("role", "listbox");
  box.append(input, list);
  // the box in the overlay, on top of the page
  overlay.append(box);
  document.body.append(overlay);
  return { overlay, input, list };
}

/** The items that match a search, best score first; an empty search lists every item. */
function paletteMatches(items: PaletteItem[], q: string): PaletteItem[] {
  return q
    ? items
        .map((it) => [it, score(q, it.title)] as const)
        .filter(([, s]) => s >= 0)
        .sort((a, b) => b[1] - a[1])
        .map(([it]) => it)
    : items;
}

/** One row of the palette: the item's icon, short name, the rest muted, and its keys; a click closes the palette and
 *  runs the item. */
function paletteRow(it: PaletteItem, on: boolean, close: () => void): HTMLButtonElement {
  // each row: a button with the icon, the short name, the rest muted, and the keys
  const row = el("button", "paletterow" + (on ? " on" : ""));
  row.type = "button";
  row.setAttribute("role", "option");
  // its icon, when the item has one
  if (it.icon) row.append(icon(it.icon, 16));
  // the name, and what follows it muted
  const [name, detail] = splitTitle(it.title),
    t = el("span", "ptitle", name);
  if (detail) t.append(el("span", "pdetail", detail));
  // the full title as the tooltip, then the keys or hint on the right
  row.title = it.title;
  row.append(t, el("kbd", "", it.hint ?? ""));
  // a click closes the palette and runs it
  row.onclick = () => {
    close();
    it.run();
  };
  return row;
}

// --- shortcuts overlay -------------------------------------------------------------------------------------------
/** "?": every command with a key, generated from the registry (plus the pointer gestures). */
export function openShortcuts(gestures: Array<[string, string]>): void {
  // only one at a time
  if (document.querySelector(".shortcuts")) return;
  // a dimmed overlay with a dialog box in it
  const overlay = el("div", "overlay");
  const box = el("div", "float shortcuts");
  box.setAttribute("role", "dialog");
  // named for screen readers, with a heading
  box.setAttribute("aria-label", "Keyboard shortcuts");
  box.append(el("h2", "", "Shortcuts"));
  // every command with keys, then the gestures, as rows of what and which keys
  const grid = el("div", "keys");
  const rows: Array<[string, string]> = [
    ...allCommands()
      .filter((c) => c.keys?.length)
      .map((c): [string, string] => [c.title, showKeys(c)]),
    ...gestures,
  ];
  // one row per shortcut
  for (const [what, key] of rows) grid.append(el("span", "", what), el("kbd", "", key));
  box.append(grid);
  // the box in the overlay, on top of the page
  overlay.append(box);
  document.body.append(overlay);
  // Escape or ? closes it, before the canvas sees the key; so does a click anywhere
  const close = () => {
    overlay.remove();
    window.removeEventListener("keydown", onKey, true);
  };
  /** Escape or ? closes the shortcut list, and the key goes no further. */
  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape" || e.key === "?") {
      e.stopPropagation();
      e.preventDefault();
      close();
    }
  };
  // the key is caught before the canvas's
  window.addEventListener("keydown", onKey, true);
  overlay.onpointerdown = close;
}

// --- context menu ------------------------------------------------------------------------------------------------
/** Entries: a command id, "|" for a separator, or an array of ids shown as one row of icon buttons. */
export type MenuEntry = string | string[];

/** Right-click menu at a screen point; items come from the command registry (title, icon, key, enabled). */
export function contextMenu(x: number, y: number, entries: MenuEntry[]): void {
  // only one menu at a time
  document.querySelector(".ctxmenu")?.remove();
  const menu = el("div", "float ctxmenu");
  menu.setAttribute("role", "menu");
  // the menu closes on a click outside it or on Escape
  const close = () => {
    menu.remove();
    document.removeEventListener("pointerdown", outside, true);
    window.removeEventListener("keydown", esc, true);
  };
  const outside = (e: Event) => {
    if (!menu.contains(e.target as Node)) close();
  };
  /** Escape closes the menu, and goes no further. */
  const esc = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      close();
    }
  };
  // each entry: a separator, a row of icon buttons, or a command
  for (const entry of entries) menu.append(menuEntry(entry, close));
  // shown, then moved so it stays on screen
  document.body.append(menu);
  const r = menu.getBoundingClientRect(); // keep it on screen
  menu.style.left = `${Math.min(x, window.innerWidth - r.width - 8)}px`;
  menu.style.top = `${Math.min(y, window.innerHeight - r.height - 8)}px`;
  // listen for a click outside and for Escape
  document.addEventListener("pointerdown", outside, true);
  window.addEventListener("keydown", esc, true);
}

/** One entry of the right-click menu: a separator, a row of icon buttons, or a command with its icon, short name and
 *  keys (greyed out when it cannot run). Each button closes the menu when used. */
function menuEntry(entry: MenuEntry, close: () => void): HTMLElement {
  // a separator line
  if (entry === "|") return el("div", "menusep");
  if (Array.isArray(entry)) {
    // a row of icon buttons (align)
    // each button runs its command and closes the menu
    const row = el("div", "menurow");
    for (const id of entry) {
      // the command's own button
      const b = commandButton(id);
      b.addEventListener("click", close);
      // added to the row
      row.append(b);
    }
    // the row as one entry of the menu
    return row;
  }
  // a command: icon, short name and keys; greyed out when it cannot run
  const c = command(entry);
  const item = el("button", "menuitem");
  // a plain button announced as a menu item
  item.type = "button";
  item.setAttribute("role", "menuitem");
  // greyed out when it cannot run now
  item.disabled = !isEnabled(c);
  if (c.icon) item.append(icon(c.icon, 16));
  // its full title as the tooltip
  item.title = c.title;
  item.append(el("span", "mtitle", splitTitle(c.title)[0]), el("kbd", "", showKeys(c)));
  // a click closes the menu and runs it
  item.onclick = () => {
    close();
    run(entry);
  };
  return item;
}

// --- arrange-in-grid popover ---------------------------------------------------------------------------------------
export interface GridValues {
  rows: number;
  cols: number;
  gapX: number;
  gapY: number;
  fill: boolean;
}

/**
 * A small floating form for rows, columns and gaps (mm). Every change calls `preview`; Apply calls
 * `apply`, Cancel or Escape calls `cancel`. Placed next to the Inspector.
 */
export function gridPopover(
  init: GridValues,
  preview: (v: GridValues) => void,
  apply: (v: GridValues) => void,
  cancel: () => void,
): void {
  // only one popover at a time
  document.querySelector(".gridpop")?.remove();
  // a floating dialog with a heading
  const box = el("div", "float gridpop");
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-label", "Arrange in grid");
  // the heading: an icon and the title
  box.append(popHead("grid", "Arrange in grid"));
  // the values being edited, starting from those given
  const v = { ...init };
  // rows, columns and the two gaps
  const grid = el("div", "grid");
  /** A number field for one of the dialog's values, previewed as typed. */
  const num = (label: string, key: NumberKey, step: number, unit = "") =>
    gridNumber(v, preview, label, key, step, unit);
  grid.append(num("R", "rows", 1), num("C", "cols", 1), num("↔", "gapX", 0.5, "mm"), num("↕", "gapY", 0.5, "mm"));
  // a tick box for filling the cells, previewed when changed
  const fill = gridFillBox(v, preview);
  // the dialog ends by Apply or Enter (apply the values) or by Cancel or Escape (cancel)
  const done = (ok: boolean) => {
    box.remove();
    window.removeEventListener("keydown", keys, true);
    (ok ? apply : () => cancel())({ ...v });
  };
  // the Apply and Cancel buttons
  box.append(grid, fill, applyButtons(done));
  /** Escape cancels and Enter applies, before the canvas's own keys see them. */
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      done(false);
    } else if (e.key === "Enter") {
      e.stopPropagation();
      e.preventDefault();
      done(true);
    }
  };
  // keys go to the dialog first; show it, preview the first values and put the cursor in the first field
  window.addEventListener("keydown", keys, true);
  document.body.append(box);
  // the first field gets the cursor
  preview({ ...v });
  (box.querySelector("input") as HTMLInputElement).focus();
}

/** The numeric values of the arrange-in-grid dialog. */
type NumberKey = "rows" | "cols" | "gapX" | "gapY";

/** A pop-up's heading: an icon and the title. */
function popHead(name: IconName, title: string): HTMLElement {
  // a heading row: the icon, then the title
  const head = el("div", "pophead");
  head.append(icon(name, 16), el("span", "", title));
  return head;
}

/** A number field for one of the grid dialog's values; each valid value typed is stored in `v` and previewed at once. */
function gridNumber(
  v: GridValues,
  preview: (v: GridValues) => void,
  label: string,
  key: NumberKey,
  step: number,
  unit: string,
): HTMLElement {
  // a labelled number field with the value's step and minimum
  const l = el("label", "field");
  const input = el("input");
  input.type = "number";
  // whole steps for rows and columns, half a mm for gaps
  input.step = String(step);
  input.min = key === "rows" || key === "cols" ? "1" : "0";
  // rows and columns at least 1, gaps at least 0
  input.value = String(v[key]);
  // a value below the field's minimum, or not a number, is ignored until corrected
  input.oninput = () => {
    const n = parseFloat(input.value);
    if (Number.isFinite(n) && n >= Number(input.min)) {
      v[key] = key === "rows" || key === "cols" ? Math.round(n) : n;
      preview({ ...v });
    }
  };
  // the label, the field and its unit
  l.append(el("span", "", label), input, el("span", "unit", unit));
  return l;
}

/** The grid dialog's tick box for resizing axes to fill their cells, stored in `v` and previewed when changed. */
function gridFillBox(v: GridValues, preview: (v: GridValues) => void): HTMLElement {
  // a labelled tick box
  const fill = el("label", "check");
  const cb = el("input");
  cb.type = "checkbox";
  // ticked when the dialog starts with filling
  cb.checked = v.fill;
  cb.onchange = () => {
    v.fill = cb.checked;
    preview({ ...v });
  };
  fill.append(cb, el("span", "", "Resize axes to fill cells"));
  return fill;
}

/** The grid dialog's Cancel and Apply buttons (Cancel first, Apply on the right); each ends the dialog through
 *  `done`, with true for Apply. */
function applyButtons(done: (ok: boolean) => void): HTMLElement {
  // the row that holds both buttons
  const buttons = el("div", "popbuttons");
  // Apply and Cancel end it
  const applyB = el("button", "action", "Apply");
  applyB.type = "button";
  applyB.onclick = () => done(true);
  // Cancel, the same way
  const cancelB = el("button", "ghost", "Cancel");
  cancelB.type = "button";
  cancelB.onclick = () => done(false);
  // Cancel first, Apply on the right
  buttons.append(cancelB, applyB);
  return buttons;
}

/** A change explained before it is made: what will happen, then the choices (the last one is the default, Enter). */
export function explainPopover(
  title: string,
  lines: string[],
  choices: Array<{ label: string; run: () => void }>,
  cancel: () => void,
): void {
  // only one popover at a time
  document.querySelector(".gridpop")?.remove();
  // a floating dialog with a heading and the explanation, one paragraph per line
  const box = el("div", "float gridpop explain");
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-label", title);
  // the heading: an icon and the title
  box.append(popHead("fit", title));
  // one hint paragraph per line
  for (const l of lines) box.append(el("p", "hint tight", l));
  // its buttons; closing removes it and its keys
  /** Remove the popover and stop listening for its keys. */
  const close = () => {
    box.remove();
    window.removeEventListener("keydown", keys, true);
  };
  box.append(choiceButtons(choices, close, cancel));
  /** Escape cancels; Enter runs the last choice, the default. */
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      close();
      cancel();
    } else if (e.key === "Enter" && choices.length) {
      e.stopPropagation();
      e.preventDefault();
      close();
      choices[choices.length - 1].run();
    }
  };
  // keys go to the popover first; then show it
  window.addEventListener("keydown", keys, true);
  document.body.append(box);
}

/** The explain popover's buttons: Cancel first (closes it and cancels), then one button per choice (closes it and
 *  runs that choice); the last, the default, is the strong one. */
function choiceButtons(
  choices: Array<{ label: string; run: () => void }>,
  close: () => void,
  cancel: () => void,
): HTMLElement {
  // the row that holds the buttons
  const buttons = el("div", "popbuttons");
  // Cancel first
  const cancelB = el("button", "ghost", "Cancel");
  cancelB.type = "button";
  // a click closes it and cancels
  cancelB.onclick = () => {
    close();
    cancel();
  };
  buttons.append(cancelB);
  // then one button per choice; the last, the default, is the strong one
  for (const [i, c] of choices.entries()) {
    const b = el("button", i === choices.length - 1 ? "action" : "ghost", c.label);
    b.type = "button";
    // a click closes it and runs that choice
    b.onclick = () => {
      close();
      c.run();
    };
    buttons.append(b);
  }
  return buttons;
}
