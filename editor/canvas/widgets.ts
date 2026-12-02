// Small inspector widgets shared by the panels: an on/off button, colour swatches, a segmented choice, a pt field.
import { el } from "./ui";

/** One inspector row: its label in the label column and its controls beside it, so every row's controls start on
 *  one line. */
export function prop(label: string, ...controls: HTMLElement[]): HTMLDivElement {
  const r = el("div", "prop");
  // the label, with the full text as a tooltip when it is cut short
  const l = el("span", "plabel", label);
  l.title = label;
  // the controls side by side, beside the label
  const c = el("div", "pctl");
  c.append(...controls);
  // the row: label, then controls
  r.append(l, c);
  return r;
}

/** A small heading for one part of a section (X ticks, one line of a plot, one panel of a grid). */
export const subhead = (text: string): HTMLDivElement => el("div", "subhead", text);

/** A small on/off button (bold, italic). */
export function toggle(label: string, tip: string, on: boolean, enabled: boolean, flip: () => void): HTMLButtonElement {
  const b = el("button", "tog" + (on ? " on" : ""), label);
  // a plain button with a tooltip, saying whether it is on
  b.type = "button";
  b.title = tip;
  b.setAttribute("aria-pressed", String(on));
  // greyed out when it cannot be used; a click flips it
  b.disabled = !enabled;
  b.onclick = flip;
  return b;
}

const SWATCHES = ["#000000", "#555555", "#d62728", "#1f77b4", "#2ca02c", "#ff7f0e", "#9467bd", "#ffffff"];

/** A row of colour swatches, an optional "none", and a hex field. */
export function swatches(
  label: string,
  current: string | undefined,
  pick: (c: string) => void,
  withNone: boolean,
): HTMLElement {
  const row = el("div", "swatches");
  row.setAttribute("aria-label", label);
  /** One swatch button for colour `c` (or "none"), marked when it is the current colour. */
  const sw = (c: string, title: string) => {
    const b = el(
      "button",
      "sw" + (c === "none" ? " none" : "") + ((current ?? "none").toLowerCase() === c ? " on" : ""),
    );
    // a plain button with the colour's name as tooltip, filled with the colour
    b.type = "button";
    b.title = `${label}: ${title}`;
    if (c !== "none") b.style.background = c;
    // a click picks the colour
    b.onclick = () => pick(c);
    return b;
  };
  // "none" first when asked for, then the fixed colours
  if (withNone) row.append(sw("none", "none"));
  for (const c of SWATCHES) row.append(sw(c, c));
  // a hex field for any other colour, empty when the colour is none or unset
  const hex = el("input", "swhex");
  hex.placeholder = "#rrggbb";
  // named for screen readers
  hex.value = current && current !== "none" ? current : "";
  hex.setAttribute("aria-label", `${label} (hex)`);
  // only a full #rrggbb is taken
  hex.onchange = () => {
    if (/^#[0-9a-fA-F]{6}$/.test(hex.value)) pick(hex.value.toLowerCase());
  };
  row.append(hex);
  return row;
}

/** A small segmented choice. */
export function segmented(
  label: string,
  options: Array<[string, string]>,
  current: string,
  pick: (v: string) => void,
): HTMLElement {
  // a group of radio buttons, named for screen readers
  const seg = el("div", "segmented");
  seg.setAttribute("role", "radiogroup");
  seg.setAttribute("aria-label", label);
  // one button per option, checked when it is the current one; a click picks it
  for (const [v, text] of options) {
    const b = el("button", "seg" + (current === v ? " on" : ""), text);
    b.type = "button";
    // a plain button announced as a radio
    b.setAttribute("role", "radio");
    b.setAttribute("aria-checked", String(current === v));
    // a click picks the option
    b.onclick = () => pick(v);
    seg.append(b);
  }
  return seg;
}

/** A number field in points; empty means "not set" (the placeholder shows what applies then). Commits on change. */
export function ptField(
  label: string,
  value: number | undefined,
  placeholder: number | undefined,
  commit: (v: number | null) => void,
): HTMLLabelElement {
  // a number field in steps of 0.1 pt, never below 0
  const l = el("label", "field");
  const input = el("input");
  input.type = "number";
  // a decimal step, never negative
  input.step = "0.1";
  input.min = "0";
  // the value, or the script's value greyed as a placeholder
  input.value = value !== undefined ? String(value) : "";
  input.placeholder = placeholder !== undefined ? String(placeholder) : "–";
  input.setAttribute("aria-label", `${label} (pt)`);
  // an empty field sends null (back to the script's); a bad value too
  input.onchange = () => {
    const v = parseFloat(input.value);
    commit(input.value.trim() === "" ? null : Number.isFinite(v) && v >= 0 ? v : null);
  };
  // narrow, with its unit
  l.classList.add("tssize");
  l.append(input, el("span", "unit", "pt"));
  return l;
}

const SPIN_COMMIT_MS = 400; // a burst of steps (clicks, wheel notches) becomes one change: one edit, one render

/**
 * Up and down buttons on every number field under `root`, and the wheel on a focused one: each step is the field's
 * own `step` (Shift: ten steps), kept above its `min`. The value changes at once; the field's change handler runs
 * once the steps pause, so a burst is one edit.
 */
export function spinNumbers(root: HTMLElement): void {
  // every number field in the section, each once; a disabled one gets no buttons
  for (const input of Array.from(root.querySelectorAll<HTMLInputElement>("input[type=number]"))) {
    if (input.dataset.spin || input.disabled) continue;
    // marked, so a later call skips it; its own timer for the delayed change
    input.dataset.spin = "1";
    let timer = 0;
    /** Step the field up or down (ten steps with Shift), never below its minimum, shown to the step's decimals; the
     *  change is sent once the steps pause. */
    const bump = (dir: number, big: boolean) => {
      // the step and minimum from the field; an empty field starts from its placeholder
      const step = parseFloat(input.step) || 1,
        min = input.min === "" ? -Infinity : parseFloat(input.min);
      const cur = parseFloat(input.value || input.placeholder) || 0;
      // the new value, with as many decimals as the step has
      const digits = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
      input.value = Math.max(min, cur + dir * step * (big ? 10 : 1)).toFixed(digits);
      // the change is sent once the steps pause
      window.clearTimeout(timer);
      timer = window.setTimeout(() => input.dispatchEvent(new Event("change")), SPIN_COMMIT_MS);
    };
    // an up and a down button beside the field
    const box = el("span", "spin");
    for (const [dir, text, tip] of [
      [1, "▴", "Up"],
      [-1, "▾", "Down"],
    ] as const) {
      const b = el("button", "spinb", text);
      // not in the tab order; named with the Shift hint
      b.type = "button";
      b.tabIndex = -1;
      b.setAttribute("aria-label", `${tip} (Shift: ×10)`);
      b.onpointerdown = (e) => e.preventDefault(); // keep the focus in the field
      b.onclick = (e) => bump(dir, e.shiftKey);
      box.append(b);
    }
    input.after(box);
    // the wheel steps the value while the field is focused
    input.addEventListener(
      "wheel",
      (e) => {
        if (document.activeElement !== input) return; // scrolling the panel never changes a value
        e.preventDefault();
        bump(e.deltaY < 0 ? 1 : -1, e.shiftKey);
      },
      { passive: false },
    );
  }
}
