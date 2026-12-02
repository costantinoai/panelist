// The Look section of the inspector (the figure's look with nothing selected, a panel's or plot's override when one is
// selected) and its palette picker. Each change is one set_look edit (look.ts); text is set with textContent.
import {
  colormapChange,
  customChange,
  gradient,
  lookEdit,
  ownSpec,
  paletteChange,
  paletteGroups,
  repeats,
  showState,
} from "./look";
import type { Edit, LookChange, LookSpec, PaletteEntry, ServerLook, Showable, Side } from "./protocol";
import { state } from "./state";
import { el } from "./ui";
import { prop, ptField, segmented, subhead, swatches, toggle } from "./widgets";

const SIDES: Array<[Side, string, string]> = [
  ["top", "T", "Top"],
  ["right", "R", "Right"],
  ["left", "L", "Left"],
  ["bottom", "B", "Bottom"],
];
const SHOW: Array<[Showable, string]> = [
  ["title", "Titles"],
  ["axis_labels", "Axis labels"],
  ["tick_labels", "Tick labels"],
  ["legend", "Legends"],
  ["grid", "Grid lines"],
  ["colorbar", "Colorbars"],
];
const OWN_START = ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728"]; // "your own" starts from matplotlib's first four

/** A spine's on/off button (upright, unlike the italic toggle it is built from). */
const sideToggle = (...args: Parameters<typeof toggle>) => {
  const b = toggle(...args);
  b.classList.add("side");
  return b;
};

/** A strip showing a palette: its colours side by side (a gradient for a continuous map's stops). */
function strip(colors: string[], discrete: boolean, cls = "palsw"): HTMLElement {
  const s = el("span", cls);
  // a palette shows one cell per colour; a continuous map shows as one smooth gradient
  if (discrete) {
    // one coloured cell per palette colour
    for (const c of colors) {
      const b = el("span", "palcell");
      b.style.background = c;
      s.append(b);
    }
  } else s.style.background = gradient(colors);
  return s;
}

/** What every part of one Look section works from: the server's look, the scope's own settings and the settings
 *  that apply to it (its own over the figure's), whether it is the whole figure, and how a change is sent. */
interface LookCtx {
  sl: ServerLook;
  scope: string;
  own: LookSpec;
  eff: LookSpec;
  figure: boolean;
  send: (change: LookChange | null) => void;
}

/** The look of `scope` ("figure", a panel or a plot): colours, lines and axes, bars, what is shown; empty fields
 *  inherit (their placeholder shows what applies). */
export function lookSection(root: HTMLElement, commit: (e: Edit) => void, scope: string): void {
  const sl = state.look.server;
  // no look from the server yet (the first render has not arrived): no section
  if (!sl) return;
  // what this scope sets itself, what applies to it, and how a change is sent
  const own = ownSpec(sl.look, scope),
    eff: LookSpec = sl.effective[scope] ?? {},
    figure = scope === "figure";
  const send = (change: LookChange | null) => commit(lookEdit(scope, change));
  const c: LookCtx = { sl, scope, own, eff, figure, send };
  // the heading and what the scope covers
  root.append(el("h3", "", "Look"));
  root.append(
    el(
      "p",
      "hint tight",
      figure
        ? "Every plot in the figure."
        : `Only ${scope}: what is set here overrides the figure's look; empty fields follow it.`,
    ),
  );
  // the section's parts, in the order the user reads them
  colourRows(root, c);
  lineRows(root, c);
  // bars, then what is shown or hidden
  barRows(root, c);
  showRows(root, c);
}

/** The colours: the palette button (with a way back to the script's or the figure's colours), the colour map of
 *  colour-mapped plots, and a warning when there are more colour groups than colours. */
function colourRows(root: HTMLElement, c: LookCtx): void {
  const { sl, scope, own } = c;
  // the palette button, with a way back when the palette is set here
  const row = paletteRow(c);
  // a palette recolours series; a scope that draws only colour-mapped plots has none, so it gets no Colours row
  if ((sl.series[scope] ?? 1) > 0 || own.palette) root.append(prop("Colours", row));
  const mapped = sl.mapped?.[scope] ?? 0;
  // images, heatmaps, colour-coded points: their map
  if (mapped > 0 || own.colormap) root.append(prop("Colour map", colourMapRow(c)));
  // more colour groups than the palette has colours: say so, and offer to sample a gradient again for the count
  repeatRows(root, c);
}

