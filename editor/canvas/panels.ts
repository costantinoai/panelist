// Side panels: the layers tree (left) and the inspector (right). Rebuilt only when the model or the
// selection changes, never per frame. Text is always set with textContent (names come from files).
import { cropTarget, limitsEdit, uncropEdit } from "./crop";
import { offset } from "./geometry";
import { gridSection } from "./gridsection";
import { boxAfter, liveGrids } from "./gridtool";
import { icon } from "./icons";
import { type Actions, buttonRow, field, resetButton, rotationField, textBox } from "./inspector";
import { KIND_ICON } from "./layerspanel";
import { childGroups, moveTargets, moveToEdit, plotLevel, plotsOffEdit } from "./levels";
import { lookScope } from "./look";
import { lookSection } from "./lookpanel";
import { followEdit, ownedStyleEdit, textEdit } from "./owned";
import { checkSection, exportSection, figureTextsSection, pageSection, textStylesSection } from "./pagesections";
import { legendSection, seriesSection, textColoursSection, ticksSection } from "./plotsections";
import type { Rect, ShapeSpec, TextSpec } from "./protocol";
import { arrangeRect, groupNamed, placeEdit, state, type Item } from "./state";
import { overrideEdit, overrideOf } from "./textstyles";
import { el } from "./ui";
import { prop, segmented, spinNumbers, swatches } from "./widgets";
export { renderLayers } from "./layerspanel";
export type { Actions } from "./inspector";

const ALIGN = ["align.left", "align.hcenter", "align.right", "align.top", "align.vcenter", "align.bottom"];

/** A full-width button for one way to change the plot level. */
function levelButton(label: string, title: string, go: () => void): HTMLButtonElement {
  const b = el("button", "ghost wide", label);
  // a plain button (never a form submit) with a tooltip and its action
  b.type = "button";
  b.title = title;
  b.onclick = go;
  // ready to add
  return b;
}

/** A panel's plot level (made, waiting, off) with the ways to change it, or, for an element, which plot it is in. */
function levelSection(root: HTMLElement, a: Actions, it: Item): void {
  // a panel: its plot level, explained, with the buttons that change it
  if (it.kind === "group") plotLevelRows(root, a, it);
  // an element inside a panel: an "In" menu of the plots (and the panel) it can be moved to
  else inMenu(root, a, it);
}

/** A panel's plot level, explained, with the buttons that change it: made when the panel is entered, made (make
 *  again or dissolve), or switched off (switch back on). A panel with a single plot shows nothing. */
function plotLevelRows(root: HTMLElement, a: Actions, it: Item): void {
  const m = state.model!;
  const level = plotLevel(m, it);
  // a panel with a single plot has no plot level to show
  if (level === "none") return;
  root.append(el("h3", "", "Plots"));
  // not made yet: they are made the first time the panel is entered
  if (level === "pending") {
    root.append(
      el(
        "p",
        "hint tight",
        `${(it.plots as string[][]).length} plots, each with its colorbar and titles: made when you go in (double-click).`,
      ),
    );
    // a button to make them now and go in
    root.append(levelButton("Go in", "Make the plots and go in", () => a.goInto(it)));
  } else if (level === "made") {
    // made: they can be made again from the figure, or dissolved
    root.append(
      el(
        "p",
        "hint tight",
        `${childGroups(m, it.name).length} plots inside. Drag an item in Layers, or use "In" on an item, to move it to another plot.`,
      ),
    );
    root.append(
      levelButton(
        "Group again automatically",
        "Make the plots again from the figure as it is now (nothing moves)",
        () => a.plotsAgain(it),
      ),
    );
    // or dissolve them, keeping everything where it is
    root.append(
      levelButton("No plot level", "Dissolve the plots: their items go back to the panel (nothing moves)", () =>
        a.commit(plotsOffEdit(it)),
      ),
    );
  } else {
    // switched off: it can be switched back on
    root.append(el("p", "hint tight", "No plot level: going in reaches the items directly."));
    root.append(
      levelButton("Group into plots automatically", "Group the panel's items into plots (nothing moves)", () =>
        a.plotsAgain(it),
      ),
    );
  }
}

/** An element's "In" menu: its own group first (the current choice), then the plots (and the panel) it can be moved
 *  to; picking another moves it there. An element with nowhere else to go gets no menu. */
