// The inspector's sections with nothing selected: page size and journal widths, figure texts, Check, Export, Text styles.
import { run } from "./commands";
import { type Actions, field, textBox } from "./inspector";
import { renderInspector } from "./panels";
import { checkable, preflightRows } from "./preflight";
import { EXPORT_DPI, EXPORT_FORMATS, type ExportFormat } from "./protocol";
import type { Role, TextStyles } from "./protocol";
import { state } from "./state";
import {
  coverage,
  figureTextLabel,
  fontEdit,
  matchingPreset,
  presetEdit,
  roleEdit,
  ROLES,
  scaleEdit,
  sharedFont,
  SIZE_AND_FONT_ONLY,
  SIZE_STEP_PT,
  textPresets,
} from "./textstyles";
import { el } from "./ui";
import { prop, segmented, subhead, toggle } from "./widgets";

/** The page: its size in mm, and the widths journals print figures at (single, 1.5, double column), one click each. */
/** The figure's texts no target names (a suptitle, subfigure titles, fig.text): typed over through the layout's
 *  `content` by their kind key; an empty box or Reset gives the script's own back. */
export function figureTextsSection(root: HTMLElement, a: Actions): void {
  root.append(el("h3", "", "Figure texts"));
  for (const t of state.model!.figureTexts!) {
    root.append(
      textBox(figureTextLabel(t.key), t.text, t.own, (text) => a.commit({ op: "set_content", target: t.key, text })),
    );
  }
}

/** Check the figure against a journal preset (preflight.py): page size, text sizes, fonts, content off the page. */
export function checkSection(root: HTMLElement, a: Actions): void {
  const p = state.preflight,
    presets = checkable(state.text.presets);
  root.append(el("h3", "", "Check"));
  if (!p.preset && presets.length)
    p.preset = presets.find((x) => x.id === state.text.styles?.preset)?.id ?? presets[0].id; // the one it follows
  // a menu of the presets that can be checked against; picking one clears the old result and redraws
  const menu = el("select", "select");
  menu.setAttribute("aria-label", "Check against");
  // one option per preset, the chosen one selected
  for (const x of presets) menu.append(new Option(x.name, x.id, false, x.id === p.preset));
  menu.onchange = () => {
    p.preset = menu.value;
    p.result = null;
    renderInspector((root.closest(".cardbody") as HTMLElement) ?? root, a);
  };
  // a button that asks the host to check the figure
  const go = el("button", "ghost wide primary", "Check the figure");
  go.type = "button";
  // the menu and the button, one row each
  go.onclick = () => a.checkFigure(p.preset);
  root.append(prop("Against", menu), prop("", go));
  // no result yet: nothing more to show
  if (!p.result) return;
  // each issue, or a line saying the figure meets the rules
  const rows = preflightRows(state.model!, p.result);
  if (!rows.length) root.append(el("p", "hint", `Meets ${p.result.journal}'s rules (${p.result.checked.join(", ")}).`));
  for (const r of rows) {
    // each issue on its own line, coloured by its level
    const line = el("div", `checkrow ${r.level}`);
    line.append(el("span", "", r.text));
    // an issue on an item gets a button that selects it
    if (r.item) {
      const sel = el("button", "ghost small", "Select");
      sel.type = "button";
      // a click selects the item, so it can be fixed
      sel.onclick = () => a.setSelection([r.item!]);
      line.append(sel);
    }
    root.append(line);
  }
}

/** Save the figure: format, resolution, and a second step before replacing a file that is already there. */
export function exportSection(root: HTMLElement, a: Actions): void {
  // the export settings kept across rebuilds of the panel
  const e = state.exporting;
  root.append(el("h3", "", "Export"));
  // the format; changing it forgets a pending replace and redraws
  root.append(
    prop(
      "Format",
      segmented("Export format", EXPORT_FORMATS, e.format, (v) => {
        e.format = v as ExportFormat;
        e.replace = null;
        renderInspector((root.closest(".cardbody") as HTMLElement) ?? root, a);
      }),
    ),
  );
  // the resolution, kept only within the allowed range, as a narrow field
  const dpi = field(
    "",
    e.dpi,
    (v) => {
      if (v >= EXPORT_DPI[0] && v <= EXPORT_DPI[1]) e.dpi = Math.round(v);
    },
    "dpi",
    0,
  );
  // named DPI for screen readers
  dpi.querySelector("input")!.setAttribute("aria-label", "DPI");
  dpi.classList.add("narrow");
  root.append(prop("Resolution", dpi));
  // the file is already there: ask before replacing it; else the plain Export button
  exportButtons(root, a);
  // where the file goes, and how it is made
  root.append(
    el(
      "p",
      "hint",
      "Saved beside your script (fig.pdf; a variant: fig_compact.pdf), fonts kept as text. " +
        "Built by a fresh run of your script with this layout, as the published figure is.",
    ),
  );
  // the module the script imports: written from here, so the editor is all a figure needs
  root.append(subhead("Module"));
  const compile = el("button", "ghost wide", "Save and compile");
  compile.type = "button";
  // a click saves the layout and writes its module
  compile.onclick = () => a.compileLayout();
  root.append(prop("", compile));
  root.append(
    el(
      "p",
      "hint",
      "Saves the layout and writes its module beside your script (fig_layout.py; a variant: fig_compact_layout.py). " +
        "Your script imports apply_layout from it and needs only matplotlib.",
    ),
  );
}

