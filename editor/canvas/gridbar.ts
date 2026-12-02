// The floating bar of the selected layout grid, placed just above it on the canvas: rows and columns
// steppers, gap, stacking, equalise, delete. Every button is a registered command (commands.ts), so the
// bar, the context menu, the palette and the keys share one definition; this file only lays them out.
import { DEFAULT_GAP } from "./grids";
import { gridScreenBox, liveGrids, withGrid } from "./gridtool";
import type { Grids } from "./grids";
import { state } from "./state";
import { commandButton, el } from "./ui";

const GAP_ABOVE_PX = 10; // space between the bar and the grid's top edge

export interface GridBar {
  root: HTMLDivElement;
  sync(viewTop: number, viewLeft: number): void;
}

/** Build the floating bar of the selected layout grid: its name, row and column steppers, its gap (previewed while
 *  typed, sent on change), and the stacking, fit, equalise and delete commands. `sync` places it over the grid. */
export function gridBar(commitGrids: (after: Grids) => void, preview: (after: Grids | null) => void): GridBar {
  // a floating toolbar, named for screen readers
  const root = el("div", "float gridbar");
  root.setAttribute("role", "toolbar");
  root.setAttribute("aria-label", "Layout grid");
  // the grid's name, and the row and column counts
  const name = el("span", "gridname");
  const rows = el("span", "count"),
    cols = el("span", "count");
  // the gap field: typing previews the cells that would not fit, a change sends it, leaving the field ends the preview
  const { gap, gapBox } = gapField(commitGrids, preview);
  // the bar's contents, left to right
  root.append(
    name,
    el("span", "sep"),
    stepper("Rows", "grid.rowRemove", rows, "grid.rowAdd"),
    stepper("Cols", "grid.colRemove", cols, "grid.colAdd"),
    gapBox,
    el("span", "sep"),
    commandButton("grid.stackBelow"),
    commandButton("grid.stackRight"),
    commandButton("grid.fit"),
    commandButton("grid.equalize"),
    commandButton("grid.delete"),
  );

  return {
    root,
    /** Show the bar above the selected grid (below it when there is no room), hide it otherwise. */
    sync(viewTop, viewLeft) {
      syncBar({ root, name, rows, cols, gap }, viewTop, viewLeft);
    },
  };
}

/** A labelled count between a minus and a plus command button. */
function stepper(label: string, minus: string, count: HTMLSpanElement, plus: string): HTMLDivElement {
  // its label, minus, the count, plus
  const s = el("div", "stepper");
  s.append(el("span", "steplabel", label), commandButton(minus), count, commandButton(plus));
  return s;
}

/** The bar's gap field with its label and unit: typing previews the cells that would not fit, a change sends it,
 *  leaving the field ends the preview. */
function gapField(
  commitGrids: (after: Grids) => void,
  preview: (after: Grids | null) => void,
): { gap: HTMLInputElement; gapBox: HTMLLabelElement } {
  // a number field in half millimetres from 0
  const gap = el("input");
  gap.type = "number";
  gap.step = "0.5";
  gap.min = "0";
  gap.title = "Gap between cells (mm)";
  /** The grids with the typed gap on the selected grid, or null while the field holds no valid gap. */
  const withGap = () => {
    // the typed gap and the grids now
    const v = parseFloat(gap.value),
      base = state.model?.grids ?? {};
    // a valid gap for the selected grid: the grids with that gap on both axes
    return state.grid && state.grid in base && Number.isFinite(v) && v >= 0
      ? withGrid(base, state.grid, (g) => ({ ...g, gap_mm: [v, v] }))
      : null;
  };
  gap.oninput = () => preview(withGap()); // typing: show the cells that would not fit
  // committing sends it; leaving the field drops the preview
  gap.onchange = () => {
    const after = withGap();
    preview(null);
    if (after) commitGrids(after);
  };
  gap.onblur = () => preview(null);
  // the gap field with its label and unit
  const gapBox = el("label", "stepper");
  gapBox.append(el("span", "steplabel", "Gap"), gap, el("span", "unit", "mm"));
  return { gap, gapBox };
}

/** Show the bar above the selected grid (below it when there is no room) with the grid's name, counts and gap; hide
 *  it with no grid selected or while a gesture other than a move runs. */
function syncBar(
  parts: {
    root: HTMLDivElement;
    name: HTMLSpanElement;
    rows: HTMLSpanElement;
    cols: HTMLSpanElement;
    gap: HTMLInputElement;
  },
  viewTop: number,
  viewLeft: number,
): void {
  const { root, name, rows, cols, gap } = parts;
  // the selected grid and its box on screen, and whether the bar shows
  const g = state.grid ? liveGrids()[state.grid] : undefined,
    box = state.grid ? gridScreenBox(state.grid) : null;
  const show = !!g && !!box && !(state.gesture && state.gesture.kind !== "move");
  // hidden with no grid selected, or while a gesture other than a move runs
  root.hidden = !show;
  if (!show) return;
  // the counts and the gap of this grid (the gap only when the user is not typing in it)
  name.textContent = state.grid!;
  // its name and track counts
  rows.textContent = String(g!.rows.length);
  cols.textContent = String(g!.cols.length);
  if (document.activeElement !== gap) gap.value = String((g!.gap_mm ?? DEFAULT_GAP)[0]);
  // above the grid when there is room under the toolbar, else just below it
  // the bar's height, and where it would sit above the grid
  const h = root.offsetHeight || 40;
  const above = viewTop + box!.y - h - GAP_ABOVE_PX;
  root.style.top = `${above > 56 ? above : viewTop + box!.y + box!.h + GAP_ABOVE_PX}px`;
  // never past the canvas's left edge
  root.style.left = `${Math.max(8, viewLeft + box!.x)}px`;
}
