// The inspector's section for a selected layout grid: tracks, gaps, position and each panel's cell and place in it.
import { DEFAULT_GAP, gridBoxes, type Grids, tracks, type LayoutGrid, type Side, withTrackSize } from "./grids";
import { changeTracks, liveGrids, placeOf, withGrid } from "./gridtool";
import { icon } from "./icons";
import { type Actions, buttonRow, field } from "./inspector";
import { renderInspector } from "./panels";
import type { Rect } from "./protocol";
import { state, type Model } from "./state";
import { el } from "./ui";

export const SIDES: Side[] = ["below", "above", "right", "left"];

export const H_PLACE: Array<[number, string]> = [
  [0, "Left"],
  [0.5, "Centre"],
  [1, "Right"],
];

export const V_PLACE: Array<[number, string]> = [
  [0, "Top"],
  [0.5, "Middle"],
  [1, "Bottom"],
];

/** A small select of numbered choices; a value off the list shows as "Custom". */
export function choice(
  label: string,
  options: Array<[number, string]>,
  value: number,
  pick: (v: number) => void,
): HTMLSelectElement {
  // a small menu, named for screen readers
  const s = el("select", "select small");
  s.setAttribute("aria-label", label);
  // a value not among the options is shown as Custom
  const known = options.some(([v]) => Math.abs(v - value) < 1e-6);
  if (!known) s.append(new Option(`Custom (${+value.toFixed(2)})`, String(value), true, true));
  // the options, the current one selected; a choice is sent as a number
  for (const [v, text] of options) s.append(new Option(text, String(v), false, Math.abs(v - value) < 1e-6));
  s.onchange = () => pick(parseFloat(s.value));
  return s;
}

/** A selected grid's section as it is built: the inspector, the grid and its box, the live grids, its gaps and how
 *  one change of it is sent. */
interface GridRows {
  root: HTMLElement;
  a: Actions;
  name: string;
  m: Model;
  grids: Grids;
  g: LayoutGrid;
  box: Rect | undefined;
  change: (f: (g: LayoutGrid) => LayoutGrid) => void;
  gx: number;
  gy: number;
}

/**
 * The selected layout grid's properties, all of them editable: rows and columns (count and each track's size), the
 * gaps, where the grid sits (on the page, on an edge of another grid, or in a cell of one) and each panel's cell and
 * place in it. Every change is one grid edit, checked for room like a drag on the canvas.
 */
export function gridSection(root: HTMLElement, a: Actions, name: string): void {
  const m = state.model!,
    grids = liveGrids(),
    g = grids[name],
    box = gridBoxes(grids).get(name);
  // one change of this grid, sent as a grid edit (checked for room like a drag)
  const change = (f: (g: LayoutGrid) => LayoutGrid) => a.commitGrids(withGrid(m.grids, name, f));
  const [gx, gy] = g.gap_mm ?? DEFAULT_GAP;
  const t: GridRows = { root, a, name, m, grids, g, box, change, gx, gy };
  // the heading, the tracks and gaps, the position, then the panels
  gridHead(t);
  gridCountRows(t);
  if (box) {
    // the column widths, then the row heights
    gridTrackSizes(t, box, "cols");
    gridTrackSizes(t, box, "rows");
  }
  gridPosition(t);
  gridPanels(t);

  // the grid tools
  root.append(buttonRow(["grid.stackBelow", "grid.stackRight", "grid.fit", "grid.equalize", "grid.delete"]));
}

/** The grid section's heading: the grid's name, its size in tracks and where it sits. */
function gridHead({ root, name, g }: GridRows): void {
  // the heading: the grid's name, its size in tracks and where it sits
  const head = el("div", "head");
  // a big badge with the grid icon
  const badge = el("span", "badge big");
  badge.append(icon("layoutGrid", 18));
  // where it sits: on the page, on an edge of another grid, or in a cell
  const where = g.rect_mm
    ? "on the page"
    : g.anchor
      ? `${g.anchor.side} ${g.anchor.to}`
      : g.in
        ? `in ${g.in.grid}`
        : "";
  head.append(
    badge,
    el("div", "title", name),
    el("div", "sub", `Layout grid · ${g.rows.length} × ${g.cols.length} · ${where}`),
  );
  root.append(head);
}

/** The grid's track counts and gaps, four fields: a new count changes the tracks, a gap of 0 or more is sent. */
function gridCountRows({ root, a, name, m, g, change, gx, gy }: GridRows): void {
  // track counts and gaps, four fields
  root.append(el("h3", "", "Rows and columns"));
  const counts = el("div", "grid");
  /** A whole-number field for a track count from 1 to 24; only a real change is sent. */
  const count = (label: string, n: number, set: (n: number) => void) => {
    const f = field(
      label,
      n,
      (v) => {
        const k = Math.round(v);
        if (k >= 1 && k <= 24 && k !== n) set(k);
      },
      "",
      0,
    );
    // whole numbers from 1
    const input = f.querySelector("input")!;
    input.step = "1";
    input.min = "1";
    return f;
  };
  // a new count changes the tracks (and what the cells and nested grids hold); a gap of 0 or more is sent
  counts.append(
    count("Rows", g.rows.length, (k) => a.commitGrids(changeTracks(m, m.grids, name, k, g.cols.length))),
    count("Cols", g.cols.length, (k) => a.commitGrids(changeTracks(m, m.grids, name, g.rows.length, k))),
    field("Gap ↔", gx, (v) => v >= 0 && change((s) => ({ ...s, gap_mm: [v, gy] })), "mm", 1),
    field("Gap ↕", gy, (v) => v >= 0 && change((s) => ({ ...s, gap_mm: [gx, v] })), "mm", 1),
  );
  root.append(counts);
}

