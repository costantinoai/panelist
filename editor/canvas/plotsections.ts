// The inspector's sections for one plot: its lines (Series), text colours, legend and ticks.
import { type Actions, resetButton, rotationField } from "./inspector";
import { columnsChange, frameOf, LEGEND_LOCS, legendEdit, type LegendSpec } from "./legend";
import { renderInspector } from "./panels";
import { LINE_STYLES, MARKERS, seriesEdit, sizeChange } from "./series";
import type { TickSpec } from "./protocol";
import { state, type Item } from "./state";
import { overrideEdit, overrideOf } from "./textstyles";
import {
  DEFAULT_MAX_N,
  formatChange,
  formatOf,
  minorOf,
  parseValues,
  sideChange,
  sideOf,
  TICK_SIDES,
  tickEdit,
  type Format,
  type TickAxis,
  type Where,
  whereChange,
  whereOf,
} from "./ticks";
import { el } from "./ui";
import { prop, segmented, subhead, swatches } from "./widgets";

/** One line of a plot as drawn (its key, colour, style, marker and sizes). */
type DrawnLine = NonNullable<Item["series"]>[number];

/** How a section sends a change: the change, or null to drop what the layout sets there. */
type Send = (c: Record<string, unknown> | null) => void;

/** A plot's lines one by one: colour, style, width, marker and its size (the layout's `series`; the drawn value shows). */
export function seriesSection(root: HTMLElement, a: Actions, plot: Item): void {
  root.append(el("h3", "", "Series"));
  // one block per line in the plot: its colour, style, marker, width and marker size
  for (const line of plot.series!) root.append(seriesBlock(a, plot, line));
}

/** One line's block in the Series section: its colour, line style and width, marker and size, and a reset when the
 *  layout sets anything on it. */
function seriesBlock(a: Actions, plot: Item, line: DrawnLine): HTMLElement {
  // what the layout sets on this line, and how a change is sent
  const own = state.series[plot.name]?.[line.key],
    send: Send = (c) => a.commit(seriesEdit(plot.name, line.key, c));
  // the line's key as the block's heading, then its colour
  const block = el("div", "subblock");
  block.append(subhead(line.key));
  block.append(
    prop(
      "Colour",
      swatches(`${line.key} colour`, own?.color ?? line.color, (c) => send({ color: c }), false),
    ),
  );
  // a menu of line styles, the current one selected
  const style = el("select", "select");
  style.setAttribute("aria-label", `${line.key} line style`);
  // one option per style; a choice is sent
  for (const [v, t] of LINE_STYLES) style.append(new Option(t, v, false, (own?.linestyle ?? line.linestyle) === v));
  style.onchange = () => send({ linestyle: style.value });
  // a menu of markers, the current one selected
  const marker = el("select", "select");
  marker.setAttribute("aria-label", `${line.key} marker`);
  // one option per marker; a choice is sent
  for (const [v, t] of MARKERS) marker.append(new Option(t, v, false, (own?.marker ?? line.marker) === v));
  marker.onchange = () => send({ marker: marker.value });
  // width and marker size in pt, each empty when drawn as the script draws it
  const size = seriesSizeFields(line, own, send);
  // line style and width on one row, marker and its size on the next
  block.append(prop("Line", style, size.linewidth_pt), prop("Marker", marker, size.markersize_pt));
  // a line the layout sets anything on can be reset
  if (own)
    block.append(
      prop(
        "",
        resetButton("Reset this line", () => send(null)),
      ),
    );
  return block;
}

/** A line's width and marker size fields in pt: each shows what the layout sets, else is empty with the drawn value
 *  as its hint, and sends a valid size. */