/** The Export section's buttons: when the file is already there, Replace it (exports again with overwrite) and Cancel
 *  (only forgets the question); else the plain Export button. */
function exportButtons(root: HTMLElement, a: Actions): void {
  // the export settings kept across rebuilds of the panel
  const e = state.exporting;
  // the file is already there: ask before replacing it
  if (e.replace) {
    root.append(el("p", "hint tight warn", `${e.replace.split(/[\\/]/).pop()} is already there.`));
    // Replace it exports again with overwrite; Cancel only forgets the question
    const row = el("div", "btnpair");
    const yes = el("button", "ghost", "Replace it"),
      no = el("button", "ghost", "Cancel");
    yes.type = no.type = "button";
    // a click on either button
    yes.onclick = () => {
      e.replace = null;
      a.exportFigure(true);
    };
    no.onclick = () => {
      e.replace = null;
      renderInspector((root.closest(".cardbody") as HTMLElement) ?? root, a);
    };
    row.append(yes, no);
    // the two buttons side by side
    root.append(prop("", row));
  } else {
    // no question pending: the plain Export button
    const go = el("button", "ghost wide primary", "Export figure");
    go.type = "button";
    // a click exports the figure
    go.onclick = () => a.exportFigure();
    root.append(prop("", go));
  }
}

/** The Page section: the page's width and height, which edge a typed size moves, trimming to the content, the
 *  panel letters, and one-click journal widths from the presets that have them. */
export function pageSection(root: HTMLElement, a: Actions): void {
  const page = state.model!.page;
  root.append(el("h3", "", "Page"));
  // width and height; a size of zero or less is not sent
  const g = el("div", "grid");
  g.append(
    field("W", page.w, (v) => v > 0 && a.pageTo(v, page.h), "mm", 1),
    field("H", page.h, (v) => v > 0 && a.pageTo(page.w, v), "mm", 1),
  );
  root.append(g);
  // which edge a typed width or height moves: near (left, top), both, far (right, bottom), or everything in proportion
  // one row for width, one for height
  root.append(edgeRow(root, a, "x", "Left", "Right"), edgeRow(root, a, "y", "Top", "Bottom"));
  // the trim row, then the letters row
  root.append(prop("Trim", trimButtons()), prop("Letters", lettersButton()));
  // each journal with page widths: one button per width, marked when the page has that width now
  journalRows(root, a, page);
}

/** The button that letters the panels a, b, c… in reading order (replacing old letters). */
function lettersButton(): HTMLButtonElement {
  // the button that letters the panels, placed below with the trim buttons
  const letters = el("button", "ghost wide", "Add a, b, c…");
  // its tooltip says what it does
  letters.title = "Letter the panels a, b, c… in reading order (replaces old letters)";
  letters.type = "button";
  // a click runs the letters command
  letters.onclick = () => run("letters");
  return letters;
}

/** Which edge a typed width (`x`) or height (`y`) moves: near (left, top), both, far (right, bottom), or everything
 *  in proportion; the choice is kept in the editor state and redraws the section. */
function edgeRow(root: HTMLElement, a: Actions, axis: "x" | "y", near: string, far: string): HTMLElement {
  // a segmented row whose choice is kept in the editor state and redraws the section
  const row = prop(
    axis === "x" ? "W moves" : "H moves",
    segmented(
      axis === "x" ? "Width changes at" : "Height changes at",
      [
        ["near", near],
        ["both", "Both"],
        ["far", far],
        ["scale", "Scale"],
      ],
      state.pageFrom[axis],
      (v) => {
        state.pageFrom[axis] = v as typeof state.pageFrom.x;
        renderInspector((root.closest(".cardbody") as HTMLElement) ?? root, a);
      },
    ),
  );
  // the tooltip spells out each choice
  row.title =
    axis === "x"
      ? "Which edge a new width moves: left, both (content stays centred), right; Scale keeps everything in proportion"
      : "Which edge a new height moves: top, both (content stays centred), bottom; Scale keeps everything in proportion";
  return row;
}

