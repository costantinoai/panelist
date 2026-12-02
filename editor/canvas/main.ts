// Entry point: wires the host, state, painting, panels, interaction and the floating UI together.
// Owns only glue: commands (defined once, in the registry), canvas sizing, renders, render-size requests.
import { changed, handleKey, register, run } from "./commands";
import {
  addedOverhang,
  align,
  autoGrid,
  distribute,
  fit,
  gridArrange,
  matchSize,
  MM_PER_INCH,
  pick,
  toMm,
  type AlignMode,
  type View,
} from "./geometry";
import { gridBar } from "./gridbar";
import type { Grids, LayoutGrid } from "./grids";
import {
  canonical,
  cellLeak,
  changeTracks,
  deleteGrid,
  fitGridToItems,
  lettersEdit,
  roomProblems,
  freeCell,
  gridsEdit,
  inGrid,
  liveGrids,
  newConflicts,
  newGridName,
  placedByEdit,
  previewRects,
  refitEdit,
  settleEdit,
  stackedGrid,
  withGrid,
  withoutCells,
} from "./gridtool";
import { connectHost, type Host } from "./host";
import { attach, type Hooks } from "./interact";
import { dropWaiting, runWaiting } from "./later";
import { paint } from "./paint";
import { renderInspector, renderLayers, showSection } from "./panels";
import { pageTo as pageChange, trimPage as trimChange, type PageCtx } from "./pagechange";
import type { ServerRender } from "./protocol";
import { panelTrace, runSelfTest } from "./selftest";
import { cropTarget } from "./crop";
import { childGroups, makePlotsEdit, plotsAgainEdit } from "./levels";
import { flip, flipTarget, layouts, switcher } from "./switcher";
import { presetEdit, textPresets } from "./textstyles";
import {
  arrangeEdit,
  arrangeRect,
  childrenIn,
  deleteEdit,
  focusNames,
  groupNamed,
  inOrder,
  invalidate,
  onPaint,
  panelItems,
  restoreSelection,
  selectable,
  selectionBounds,
  state,
  toModel,
  withoutCovered,
  type Item,
  type Model,
} from "./state";
import {
  card,
  contextMenu,
  el,
  gridPopover,
  openPalette,
  openShortcuts,
  toast,
  toolbar,
  zoomPill,
  type GridValues,
  type PaletteItem,
} from "./ui";
import { zorderEdit } from "./zorder";
import type { IconName } from "./icons";
import { readout } from "./crop";
import { insetEdit } from "./owned";

const app = document.getElementById("app")!;
const view = document.getElementById("view") as HTMLCanvasElement;
const ctx = view.getContext("2d")!;

let host: Host | null = null;
let renderWidth = 0; // width (px) of the render on screen now
let viewTimer = 0,
  refreshTimer = 0,
  sentAt = 0;
const REFRESH_MS = 800; // after an inexact partial render: one exact draw once edits pause
const TRUE_SIZE = 96 / MM_PER_INCH; // zoom (screen px per mm) at which 100 % is true size
const REFIT_SLACK_MM = 0.8; // room left by the measured refit: text extents differ a little between resolutions
const startedAt = performance.now();
let firstViewMs = -1;
const renderWaiters: Array<(ms: number) => void> = [];
let editSeq = 0; // number of the last edit sent; renders echo the last one they include
let afterRender: ((m: NonNullable<typeof state.model>) => void) | null = null;
let refitPasses = 0; // after "scale plots to fit": measured passes left that may scale a little more
/** Panel sizes when the user's last edit was sent: its follow-up edits (refit, re-centring) compare with these, so a
 *  panel whose size changed anywhere in the sequence is re-centred, whichever render it changed in. */
let sizesAtEdit = new Map<string, [number, number]>();
const sizes = (m: NonNullable<typeof state.model>) =>
  new Map(m.groups.map((g) => [g.name, [g.box.w, g.box.h] as [number, number]])); // e.g. select the group just made
const pageBitmap = document.createElement("canvas"); // the page as last rendered; patched in place

// --- floating UI ------------------------------------------------------------------------------------------------
const layers = card("Layers", "layers", "left");
const inspector = card("Inspector", "sliders", "right");
const status = el("div", "float statuspill");
const readoutPill = el("div", "float readoutpill"); // the pointer in page mm, and in data units over a plot
readoutPill.setAttribute("aria-label", "Pointer position");
status.setAttribute("role", "status");
const progress = el("div", "progress");
const zoomPct = () => `${Math.round((state.view.zoom / TRUE_SIZE) * 100)} %`;

/** Status pill. A busy text (the server's progress while building) gets a running seconds counter. */
let busySince = 0,
  busyTimer = 0,
  busyText = "";
const showBusy = () => {
  status.textContent = `${busyText} · ${Math.round((performance.now() - busySince) / 1000)} s`;
};
/** Show a plain status text, ending any busy counter. */
function setStatus(s: string): void {
  window.clearInterval(busyTimer);
  busySince = busyTimer = 0;
  status.textContent = s;
}
/** Show a busy text with a seconds counter that started with the first busy text and runs until the next status. */
function setBusyStatus(s: string): void {
  if (!busySince) {
    busySince = performance.now();
    busyTimer = window.setInterval(showBusy, 1000);
  }
  busyText = s;
  showBusy();
}
/** Build the Layers card and the inspector again from the current state. */
const refreshPanels = () => {
  renderLayers(layers.body, hooks);
  renderInspector(inspector.body, hooks);
  changed();
};

// --- renders ----------------------------------------------------------------------------------------------------
/** Decode a base64 PNG off the main thread (createImageBitmap), without a data: URL fetch (CSP). */
async function bitmapOf(b64: string): Promise<ImageBitmap> {
  const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  return createImageBitmap(new Blob([bytes], { type: "image/png" }));
}

/** A whole page replaces the page bitmap; a patch (a partial redraw, or the part of the page a full draw changed) is
 *  pasted at its offset; a render with neither leaves the picture as it is. */
async function updateBitmap(r: ServerRender): Promise<void> {
  // the page picture the canvas draws from
  const g = pageBitmap.getContext("2d")!;
  if (r.png) {
    // a whole new picture: the bitmap takes its size and is drawn whole
    const bmp = await bitmapOf(r.png);
    pageBitmap.width = r.size_px[0];
    pageBitmap.height = r.size_px[1];
    // the decoded image is freed once drawn
    g.drawImage(bmp, 0, 0);
    bmp.close();
  } else if (r.patch) {
    // only a rectangle changed: that part is cleared and drawn again
    const p = r.patch,
      bmp = await bitmapOf(p.png);
    g.clearRect(p.x, p.y, p.w, p.h);
    g.drawImage(bmp, p.x, p.y);
    // the decoded image is freed once drawn
    bmp.close();
  }
}

/** Render width that matches the page's size on screen (device pixels), in steps of 100 px. */
function wantedWidth(): number {
  const w = (state.model ? state.model.page.w : 180) * state.view.zoom * (window.devicePixelRatio || 1);
  return Math.min(4000, Math.max(400, Math.round(w / 100) * 100));
}

/** After zooming settles, ask for a sharper (or lighter) render if the size changed by more than 20 %. */
function requestView(): void {
  // wait until zooming has paused for 250 ms
  window.clearTimeout(viewTimer);
  viewTimer = window.setTimeout(() => {
    // the server renders again only when the width it would need differs by more than a fifth
    const want = wantedWidth();
    if (host && state.model && !state.busy && Math.abs(want - renderWidth) / renderWidth > 0.2) {
      // the new width is asked for
      renderWidth = want;
      host.post({ type: "view", width_px: want });
    }
  }, 250);
  // the canvas redraws at once, from the picture it has
  changed();
}

const onRender = inOrder(applyRender); // decoded and applied strictly in arrival order

