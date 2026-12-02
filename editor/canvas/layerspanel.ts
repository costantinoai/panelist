// The Layers card: the tree of panels, plots and elements, the breadcrumb, and dragging an element to another plot.
import { liveGrids, showEdit } from "./gridtool";
import { icon, type IconName } from "./icons";
import { Actions } from "./inspector";
import { childGroups, levelPath, moveTargets, moveToEdit } from "./levels";
import { childrenIn, groupNamed, state, type Item } from "./state";
import { el } from "./ui";

export const KIND_ICON: Record<Item["kind"], IconName> = {
  group: "group",
  Axes: "axes",
  Text: "text",
  Legend: "legend",
  Shape: "rect",
  Note: "textBox",
};

/** The element being dragged in the layers tree (to another plot or back to its panel). */
let dragged: Item | null = null;

/** One row of the layers tree: the item's icon, name and member count, indented by depth; a hidden item gets an
 *  eye to show it again; a click selects, Shift-click toggles, a double-click enters a group; elements can be dragged
 *  onto another plot or their panel, and groups accept such a drop. */
export function row(it: Item, depth: number, a: Actions, here: Set<Item>): HTMLButtonElement {
  // the current level (what a click on the canvas selects) is shown plainly, the rest dimmed; the entered group is marked
  const b = el(
    "button",
    "row" +
      (state.selection.includes(it) ? " on" : "") +
      (here.has(it) ? "" : " dim") +
      (it.name === state.entered ? " here" : ""),
  );
  // indented by its depth in the tree, then its icon, name and, for a group, how many members it has
  b.type = "button";
  b.style.paddingLeft = `${8 + depth * 16}px`;
  // the kind's icon in a badge, the name, and the member count
  const badge = el("span", "badge");
  badge.append(icon(KIND_ICON[it.kind], 14));
  b.append(badge, el("span", "name", it.name));
  // a group shows how many members it has
  if (it.members) b.append(el("span", "count", String(it.members.length)));
  if (it.hidden) {
    // deleted (hidden by the layout): show it again
    // struck through, with an eye that shows it again; the click does not select the row
    b.classList.add("hidden");
    b.append(showEye(it, a));
  }
  // a click selects, a modifier click toggles; a double-click on a group enters it; hovering marks it on the canvas
  b.onclick = (e) => {
    if (e.shiftKey || e.ctrlKey || e.metaKey) {
      // toggle, like on the canvas
      a.setSelection(state.selection.includes(it) ? state.selection.filter((x) => x !== it) : [...state.selection, it]);
    } else a.enter(it.group ?? null, it); // select it at its own level
  };
  // a double-click enters a group; hovering marks the item on the canvas
  b.ondblclick = () => it.kind === "group" && a.goInto(it);
  b.onmouseenter = () => a.hover(it);
  b.onmouseleave = () => a.hover(null);
  // the model, for the drag checks below
  const m = state.model!;
  // an element: drag it onto another plot or its panel
  if (moveTargets(m, it).length) dragFrom(b, it);
  // a group accepts a dragged element it can hold, marked while the element is over it
  if (it.kind === "group") dropOnto(b, it, m, a);
  return b;
}

/** The eye on a hidden item's row: a span acting as a button (so it can sit inside the row button) whose click puts
 *  the item back at its place in its grid cell, without selecting the row. */
function showEye(it: Item, a: Actions): HTMLSpanElement {
  const eye = el("span", "eyebtn");
  // a span acting as a button, so it can sit inside the row button
  eye.setAttribute("role", "button");
  eye.title = "Hidden by the layout: click to show it again";
  eye.append(icon("eyeOff", 14));
  // a click puts it back (at its place in its grid cell)
  eye.onclick = (e) => {
    e.stopPropagation();
    if (state.model) a.commit(showEdit(state.model, liveGrids(), it));
  };
  return eye;
}

/** Make an element's row draggable onto another plot or its panel: the dragged item is remembered, and marks left
 *  on rows are cleared at the end. */
function dragFrom(b: HTMLButtonElement, it: Item): void {
  // the row can be dragged; the tooltip says what a drop does
  b.draggable = true;
  b.title = "Drag onto another plot or onto its panel to move it there (nothing moves on the page)";
  // the dragged item is remembered; marks left on rows are cleared at the end
  b.ondragstart = (e) => {
    dragged = it;
    e.dataTransfer?.setData("text/plain", it.name);
  };
  b.ondragend = () => {
    dragged = null;
    document.querySelectorAll(".row.drop").forEach((r) => r.classList.remove("drop"));
  };
}

/** Let a group's row accept a dragged element it can hold, marked while the element is over it; a drop moves the
 *  element into the group. */