/** The palette button, showing the palette that applies ("(figure)" when inherited), and a × beside it that drops a
 *  palette set here; a click on the button opens the palette picker. */
function paletteRow({ scope, own, eff, figure, send }: LookCtx): HTMLElement {
  // the palette button shows the palette that applies, marked "(figure)" when it is inherited
  const pal = eff.palette,
    row = el("div", "palrow");
  // a plain button with a tooltip
  const btn = el("button", "palbtn");
  btn.type = "button";
  btn.title = "Choose a palette";
  // the palette's colours and name, or the script's own colours
  if (pal) btn.append(strip(pal.colors, true), el("span", "palname", `${pal.name}${own.palette ? "" : " (figure)"}`));
  else btn.append(el("span", "palname", "Script's colours"));
  // a click opens the palette picker
  btn.onclick = () => palettePicker(scope, send);
  row.append(btn);
  // a palette set here can be dropped, giving back what applied before
  if (own.palette) {
    const x = el("button", "ghost", "×");
    // a small × that drops the palette
    x.type = "button";
    x.title = figure ? "Back to the script's colours" : "Back to the figure's colours";
    // a click drops it; the button sits beside the palette's
    x.onclick = () => send({ palette: null });
    row.append(x);
  }
  return row;
}

/** The colour map button of colour-mapped plots (images, heatmaps, colour-coded points), showing the map in use
 *  ("(figure)" when inherited), and a × beside it that drops a map set here. */
function colourMapRow({ scope, own, eff, figure, send }: LookCtx): HTMLElement {
  // images, heatmaps, colour-coded points: their map
  const cm = eff.colormap,
    crow = el("div", "palrow"),
    cbtn = el("button", "palbtn");
  // a button showing the map in use, or the script's own maps
  cbtn.type = "button";
  cbtn.title = "Choose the colour map of the colour-mapped plots (images, heatmaps); their colorbars follow";
  // its strip and name show the map that applies, "(figure)" when inherited
  if (cm) cbtn.append(strip(cm.colors, false), el("span", "palname", `${cm.name}${own.colormap ? "" : " (figure)"}`));
  else cbtn.append(el("span", "palname", "Script's colour maps"));
  // a click opens the picker for colour maps
  cbtn.onclick = () => palettePicker(scope, send, "colormap");
  crow.append(cbtn);
  // a colour map set here can be dropped the same way
  if (own.colormap) {
    const x = el("button", "ghost", "×");
    // a small × that drops the colour map
    x.type = "button";
    x.title = figure ? "Back to the script's colour maps" : "Back to the figure's colour map";
    // a click drops it; the button sits beside the map's
    x.onclick = () => send({ colormap: null });
    crow.append(x);
  }
  return crow;
}

/** A warning when the scope has more colour groups than the palette has colours, and, for a gradient, a button that
 *  samples it again for the number of groups. */
function repeatRows(root: HTMLElement, { sl, scope, send }: LookCtx): void {
  // more colour groups than the palette has colours: say so, and offer to sample a gradient again for the count
  const rep = repeats(sl, scope, state.look.palettes);
  if (rep) {
    // the warning
    root.append(
      el(
        "p",
        "hint warn",
        `${rep.groups} colour groups, ${rep.colors} colour${rep.colors > 1 ? "s" : ""}: colours repeat.`,
      ),
    );
    if (rep.resample) {
      // a button that samples the gradient again for the number of groups
      const b = el("button", "ghost wide", `Sample ${rep.resample} for ${rep.groups} groups`);
      b.type = "button";
      // a click asks for the palette again with that many colours
      b.onclick = () => send({ palette: { name: rep.resample!, n: rep.groups } });
      root.append(b);
    }
  }
}

/** A width or length field in points: empty means the script's value; a panel's field shows the figure's value as
 *  its placeholder. */
function numField(
  { own, eff, figure, send }: LookCtx,
  k: "line_width_pt" | "spine_width_pt" | "tick_length_pt" | "tick_width_pt" | "bar_edge_width_pt",
  label: string,
): HTMLElement {
  return ptField(label, own[k], figure ? undefined : eff[k], (v) => send({ [k]: v }));
}