/** Take one render from the server: keep what it reports (styles, presets, look, ticks...), install its picture as
 *  the new model, carry the selection and the entered level over, refit the view to a new page size, and when the
 *  render is for the latest edit end the busy state, run what waited for it and put panels whose size changed back
 *  in their cells. */
async function applyRender(r: ServerRender, seq: number): Promise<void> {
  // what the render reports besides the picture, kept for the panels that show it
  keepReports(r);
  // the new picture becomes the model; the selection is found again in it by name
  await updateBitmap(r);
  const before = state.model;
  // the old model, to compare the page size with
  const m = toModel(r, pageBitmap);
  state.model = m;
  // the width the server rendered at
  renderWidth = r.size_px[0];
  // the selection and the entered level, found again in the new picture
  carrySelection(m);
  // the first render fits the page in the window
  if (!state.fitted) fitView(false);
  else if (before && (before.page.w !== m.page.w || before.page.h !== m.page.h)) fitView(true); // a new page size: show it all
  // the status line: what was drawn and how long it took
  const what = r.partial ? "Redrew the selection" : "Rendered";
  let s = `${what} · draw ${Math.round(r.timing_ms.draw)} ms`;
  // a render of older text (a zoom or refresh render already in flight) is shown but does not end the edit
  const forEdit = seq >= editSeq,
    ownEdit = state.busy && forEdit;
  // the render of the latest edit: report the time from send to view, and wake who waited for it
  if (state.busy && forEdit) {
    // the time from sending the edit to seeing it
    const ms = performance.now() - sentAt;
    s = `${what} in ${Math.round(ms)} ms`;
    // whoever waited for this render (the self-test) gets that time
    renderWaiters.splice(0).forEach((w) => w(ms));
  }
  // an older render: shown, while the edit stays busy
  if (!forEdit) {
    refreshPanels();
    invalidate();
    return;
  }
  // the edit is done: drafts dropped, busy state ended, and what waited for this render run
  endEdit(r, m);
  // then the status, panels and canvas show the new state
  setStatus(s);
  refreshPanels();
  invalidate();
  // after one of our edits, panels whose size changed (text styles, a resized plot) go back to their place in
  // their cell, in the same undo step; undo, redo and outside text changes are left as they are
  if (ownEdit && before) settleAfterEdit(m);
  runWaiting();
}

/** Keep what a render reports besides the picture (engine, text styles, presets, fonts, look, ticks, legends,
 *  overrides, series, palettes), for the panels that show it. */
function keepReports(r: ServerRender): void {
  // what the render reports besides the picture, kept for the panels that show it
  if (r.engine) state.engine = r.engine;
  // text styles, presets (and broken preset files) and installed fonts, for the Text styles panel
  if (r.styles) state.text.styles = r.styles;
  if (r.presets) {
    state.text.presets = r.presets.presets;
    state.text.errors = r.presets.errors;
  }
  if (r.fonts) state.text.fonts = r.fonts;
  // the look, ticks, legends, overrides and series as the server sees them, and the palette catalogue
  if (r.look) state.look.server = r.look;
  if (r.ticks) state.ticks = r.ticks;
  // the legends, per-text overrides and line settings, for the plot sections
  if (r.legends) state.legends = r.legends;
  // the plot lists and the palette catalogue
  if (r.overrides) state.overrides = r.overrides;
  if (r.series) state.series = r.series;
  if (r.palettes) state.look.palettes = r.palettes;
}

/** Carry the selection over to a new model by name (the host hears when an item was lost), drop hover and previews
 *  of the old picture, and keep the entered level valid: back to the top when its group is gone, following an
 *  element that moved to another plot or back to its panel. */
function carrySelection(m: Model): void {
  // if the selection lost an item, the host hears of what is still selected
  const previous = state.selection.length;
  state.selection = restoreSelection(m, state.selection);
  if (state.selection.length !== previous) host?.post({ type: "focus", names: focusNames(state.selection) });
  // the last selected item is the one the inspector shows; hover and previews belong to the old picture
  state.sel = state.selection[state.selection.length - 1] ?? null;
  state.hover = null;
  state.preview = null;
  // the entered group may be gone (ungrouped): back to the top
  if (state.entered && !m.groups.some((g) => g.name === state.entered)) state.entered = null;
  // an element moved to another plot or back to its panel (move_to): the level follows it, so what is selected is
  // always at the level being edited
  const levels = new Set(state.selection.filter((it) => !it.owned).map((it) => it.group ?? null));
  if (levels.size === 1 && state.selection.every((it) => !it.owned)) state.entered = [...levels][0];
}

/** End the edit a render shows: drop the grid drafts and previews, end the busy state (a partial redraw asks for an
 *  exact full render a moment later), time the first view once, and run what an action asked to do after it. */
function endEdit(r: ServerRender, m: Model): void {
  state.gridDraft = state.fitPreview = null; // the grids are now what the render shows
  state.roomProblems = null;
  if (state.grid && !(state.grid in m.grids)) state.grid = null;
  // the edit is done; a partial redraw gets an exact full render a moment later
  state.busy = false;
  // no longer marked busy
  app.classList.remove("busy");
  window.clearTimeout(refreshTimer);
  if (r.partial && !r.exact) refreshTimer = window.setTimeout(() => host?.post({ type: "refresh" }), REFRESH_MS);
  // the first view is timed once, for the self-test
  if (firstViewMs < 0) firstViewMs = performance.now() - startedAt;
  // run once what an action asked to do after this render (select the new item, enter a panel)
  if (afterRender) {
    const f = afterRender;
    afterRender = null;
    f(m);
  }
}

/** After one of our edits, put panels whose size changed back at their place in their cell, in the same undo step;
 *  a measured refit (at most a few passes) first fits what still overflows. */
function settleAfterEdit(m: Model): void {
  const refit = refitPasses > 0 ? refitEdit(m, m.grids, REFIT_SLACK_MM) : null; // measured: fit what still overflows
  refitPasses = refit ? refitPasses - 1 : 0;
  // refits run at most a few times; then panels are put back at their places
  const settle = refit ?? settleEdit(m, m.grids, sizesAtEdit);
  if (settle) hooks.commit(settle, true);
}

// --- view: fit (animated), zoom -----------------------------------------------------------------------------------
function animateTo(target: View, ms = 220): void {
  const from = { ...state.view },
    t0 = performance.now();
  /** One frame of the animation: eased from the start view to the target; the server hears of the view at the end. */
  const step = (now: number) => {
    const k = Math.min(1, (now - t0) / ms),
      e = 1 - (1 - k) ** 3; // ease-out cubic
    // the view part of the way to the target
    state.view = {
      zoom: from.zoom + (target.zoom - from.zoom) * e,
      ox: from.ox + (target.ox - from.ox) * e,
      oy: from.oy + (target.oy - from.oy) * e,
    };
    invalidate();
    // go on until the end, then tell the server the zoom
    if (k < 1) requestAnimationFrame(step);
    else requestView();
  };
  // start the animation
  requestAnimationFrame(step);
}

/** Fit the whole page in the window (animated, or at once), leaving room for the floating panels. */
function fitView(animate = true): void {
  // nothing to fit before the first render
  if (!state.model) return;
  const r = view.getBoundingClientRect(),
    m = state.model;
  const target = fit(m.page.w, m.page.h, r.width, r.height, 72); // margin leaves room for the floating UI
  state.fitted = true;
  if (animate) animateTo(target);
  else {
    state.view = target;
    invalidate();
    requestView();
  }
}

/** Zoom to a level about the centre of the canvas, animated. */
function zoomTo(zoom: number): void {
  const r = view.getBoundingClientRect(),
    cx = r.width / 2,
    cy = r.height / 2,
    k = zoom / state.view.zoom;
  animateTo({ zoom, ox: cx - (cx - state.view.ox) * k, oy: cy - (cy - state.view.oy) * k });
}