/** Trim the page to its content on both axes, or only its width or its height: one button per choice. */
function trimButtons(): HTMLElement {
  // trim the page to its content on both axes, or only its width or its height
  const trim = el("div", "segmented");
  // one button per choice, each running its trim command
  for (const [id, label, tip] of [
    ["trim", "All", "Width and height"],
    ["trim.x", "Width", "Width only: left and right"],
    ["trim.y", "Height", "Height only: top and bottom"],
  ]) {
    const b = el("button", "seg", label);
    b.type = "button";
    // its tooltip names the trim margin
    b.title = `Trim the page to its content (1 mm margin): ${tip}`;
    b.onclick = () => run(id);
    trim.append(b);
  }
  return trim;
}

/** Each journal with page widths: a row of one button per width, on when the page has that width now; a click plans
 *  the page at that width. */
function journalRows(root: HTMLElement, a: Actions, page: { w: number; h: number }): void {
  // each journal with page widths: one button per width, marked when the page has that width now
  const journals = state.text.presets.filter((x) => x.page);
  if (journals.length) root.append(subhead("Journal widths"));
  // a row per journal: its name, then its widths
  for (const p of journals) {
    const row = el("div", "prop journal"),
      tray = el("div", "segmented");
    row.append(el("span", "plabel jname", p.name), tray);
    // each width as a button, on when the page has it; a click plans the page at that width
    for (const [size, mm] of Object.entries(p.page!.widths_mm)) {
      const b = el(
        "button",
        "seg" + (Math.abs(page.w - mm) < 0.05 ? " on" : ""),
        `${size.replace(" column", "")} ${mm}`,
      );
      b.type = "button";
      // its tooltip names the journal's guide
      b.title = `${p.name}: ${size}, ${mm} mm wide${p.page!.source ? ` (${p.page!.source})` : ""}`;
      // a click plans the page at this width
      b.onclick = () => a.pageTo(mm, page.h, { name: p.name, size, maxHeight: p.page!.max_height_mm });
      tray.append(b);
    }
    root.append(row);
  }
}

/**
 * Text styles for the whole figure, by role: a preset (journal defaults, or the user's own files), all text a step
 * larger or smaller, one font for everything, and each role's size, weight and slant. Each change is one edit.
 */
export function textStylesSection(root: HTMLElement, a: Actions): void {
  // no styles from the server yet: no section
  const s = state.text.styles;
  if (!s) return;
  root.append(el("h3", "", "Text styles"));
  // the preset menu, then the font and the size steps
  presetRows(root, a, s);
  fontRows(root, a, s);
  root.append(subhead("By role"));

  // each role: its size field, bold and italic
  for (const [role, label] of ROLES) root.append(roleRow(a, s, role, label));
  // say how far the styles reach, and offer to reach all text when they do not
  coverageRows(root, a, s);
  // what an empty size means, and any broken preset files
  root.append(
    el(
      "p",
      "hint",
      "An empty size keeps the script's own. A picked preset is followed by reference: change its file and every layout that names it follows on its next render or compile; a size set here wins over it. Make your own with `panelist styles new <name>` (a JSON file; see the README).",
    ),
  );
  for (const e of state.text.errors) root.append(el("p", "hint warn", e));
}

/** The text styles' preset menu (when none matches, Custom or the script's own leads), and the chosen preset's
 *  description; picking a preset sends it as one edit. */
function presetRows(root: HTMLElement, a: Actions, s: TextStyles): void {
  // the presets, and the one that matches the styles now, if any
  const presets = textPresets(state.text.presets),
    chosen = matchingPreset(s, presets);
  // a menu of the presets; when none matches, Custom (or the script's own) leads
  const menu = el("select", "select");
  menu.setAttribute("aria-label", "Style preset");
  // the matching preset is selected; user presets say whether they are the project's or yours
  if (!chosen) menu.append(new Option(Object.keys(s.roles).length ? "Custom" : "Script's own styles", "", true, true));
  for (const p of presets)
    menu.append(
      new Option(p.builtin ? p.name : `${p.name} (${p.project ? "project" : "yours"})`, p.id, false, p === chosen),
    );
  // picking a preset sends it as one edit
  menu.onchange = () => {
    const p = presets.find((x) => x.id === menu.value);
    if (p) a.commit(presetEdit(p));
  };
  root.append(prop("Preset", menu));
  // a preset with a description shows it
  if (chosen?.description) root.append(el("p", "hint tight", chosen.description));
}