function dropOnto(b: HTMLButtonElement, it: Item, m: NonNullable<typeof state.model>, a: Actions): void {
  // only an element this group can take
  const ok = () => !!dragged && moveTargets(m, dragged).includes(it);
  b.ondragover = (e) => {
    if (ok()) {
      e.preventDefault();
      b.classList.add("drop");
    }
  };
  b.ondragleave = () => b.classList.remove("drop");
  // a drop moves the element into this group
  b.ondrop = (e) => {
    e.preventDefault();
    b.classList.remove("drop");
    if (ok()) a.commit(moveToEdit(dragged!, it));
    dragged = null;
  };
}

/** Where you are: Figure > panel > plot, each part clickable, and a button one level up. */
export function crumbs(m: NonNullable<typeof state.model>, a: Actions): HTMLElement {
  const bar = el("div", "crumbs");
  // the Up button, disabled at the top level
  const up = el("button", "ghost upbtn");
  // its icon and label, with Esc named in the tooltip
  up.type = "button";
  up.append(icon("up", 14), el("span", "", "Up"));
  up.title = "Up one level (Esc)";
  // disabled at the top level
  up.disabled = !state.entered;
  // one level up, selecting the group just left
  up.onclick = () => {
    const g = groupNamed(m, state.entered);
    a.enter(g?.group ?? null, g);
  };
  bar.append(up);
  // then Figure and every group on the way to where you are, each a button that goes there
  const path = levelPath(m, state.entered);
  /** One part of the path, as a button; the last part is where you are. */
  const crumb = (label: string, go: () => void, last: boolean) => {
    const c = el("button", "crumb" + (last ? " last" : ""), label);
    // a plain button; a click goes there
    c.type = "button";
    c.onclick = go;
    bar.append(c);
  };
  // Figure first, then each group on the path, with separators
  crumb("Figure", () => a.enter(null), !path.length);
  path.forEach((g, i) => {
    bar.append(el("span", "crumbsep", "›"));
    crumb(g.name, () => a.enter(g.name), i === path.length - 1);
  });
  return bar;
}

/** Rebuild the Layers card: the breadcrumb path, the layout grids, then the tree of panels and objects with the
 *  groups on the way to the entered group and the selection opened. */
export function renderLayers(root: HTMLElement, a: Actions): void {
  root.replaceChildren();
  // nothing to list before the first render
  const m = state.model;
  if (!m) return;
  for (const [name, g] of Object.entries(m.grids)) {
    // layout grids first: they hold the panels
    // each grid as a row, nested grids indented, selected when it is the chosen grid
    const b = el("button", "row" + (state.grid === name ? " on" : ""));
    b.type = "button";
    b.style.paddingLeft = `${8 + (g.anchor || g.in ? 16 : 0)}px`;
    // its icon, name, and rows × columns
    const badge = el("span", "badge");
    badge.append(icon("layoutGrid", 14));
    b.append(badge, el("span", "name", name), el("span", "count", `${g.rows.length}×${g.cols.length}`));
    // a click selects the grid, and nothing else
    b.onclick = () => {
      a.setSelection([]);
      a.selectGrid(name);
    };
    root.append(b);
  }
  // the path goes above the grids; the tree's rows say which items are at the current level
  root.prepend(crumbs(m, a));
  const here = new Set(childrenIn(m, state.entered));
  // the tree: top-level panels and objects. Open: the groups on the way to the entered group and to the selected
  // item, and the plots of the panel being worked on (entered, or the one around the entered plot), so their elements
  // can be seen and dragged from one plot to another
  const sel = state.sel,
    open = new Set<string>();
  /** Open a group and every group around it. */
  const openUp = (start: string | null) => {
    for (let g = start; g && !open.has(g); g = groupNamed(m, g)?.group ?? null) open.add(g);
  };
  // open the way to the entered group and to the selection
  openUp(state.entered);
  openUp(sel?.kind === "group" ? sel.name : (sel?.group ?? null));
  // the panel being worked on: the entered one, or the one around an entered plot
  const entered = groupNamed(m, state.entered);
  const panel = entered && !childGroups(m, entered.name).length ? groupNamed(m, entered.group) : entered;
  // its plots are shown open
  if (panel) childGroups(m, panel.name).forEach((g) => open.add(g.name));
  /** Add the rows of a group's members (the top level for null), going into the open groups. */
  const walk = (parent: string | null, depth: number) => {
    const items =
      parent === null
        ? childrenIn(m, null) // a group's own order, stable
        : (groupNamed(m, parent)?.members ?? [])
            .map((n) => groupNamed(m, n) ?? m.targets.find((x) => x.name === n))
            .filter((x): x is Item => !!x);
    // a row per item; open groups list their members below, one level deeper
    for (const it of items) {
      root.append(row(it, depth, a, here));
      if (it.kind === "group" && open.has(it.name)) walk(it.name, depth + 1);
    }
  };
  // start at the top level
  walk(null, 0);
}