/** Lines and axes: line, spine and tick widths, tick length, which spines show (with Despine) and the tick
 *  direction. */
function lineRows(root: HTMLElement, c: LookCtx): void {
  const { own, eff, send } = c;
  // line, spine and tick sizes in pt; an empty field keeps the script's
  const num = (k: Parameters<typeof numField>[1], label: string) => numField(c, k, label);
  root.append(subhead("Lines and axes"), el("p", "hint tight", "Empty fields keep what the script draws."));
  // the four fields, two to a row
  root.append(
    prop("Line width", num("line_width_pt", "Line width")),
    prop("Spine width", num("spine_width_pt", "Spine width")),
    prop("Tick length", num("tick_length_pt", "Tick length")),
    prop("Tick width", num("tick_width_pt", "Tick width")),
  );
  // one toggle per spine, showing whether it is drawn now and whether that is the script's choice; a click flips it
  const sides = el("div", "sidetray");
  // each side's current state, as drawn or as the layout sets it
  for (const [side, label, name] of SIDES) {
    const shown = eff.spines?.[side] ?? true;
    // each toggle is named with its side, its state, and "(as drawn)" when the script decides it
    sides.append(
      sideToggle(
        label,
        `${name} spine: ${shown ? "shown" : "hidden"}${own.spines?.[side] === undefined ? " (as drawn)" : ""}`,
        shown,
        true,
        () => send({ spines: { [side]: !shown } }),
      ),
    );
  }
  // Despine hides the top and right spines in one step, the usual look of a scientific plot
  const despine = el("button", "ghost", "Despine");
  despine.type = "button";
  despine.title = "Hide the top and right spines";
  // a click hides both
  despine.onclick = () => send({ spines: { top: false, right: false } });
  root.append(prop("Spines", sides, despine));
  // the toggles and Despine on one row; then which way ticks point (Script: as drawn)
  root.append(
    prop(
      "Ticks point",
      segmented(
        "Tick direction",
        [
          ["", "Script"],
          ["out", "Out"],
          ["in", "In"],
          ["inout", "Both"],
        ],
        own.tick_direction ?? "",
        (v) => send({ tick_direction: v === "" ? null : (v as "in" | "out" | "inout") }),
      ),
    ),
  );
}

/** Bars: their edge colour and width, with a way back to the edges the script draws. */
function barRows(root: HTMLElement, c: LookCtx): void {
  const { own, send } = c;
  // the edge colour (with a no-colour option) and width
  root.append(subhead("Bars"));
  root.append(
    prop(
      "Edge colour",
      swatches("Bar edge colour", own.bar_edge_color, (c) => send({ bar_edge_color: c }), true),
    ),
  );
  const bg = prop("Edge width", numField(c, "bar_edge_width_pt", "Edge width"));
  // edges set here can be dropped together, giving back the script's
  if (own.bar_edge_color) {
    // a small button that drops both
    const x = el("button", "ghost small", "As drawn");
    x.type = "button";
    x.title = "Bar edges as the script draws them";
    // a click drops colour and width; the button sits in the width row
    x.onclick = () => send({ bar_edge_color: null, bar_edge_width_pt: null });
    bg.querySelector(".pctl")!.append(x);
  }
  root.append(bg);
}

/** Show and hide: Script, Show or Hide for titles, axis labels, tick labels, legends, grid lines and colorbars,
 *  then a reset of everything this scope sets. */
function showRows(root: HTMLElement, { scope, own, figure, send }: LookCtx): void {
  root.append(subhead("Show"));
  // one three-way choice per kind of element; "Script" removes the setting
  for (const [key, label] of SHOW) {
    root.append(
      prop(
        label,
        segmented(
          label,
          [
            ["", "Script"],
            ["show", "Show"],
            ["hide", "Hide"],
          ],
          showState(own.show?.[key]),
          (v) => send({ show: { [key]: v === "" ? null : v === "show" } }),
        ),
      ),
    );
  }
  // a scope that sets anything can drop it all at once
  if (Object.keys(own).length) {
    // a wide button that drops everything this scope sets
    const reset = el(
      "button",
      "ghost wide",
      figure ? "Reset the figure's look" : `Reset ${scope} to the figure's look`,
    );
    reset.type = "button";
    // a click sends a change that clears the scope's look
    reset.onclick = () => send(null);
    root.append(reset);
  }
}