/** One font for all text (the script's fonts, the shared font list, every installed font), and buttons that make all
 *  text a step larger or smaller. */
function fontRows(root: HTMLElement, a: Actions, s: TextStyles): void {
  /** A button that makes all text `d` points larger or smaller; disabled when that edit would change nothing. */
  const step = (d: number, label: string, tip: string) => {
    // a plain button with a tooltip
    const b = el("button", "ghost", label);
    b.type = "button";
    b.title = tip;
    // the edit it would make; none: disabled
    const e = scaleEdit(s, d);
    b.disabled = !e;
    // a click sends it
    b.onclick = () => e && a.commit(e);
    return b;
  };
  // a font menu: the script's fonts (or mixed), the shared font list when there is one, then every installed font
  const font = el("select", "select");
  font.setAttribute("aria-label", "Font for all text");
  const shared = sharedFont(s),
    value = shared ? JSON.stringify(shared) : "";
  // the first choice: the script's fonts, or a note that they are mixed
  font.append(new Option(shared ? "Script's fonts" : "Fonts: as drawn / mixed", "", false, !shared));
  if (shared && shared.length > 1) font.append(new Option(shared.join(" / "), value, false, true));
  // every installed font, the one in use selected
  for (const f of state.text.fonts)
    font.append(new Option(f, JSON.stringify([f]), false, value === JSON.stringify([f])));
  // picking a font sends it for all text; the empty choice gives the script's back
  font.onchange = () => a.commit(fontEdit(s, font.value ? JSON.parse(font.value) : undefined));
  // the font and the size steps, then the roles
  root.append(
    prop("Font", font),
    prop(
      "All text",
      step(-SIZE_STEP_PT, "A−", `All text ${SIZE_STEP_PT} pt smaller`),
      step(SIZE_STEP_PT, "A+", `All text ${SIZE_STEP_PT} pt larger`),
    ),
  );
}

/** One role's row: its size field (empty when the script decides), then bold and italic, which tick labels do not
 *  take. Each change is one edit. */
function roleRow(a: Actions, s: TextStyles, role: Role, label: string): HTMLElement {
  const st = s.roles[role] ?? {},
    only = SIZE_AND_FONT_ONLY.has(role as Role);
  // a size field in the role's steps, empty when the script decides
  const size = el("input");
  size.type = "number";
  size.step = String(SIZE_STEP_PT);
  // at least 1 pt; a dash when empty
  size.min = "1";
  size.placeholder = "–";
  // its value, named for screen readers
  size.value = st.size !== undefined ? String(st.size) : "";
  size.setAttribute("aria-label", `${label} size (pt)`);
  // a positive size is sent; an empty or bad one gives the script's back
  size.onchange = () => {
    const v = parseFloat(size.value);
    a.commit(roleEdit(s, role, { size: Number.isFinite(v) && v > 0 ? v : undefined }));
  };
  // the field with its unit
  const box = el("label", "field tssize");
  box.append(size, el("span", "unit", "pt"));
  // the row: size, then B and I, which tick labels do not take
  const r = prop(
    label,
    box,
    toggle("B", only ? "Tick labels take size and font only" : "Bold", st.weight === "bold", !only, () =>
      a.commit(roleEdit(s, role, { weight: st.weight === "bold" ? undefined : "bold" })),
    ),
    toggle("I", only ? "Tick labels take size and font only" : "Italic", st.style === "italic", !only, () =>
      a.commit(roleEdit(s, role, { style: st.style === "italic" ? undefined : "italic" })),
    ),
  );
  // styled as a text style row
  r.classList.add("tsrow");
  return r;
}

/** How far the text styles reach: every text, or so many of the named objects with a button that makes them reach
 *  all text. */
function coverageRows(root: HTMLElement, a: Actions, s: TextStyles): void {
  // say how far the styles reach, and offer to reach all text when they do not
  const c = coverage(s);
  if (c.all)
    root.append(
      el(
        "p",
        "hint",
        "These styles reach every text in the figure: titles, labels, ticks, legends, " +
          "notes, colorbars and figure titles.",
      ),
    );
  // some roles set: say how many named objects they reach
  else if (Object.keys(s.roles).length) {
    root.append(
      el(
        "p",
        "hint",
        `These styles reach ${c.styled} of ${c.reachable} named objects, not the rest of the figure's text.`,
      ),
    );
    // one click makes the styles reach every text
    const b = el("button", "ghost wide", "Apply to all text");
    b.type = "button";
    // a click makes all_text true
    b.onclick = () => a.commit({ op: "set_styles", apply_to: "all" });
    root.append(b);
  }
}