function inMenu(root: HTMLElement, a: Actions, it: Item): void {
  const m = state.model!;
  // an element inside a panel: an "In" menu of the plots (and the panel) it can be moved to
  const to = moveTargets(m, it);
  // nowhere else to go: no menu
  if (!to.length) return;
  // a menu named "In" for screen readers
  const s = el("select", "select");
  s.setAttribute("aria-label", "In");
  // its own group first (the current choice), then the groups it can move into
  for (const g of [groupNamed(m, it.group)!, ...to]) {
    const o = el("option", "", g.name);
    // the option's value is the group's name, which the change handler moves the item into
    o.value = g.name;
    s.append(o);
  }
  // the current owner is chosen; picking another moves the element there
  s.value = it.group!;
  s.onchange = () => {
    const g = to.find((x) => x.name === s.value);
    if (g) a.commit(moveToEdit(it, g));
  };
  root.append(prop("In", s));
}

/** Arrange tools: align (to the selection, or the page for one item), distribute, match size, grid, group. */
function arrangeSection(root: HTMLElement, a: Actions, multi: boolean): void {
  root.append(el("h3", "", multi ? "Arrange" : "Align to page"));
  // the six align buttons, always
  root.append(buttonRow(ALIGN));
  if (state.selection.some((it) => it.kind === "Axes")) {
    // frame (spines line up) or outer edge (labels line up)
    const seg = el("div", "segmented");
    seg.setAttribute("role", "radiogroup");
    seg.setAttribute("aria-label", "Align axes by");
    // two radio buttons; choosing one rebuilds the inspector so the choice shows as on
    for (const [by, text] of [
      ["frame", "Frame"],
      ["outer", "Outer edge"],
    ] as const) {
      const b = el("button", "seg" + (state.alignBy === by ? " on" : ""), text);
      // announced as a radio button, checked when it is the current choice
      b.type = "button";
      b.setAttribute("role", "radio");
      b.setAttribute("aria-checked", String(state.alignBy === by));
      // choosing it rebuilds the inspector, so the choice shows as on
      b.onclick = () => {
        state.alignBy = by;
        renderInspector((root.closest(".cardbody") as HTMLElement) ?? root, a);
      };
      // added to the segmented control
      seg.append(b);
    }
    root.append(prop("Align axes by", seg));
  }
  // one item aligns to the page only; the tools below need several
  if (!multi) return;
  root.append(buttonRow(["distribute.x", "distribute.y", "match.w", "match.h", "grid", "group"]));
  // equal spacing by a typed gap, horizontally or vertically
  root.append(el("h3", "", "Spacing"));
  const g = el("div", "grid");
  // the gap starts at 3 mm; typing in the field updates it at once
  let gap = 3;
  const gapField = field("Gap", gap, (v) => {
    gap = v;
  });
  gapField.querySelector("input")!.onchange = (e) => {
    gap = parseFloat((e.target as HTMLInputElement).value) || 0;
  };
  // one button per direction, each spacing the selection by the gap
  const sx = el("button", "ghost", "Space horizontally");
  sx.type = "button";
  sx.onclick = () => a.distributeGap("x", gap);
  // the vertical one, the same way
  const sy = el("button", "ghost", "Space vertically");
  sy.type = "button";
  sy.onclick = () => a.distributeGap("y", gap);
  // the two buttons under the gap field
  g.append(sx, sy);
  root.append(prop("Gap", gapField), g);
}

/** The text of what the script draws: a Text target's string, or a plot's title and axis labels. */
function contentSection(root: HTMLElement, a: Actions, it: Item): void {
  // a text the script draws: its string, and its colour and rotation as overrides with a reset
  if (it.text) {
    root.append(el("h3", "", "Text"));
    // its string, rewritten through the layout
    root.append(
      textBox("Text", it.text.now, it.text.own, (text) => a.commit({ op: "set_content", target: it.name, text })),
    );
    // the override already set on it, if any
    const o = overrideOf(state.overrides, it.name, null);
    root.append(
      prop(
        "Colour",
        swatches("Text colour", o?.color, (c) => a.commit(overrideEdit(it.name, null, { color: c })), false),
      ),
    );
    root.append(
      rotationField("Text rotation", o?.rotation, (v) => a.commit(overrideEdit(it.name, null, { rotation: v }))),
    );
    // a reset only when something is overridden
    if (o?.color !== undefined || o?.rotation !== undefined)
      root.append(
        prop(
          "",
          resetButton("Reset colour and rotation", () =>
            a.commit(overrideEdit(it.name, null, { color: null, rotation: null })),
          ),
        ),
      );
  } else if (it.labels) {
    // a plot: its title and axis labels, each with the script's own text as the fallback
    root.append(el("h3", "", "Labels"));
    for (const [key, label] of [
      ["title", "Title"],
      ["xlabel", "X label"],
      ["ylabel", "Y label"],
    ] as const) {
      root.append(
        textBox(label, it.labels.now[key], it.labels.own[key], (text) =>
          a.commit({ op: "set_content", target: it.name, key, text }),
        ),
      );
    }
  }
}