/** The palette picker: matplotlib's and seaborn's palettes grouped by kind, reversed if asked, and your own colours.
 *  A gradient is sampled for the scope's number of colour groups. One click is one edit. */
export function palettePicker(
  scope: string,
  send: (change: LookChange | null) => void,
  kind: "palette" | "colormap" = "palette",
): void {
  // only one popover at a time: close any that is open
  document.querySelector(".gridpop")?.remove();
  // the series count sets how many colours a gradient gives
  const sl = state.look.server!,
    n = Math.max(1, sl.series[scope] ?? 1);
  const box = el("div", "float gridpop palpick");
  // a floating dialog, named for screen readers
  box.setAttribute("role", "dialog");
  const maps = kind === "colormap";
  box.setAttribute("aria-label", maps ? "Colour map" : "Palette");
  // closing removes the popover and its Escape handler; Escape closes it without going further
  const close = () => {
    box.remove();
    window.removeEventListener("keydown", keys, true);
  };
  /** Escape closes the picker, and goes no further (it would also clear the selection). */
  const keys = (e: KeyboardEvent) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      close();
    }
  };
  // the title says what is being chosen and for which scope, with a close button
  const head = pickerHead(scope, maps, close);
  // a hint: what a colour map affects, or how many colours a gradient will give
  box.append(head, pickerHint(maps, n));
  // the Reversed box applies to whichever entry is clicked next
  const { rev, cb } = reversedBox();
  // a way back: the script's colours (for the figure) or the figure's (for a panel)
  const none = backButton(scope, maps, close, send);
  box.append(rev, none);
  // a click on an entry closes the popover and sends that palette or map as one edit
  const pick = (p: PaletteEntry) => {
    close();
    send(maps ? colormapChange(p.name, cb.checked) : paletteChange(p.name, cb.checked, n));
  };
  // every palette, by group, as a button showing its colours, its name and where it comes from
  paletteEntries(box, maps, pick);
  // a colour map has no "your own" part: the popover is complete
  if (maps) {
    // keys go to the popover first (Escape closes it); then show it
    window.addEventListener("keydown", keys, true);
    document.body.append(box);
    return;
  }
  // a palette also gets the user's own colours to edit
  ownColours(box, sl.effective[scope]?.palette?.colors, close, send);
  // keys go to the popover first; then show it
  window.addEventListener("keydown", keys, true);
  document.body.append(box);
}

/** The picker's hint: what a colour map affects, or how many colours a gradient will give for `n` colour groups. */
function pickerHint(maps: boolean, n: number): HTMLElement {
  return el(
    "p",
    "hint tight",
    maps
      ? "For images, heatmaps and colour-coded points; their colorbars follow."
      : `${n} colour group${n > 1 ? "s" : ""}: a gradient is sampled for ${n === 1 ? "it" : `all ${n}`}.`,
  );
}

/** The picker's Reversed tick box (its label and its input), which applies to whichever entry is clicked next. */
function reversedBox(): { rev: HTMLLabelElement; cb: HTMLInputElement } {
  // a tick box with its label
  const rev = el("label", "check"),
    cb = el("input");
  cb.type = "checkbox";
  rev.append(cb, el("span", "", "Reversed"));
  return { rev, cb };
}

/** The palette picker's heading: what is being chosen and for which scope, with a × that closes the picker. */
function pickerHead(scope: string, maps: boolean, close: () => void): HTMLElement {
  // the title says what is being chosen and for which scope
  const head = el("div", "pophead");
  head.append(el("span", "", `${maps ? "Colour map" : "Colours"} · ${scope === "figure" ? "the figure" : scope}`));
  // the close button
  const x = el("button", "ghost", "×");
  x.type = "button";
  // a click closes the popover
  x.onclick = close;
  head.append(x);
  return head;
}

/** The picker's way back: the script's colours (for the figure) or the figure's (for a panel); choosing it closes
 *  the picker and drops the setting. */