// --- selection and edits ------------------------------------------------------------------------------------------
/** Set the selection and tell the server, so its next render of an edit can redraw only that. */
function setSelection(items: Item[]): void {
  if (state.model) items = withoutCovered(state.model, items); // a group and its own children: the group
  // the last item is the one the inspector shows
  state.selection = items;
  state.sel = items[items.length - 1] ?? null;
  // the host reveals it (VS Code: in the text); panels and canvas show it
  host?.post({ type: "focus", names: focusNames(items) });
  refreshPanels();
  invalidate();
}
const select = (it: Item | null): void => setSelection(it ? [it] : []);

// --- arranging: geometry in geometry.ts, the edit is one batch (one undo step) ------------------------------------
/** Arrange the selection: `by` = "frame" for anything that resizes (match size, fill cells). */
function arrange(
  newRects: (rs: ReturnType<typeof arrangeRect>[]) => ReturnType<typeof arrangeRect>[],
  by: "frame" | "outer" = state.alignBy,
): void {
  const items = state.selection;
  const edit = arrangeEdit(items, newRects(items.map((it) => arrangeRect(it, by))), by);
  if (edit) commitArranged(items, edit);
  else toast("Already arranged: nothing to move"); // say so, rather than a silent click
}

/**
 * Commit an arrangement (align, distribute, match size, Arrange in grid). Items that sat in a layout grid leave
 * their cells in the same edit, or a later grid change would pull them back: one transaction, one undo step.
 */
function commitArranged(items: Item[], edit: NonNullable<ReturnType<typeof arrangeEdit>>): void {
  const after = withoutCells(
    liveGrids(),
    items.map((it) => it.name),
  );
  if (after) hooks.commitGrids(after, [edit]);
  else hooks.commit(edit);
}
const alignTo = (mode: AlignMode) =>
  arrange((rs) => align(rs, mode, rs.length > 1 ? selectionBounds()! : state.model!.page)); // one item: the page

/**
 * Arrange in grid… Selected children count as their whole panel, and panels keep their size. The dialog opens
 * with the first shape (rows x cols) that keeps every item on the page; an arrangement that would push one off
 * is refused with the item and the mm, never clipped.
 */
function openGrid(): void {
  const items = panelItems(state.model!, state.selection),
    n = items.length,
    page = state.model!.page;
  const by = (fill: boolean) => (fill ? "frame" : state.alignBy); // filling cells resizes frames
  const rects = (fill: boolean) => items.map((it) => arrangeRect(it, by(fill)));
  /** Where each item goes in the grid being arranged; a panel keeps its own size, a plot takes its cell's. */
  const layout = (v: GridValues) =>
    gridArrange(rects(v.fill), v).map((r, i) =>
      items[i].kind === "group" ? { ...r, w: items[i].box.w, h: items[i].box.h } : r,
    );
  /** Items the layout pushes (further) off the page, worst first, with by how many mm. */
  const offPage = (out: ReturnType<typeof layout>) =>
    items
      .map((it, i) => ({ it, by: addedOverhang(page, arrangeRect(it, state.alignBy), out[i]) }))
      .filter((o) => o.by > 0.05)
      .sort((a, b) => b.by - a.by);
  // shapes to try: the automatic one, then 1 to n columns
  const shapes = [autoGrid(n), ...Array.from({ length: n }, (_, k) => ({ rows: Math.ceil(n / (n - k)), cols: n - k }))];
  // start with the first that keeps everything on the page
  const start = shapes.find((sh) => !offPage(layout({ ...sh, gapX: 3, gapY: 3, fill: false })).length) ?? shapes[0];
  gridPopover(
    { ...start, gapX: 3, gapY: 3, fill: false },
    // each change in the dialog previews the arrangement
    (v) => {
      const out = layout(v);
      state.preview = new Map(items.map((it, i) => [it, out[i]]));
      invalidate();
    },
    (v) => {
      // Apply: clear the preview and refuse an arrangement that pushes something off the page
      state.preview = null;
      const out = layout(v),
        off = offPage(out);
      if (off.length) {
        // name the worst item and by how much; nothing is sent
        toast(
          `Not enough room: ${off[0].it.name} would leave the page by ${Math.round(off[0].by * 100) / 100} mm; try other rows and columns or smaller gaps`,
          "error",
        );
        return invalidate();
      }
      // else send it as one edit
      const e = arrangeEdit(items, out, by(v.fill));
      if (e) commitArranged(items, e);
    },
    // Cancel: just clear the preview
    () => {
      state.preview = null;
      invalidate();
    },
  );
}

/** Group the selection (objects and/or groups: groups nest); when the render arrives, select the new group,
 *  found as the group that now holds the first selected item, at the level where it sits. */
function groupSelection(): void {
  const first = state.selection[0]?.name;
  hooks.commit({ op: "group", items: state.selection.map((it) => it.name) });
  afterRender = (m) => {
    const g = m.groups.find((x) => first && x.members?.includes(first));
    if (g) hooks.enter(g.group ?? null, g);
  };
}

/** Ungroup: the members go up one level and stay selected there. */
function ungroupSelection(): void {
  // the group to ungroup
  const g = state.sel!;
  // once drawn, go to the level its members are now on and select them
  hooks.commit({ op: "ungroup", group: g.name });
  afterRender = (m) => {
    // the members are one level up now
    hooks.enter(g.group ?? null);
    setSelection([...m.groups, ...m.targets].filter((x) => g.members?.includes(x.name)));
  };
}