function seriesSizeFields(
  line: DrawnLine,
  own: (typeof state.series)[string][string] | undefined,
  send: Send,
): Record<"linewidth_pt" | "markersize_pt", HTMLElement> {
  // the two fields, by the setting each sends
  const size = {} as Record<"linewidth_pt" | "markersize_pt", HTMLElement>;
  // one field per size, labelled for screen readers by what it sets
  for (const [field, label, now] of [
    ["linewidth_pt", "Width", line.linewidth],
    ["markersize_pt", "Marker", line.markersize],
  ] as const) {
    // a narrow number field in quarter points, the drawn value as placeholder
    const l = el("label", "field narrow"),
      input = el("input");
    input.type = "number";
    input.min = "0";
    input.step = "0.25";
    // what the layout sets, else empty with the drawn value as the hint
    input.value = own?.[field] !== undefined ? String(own[field]) : "";
    input.placeholder = String(now);
    input.setAttribute("aria-label", `${line.key} ${label.toLowerCase()} (pt)`);
    // a valid size is sent
    input.onchange = () => {
      const c = sizeChange(field, input.value);
      if (c) send(c);
    };
    l.append(input, el("span", "unit", "pt"));
    size[field] = l;
  }
  return size;
}

/** A plot's text colours by role (its title, axis labels, tick labels, notes), as overrides of that plot. */
export function textColoursSection(root: HTMLElement, a: Actions, target: string): void {
  root.append(el("h3", "", "Text colours"));
  // one swatch row per text role, each set as an override on this plot
  for (const [role, label] of [
    ["title", "Title"],
    ["axis_label", "Axis labels"],
    ["tick_label", "Tick labels"],
    ["annotation", "Notes"],
  ] as const) {
    const o = overrideOf(state.overrides, target, role);
    const sw = swatches(`${label} colour`, o?.color, (c) => a.commit(overrideEdit(target, role, { color: c })), false);
    // a colour set here gets a reset
    if (o?.color) sw.append(resetButton("Reset", () => a.commit(overrideEdit(target, role, { color: null }))));
    root.append(prop(label, sw));
  }
}

/** A legend's columns, frame, title and corner (the layout's `legends`; empty or Script: the plotting code's). */
export function legendSection(root: HTMLElement, a: Actions, target: string): void {
  // the legend's settings, and how a change is sent
  const s = state.legends[target],
    send = (c: Record<string, unknown> | null) => a.commit(legendEdit(target, c));
  root.append(el("h3", "", "Legend"));
  // the column count, empty for the script's
  root.append(prop("Columns", legendColumnsField(s, send)));
  // the frame: the script's, on or off
  root.append(
    prop(
      "Frame",
      segmented(
        "Legend frame",
        [
          ["script", "Script"],
          ["on", "On"],
          ["off", "Off"],
        ],
        frameOf(s),
        (v) => send({ frame: v === "script" ? null : v === "on" }),
      ),
    ),
  );
  // the title, empty for the script's
  const title = el("input", "tickvalue");
  title.value = s?.title ?? "";
  // "The script's" shows when empty; a change is sent, empty meaning the script's
  title.placeholder = "The script's";
  title.setAttribute("aria-label", "Legend title");
  title.onchange = () => send({ title: title.value === "" ? null : title.value });
  // the corner, or the script's
  const loc = el("select", "select");
  loc.setAttribute("aria-label", "Legend corner");
  // the script's corner first, then each corner; a choice is sent
  loc.append(new Option("The script's", "", false, !s?.loc));
  for (const l of LEGEND_LOCS) loc.append(new Option(l, l, false, s?.loc === l));
  loc.onchange = () => send({ loc: loc.value === "" ? null : loc.value });
  // title and corner rows; a legend the layout sets anything on gets a reset
  root.append(prop("Title", title), prop("Corner", loc));
  if (s) {
    // a small button that drops every legend setting
    const reset = el("button", "ghost small", "Reset legend");
    reset.type = "button";
    reset.onclick = () => send(null);
    root.append(prop("", reset));
  }
}

/** The legend's column count field: what the layout sets, else empty for the script's; a valid count is sent. */
function legendColumnsField(s: LegendSpec | undefined, send: Send): HTMLElement {
  // a narrow whole-number field from 1 to 10
  const cols = el("label", "field narrow"),
    colsIn = el("input");
  colsIn.type = "number";
  colsIn.min = "1";
  colsIn.max = "10";
  colsIn.step = "1";
  // what the layout sets, else empty, named for screen readers
  colsIn.value = s?.ncols !== undefined ? String(s.ncols) : "";
  colsIn.placeholder = "script";
  colsIn.setAttribute("aria-label", "Legend columns");
  // a valid count is sent
  colsIn.onchange = () => {
    const c = columnsChange(colsIn.value);
    if (c) send(c);
  };
  cols.append(colsIn);
  return cols;
}