/** The sections of a shape or text the layout owns: its own text or stroke rows, what it follows, and Delete. */
function ownedSection(root: HTMLElement, a: Actions, it: Item): void {
  const o = it.owned!,
    m = state.model!;
  // a text the layout owns: its string, alignment, colour, rotation and, when free, a box
  if (o.kind === "text") ownedTextRows(root, a, it, o.spec as TextSpec);
  // a shape: its stroke (colour, width, dash), arrowheads for an arrow, a fill for a box or ellipse
  else shapeRows(root, a, it, o.spec as ShapeSpec);
  // an inset explains which plots it joins, since it cannot follow a panel
  if (o.kind === "inset")
    root.append(
      el(
        "p",
        "hint",
        `Joins ${(o.spec as ShapeSpec).parent}'s region to ${(o.spec as ShapeSpec).inset}; it follows both plots.`,
      ),
    );
  // what the item moves with: the page or a panel (an anchored text or an inset already follows its plots)
  if (!(o.kind === "text" && (o.spec as TextSpec).anchor) && o.kind !== "inset") {
    // an anchored text or an inset follows its plots
    const sel = el("select", "select");
    sel.setAttribute("aria-label", "Follows");
    // the page, then every top-level panel the item can follow
    sel.append(new Option("The page (stays put)", "", false, !o.follows));
    for (const p of m.groups.filter((x) => !x.group))
      sel.append(new Option(`${p.name} (moves with it)`, p.name, false, o.follows === p.name));
    // choosing one makes the item follow it
    sel.onchange = () => a.commit(followEdit(it, m.groups.find((x) => x.name === sel.value) ?? null));
    root.append(prop("Follows", sel));
  }
  // owned items can be deleted from here
  root.append(buttonRow(["delete"]));
}

/** The Text section of a text the layout owns: its string, alignment across and down, colour, rotation and, for a
 *  free text, a box with its fill and edge. */
function ownedTextRows(root: HTMLElement, a: Actions, it: Item, t: TextSpec): void {
  // the text's own string in a two-line box
  root.append(el("h3", "", "Text"));
  const area = el("textarea", "textedit");
  area.value = t.text;
  // two lines high, named for screen readers
  area.rows = 2;
  area.setAttribute("aria-label", "Text");
  // only a real change is sent
  area.onchange = () => {
    if (area.value !== t.text) a.commit(textEdit(it, { text: area.value }));
  };
  root.append(prop("Text", area));
  // where it sits against its point, across and down
  textAlignRows(root, a, it, t);
  // its colour and rotation
  root.append(
    prop(
      "Colour",
      swatches("Text colour", t.color ?? "#000000", (c) => a.commit(textEdit(it, { color: c })), false),
    ),
  );
  root.append(rotationField("Text rotation", t.rotation, (v) => a.commit(textEdit(it, { rotation: v ?? undefined }))));
  // a free text can sit in a box; an anchored text follows its plot and gets no box
  if (!t.anchor) textBoxRows(root, a, it, t);
}

/** The Stroke section of a shape the layout owns: colour, width and dash, arrowheads for an arrow, a fill for a box
 *  or an ellipse. */