const hooks: Hooks = {
  /** The one way an edit leaves the canvas. A move of panels that sit in grid cells becomes their new place in the
   *  cell (placedByEdit), so every way of moving a panel is remembered. `merge`: part of the previous undo step. */
  commit(edit, merge = false) {
    // one edit at a time, and only with a host to send it to
    if (!host || state.busy) return;
    // a move of panels in grid cells is stored as their new places instead
    const placed = !merge && state.model ? placedByEdit(state.model, liveGrids(), edit) : null;
    if (placed) {
      hooks.commitGrids(placed);
      return;
    }
    // a pending exact render is no longer wanted
    window.clearTimeout(refreshTimer);
    // panel sizes now, so the panels whose size the edit changes can be put back in their cells
    if (!merge && state.model) sizesAtEdit = sizes(state.model);
    // mark the editor busy until the render arrives
    state.busy = true;
    app.classList.add("busy");
    // timed from here; the sequence number ties the render to this edit
    sentAt = performance.now();
    host.post({ type: "edit", edit, seq: ++editSeq, ...(merge ? { merge } : {}) });
    invalidate();
  },
  /** Commit a typed position or a resize, unless it would push the panel out of its grid cell. */
  commitPlaced(it, edit, box) {
    // typed positions and resize handles
    // a typed or dragged change that pushes a panel out of its cell is refused with the reason
    const leak = state.model ? cellLeak(state.model, liveGrids(), it, box) : null;
    if (!leak) return hooks.commit(edit);
    // no room: say so and show the old value again
    state.roomProblems = null;
    toast(`Not enough room: ${leak.text}`, "error");
    refreshPanels(); // the field shows the kept value again
    invalidate();
  },
  select,
  setSelection,
  /** Go one level down into a group (a panel, a plot), with `sel` selected inside it. */
  enter(group, sel = null) {
    state.entered = group;
    select(sel);
  },
  /** Enter a panel; the first time, its plots are made first (one edit) and the panel is entered once they are drawn,
   *  selecting what is under the point `at`, if given. */
  goInto(g, at = null) {
    const m = state.model;
    if (!m) return;
    // the item under the point, among the panel's children in a given model
    const under = (mm: typeof m) => (at ? pick(childrenIn(mm, g.name), (i) => i.box, at[0], at[1]) : null);
    // the plots exist already (or the panel has none): just enter it
    const make = makePlotsEdit(m, g);
    if (!make) return hooks.enter(g.name, under(m));
    hooks.commit(make);
    // made: enter it on the new picture and say what was made
    afterRender = (m2) => {
      hooks.enter(g.name, under(m2));
      toast(
        `${g.name}: ${childGroups(m2, g.name).length} plots, each with its colorbar and titles. Not right? Drag an item in Layers, or see the panel's Plots section.`,
      );
    };
  },
  /** Make a panel's plots again from the figure as it is now: dissolve them, then make them anew after the render,
   *  as a follow-up in the same undo step. */
  plotsAgain(g) {
    hooks.commit(plotsAgainEdit(state.model!, g));
    afterRender = (m2) => {
      const g2 = groupNamed(m2, g.name),
        e = g2 && makePlotsEdit(m2, g2);
      if (e) hooks.commit(e, true);
    };
  },
  distributeGap(axis, gap) {
    arrange((rs) => distribute(rs, axis, gap));
  },
  /** The right-click menu for what was clicked: a guide, shapes and texts the layout owns, an empty grid cell, or
   *  the selection (with the grid commands of an item in a cell). */
  contextMenu(x, y) {
    if (state.guideMenu >= 0) return contextMenu(x, y, ["guide.delete", "guides.clear"]);
    if (state.selection.length > 0 && state.selection.every((it) => it.owned)) {
      // shapes and texts the layout owns
      return contextMenu(x, y, [
        "delete",
        "|",
        ["align.left", "align.hcenter", "align.right", "align.top", "align.vcenter", "align.bottom"],
        "|",
        "distribute.x",
        "distribute.y",
        "|",
        ["z.front", "z.forward", "z.backward", "z.back"],
        "|",
        "selectAll",
      ]);
    }
    if (state.selection.length === 0 && state.grid) {
      // on a grid's empty cell: grid tools
      // a grid's empty cell: the grid tools
      return contextMenu(x, y, [
        "grid.split",
        "|",
        "grid.rowAdd",
        "grid.colAdd",
        "grid.fit",
        "grid.equalize",
        "|",
        "grid.stackBelow",
        "grid.stackRight",
        "|",
        "grid.delete",
      ]);
    }
    // items: span tools when one sits in a cell, then align, distribute, match, group, z-order and delete
    contextMenu(x, y, [
      ...(itemCell() ? ["grid.spanRight", "grid.spanDown", "grid.unspan", "grid.release", "|"] : []),
      ["align.left", "align.hcenter", "align.right", "align.top", "align.vcenter", "align.bottom"],
      "|",
      "distribute.x",
      "distribute.y",
      "match.w",
      "match.h",
      "grid",
      "inset",
      "|",
      ["z.front", "z.forward", "z.backward", "z.back"],
      "|",
      "group",
      "ungroup",
      "|",
      "enter",
      "selectAll",
      "|",
      "delete",
    ]);
  },
  /** Highlight the item under the pointer (or none). */
  hover(it) {
    state.hover = it;
    invalidate();
  },
  pageTo,
  /** Ask the host to check the shown figure against a journal preset; the answer arrives as a message. */
  checkFigure(preset) {
    // nothing to check without a host or a chosen preset
    // remember the preset; the result arrives as a preflight message
    if (!host || !preset) return;
    state.preflight.preset = preset;
    // say so while the server checks
    setStatus("Checking…");
    host.post({ type: "preflight", preset });
  },
  /** Ask the host to export the figure in the chosen format and dpi, replacing an existing file only when asked. */
  exportFigure(overwrite = false) {
    // no host: nothing can export
    if (!host) return;
    const e = state.exporting;
    // the format and dpi chosen in the Export section; overwrite only after Replace it
    setStatus(`Exporting ${e.format.toUpperCase()}…`);
    host.post({ type: "export", format: e.format, dpi: e.dpi, ...(overwrite ? { overwrite } : {}) });
  },
  /** Ask the host to save the shown layout and write its module, as `panelist compile` does. */
  compileLayout() {
    // no host: nothing can save or compile
    if (!host) return;
    setStatus("Compiling…");
    host.post({ type: "compile" });
  },
  /** Select the layout's own item `name` once the render that draws it has arrived. */
  selectWhenDrawn(name) {
    afterRender = (m) => {
      const it = m.owned.find((o) => o.name === name);
      if (it) setSelection([it]);
    };
  },
  onView: requestView,
  /** Select a layout grid (or none): the inspector then shows its properties. */
  selectGrid(name) {
    // already selected: nothing to redraw
    if (state.grid === name) return;
    state.grid = name;
    if (name && !state.selection.length) inspector.setOpen(true); // the grid's properties show in the inspector
    refreshPanels();
    invalidate();
  },
  /** Send a change of the layout grids as one edit, after checking that every panel still fits its cell; a change
   *  that does not fit is refused with a message and sends nothing. Returns whether an edit was sent. */
  commitGrids(after, extra = [], move = false) {
    const m = state.model;
    state.fitPreview = null;
    // nothing to change before a render, and one edit at a time
    if (!m || state.busy) {
      state.gridDraft = null;
      invalidate();
      return false;
    }
    after = canonical(after, m.grids); // check exactly what will be stored
    const bad = newConflicts(m, m.grids, after);
    if (bad.length) {
      // panels are rigid: refuse, and say what is missing
      // the draft is dropped, the reason shown
      state.gridDraft = null;
      toast(`Not enough room: ${bad[0].text}${bad.length > 1 ? ` and ${bad.length - 1} more` : ""}`, "error");
      // redraw without the draft; nothing was sent
      invalidate();
      return false;
    }
    const edit = gridsEdit(m, m.grids, after, extra, move);
    // shown until the render arrives, grids and panels alike: a dropped or re-fitted panel stays where it is
    // going instead of jumping back to its old pixels for the length of the render
    state.gridDraft = edit ? after : null;
    state.fitPreview = edit ? previewRects(m, m.grids, after, move) : null;
    // send it (a change that changes nothing sends no edit)
    if (edit) hooks.commit(edit);
    invalidate();
    return !!edit;
  },
};

// --- page size and trimming: pagechange.ts (explained and previewed first, one undo step) --------------------------
const pageCtx: PageCtx = {
  commit: (e) => hooks.commit(e),
  refit: (passes) => {
    refitPasses = passes;
  },
};
function pageTo(w: number, h: number, journal?: { name: string; size: string; maxHeight?: number }): void {
  pageChange(pageCtx, w, h, journal);
}
function trimPage(axes: "both" | "x" | "y" = "both"): void {
  trimChange(pageCtx, axes);
}

const selGrid = () => (state.grid ? liveGrids()[state.grid] : undefined);
const changeGrid = (f: (grids: Grids, name: string) => Grids, move = false) => {
  if (state.grid) hooks.commitGrids(f(liveGrids(), state.grid), [], move);
};
/** Add one grid and select it once its render arrives; nothing is queued when the edit is refused. */
const addGrid = (spec: (grids: Grids) => LayoutGrid) => {
  const gs = liveGrids(),
    name = newGridName(gs, state.model!);
  if (hooks.commitGrids({ ...gs, [name]: spec(gs) })) afterRender = () => hooks.selectGrid(name);
};
/** Add or remove rows (`dr`) and columns (`dc`) of the selected grid, never below one. */
const tracksBy = (dr: number, dc: number) =>
  changeGrid((gs, n) =>
    changeTracks(state.model!, gs, n, Math.max(1, gs[n].rows.length + dr), Math.max(1, gs[n].cols.length + dc)),
  );