/** The size field of each row or each column in mm (the others share the rest); a size with no room for its panels
 *  is refused and the field shows the kept size again. A single track has nothing to share, so it gets no fields. */
function gridTrackSizes({ root, a, g, change, gx, gy }: GridRows, box: Rect, axis: "rows" | "cols"): void {
  // the length and gap along the axis, and the track weights
  const len = axis === "cols" ? box.w : box.h,
    gap = axis === "cols" ? gx : gy,
    ws = g[axis];
  // a single track has nothing to share
  if (ws.length < 2) return;
  root.append(el("h3", "", axis === "cols" ? "Column widths" : "Row heights"));
  const fields = el("div", "grid");
  // one field per track, named R1, R2... or C1, C2...
  tracks(0, len, ws, gap).forEach(([, size], i) =>
    fields.append(
      field(
        `${axis === "cols" ? "C" : "R"}${i + 1}`,
        size,
        (v) => {
          const w = withTrackSize(ws, i, v, len, gap);
          if (w) change((s) => ({ ...s, [axis]: w }));
          else renderInspector(root, a); // no room: the field shows the kept size again
        },
        "mm",
        1,
      ),
    ),
  );
  root.append(fields);
}

/** Where the grid sits: its rect on the page, its side, size and gap on another grid's edge, or the cell it splits. */
function gridPosition({ root, g, change, gx, gy }: GridRows): void {
  // where the grid sits
  root.append(el("h3", "", "Position"));
  const pos = el("div", "grid");
  // on the page: its rect as four fields; a width or height of zero or less is not sent
  if (g.rect_mm) {
    const [x, y, w, h] = g.rect_mm,
      to = (r: [number, number, number, number]) => r[2] > 0 && r[3] > 0 && change((s) => ({ ...s, rect_mm: r }));
    pos.append(
      field("X", x, (v) => to([v, y, w, h]), "mm", 1),
      field("Y", y, (v) => to([x, v, w, h]), "mm", 1),
      field("W", w, (v) => to([x, y, v, h]), "mm", 1),
      field("H", h, (v) => to([x, y, w, v]), "mm", 1),
    );
    // under the heading
    root.append(pos);
  } else if (g.anchor) {
    // on an edge of another grid: which side, its size away from that grid and the gap between them
    const an = g.anchor;
    // a menu of the four sides of the parent grid
    const side = el("select", "select small");
    side.setAttribute("aria-label", "Side");
    for (const sd of SIDES)
      side.append(new Option(`${sd[0].toUpperCase()}${sd.slice(1)} ${an.to}`, sd, false, sd === an.side));
    // a new side moves the grid there
    side.onchange = () => change((s) => ({ ...s, anchor: { ...an, side: side.value as Side } }));
    // its size away from the parent, and the gap; only valid values are sent
    pos.append(
      field(
        an.side === "left" || an.side === "right" ? "W" : "H",
        an.size_mm,
        (v) => v > 0 && change((s) => ({ ...s, anchor: { ...an, size_mm: v } })),
      ),
      field(
        "Gap",
        an.gap_mm ?? (an.side === "left" || an.side === "right" ? gx : gy),
        (v) => v >= 0 && change((s) => ({ ...s, anchor: { ...an, gap_mm: v } })),
        "mm",
        1,
      ),
    );
    // the side menu, then the size fields
    root.append(side, pos);
  } else if (g.in) {
    // in a cell of another grid: nothing to set, its size follows that cell
    root.append(
      el(
        "p",
        "hint tight",
        `Splits cell row ${g.in.cell[0] + 1}, column ${g.in.cell[1] + 1} of ${g.in.grid}: its size follows that cell.`,
      ),
    );
  }
}

/** Each panel in the grid: its cell, its span, and two menus for where it sits in the cell across and down. */
function gridPanels({ root, grids, g, change }: GridRows): void {
  // each panel in the grid: its cell, its span, and where it sits in the cell across and down
  const cells = Object.entries(g.cells ?? {});
  root.append(el("h3", "", "Panels"));
  // a grid without panels says how to add one
  if (!cells.length) root.append(el("p", "hint tight", "No panels yet: drag a panel onto a cell."));
  for (const [item, [r, c, rs, cs]] of cells) {
    // the panel's place in its cell, and a change of it sent as a grid edit
    const row = el("div", "cellrow");
    const [fx, fy] = placeOf(grids, item);
    const place = (p: [number, number]) => change((s) => ({ ...s, place: { ...s.place, [item]: p } }));
    // its name, its cell and span, and two menus for its place across and down
    row.append(
      el("span", "cellname", item),
      el("span", "cellpos", `R${r + 1} C${c + 1}${rs > 1 || cs > 1 ? ` · ${rs}×${cs}` : ""}`),
      choice(`${item}: horizontal place`, H_PLACE, fx, (v) => place([v, fy])),
      choice(`${item}: vertical place`, V_PLACE, fy, (v) => place([fx, v])),
    );
    // one row per panel
    root.append(row);
  }
}