function shapeRows(root: HTMLElement, a: Actions, it: Item, s: ShapeSpec): void {
  const st = s.style ?? {};
  // the stroke's colour
  root.append(el("h3", "", "Stroke"));
  root.append(
    prop(
      "Colour",
      swatches("Stroke colour", st.color ?? "#000000", (c) => a.commit(ownedStyleEdit(it, { color: c })), false),
    ),
  );
  // its width in pt; only a positive width is sent
  const w = field("", st.width_pt ?? 1, (v) => v > 0 && a.commit(ownedStyleEdit(it, { width_pt: v })), "pt", 1);
  // a narrow field named for screen readers, since the row label says only "Width"
  w.classList.add("narrow");
  w.querySelector("input")!.setAttribute("aria-label", "Stroke width (pt)");
  root.append(prop("Width", w));
  // its dash; solid is the default and is stored as no dash
  root.append(
    prop(
      "Dash",
      segmented(
        "Dash",
        [
          ["solid", "Solid"],
          ["dashed", "Dashed"],
          ["dotted", "Dotted"],
        ],
        st.dash ?? "solid",
        (v) => a.commit(ownedStyleEdit(it, { dash: v === "solid" ? undefined : (v as "dashed" | "dotted") })),
      ),
    ),
  );
  // arrowheads for an arrow, a fill for a box or an ellipse
  shapeKindRows(root, a, it, s);
}

/** Where an owned text sits against its point: its alignment across and down. */
function textAlignRows(root: HTMLElement, a: Actions, it: Item, t: TextSpec): void {
  // where it sits against its point, across and down
  root.append(
    prop(
      "Across",
      segmented(
        "Text horizontal align",
        [
          ["left", "Left"],
          ["center", "Centre"],
          ["right", "Right"],
        ],
        t.ha ?? "left",
        (v) => a.commit(textEdit(it, { ha: v })),
      ),
    ),
  );
  root.append(
    prop(
      "Down",
      segmented(
        "Text vertical align",
        [
          ["top", "Top"],
          ["center", "Middle"],
          ["bottom", "Bottom"],
          ["baseline", "Base"],
        ],
        t.va ?? (t.anchor ? "top" : "baseline"),
        (v) => a.commit(textEdit(it, { va: v })),
      ),
    ),
  );
}

/** A free text's box: a tick box that gives it a white box with a black edge (or takes it away), then the box's
 *  fill and edge colours once it has one. */
function textBoxRows(root: HTMLElement, a: Actions, it: Item, t: TextSpec): void {
  const lab = el("label", "check"),
    cb = el("input");
  // ticking the box gives it a white box with a black edge; unticking takes the box away
  cb.type = "checkbox";
  cb.checked = !!t.box;
  cb.onchange = () =>
    a.commit(textEdit(it, { box: cb.checked ? { fill: "#ffffff", edge: "#000000", pad_mm: 1 } : undefined }));
  // the tick box with its label
  lab.append(cb, el("span", "", "In a box"));
  root.append(prop("Box", lab));
  // the box's fill and edge colours show once it has a box
  if (t.box) {
    root.append(
      prop(
        "Fill",
        swatches("Box fill", t.box.fill, (c) => a.commit(textEdit(it, { box: { ...t.box, fill: c } })), true),
      ),
    );
    root.append(
      prop(
        "Edge",
        swatches("Box edge", t.box.edge, (c) => a.commit(textEdit(it, { box: { ...t.box, edge: c } })), true),
      ),
    );
  }
}

/** The Stroke rows that depend on a shape's kind: arrowheads for an arrow, a fill for a box or an ellipse. */
function shapeKindRows(root: HTMLElement, a: Actions, it: Item, s: ShapeSpec): void {
  const st = s.style ?? {};
  // an arrow can have its head at either end or both
  if (s.kind === "arrow") {
    root.append(
      prop(
        "Heads",
        segmented(
          "Arrowheads",
          [
            ["end", "→"],
            ["start", "←"],
            ["both", "↔"],
          ],
          st.heads ?? "end",
          (v) => a.commit(ownedStyleEdit(it, { heads: v === "end" ? undefined : (v as "start" | "both") })),
        ),
      ),
    );
  }
  // only closed shapes have an inside to fill
  if (s.kind === "rect" || s.kind === "ellipse") {
    root.append(
      prop(
        "Fill",
        swatches(
          "Fill",
          st.fill ?? "none",
          (c) => a.commit(ownedStyleEdit(it, { fill: c === "none" ? undefined : c })),
          true,
        ),
      ),
    );
  }
}

/** Which inspector sections are folded, by title; kept across selections and renders. */
const folded = new Map<string, boolean>([
  ["Text styles", true],
  ["Look", true],
]);