/** The selected item's cell, when it sits in a grid. */
const itemCell = () => (state.selection.length === 1 && state.sel ? inGrid(liveGrids(), state.sel.name) : null);
/** The selected item's cell grown or shrunk by (dr, dc), when the cells it would take are free; null otherwise. The one
 *  plan for both the command's enabled state and the edit. */
function spanPlan(
  dr: number,
  dc: number,
): { grid: string; name: string; cell: [number, number, number, number] } | null {
  const at = itemCell(),
    it = state.sel;
  // no item in a cell: nothing to span
  if (!at || !it) return null;
  // the cell grown or shrunk by (dr, dc)
  const g = liveGrids()[at.grid],
    [r, c, rs, cs] = at.cell,
    cell: [number, number, number, number] = [r, c, rs + dr, cs + dc];
  // it must keep at least one row and column and stay inside the grid
  if (cell[2] < 1 || cell[3] < 1 || r + cell[2] > g.rows.length || c + cell[3] > g.cols.length) return null;
  // and the cells it would cover must be free
  return freeCell(liveGrids(), at.grid, cell, it.name) ? { grid: at.grid, name: it.name, cell } : null;
}
/** Grow or shrink the selected item's span by (dr, dc) when the cells it would take are free. */
function span(dr: number, dc: number): void {
  // the planned cell, or a reason it cannot span
  const p = spanPlan(dr, dc);
  if (!p) {
    // say why only when the item is in a cell
    if (itemCell()) toast("No free cell there");
    return;
  }
  // the item's cell is the planned one
  hooks.commitGrids(withGrid(liveGrids(), p.grid, (s) => ({ ...s, cells: { ...s.cells, [p.name]: p.cell } })));
}
const canSpan = (dr: number, dc: number) => spanPlan(dr, dc) !== null;
/** The grid cell the context menu was opened on, when it is empty; null otherwise. */
const emptyCell = () => {
  const gc = state.gridCell,
    g = gc ? liveGrids()[gc.grid] : undefined;
  return gc && g && freeCell(liveGrids(), gc.grid, [gc.cell[0], gc.cell[1], 1, 1]) ? gc : null;
};