/** Every or Values chosen but not typed yet (per plot axis), so the field shows before anything is sent. */
export const pendingWhere = new Map<string, Where>();

/** One plot axis in the Ticks section: what the layout sets on it, its pending key, how a change is sent, where its
 *  ticks go (a choice not typed yet counts) and the block its rows go into. */
interface TickAxisRows {
  root: HTMLElement;
  a: Actions;
  axis: TickAxis;
  s: TickSpec | undefined;
  key: string;
  send: Send;
  where: Where;
  block: HTMLElement;
}

/** A plot's ticks, X and Y: where they go, the number format, tick labels per side and minor ticks (the layout's
 *  `ticks`; "Script" everywhere is the plotting code's own). */
export function ticksSection(root: HTMLElement, a: Actions, target: string, threeD = false): void {
  root.append(el("h3", "", "Ticks"));
  // one block per axis
  for (const axis of (threeD ? ["x", "y", "z"] : ["x", "y"]) as TickAxis[]) {
    // what the layout sets on this axis, how a change is sent, and where the ticks go (a choice not typed yet counts)
    const s = state.ticks[target]?.[axis],
      key = `${target}.${axis}`;
    const send = (change: Record<string, unknown> | null) => a.commit(tickEdit(target, axis, change));
    const where = pendingWhere.get(key) ?? whereOf(s);
    // the axis's heading, then its rows in order: where, scale, format, labels, rotation, minor ticks, reset
    const block = el("div", "subblock");
    block.append(subhead(`${axis.toUpperCase()} axis`));
    const t: TickAxisRows = { root, a, axis, s, key, send, where, block };
    tickWhereRows(t);
    tickScaleRow(t);
    tickFormatRows(t);
    tickLabelRows(t);
    tickResetRow(t);
    root.append(block);
  }
}

/** Where an axis's ticks go (Script, At most, Every or Values), with a field for the count, step or values when
 *  one is chosen. */
function tickWhereRows(t: TickAxisRows): void {
  const { root, a, axis, s, key, send, where, block } = t;
  // Script, At most, Every or Values
  const whereRow = prop(
    "Ticks",
    segmented(
      `${axis} ticks where`,
      [
        ["script", "Script"],
        ["max_n", "At most"],
        ["step", "Every"],
        ["at", "Values"],
      ],
      where,
      (v) => {
        // a choice that needs a value waits for it; else it is sent
        const c = whereChange(v as Where, s);
        if (c) {
          pendingWhere.delete(key);
          send(c);
        } else {
          pendingWhere.set(key, v as Where);
          renderInspector((root.closest(".cardbody") as HTMLElement) ?? root, a);
        }
      },
    ),
  );
  block.append(whereRow);
  // Every, Values or At most: a field for the step, the values or the count
  if (where !== "script") whereRow.querySelector(".pctl")!.append(tickWhereField(t));
}

/** The field for an axis's tick step, values or count: what is set now, or an example as the hint; only a valid
 *  value is sent. */
function tickWhereField(t: TickAxisRows): HTMLInputElement {
  const { axis, s, key, send, where } = t;
  const input = el("input", "tickvalue");
  input.setAttribute(
    "aria-label",
    `${axis} ticks ${where === "at" ? "values" : where === "step" ? "step" : "at most"}`,
  );
  // the value set now, or an example as the hint
  input.value = where === "at" ? (s?.at ?? []).join(", ") : String((where === "step" ? s?.step : s?.max_n) ?? "");
  input.placeholder = where === "at" ? "0, 0.5, 1" : where === "step" ? "0.5" : String(DEFAULT_MAX_N);
  // only a valid value is sent; a sent one is no longer pending
  input.onchange = () => {
    if (where === "at") {
      const vs = parseValues(input.value);
      if (vs) {
        pendingWhere.delete(key);
        send({ at: vs });
      }
      return;
    }
    // a step must be positive; at most N between 2 and 50
    const v = Number(input.value);
    if (where === "step" && v > 0) {
      pendingWhere.delete(key);
      send({ step: v });
    }
    if (where === "max_n" && Number.isInteger(v) && v >= 2 && v <= 50) send({ max_n: v });
  };
  return input;
}