/**
 * Each section (an h3 and what follows it up to the next one) as its own compact panel that folds on a click of its
 * title, so the inspector shows one topic at a time instead of everything at once.
 */
function foldSections(root: HTMLElement): void {
  for (const h of Array.from(root.querySelectorAll(":scope > h3"))) {
    const title = h.textContent ?? "",
      sec = el("section", "sec"),
      head = el("button", "sechead"),
      body = el("div", "secbody");
    // the section's title becomes a button with a chevron that folds it
    head.type = "button";
    const chev = icon("chevron", 14);
    // the chevron shows whether it is open
    chev.classList.add("chev");
    head.append(el("span", "", title), chev);
    // everything up to the next title moves into the section's body
    while (h.nextSibling && !(h.nextSibling instanceof HTMLHeadingElement)) body.append(h.nextSibling);
    /** Fold the section shut or open, and say so to screen readers. */
    const set = (shut: boolean) => {
      sec.classList.toggle("shut", shut);
      head.setAttribute("aria-expanded", String(!shut));
    };
    // open or folded as it was last time; a click flips it and remembers the choice
    set(folded.get(title) ?? false);
    head.onclick = () => {
      const shut = !sec.classList.contains("shut");
      folded.set(title, shut);
      set(shut);
    };
    // the folding section takes the place of the plain heading
    sec.append(head, body);
    h.replaceWith(sec);
  }
}

/** Open one inspector section (a command that is about it, e.g. Text styles) and bring it into view. */
export function showSection(root: HTMLElement, title: string): void {
  // remember it as open, so the next rebuild keeps it open
  folded.set(title, false);
  // open it now too, and scroll it to the top
  const head = Array.from(root.querySelectorAll<HTMLElement>(".sechead")).find((h) => h.textContent === title);
  head?.parentElement?.classList.remove("shut");
  head?.scrollIntoView({ block: "start" });
}

/** Rebuild the inspector for the current selection, then fold its sections and give its number fields their
 *  up and down buttons. */
export function renderInspector(root: HTMLElement, a: Actions): void {
  build(root, a);
  foldSections(root);
  spinNumbers(root);
}

/** The inspector with nothing selected: a hint on how to select, then the figure's own sections (page, figure
 *  texts, checks, export, text styles, look). Text styles show even before the first render. */
function figureSections(root: HTMLElement, a: Actions): void {
  root.append(
    el(
      "p",
      "hint",
      "Click a panel to select it, Shift-click or drag a box to select several. " +
        "Double-click a panel to edit what is inside. Right-click for arrange tools.",
    ),
  );
  // the sections about the figure need a render to describe; the text styles do not
  if (state.model) pageSection(root, a);
  // the figure texts only when there are any
  if (state.model?.figureTexts?.length) figureTextsSection(root, a);
  // the journal check and the export
  if (state.model) checkSection(root, a);
  if (state.model) exportSection(root, a);
  // then text styles, and the look of the whole figure
  textStylesSection(root, a);
  if (state.model) lookSection(root, (e) => a.commit(e), "figure");
}

/** The inspector for several selected items: how many there are and the size of the box around them all, then the
 *  arrange tools. */
function multiSections(root: HTMLElement, a: Actions, sel: Item[]): void {
  const head = el("div", "head");
  const badge = el("span", "badge big");
  badge.append(icon("selectAll", 18));
  // the union of every item's arrange rect, grown from the first one
  const b = arrangeRect(sel[0]);
  const bounds = sel
    .map((it) => arrangeRect(it))
    .reduce(
      (u, r) => ({
        x: Math.min(u.x, r.x),
        y: Math.min(u.y, r.y),
        w: Math.max(u.x + u.w, r.x + r.w) - Math.min(u.x, r.x),
        h: Math.max(u.y + u.h, r.y + r.h) - Math.min(u.y, r.y),
      }),
      b,
    );
  // the heading: the count and the size of the box around them all
  head.append(
    badge,
    el("div", "title", `${sel.length} items`),
    el("div", "sub", `${bounds.w.toFixed(1)} × ${bounds.h.toFixed(1)} mm`),
  );
  root.append(head);
  // then the arrange tools for several items
  arrangeSection(root, a, true);
}

/** The heading of one selected item: its icon, its name, and a line saying what it is (a group and how many objects
 *  it has, a shape or text the layout owns and what it follows, or a target and its group). */
