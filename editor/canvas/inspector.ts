// The inspector's shared parts: the actions sections call and the small fields they are built from.
import { type Grids } from "./grids";
import type { Edit, Rect } from "./protocol";
import { type Item } from "./state";
import { commandButton, el } from "./ui";
import { prop } from "./widgets";

export interface Actions {
  commit(e: Edit, merge?: boolean): void; // merge: a follow-up that joins the previous undo step
  /** Commit an edit that puts one item's drawn box at `box`, unless its panel's grid cell has no room for that. */
  commitPlaced(it: Item, e: Edit, box: Rect): void;
  select(it: Item | null): void;
  setSelection(items: Item[]): void;
  enter(group: string | null, sel?: Item | null): void;
  /** Go one level into group `g` (double-click, Enter): its plots are made first if it has none yet (levels.ts);
   *  `at` (page mm) selects what lies there at the new level. */
  goInto(g: Item, at?: [number, number] | null): void;
  /** Make a panel's plots again from a fresh proposal, in one undo step. */
  plotsAgain(g: Item): void;
  hover(it: Item | null): void;
  distributeGap(axis: "x" | "y", gap: number): void;
  selectGrid(name: string | null): void;
  /** Commit a change of the layout grids (and `extra` edits) as one edit; items are fitted to their cells.
   *  False when it was refused (no room for a panel) or nothing changed. */
  commitGrids(after: Grids, extra?: Edit[], move?: boolean): boolean;
  /** Consider a new page size: explained and previewed first, nothing is sent until a choice is made. */
  pageTo(w: number, h: number, journal?: { name: string; size: string; maxHeight?: number }): void;
  /** Select the shape or text with this id once the render that adds it arrives. */
  selectWhenDrawn(name: string): void;
  /** Save the shown layout's figure (export.py: a fresh run of the script); overwrite only after the person agreed. */
  exportFigure(overwrite?: boolean): void;
  /** Save the shown layout and write its module (publish.py, as `panelist compile`); the answer comes back as a
   *  message. */
  compileLayout(): void;
  /** Check the shown figure against a preset (preflight.py); the report comes back as a message. */
  checkFigure(preset: string): void;
}

const SCRUB_MM_PER_PX = 0.1; // dragging a field's label changes it by 0.1 mm per pixel (Shift: 1 mm)

/**
 * A labelled number field (mm). Commits on Enter or blur; dragging its label left/right scrubs the
 * value (0.1 mm per pixel, Shift x10) and commits once on release, like design tools' scrubby fields.
 */
export function field(
  label: string,
  value: number,
  commit: ((v: number) => void) | null,
  unit = "mm",
  digits = 2,
): HTMLLabelElement {
  // a number field showing the value to the given decimals
  const l = el("label", "field");
  const input = el("input");
  // steps of 0.1
  input.type = "number";
  input.step = "0.1";
  input.value = value.toFixed(digits);
  // no commit: read-only
  input.disabled = !commit;
  // the label, which can be dragged to scrub the value when the field is editable
  const tag = el("span", commit ? "scrub" : "", label);
  if (commit) {
    // a changed, valid value is sent
    const send = () => {
      const v = parseFloat(input.value);
      if (Number.isFinite(v) && Math.abs(v - value) > 1e-9) commit(v);
    };
    input.onchange = send;
    // dragging the label: the value follows the pointer, ten times faster with Shift, and is sent on release
    tag.onpointerdown = (e) => {
      // no text selection while scrubbing; the pointer stays with the label
      e.preventDefault();
      tag.setPointerCapture(e.pointerId);
      // where the drag began and the value then
      const x0 = e.clientX,
        v0 = parseFloat(input.value);
      tag.onpointermove = (m) => {
        // the value follows the pointer, rounded to 0.01
        const step = m.shiftKey ? SCRUB_MM_PER_PX * 10 : SCRUB_MM_PER_PX;
        input.value = (Math.round((v0 + (m.clientX - x0) * step) * 100) / 100).toFixed(2);
      };
      tag.onpointerup = () => {
        tag.onpointermove = tag.onpointerup = null;
        send();
      };
    };
  }
  // label, field and unit
  l.append(tag, input, el("span", "unit", unit));
  return l;
}

/** A row of buttons for these registered commands. */
export function buttonRow(ids: string[]): HTMLDivElement {
  const r = el("div", "btnrow");
  for (const id of ids) r.append(commandButton(id));
  return r;
}

/** A text box for one of the script's texts: what is typed goes into the layout (`content`), never the script; an
 *  empty box, or Reset, gives the script's own text back. */
export function textBox(label: string, now: string, own: string, set: (text: string | null) => void): HTMLElement {
  // the text as it is now; the script's own text shows as the placeholder
  const wrap = el("div", "textrow");
  // a text area, two lines when the text has a line break
  const area = el("textarea", "textedit");
  // the layout's text, and the script's as the hint
  area.value = now;
  area.rows = now.includes("\n") ? 2 : 1;
  area.placeholder = own || "(empty)";
  area.setAttribute("aria-label", label);
  // a change is sent; typing the script's own text, or nothing, removes the layout's text
  area.onchange = () => {
    if (area.value !== now) set(area.value === own || area.value === "" ? null : area.value);
  };
  area.onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      area.blur();
    }
  }; // Shift+Enter: new line
  wrap.append(area);
  // the layout's text differs from the script's: offer the way back
  if (now !== own) {
    // a small button that sends null, giving the script's text back
    const reset = el("button", "ghost small", "Reset");
    // its tooltip shows the script's text
    reset.type = "button";
    reset.title = `Back to the script's own: ${own || "(empty)"}`;
    reset.onclick = () => set(null);
    wrap.append(reset);
  }
  return prop(label, wrap);
}

/** Degrees, empty for the script's (or the role's) own. */
export function rotationField(
  label: string,
  value: number | undefined,
  commit: (v: number | null) => void,
): HTMLElement {
  const l = el("label", "field"),
    input = el("input");
  // steps of 15 degrees, at most one turn either way; an empty field means the script's own
  input.type = "number";
  input.step = "15";
  input.min = "-360";
  input.max = "360";
  // its value, or empty with 0 as the hint, named for screen readers
  input.value = value !== undefined ? String(value) : "";
  input.placeholder = "0";
  input.setAttribute("aria-label", label);
  // a value outside one turn, or not a number, is sent as empty
  input.onchange = () => {
    const v = Number(input.value);
    commit(input.value.trim() === "" ? null : Number.isFinite(v) && Math.abs(v) <= 360 ? v : null);
  };
  l.append(input, el("span", "unit", "°"));
  return prop("Rotation", l);
}

/** A small plain button that runs `run`: used to give back the script's own value. */
export function resetButton(text: string, run: () => void): HTMLElement {
  // a small plain button that runs the action
  const b = el("button", "ghost small", text);
  b.type = "button";
  // a click runs it
  b.onclick = run;
  return b;
}