// --- commands: the only place editor actions are defined -----------------------------------------------------------
register([
  {
    id: "tool.select",
    anytime: true,
    title: "Select and move",
    icon: "select",
    keys: ["V"],
    active: () => state.tool === "select",
    run: () => {
      state.tool = "select";
    },
  },
  {
    id: "tool.pan",
    anytime: true,
    title: "Pan (or hold Space)",
    icon: "pan",
    keys: ["H"],
    active: () => state.tool === "pan",
    run: () => {
      state.tool = "pan";
    },
  },
  {
    id: "tool.grid",
    anytime: true,
    title: "Draw a layout grid (panels inside fill its cells)",
    icon: "layoutGrid",
    keys: ["G"],
    active: () => state.tool === "grid",
    run: () => {
      state.tool = state.tool === "grid" ? "select" : "grid";
    },
  },
  ...(
    [
      ["line", "Draw a line (Shift: 45° steps)", "L"],
      ["arrow", "Draw an arrow (Shift: 45° steps)", "A"],
      ["rect", "Draw a box (Shift: square)", "R"],
      ["ellipse", "Draw an ellipse (Shift: circle)", "O"],
      ["text", "Place a text box", "T"],
    ] as const
  ).map(([tool, title, key]) => ({
    id: `tool.${tool}`,
    anytime: true,
    title,
    icon: (tool === "text" ? "textBox" : tool) as "textBox" | "line" | "arrow" | "rect" | "ellipse",
    keys: [key],
    enabled: () => !!state.model,
    active: () => state.tool === tool,
    run: () => {
      state.tool = state.tool === tool ? "select" : tool;
    },
  })),
  {
    id: "letters",
    title: "Add panel letters a, b, c… in reading order (replaces the old ones)",
    icon: "letters",
    enabled: () => !!state.model && state.model.groups.some((g) => !g.group),
    run: () => {
      const e = lettersEdit(state.model!);
      if (e) hooks.commit(e);
    },
  },
  {
    id: "delete",
    title: "Delete the selection (what the script draws is hidden: Layers shows it again)",
    icon: "trash",
    keys: ["Delete", "Backspace"],
    enabled: () => state.selection.length > 0,
    run: () => {
      // a deleted panel keeps its cell, taking no room (gridtool)
      const e = deleteEdit(state.selection, state.model?.owned ?? []);
      setSelection([]);
      if (e) hooks.commit(e);
    },
  },
  // layout grids
  { id: "grid.rowAdd", title: "Add a row", icon: "plus", enabled: () => !!selGrid(), run: () => tracksBy(1, 0) },
  {
    id: "grid.rowRemove",
    title: "Remove the last row",
    icon: "minus",
    enabled: () => (selGrid()?.rows.length ?? 0) > 1,
    run: () => tracksBy(-1, 0),
  },
  { id: "grid.colAdd", title: "Add a column", icon: "plus", enabled: () => !!selGrid(), run: () => tracksBy(0, 1) },
  {
    id: "grid.colRemove",
    title: "Remove the last column",
    icon: "minus",
    enabled: () => (selGrid()?.cols.length ?? 0) > 1,
    run: () => tracksBy(0, -1),
  },
  {
    id: "grid.stackBelow",
    title: "Add a grid below, attached to this one",
    icon: "stackBelow",
    enabled: () => !!selGrid(),
    run: () => addGrid((gs) => stackedGrid(gs, state.grid!, "below", state.model!.page)),
  },
  {
    id: "grid.stackRight",
    title: "Add a grid to the right, attached to this one",
    icon: "stackRight",
    enabled: () => !!selGrid(),
    run: () => addGrid((gs) => stackedGrid(gs, state.grid!, "right", state.model!.page)),
  },
  {
    id: "grid.fit",
    title: "Fit grid to its panels (smallest grid, no empty space)",
    icon: "fitGrid",
    enabled: () => Object.keys(selGrid()?.cells ?? {}).length > 0,
    run: () => changeGrid((gs, n) => fitGridToItems(state.model!, gs, n), true),
  },
  {
    id: "grid.equalize",
    title: "Make all rows and columns equal",
    icon: "equalize",
    enabled: () => !!selGrid(),
    run: () =>
      changeGrid((gs, n) => withGrid(gs, n, (g) => ({ ...g, rows: g.rows.map(() => 1), cols: g.cols.map(() => 1) }))),
  },
  {
    id: "grid.delete",
    title: "Delete the grid (its panels stay where they are)",
    icon: "trash",
    keys: ["Delete", "Backspace"],
    enabled: () => !!selGrid() && state.selection.length === 0,
    run: () => changeGrid((gs, n) => deleteGrid(gs, n)),
  },
  {
    id: "grid.spanRight",
    title: "Span one more column",
    icon: "spanRight",
    enabled: () => canSpan(0, 1),
    run: () => span(0, 1),
  },
  {
    id: "grid.spanDown",
    title: "Span one more row",
    icon: "spanDown",
    enabled: () => canSpan(1, 0),
    run: () => span(1, 0),
  },
  {
    id: "grid.unspan",
    title: "Back to one cell",
    enabled: () => !!itemCell() && (itemCell()!.cell[2] > 1 || itemCell()!.cell[3] > 1),
    run: () => {
      const at = itemCell()!;
      span(1 - at.cell[2], 1 - at.cell[3]);
    },
  },
  {
    id: "grid.release",
    title: "Take out of the grid",
    enabled: () => !!itemCell(),
    run: () => {
      const at = itemCell()!,
        n = state.sel!.name;
      hooks.commitGrids(
        withGrid(liveGrids(), at.grid, (g) => {
          const { [n]: _gone, ...cells } = g.cells ?? {};
          return { ...g, cells };
        }),
      );
    },
  },
  {
    id: "grid.split",
    title: "Split this cell into its own grid",
    icon: "layoutGrid",
    enabled: () => !!emptyCell(),
    run: () => {
      const gc = emptyCell()!;
      addGrid(() => ({ in: { grid: gc.grid, cell: gc.cell }, rows: [1], cols: [1, 1], gap_mm: [2, 2], cells: {} }));
    },
  },
  ...(
    [
      ["front", "Bring to front", "Ctrl+Shift+]", "toFront"],
      ["forward", "Bring forward (past what it overlaps)", "Ctrl+]", "forward"],
      ["backward", "Send backward (behind what it overlaps)", "Ctrl+[", "backward"],
      ["back", "Send to back", "Ctrl+Shift+[", "toBack"],
    ] as const
  ).map(([move, title, key, icon]) => ({
    id: `z.${move}`,
    title,
    icon: icon as IconName,
    keys: key.includes("Shift") ? [key, key.replace("Shift+]", "}").replace("Shift+[", "{")] : [key], // Shift+] arrives as "}"
    enabled: () => !!state.model && !!zorderEdit(state.model, state.selection, move),
    run: () => {
      const e = zorderEdit(state.model!, state.selection, move);
      if (e) hooks.commit(e);
    },
  })),
  {
    id: "inset",
    title: "Connect inset: a box on the larger plot around the smaller plot's region, joined to it",
    icon: "rect",
    enabled: () => !!state.model && !!insetEdit(state.model, state.selection),
    run: () => {
      const e = insetEdit(state.model!, state.selection);
      if (e) hooks.commit(e);
    },
  },
  {
    id: "export",
    anytime: true,
    title: "Export the figure (PDF, PNG, SVG or TIFF, fonts embedded) beside your script",
    icon: "export",
    keys: ["Ctrl+E"],
    enabled: () => !!host && !!state.model,
    run: () => hooks.exportFigure(),
  },
  {
    id: "compile",
    anytime: true,
    title: "Save and compile: write the layout's module (fig_layout.py) beside your script",
    enabled: () => !!host && !!state.model,
    run: () => hooks.compileLayout(),
  },
  {
    id: "save",
    anytime: true,
    title: "Save the layout (edits are kept in the editor until saved)",
    icon: "save",
    keys: ["Ctrl+S"],
    enabled: () => !!host,
    run: () => host?.post({ type: "save" }),
  },
  {
    id: "undo",
    anytime: true,
    title: "Undo",
    icon: "undo",
    keys: ["Ctrl+Z"],
    enabled: () => !!host,
    run: () => host?.post({ type: "undo" }),
  },
  {
    id: "redo",
    anytime: true,
    title: "Redo",
    icon: "redo",
    keys: ["Ctrl+Shift+Z", "Ctrl+Y"],
    enabled: () => !!host,
    run: () => host?.post({ type: "redo" }),
  },
  {
    id: "snap",
    anytime: true,
    title: "Snap to edges and centres (Alt overrides)",
    icon: "snap",
    keys: ["S"],
    active: () => state.snap,
    run: () => {
      state.snap = !state.snap;
    },
  },
  {
    id: "rulers",
    anytime: true,
    title: "Rulers (drag a guide out of a ruler; back onto it to remove)",
    icon: "ruler",
    keys: ["Shift+R", "Ctrl+R"],
    active: () => state.rulers,
    run: () => {
      state.rulers = !state.rulers;
      app.classList.toggle("rulers", state.rulers);
      invalidate();
    },
  },
  {
    id: "mmGrid",
    anytime: true,
    title: "Millimetre grid over the figure",
    icon: "mmGrid",
    keys: ["Shift+G", "Ctrl+'"],
    active: () => state.mmGrid,
    run: () => {
      state.mmGrid = !state.mmGrid;
      invalidate();
    },
  },
  {
    id: "guide.delete",
    anytime: true,
    title: "Delete this guide",
    icon: "trash",
    enabled: () => state.guideMenu >= 0,
    run: () => {
      state.rulerGuides = state.rulerGuides.filter((_, i) => i !== state.guideMenu);
      state.guideMenu = -1;
      invalidate();
    },
  },
  {
    id: "guides.clear",
    anytime: true,
    title: "Clear all ruler guides",
    enabled: () => state.rulerGuides.length > 0,
    run: () => {
      state.rulerGuides = [];
      invalidate();
    },
  },
  {
    id: "fit",
    anytime: true,
    title: "Fit page",
    icon: "fit",
    keys: ["Shift+1", "Ctrl+0"],
    enabled: () => !!state.model,
    run: () => fitView(),
  },
  {
    id: "zoomIn",
    anytime: true,
    title: "Zoom in",
    icon: "zoomIn",
    keys: ["Ctrl+="],
    run: () => zoomTo(state.view.zoom * 1.25),
  },
  {
    id: "zoomOut",
    anytime: true,
    title: "Zoom out",
    icon: "zoomOut",
    keys: ["Ctrl+-"],
    run: () => zoomTo(state.view.zoom / 1.25),
  },
  { id: "zoom100", anytime: true, title: "Zoom to true size (100 %)", keys: ["Ctrl+1"], run: () => zoomTo(TRUE_SIZE) },
  {
    id: "enter",
    title: "Edit inside the selected panel",
    icon: "enter",
    keys: ["Enter"],
    enabled: () => state.sel?.kind === "group",
    run: () => hooks.goInto(state.sel!),
  },
  {
    id: "trim",
    title: "Trim the page to its content (1 mm margin)",
    icon: "fit",
    enabled: () => !!state.model,
    run: () => trimPage("both"),
  },
  {
    id: "trim.x",
    title: "Trim the page width only to its content",
    icon: "fit",
    enabled: () => !!state.model,
    run: () => trimPage("x"),
  },
  {
    id: "trim.y",
    title: "Trim the page height only to its content",
    icon: "fit",
    enabled: () => !!state.model,
    run: () => trimPage("y"),
  },
  {
    id: "crop",
    anytime: true,
    title: "Crop the plot: drag its edges or corners (Esc: done)",
    icon: "crop",
    keys: ["C"],
    enabled: () => !!state.model && !!cropTarget(state.model, state.selection),
    active: () => state.cropping,
    run: () => {
      state.cropping = !state.cropping;
      invalidate();
    },
  },
  {
    id: "up",
    anytime: true,
    title: "Up one level / deselect",
    icon: "up",
    keys: ["Escape"],
    enabled: () => !!state.sel || !!state.entered || !!state.grid || state.tool !== "select" || state.cropping,
    run: () => {
      if (state.cropping) state.cropping = false;
      else if (state.tool !== "select") state.tool = "select";
      else if (state.entered) {
        // up one level: the entered group, selected
        const g = state.model ? groupNamed(state.model, state.entered) : null;
        hooks.enter(g?.group ?? null, g);
      } else {
        select(null);
        hooks.selectGrid(null);
      }
    },
  },
  // arrange (Figma-style keys: Alt+A/D/W/S/H/V align, Alt+Shift+H/V distribute)
  {
    id: "align.left",
    title: "Align left",
    icon: "alignLeft",
    keys: ["Alt+A"],
    enabled: () => state.selection.length > 0,
    run: () => alignTo("left"),
  },
  {
    id: "align.hcenter",
    title: "Align centres horizontally",
    icon: "alignHCenter",
    keys: ["Alt+H"],
    enabled: () => state.selection.length > 0,
    run: () => alignTo("hcenter"),
  },
  {
    id: "align.right",
    title: "Align right",
    icon: "alignRight",
    keys: ["Alt+D"],
    enabled: () => state.selection.length > 0,
    run: () => alignTo("right"),
  },
  {
    id: "align.top",
    title: "Align top",
    icon: "alignTop",
    keys: ["Alt+W"],
    enabled: () => state.selection.length > 0,
    run: () => alignTo("top"),
  },
  {
    id: "align.vcenter",
    title: "Align centres vertically",
    icon: "alignVCenter",
    keys: ["Alt+V"],
    enabled: () => state.selection.length > 0,
    run: () => alignTo("vcenter"),
  },
  {
    id: "align.bottom",
    title: "Align bottom",
    icon: "alignBottom",
    keys: ["Alt+S"],
    enabled: () => state.selection.length > 0,
    run: () => alignTo("bottom"),
  },
  {
    id: "distribute.x",
    title: "Distribute horizontally (equal gaps)",
    icon: "distributeX",
    keys: ["Alt+Shift+H"],
    enabled: () => state.selection.length > 2,
    run: () => arrange((rs) => distribute(rs, "x")),
  },
  {
    id: "distribute.y",
    title: "Distribute vertically (equal gaps)",
    icon: "distributeY",
    keys: ["Alt+Shift+V"],
    enabled: () => state.selection.length > 2,
    run: () => arrange((rs) => distribute(rs, "y")),
  },
  {
    id: "match.w",
    title: "Match widths (axes)",
    icon: "matchW",
    enabled: () => state.selection.filter((i) => i.kind === "Axes").length > 1,
    run: () => arrange((rs) => matchSize(rs, "w"), "frame"),
  },
  {
    id: "match.h",
    title: "Match heights (axes)",
    icon: "matchH",
    enabled: () => state.selection.filter((i) => i.kind === "Axes").length > 1,
    run: () => arrange((rs) => matchSize(rs, "h"), "frame"),
  },
  {
    id: "alignBy",
    anytime: true,
    title: "Align axes by outer edge (labels) instead of frame",
    keys: ["Alt+E"],
    active: () => state.alignBy === "outer",
    run: () => {
      state.alignBy = state.alignBy === "frame" ? "outer" : "frame";
      refreshPanels();
    },
  },
  {
    id: "grid",
    title: "Arrange in grid…",
    icon: "grid",
    keys: ["Ctrl+Alt+G"],
    enabled: () => state.selection.length > 1,
    run: openGrid,
  },
  {
    id: "group",
    title: "Group",
    icon: "group",
    keys: ["Ctrl+G"],
    enabled: () => state.selection.length > 1,
    run: groupSelection,
  },
  {
    id: "ungroup",
    title: "Ungroup",
    icon: "ungroup",
    keys: ["Ctrl+Shift+G"],
    enabled: () => state.selection.length === 1 && state.sel?.kind === "group",
    run: ungroupSelection,
  },
  {
    id: "selectAll",
    anytime: true,
    title: "Select all",
    icon: "selectAll",
    keys: ["Ctrl+A"],
    enabled: () => !!state.model,
    run: () => setSelection(selectable(state.model!)),
  },
  {
    id: "layers",
    anytime: true,
    title: "Show or hide Layers",
    icon: "layers",
    keys: ["Alt+1"],
    active: () => layers.isOpen(),
    run: () => layers.setOpen(!layers.isOpen()),
  },
  {
    id: "inspector",
    anytime: true,
    title: "Show or hide Inspector",
    icon: "sliders",
    keys: ["Alt+2"],
    active: () => inspector.isOpen(),
    run: () => inspector.setOpen(!inspector.isOpen()),
  },
  {
    id: "textStyles",
    anytime: true,
    title: "Text styles (sizes, weights and fonts for all text)",
    icon: "text",
    keys: ["Alt+3"],
    enabled: () => !!state.model,
    run: () => {
      setSelection([]);
      state.grid = null;
      inspector.setOpen(true);
      refreshPanels();
      showSection(inspector.body, "Text styles");
    },
  },
  {
    id: "layout.flip",
    anytime: true,
    title: "Flip to the other layout (compare)",
    icon: "fit",
    keys: ["Ctrl+Shift+L"],
    enabled: () => !!layouts.info && !!flipTarget(layouts.info, layouts.previous),
    run: () => flip((m) => host?.post(m)),
  },
  {
    id: "palette",
    anytime: true,
    title: "Command palette",
    icon: "command",
    keys: ["Ctrl+K"],
    run: () => openPalette(paletteExtras),
  },
  {
    id: "help",
    anytime: true,
    title: "Keyboard shortcuts",
    icon: "help",
    keys: ["?"],
    run: () => openShortcuts(GESTURES),
  },
]);