function itemHead(root: HTMLElement, it: Item): void {
  const head = el("div", "head");
  // a big badge with the kind's icon, and the name
  const badge = el("span", "badge big");
  badge.append(icon(KIND_ICON[it.kind], 18));
  head.append(badge, el("div", "title", it.name));
  // under it: a group's object count, a shape's kind and what it follows, or a target's kind and group
  head.append(
    el(
      "div",
      "sub",
      it.kind === "group"
        ? `Group · ${it.members?.length ?? 0} objects`
        : it.owned
          ? `${it.owned.kind === "text" ? "Text" : it.owned.kind[0].toUpperCase() + it.owned.kind.slice(1)}${it.owned.follows ? ` · follows ${it.owned.follows}` : ""}`
          : `${it.kind}${it.group ? ` · in ${it.group}` : ""}`,
    ),
  );
  root.append(head);
}

/** Where the item sits, as typed fields: a group's offset, or a plot's frame (x, y, width and height); a plot that
 *  keeps its aspect also says how it is drawn inside its frame. */
function placementSection(root: HTMLElement, a: Actions, it: Item): void {
  const grid = el("div", "grid");
  if (it.kind === "group") {
    // a group moves by its translation; the preview shows its box shifted by the change
    const [tx, ty] = it.translate ?? [0, 0];
    root.append(el("h3", "", "Offset"));
    // one field per axis, each setting that part of the translation
    grid.append(
      field("X", tx, (v) =>
        a.commitPlaced(it, { op: "set_group_translate", group: it.name, x_mm: v, y_mm: ty }, offset(it.box, v - tx, 0)),
      ),
      field("Y", ty, (v) =>
        a.commitPlaced(it, { op: "set_group_translate", group: it.name, x_mm: tx, y_mm: v }, offset(it.box, 0, v - ty)),
      ),
    );
  } else if (it.kind === "Axes" && it.frame) {
    // a plot is placed by its frame; each field changes one side of it
    const f = it.frame,
      to = (g: Rect) => a.commitPlaced(it, placeEdit(it, g), boxAfter(it, f, g));
    root.append(el("h3", "", "Frame"));
    // one field per side: x, y, width, height
    grid.append(
      field("X", f.x, (v) => to({ ...f, x: v })),
      field("Y", f.y, (v) => to({ ...f, y: v })),
      field("W", f.w, (v) => to({ ...f, w: v })),
      field("H", f.h, (v) => to({ ...f, h: v })),
    );
  }
  // the fields as one grid
  root.append(grid);
  // an image or a matrix plot keeps its aspect, so it may be drawn smaller than its frame: say so
  if (it.kind === "Axes" && it.fixedAspect && it.drawn && it.frame) {
    // how much of the frame is left empty around the drawn plot
    const slack = Math.max(it.frame.w - it.drawn.w, it.frame.h - it.drawn.h);
    root.append(
      el(
        "p",
        "hint",
        `Keeps its aspect: drawn ${it.drawn.w.toFixed(1)} × ${it.drawn.h.toFixed(1)} mm` +
          (slack > 0.1 ? ` inside a ${it.frame.w.toFixed(1)} × ${it.frame.h.toFixed(1)} mm frame.` : ".") +
          " Handles resize it proportionally.",
      ),
    );
  }
}

/** Everything the item draws, labels included, as read-only fields: what it takes up on the page. */
function extentSection(root: HTMLElement, it: Item): void {
  const b = it.box;
  // the box the item draws, shown read-only
  root.append(el("h3", "", "Drawn extent"));
  const ro = el("div", "grid");
  // four read-only fields
  ro.append(field("X", b.x, null), field("Y", b.y, null), field("W", b.w, null), field("H", b.h, null));
  root.append(ro);
}

/** The Crop section of the plot being cropped (none when `ct` is null): the crop tool, a reset when the plot's
 *  limits are not the script's own, and its x and y limits as typed fields. */