/** An axis's scale menu, or the script's; a choice is sent. */
function tickScaleRow(t: TickAxisRows): void {
  const { axis, s, send, block } = t;
  // the axis's scale, or the script's
  const scale = el("select", "select");
  scale.setAttribute("aria-label", `${axis} scale`);
  // one option per scale, the current one selected
  for (const [v, tx] of [
    ["", "Script's scale"],
    ["linear", "Linear"],
    ["log", "Log"],
    ["symlog", "Symmetric log"],
    ["logit", "Logit"],
  ]) {
    scale.append(new Option(tx, v, false, (s?.scale ?? "") === v));
  }
  // a choice is sent; the empty one gives the script's back
  scale.onchange = () => send({ scale: scale.value === "" ? null : scale.value });
  block.append(prop("Scale", scale));
}

/** An axis's number format menu, and a decimals field for a format that has decimals. */
function tickFormatRows(t: TickAxisRows): void {
  const { axis, s, send, block } = t;
  // the number format
  const fmt = el("select", "select");
  fmt.setAttribute("aria-label", `${axis} tick format`);
  // one option per format, the current one selected
  for (const [v, tx] of [
    ["script", "Script's format"],
    ["decimals", "Decimals"],
    ["percent", "Percent (25 → 25%)"],
    ["fraction_percent", "Percent of 1 (0.25 → 25%)"],
    ["sci", "Scientific"],
    ["thousands", "Thousands 1,000"],
  ] as Array<[Format, string]>) {
    fmt.append(new Option(tx, v, false, formatOf(s) === v));
  }
  // a choice is sent as the matching change
  fmt.onchange = () => send(formatChange(fmt.value as Format, s));
  block.append(prop("Format", fmt));
  // a format with decimals gets a decimals field, empty for the script's
  if (formatOf(s) !== "script" && formatOf(s) !== "sci") {
    const dec = el("input");
    dec.type = "number";
    dec.min = "0";
    dec.max = "6";
    dec.step = "1";
    // the decimals set now, or a hint, named for screen readers
    dec.value = s?.decimals !== undefined ? String(s.decimals) : "";
    dec.placeholder = "decimals";
    dec.setAttribute("aria-label", `${axis} tick decimals`);
    dec.onchange = () => {
      const v = Number(dec.value);
      send({ decimals: dec.value === "" ? null : Number.isInteger(v) && v >= 0 && v <= 6 ? v : null });
    };
    const wrap = el("label", "field"); // keeps the field's up/down buttons beside it
    wrap.append(dec);
    block.append(prop("Decimals", wrap));
  }
}

/** An axis's tick labels per side (the script's, shown or hidden), their rotation, and minor ticks. */
function tickLabelRows(t: TickAxisRows): void {
  const { axis, s, send, block } = t;
  // each side's labels: the script's, shown or hidden
  for (const side of TICK_SIDES[axis]) {
    block.append(
      prop(
        `Labels ${side}`,
        segmented(
          `${axis} tick labels ${side}`,
          [
            ["script", "Script"],
            ["show", "Show"],
            ["hide", "Hide"],
          ],
          sideOf(s, side),
          (v) => send(sideChange(side, v as "script" | "show" | "hide")),
        ),
      ),
    );
  }
  // the tick labels' rotation, and minor ticks
  block.append(rotationField(`${axis} tick label rotation`, s?.rotation, (v) => send({ rotation: v })));
  block.append(
    prop(
      "Minor ticks",
      segmented(
        `${axis} minor ticks`,
        [
          ["script", "Script"],
          ["on", "On"],
          ["off", "Off"],
        ],
        minorOf(s),
        (v) => send({ minor: v === "script" ? null : v === "on" }),
      ),
    ),
  );
}

/** A reset for an axis the layout sets anything on; it also forgets a pending choice. */
function tickResetRow(t: TickAxisRows): void {
  const { axis, s, key, send, block } = t;
  // an axis the layout sets nothing on has nothing to reset
  if (!s) return;
  // a small button that drops the axis's settings
  const reset = el("button", "ghost small", `Reset ${axis.toUpperCase()} ticks`);
  reset.type = "button";
  reset.onclick = () => {
    pendingWhere.delete(key);
    send(null);
  };
  block.append(prop("", reset));
}