const GESTURES: Array<[string, string]> = [
  ["Move a panel or axes", "Drag"],
  ["Edit inside a panel", "Double-click"],
  ["Nudge 0.1 mm (1 mm)", "Arrows (Shift)"],
  ["Straight move / keep proportions", "Shift-drag"],
  ["Ignore snapping", "Alt-drag"],
  ["Zoom at the pointer", "Ctrl+wheel"],
  ["Pan", "Space-drag / wheel"],
  ["Change a value", "Drag its label"],
  ["Add to / remove from selection", "Shift-click"],
  ["Select by area", "Drag on empty canvas"],
  ["Arrange menu", "Right-click"],
  ["Layout grid around panels", "G, then drag"],
  ["Resize grid rows or columns", "Drag the gap between cells"],
  ["Put a panel in a cell (swap if taken)", "Drag it onto the cell"],
  ["Take a panel out of its grid", "Drag it off the grid"],
  ["Add a guide (rulers on)", "Drag out of a ruler"],
  ["Remove a guide", "Drag it onto its ruler / right-click"],
];

/** Palette entries besides commands: jump to any panel or object by name. */
function paletteExtras(): PaletteItem[] {
  // no figure, no extra commands
  const m = state.model;
  if (!m) return [];
  return [
    // every text style preset
    ...textPresets(state.text.presets).map((p): PaletteItem => ({
      title: `Text style: ${p.name}`,
      hint: p.builtin ? "preset" : "your preset",
      icon: "text",
      run: () => hooks.commit(presetEdit(p)),
    })),
    // every journal page width
    ...state.text.presets
      .filter((p) => p.page)
      .flatMap((p) =>
        Object.entries(p.page!.widths_mm).map(([size, mm]): PaletteItem => ({
          title: `Page: ${p.name} ${size} (${mm} mm)`,
          hint: "journal width",
          icon: "fit",
          run: () => pageTo(mm, m.page.h, { name: p.name, size, maxHeight: p.page!.max_height_mm }),
        })),
      ),
    // the other layouts of this figure
    ...(layouts.info?.layouts ?? [])
      .filter((l) => l.path !== layouts.info!.current)
      .map((l): PaletteItem => ({
        title: `Layout: ${l.name}`,
        hint: "switch",
        icon: "fit",
        run: () => {
          layouts.previous = layouts.info!.current;
          host?.post({ type: "switchLayout", path: l.path });
        },
      })),
    // every panel and target, to jump to
    ...m.groups.map((g): PaletteItem => ({
      title: `Go to ${g.name}`,
      icon: "group",
      run: () => {
        hooks.enter(null);
        select(g);
      },
    })),
    ...m.targets.map((t): PaletteItem => ({
      title: `Go to ${t.name}`,
      hint: t.group ?? "",
      icon: "axes",
      run: () => hooks.enter(t.group, t),
    })),
  ];
}