function cropSection(root: HTMLElement, a: Actions, ct: Item | null): void {
  if (ct) {
    // crop the plot; reset a crop
    root.append(el("h3", "", "Crop"));
    const row = buttonRow(["crop"]);
    const v = ct.view!;
    // a reset appears only when the limits differ from the script's: a crop says "Reset crop", typed limits "Reset limits"
    const cropped =
      JSON.stringify(v.xlim) !== JSON.stringify(v.own_xlim) || JSON.stringify(v.ylim) !== JSON.stringify(v.own_ylim);
    if (cropped) {
      // a button that brings the script's limits back
      const reset = el("button", "ghost", v.typed ? "Reset limits" : "Reset crop");
      reset.type = "button";
      reset.onclick = () => a.commit(uncropEdit(ct));
      // next to the limits
      row.append(reset);
    }
    // the row of limits and its reset
    root.append(row);
    // limits typed here keep the plot's frame (a crop above shrinks it); empty both ends: the script's own again
    for (const axis of ["x", "y"] as const) {
      const lim = axis === "x" ? v.xlim : v.ylim,
        own = axis === "x" ? v.own_xlim : v.own_ylim;
      const lr = el("div", "range");
      /** One end of the range: empty while the script's limits hold (its value shows as the placeholder); a change
       *  sends both ends together, so the edit sees the whole range. */
      const end = (val: number, i: 0 | 1) => {
        const l = el("label", "field"),
          input = el("input");
        input.type = "text";
        input.value = JSON.stringify(lim) === JSON.stringify(own) ? "" : String(+val.toPrecision(6)); // the script's: empty
        input.placeholder = String(+(i === 0 ? Math.min(...own) : Math.max(...own)).toPrecision(6));
        input.setAttribute("aria-label", `${axis} limit ${i === 0 ? "from" : "to"}`);
        input.onchange = () => {
          // read both ends of this axis; an edit that would not change anything is not sent
          const inputs = lr.querySelectorAll("input");
          // the typed ends, as one edit
          const e = limitsEdit(ct, axis, inputs[0].value, inputs[1].value);
          if (e) a.commit(e);
        };
        // the end's field, ready to go into the row
        l.append(input);
        return l;
      };
      // from the lower end to the higher one, whatever way the axis runs
      lr.append(end(Math.min(...lim), 0), el("span", "unit", "to"), end(Math.max(...lim), 1));
      root.append(prop(`${axis.toUpperCase()} limits`, lr));
    }
  }
}

/** Build the inspector's sections for what is selected: a layout grid, nothing (the figure), several items, a shape
 *  or text the layout owns, or one target or panel with the sections that apply to it. */
function build(root: HTMLElement, a: Actions): void {
  root.replaceChildren();
  const sel = state.selection;
  if (state.model && !sel.length && state.grid && liveGrids()[state.grid]) {
    // a layout grid: all its properties
    gridSection(root, a, state.grid);
    return;
  }
  // nothing selected (or nothing rendered yet): the figure's own sections
  if (!state.model || !sel.length) {
    figureSections(root, a);
    return;
  }
  // several items: only what applies to all of them together
  if (sel.length > 1) {
    // several items' sections, and nothing else
    multiSections(root, a, sel);
    return;
  }
  // one item: its heading first
  const it = sel[0];
  itemHead(root, it);
  // a shape or text the layout owns has its own sections and nothing else
  if (it.owned) {
    ownedSection(root, a, it);
    return;
  }
  // a target or panel drawn by the script: its plot level, its text, its place and size, the arrange tools
  levelSection(root, a, it);
  // its text, then where it sits and what it draws
  contentSection(root, a, it);
  placementSection(root, a, it);
  extentSection(root, it);
  // then the arrange tools for one item
  arrangeSection(root, a, false);
  // the plot this selection stands for (the plot itself, or a panel's only plot): its crop and its plot sections
  const ct = cropTarget(state.model!, sel);
  cropSection(root, a, ct);
  // a panel can be entered or ungrouped
  if (it.kind === "group") root.append(buttonRow(["enter", "ungroup"]));
  // the plot's own sections: text colours, its lines, and its ticks
  if (ct) textColoursSection(root, a, ct.name);
  if (ct?.series?.length) seriesSection(root, a, ct);
  if (ct) ticksSection(root, a, ct.name, !!ct.threeD);
  if (sel.length === 1 && it.kind === "Legend") legendSection(root, a, it.name); // the selected plot, or a panel's only plot (as for a crop)
  // the look of the selected panel or plot, when the selection has one scope to set it on
  const scope = lookScope(sel);
  if (scope) lookSection(root, (e) => a.commit(e), scope);
}