function backButton(
  scope: string,
  maps: boolean,
  close: () => void,
  send: (change: LookChange | null) => void,
): HTMLButtonElement {
  // the button's text says which colours come back
  const none = el(
    "button",
    "ghost wide",
    maps
      ? scope === "figure"
        ? "Script's colour maps"
        : "The figure's colour map"
      : scope === "figure"
        ? "Script's colours"
        : "The figure's colours",
  );
  none.type = "button";
  // choosing it closes the picker and drops the setting
  none.onclick = () => {
    close();
    send(maps ? { colormap: null } : { palette: null });
  };
  return none;
}

/** Every palette (for a colour map: gradients only), by group, as a button showing its colours, its name and where
 *  it comes from; a click picks it. */
function paletteEntries(box: HTMLElement, maps: boolean, pick: (p: PaletteEntry) => void): void {
  // every palette, by group, as a button showing its colours, its name and where it comes from
  for (const [group, entries] of paletteGroups(state.look.palettes.filter((p) => !maps || !p.discrete))) {
    // a map: gradients only
    // each group's heading, then its palettes
    box.append(el("div", "palgroup", group));
    for (const p of entries) {
      // each palette as a button: its colours, its name, and "sns" for seaborn's
      const b = el("button", "palentry");
      b.type = "button";
      b.title = `${p.name} (${p.source}${p.discrete ? `, ${p.colors.length} colours` : ", gradient"})`;
      // its colour strip, its name, and where it comes from
      b.append(
        strip(p.colors, p.discrete),
        el("span", "palname", p.name),
        el("span", "palsrc", p.source === "seaborn" ? "sns" : ""),
      );
      // a click picks it
      b.onclick = () => pick(p);
      box.append(b);
    }
  }
}

/** "Your own" part of the palette picker: the colours in order, each changed, added or removed here, then sent as
 *  one palette by "Use these colours". `start` is the palette that applies now (else matplotlib's first four). */
function ownColours(
  box: HTMLElement,
  start: string[] | undefined,
  close: () => void,
  send: (change: LookChange | null) => void,
): void {
  // your own: colours in order, added, changed and removed here; applied as one palette
  box.append(el("div", "palgroup", "Your own"));
  // start from the colours that apply now, else from matplotlib's first four
  const mine = [...(start ?? OWN_START)];
  const list = el("div", "palown");
  /** Build the list of colour wells from `mine`, with a remove button on each and an add button at the end. */
  const draw = () => {
    // redraw the whole list after each add or remove, so the numbering stays right
    list.replaceChildren();
    // one colour well and one remove button per colour
    mine.forEach((c, i) => list.append(colourWell(mine, c, i, draw)));
    // a new colour starts grey, to be changed by the user
    // a + button at the end of the list
    const add = el("button", "ghost", "+");
    add.type = "button";
    add.title = "Add a colour";
    // a click adds a grey colour and redraws the list
    add.onclick = () => {
      mine.push("#7f7f7f");
      draw();
    };
    list.append(add);
  };
  // the list as it starts
  draw();
  // the user's own colours are sent as one palette
  // the button that sends them
  const apply = el("button", "action", "Use these colours");
  apply.type = "button";
  // a click closes the popover and sends the colours
  apply.onclick = () => {
    close();
    send(customChange([...mine]));
  };
  box.append(list, apply);
}

/** One colour of "your own" list: a colour well (a change is kept in `mine`, sent only with "Use these colours") and
 *  a remove button, disabled for the last colour; a removal redraws the list. */
function colourWell(mine: string[], c: string, i: number, draw: () => void): HTMLElement {
  // a colour well for this colour, named for screen readers
  const cell = el("span", "palpick1"),
    input = el("input");
  input.type = "color";
  input.value = c;
  // its label, for screen readers
  input.setAttribute("aria-label", `Colour ${i + 1}`);
  // a changed colour is kept here and sent only with "Use these colours"
  input.oninput = () => {
    mine[i] = input.value;
  };
  // its remove button
  const del = el("button", "ghost", "×");
  del.type = "button";
  del.title = "Remove this colour";
  // a palette keeps at least one colour
  del.disabled = mine.length < 2;
  del.onclick = () => {
    mine.splice(i, 1);
    draw();
  };
  // well and button side by side in the list
  cell.append(input, del);
  return cell;
}