// --- the floating layout ----------------------------------------------------------------------------------------------
const tools = toolbar(
  [
    "tool.select",
    "tool.pan",
    "tool.grid",
    "|",
    "tool.line",
    "tool.arrow",
    "tool.rect",
    "tool.ellipse",
    "tool.text",
    "|",
    "undo",
    "redo",
    "|",
    "snap",
    "rulers",
    "mmGrid",
    "|",
    "enter",
    "up",
  ],
  "top",
);
const views = toolbar(["save", "export", "|", "layers", "inspector", "textStyles", "|", "palette", "help"], "topright");
const zoom = zoomPill(zoomPct, [
  ["Fit page", () => run("fit")],
  ["50 %", () => zoomTo(TRUE_SIZE / 2)],
  ["100 %", () => zoomTo(TRUE_SIZE)],
  ["200 %", () => zoomTo(TRUE_SIZE * 2)],
  ["400 %", () => zoomTo(TRUE_SIZE * 4)],
]);
const brand = el("div", "float brand");
const layoutPill = switcher((m) => host?.post(m));
brand.append(el("span", "", "panelist"), layoutPill);
const grids = gridBar(
  (after) => hooks.commitGrids(after),
  (after) => {
    // the gap being typed: show what would not fit
    // the grids as typed, and what would not fit in them
    const m = state.model;
    state.gridDraft = after;
    // redraw with the draft and its problem cells
    state.roomProblems = after && m ? roomProblems(m, m.grids, after) : null;
    invalidate();
  },
);
app.append(progress, brand, tools, views, layers.root, inspector.root, zoom, status, readoutPill, grids.root);
view.addEventListener("pointermove", (e) => {
  // no figure: no readout
  if (!state.model) return;
  // the pointer in page mm, and the readout of what lies there
  const r = view.getBoundingClientRect(),
    [x, y] = toMm(state.view, e.clientX - r.left, e.clientY - r.top);
  readoutPill.textContent = readout(state.model, x, y);
  readoutPill.classList.add("on");
});
view.addEventListener("pointerleave", () => readoutPill.classList.remove("on"));

// --- canvas sizing, painting, events --------------------------------------------------------------------------------
function resizeCanvas(): void {
  // the canvas's pixel size matches its size on screen times the device pixel ratio; drawing stays in CSS pixels
  const r = view.getBoundingClientRect(),
    dpr = window.devicePixelRatio || 1;
  view.width = Math.round(r.width * dpr);
  view.height = Math.round(r.height * dpr);
  // one CSS pixel is dpr device pixels
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  // the first fit waits for a model
  if (state.model && !state.fitted) fitView(false);
  invalidate();
}

onPaint(() => {
  // the canvas is drawn at its size on screen
  const r = view.getBoundingClientRect();
  paint(ctx, r.width, r.height);
  // the zoom pill and the grid bar follow the view
  (zoom as HTMLDivElement & { sync: () => void }).sync();
  grids.sync(r.top, r.left);
});

/** VS Code binds undo/redo and save keys itself (on the text document); handling them here too would undo twice. */
const vscodeOwnsKey = (e: KeyboardEvent) =>
  host?.kind === "vscode" && (e.ctrlKey || e.metaKey) && ["z", "y", "s"].includes(e.key.toLowerCase());

attach(view, hooks);
window.addEventListener("resize", resizeCanvas);
window.addEventListener("keydown", (e) => {
  if ((e.target as HTMLElement)?.closest?.("input, textarea, select, .palette") || vscodeOwnsKey(e)) return; // typing in a field
  if (handleKey(e)) e.preventDefault();
});

const connected = connectHost((h) => {
  // messages from the host
  host = h;
  h.onMessage(async (msg) => {
    // a render, a busy note, the layout list
    if (msg.type === "render") await onRender(msg.render, msg.seq ?? 0);
    else if (msg.type === "busy") setBusyStatus(msg.text);
    else if (msg.type === "layouts") {
      layouts.info = msg;
      layoutPill.sync();
    }
    // a check result: shown in the Check section, with nothing selected so the Page sections show
    else if (msg.type === "preflight") {
      state.preflight.result = msg.result;
      setStatus(
        msg.result.issues.length
          ? `${msg.result.issues.length} to check for ${msg.result.journal}`
          : `Meets ${msg.result.journal}'s rules`,
      );
      // open the inspector on the Check section
      setSelection([]);
      state.grid = null;
      inspector.setOpen(true);
      refreshPanels();
      showSection(inspector.body, "Check");
    }
    // an export: the file's name, and whether it was already there
    else if (msg.type === "exported") {
      const name = msg.path.split(/[\\/]/).pop();
      state.exporting.replace = msg.exists ? msg.path : null;
      if (msg.exists) {
        // ask in the Export section before replacing it
        // already there: the Export section asks to replace it
        setStatus(`${name} exists`);
        setSelection([]);
        state.grid = null;
        inspector.setOpen(true);
        refreshPanels();
        showSection(inspector.body, "Export");
      } else {
        // saved: say where and how big
        setStatus("Rendered");
        toast(`Saved ${name} (${Math.round((msg.bytes ?? 0) / 1024)} kB) beside your script`);
        // the export panel shows its normal state again
        refreshPanels();
      }
    }
    // a compile: name the files it wrote
    else if (msg.type === "compiled") {
      setStatus("Rendered");
      toast(`Saved the layout and wrote ${msg.written.map((p) => p.split(/[\\/]/).pop()).join(" and ")}`);
    } else if (msg.type === "error") {
      // the server refused an edit: the editor is no longer busy
      state.busy = false;
      afterRender = null; // what it would have selected never came
      dropWaiting(); // nor what waited for it: the message comes first
      state.gridDraft = state.fitPreview = null;
      app.classList.remove("busy");
      setStatus("Stopped: see the message"); // also ends a busy counter
      toast(msg.message, "error");
      invalidate();
    } else if (msg.type === "selftest") {
      // each wait for a render times out with the step's name, so a stuck step reports instead of hanging
      let step = "start";
      /** Wait for the next render; fails after 20 s naming the step, so a stuck step reports instead of hanging. */
      const next = (label = "render") => {
        // the step's name goes into a timeout error
        step = label;
        return new Promise<number>((res, rej) => {
          // the render resolves this wait; a timer fails it after 20 s
          renderWaiters.push(res);
          setTimeout(() => rej(new Error(`no render within 20 s at step "${label}"`)), 20000);
        });
      };
      try {
        // test the code that was meant: a host setting (VS Code's panelist.pythonPath) can point at another tree
        if (msg.engine && state.engine?.source !== msg.engine) {
          throw new Error(`engine is ${state.engine?.source ?? "unknown"}, expected ${msg.engine}`);
        }
        const metrics = {
          engine: state.engine,
          ...(await runSelfTest(view, msg.group, msg.dx_mm, msg.dy_mm, next, () => firstViewMs)),
        };
        if (msg.show === "contextmenu") {
          // the right-click menu at the selection, for a screenshot
          const r = view.getBoundingClientRect(),
            b = selectionBounds()!;
          hooks.contextMenu(
            r.left + (b.x + b.w / 2) * state.view.zoom + state.view.ox,
            r.top + (b.y + b.h / 2) * state.view.zoom + state.view.oy,
          );
        } else if (msg.show) run(msg.show); // e.g. open the palette or the grid popover
        // the timings go back to the host
        h.post({ type: "metrics", metrics });
      } catch (err) {
        // a failure goes back too, with the step, the selection and the groups at the time
        h.post({
          type: "metrics",
          metrics: {
            error: String(err),
            step,
            stack: (err as Error).stack ?? "",
            selection: state.selection.map((i) => i.name),
            groups: state.model?.groups.map((g) => [g.name, g.members]),
            panel_trace: panelTrace,
          },
        });
      }
    }
  });
  // fit the canvas, then ask for the first render at the width the window needs
  resizeCanvas();
  setStatus("Building the figure…");
  // tell the host the editor is ready, at the width it wants
  h.post({ type: "ready", width_px: wantedWidth() });
  changed();
});
if (!connected) toast("No host: open this page from VS Code or with `panelist edit`.", "error");
