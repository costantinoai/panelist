// Scripted interaction used to measure the editor on a real figure (both hosts run the same script).
// It drives the canvas only through real DOM events, so it exercises the code a user exercises.
import { isMac, run } from "./commands";
import { HANDLE_AT, rect, toScreen } from "./geometry";
import { DEFAULT_GAP, gridBoxes, tracks, type LayoutGrid } from "./grids";
import { conflicts, drawnGrid } from "./gridtool";
import type { Rect } from "./protocol";
import { arrangeRect, groupNamed, handleRect, panelItems, selectable, state, type Item } from "./state";

const frame = () => new Promise<number>((r) => requestAnimationFrame(r));

/** Drag from (x0, y0) to (x1, y1) in `steps` pointer moves, one per frame; returns frame times (ms). */
async function drag(
  view: HTMLCanvasElement,
  x0: number,
  y0: number,
  x1: number,
  y1: number,
  steps = 60,
): Promise<number[]> {
  // one pointer event at a screen point, as the browser would send it
  const ev = (type: string, x: number, y: number) =>
    view.dispatchEvent(new PointerEvent(type, { clientX: x, clientY: y, pointerId: 1, button: 0, bubbles: true }));
  // press, then one move per frame along the straight line, timing each frame, then release at the end
  ev("pointerdown", x0, y0);
  // the frame times between moves, starting from the frame after the press
  const gaps: number[] = [];
  let last = await frame();
  // each step moves the pointer one sixtieth of the way (or 1/steps), one frame apart
  for (let i = 1; i <= steps; i++) {
    ev("pointermove", x0 + ((x1 - x0) * i) / steps, y0 + ((y1 - y0) * i) / steps);
    // the time since the last frame is one frame's length
    const now = await frame();
    gaps.push(now - last);
    last = now;
  }
  // let go where the drag ends, and hand back the frame times
  ev("pointerup", x1, y1);
  return gaps;
}

const pct = (xs: number[], p: number) => [...xs].sort((a, b) => a - b)[Math.floor((xs.length - 1) * p)];

/** Every grid step's panel geometry (frame or box, mm) and the render scale: kept for diagnosing a failed check. */
export const panelTrace: { step: string; px_per_mm: number; geometry: Record<string, unknown> }[] = [];

/** What every stage of the self-test shares: the canvas, where it sat on screen when the test began, and helpers
 *  that turn page millimetres into pointer positions and wait for the editor. */
interface Ctx {
  view: HTMLCanvasElement;
  r: DOMRect;
  /** Resolves with the commit-to-view time of the next render. */
  nextRender: (label?: string) => Promise<number>;
  /** The screen point at the centre of a box given in page millimetres. */
  center: (b: { x: number; y: number; w: number; h: number }) => number[];
  /** Wait until no edit is in flight, follow-up edits included. */
  idle: () => Promise<void>;
  /** Click a panel by name (Shift-click adds it to the selection). */
  click: (name: string, shift: boolean) => Promise<void>;
}

/** Build the shared context once the first render is on screen, measuring the canvas's place at that moment. */
function makeContext(view: HTMLCanvasElement, nextRender: (label?: string) => Promise<number>): Ctx {
  const r = view.getBoundingClientRect();
  /** The screen point at the centre of a box given in page millimetres. */
  const center = (b: { x: number; y: number; w: number; h: number }) => {
    // the box's centre, moved from the page to the screen and then into window coordinates
    const s = toScreen(state.view, b);
    return [r.left + s.x + s.w / 2, r.top + s.y + s.h / 2];
  };

  /** Wait until no edit is in flight, follow-up edits included (a moved or resized panel is put back at its place in
   *  its cell by a second edit): the next gesture would otherwise be dropped. */
  const idle = async () => {
    for (let n = 0; n < 15; n = state.busy ? 0 : n + 1) await frame();
  };
  /** Press and release on the centre of a panel, as a click or Shift-click does, then let one frame pass. */
  const click = async (name: string, shift: boolean) => {
    // a press and release at the panel's centre, with Shift when adding
    const it = state.model!.groups.find((x) => x.name === name)!;
    const [x, y] = center(it.box);
    // both events go to the canvas, as a real click would, then one frame lets the editor react
    view.dispatchEvent(
      new PointerEvent("pointerdown", {
        clientX: x,
        clientY: y,
        pointerId: 1,
        button: 0,
        shiftKey: shift,
        bubbles: true,
      }),
    );
    view.dispatchEvent(new PointerEvent("pointerup", { clientX: x, clientY: y, pointerId: 1, bubbles: true }));
    // one frame lets the editor react
    await frame();
  };
  return { view, r, nextRender, center, idle, click };
}

/** Stage 1: click a whole group to select it (timed), then drag it by (dx, dy) mm and time the frames and the
 *  release-to-view delay. */
async function moveStage(c: Ctx, group: string, dxMm: number, dyMm: number) {
  const { view, center, nextRender } = c;
  // press on the group's centre and time how long the selection takes to show
  const g = state.model!.groups.find((x) => x.name === group)!;
  const [cx, cy] = center(g.box);
  // the time from the press to the frame that shows it
  const t0 = performance.now();
  view.dispatchEvent(
    new PointerEvent("pointerdown", { clientX: cx, clientY: cy, pointerId: 1, button: 0, bubbles: true }),
  );
  // one frame later the selection must be shown
  await frame();
  const clickToSelect = performance.now() - t0;
  // the press must have selected exactly the group asked for
  if (state.sel?.name !== group) throw new Error(`expected selection ${group}, got ${state.sel?.name}`);
  // release, then drag the selected group and time the frames and the render that follows
  view.dispatchEvent(new PointerEvent("pointerup", { clientX: cx, clientY: cy, pointerId: 1, bubbles: true }));
  const moved = nextRender("group move");
  // the drag moves by (dx, dy) mm, converted to screen pixels at the current zoom
  const moveGaps = await drag(view, cx, cy, cx + dxMm * state.view.zoom, cy + dyMm * state.view.zoom);
  const moveMs = await moved;
  // the engine's own timings for that render, kept for the report
  const moveTiming = { ...state.model!.timing };
  return { clickToSelect, moveGaps, moveMs, moveTiming };
}

/** Stage 2: enter panel b, select its largest plot and narrow it by 8 mm with the east handle (narrower always
 *  fits, also in a grid cell); checks that the resize committed. */
async function resizeStage(c: Ctx) {
  const { view, r, center, nextRender } = c;
  // panel b's largest plot is the one to resize
  const inB = groupNamed(state.model!, "panel_b")?.targets ?? [];
  const ax = state
    .model!.targets.filter((t) => inB.includes(t.name) && t.frame) // panel b's largest plot (not its colorbar)
    .sort((p, q) => q.frame!.w * q.frame!.h - p.frame!.w * p.frame!.h)[0];
  if (!ax) throw new Error("the figure has no panel_b with a plot in it");
  const [ax0, ay0] = center(ax.frame!);
  // double-click enters panel b and selects the plot; note its frame before the resize
  view.dispatchEvent(new MouseEvent("dblclick", { clientX: ax0, clientY: ay0, bubbles: true }));
  await frame();
  const before = state.sel?.frame ? { ...state.sel.frame } : null;
  const f = toScreen(state.view, handleRect(state.sel!)!); // where the editor draws the handles (a fixed-aspect plot: its drawn frame)
  const [hx, hy] = [r.left + f.x + HANDLE_AT.e[0] * f.w, r.top + f.y + HANDLE_AT.e[1] * f.h];
  // drag the east handle 8 mm to the left and time the frames and the render
  const resized = nextRender("axes resize");
  const resizeGaps = await drag(view, hx, hy, hx - 8 * state.view.zoom, hy, 30);
  const resizeMs = await resized;
  // the plot must still be selected and narrower than before
  const after = state.model!.targets.find((t) => t.name === ax.name)!.frame!;
  // the selection and the engine's timings are kept for the report
  const selectedForResize = state.sel?.name;
  const resizeTiming = { ...state.model!.timing };
  // a resize that did not commit, or did not narrow the plot, fails the test
  if (selectedForResize !== ax.name || !before || after.w >= before.w) throw new Error("axes resize did not commit");
  return { before, after, resizeGaps, resizeMs, selectedForResize, resizeTiming };
}

/** Stage 3: leave panel b, select two panels (click, Shift-click), align them left, group them and ungroup them,
 *  timing each step. */
async function arrangeStage(c: Ctx) {
  const { click, idle, nextRender } = c;
  // Escape leaves panel b
  window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  await frame();
  // two stacked panels whose left edges differ, so aligning them left moves one without overlapping
  const groups = state.model!.groups;
  // every pair of panels, and the first pair that fits; their names
  const [pa, pb] = groups
    .flatMap((a, i) => groups.slice(i + 1).map((b) => [arrangeRect(a), arrangeRect(b), a, b] as const))
    .find(([ra, rb]) => Math.abs(ra.x - rb.x) > 1 && (ra.y + ra.h <= rb.y || rb.y + rb.h <= ra.y))!
    .slice(2)
    .map((g) => (g as { name: string }).name);
  // click one panel, Shift-click the other; both must then be selected
  await click(pa, false);
  await click(pb, true);
  // exactly those two must be selected, or the align would test something else
  const selectedForAlign = state.selection.map((i) => i.name);
  if (selectedForAlign.length !== 2 || ![pa, pb].every((n) => selectedForAlign.includes(n))) {
    throw new Error(`expected selection ${pa}, ${pb}, got ${selectedForAlign.join(", ")}`);
  }
  // wait for any follow-up edit before the next step
  await idle();
  // align them left and note where their left edges ended up
  let t = performance.now();
  const aligned = nextRender("align left");
  // run the command and time it to the render
  run("align.left");
  const alignMs = await aligned;
  // both left edges, read from the new picture
  const lefts = [pa, pb].map((n) => arrangeRect(state.model!.groups.find((g) => g.name === n)!).x);
  await idle();
  // Ctrl+G groups them; the new group should be selected
  const grouped = nextRender("group");
  // the group is timed from the key press to the frame that shows it
  t = performance.now();
  // with the system's own command key: Cmd on a Mac, Ctrl elsewhere (as the canvas reads shortcuts)
  window.dispatchEvent(new KeyboardEvent("keydown", { key: "g", ctrlKey: !isMac, metaKey: isMac, bubbles: true }));
  // the render, then one frame for it to be shown
  await grouped;
  await frame();
  const groupMs = performance.now() - t;
  // the group just made, if the selection is one
  const newGroup = state.sel?.kind === "group" ? state.sel : null;
  await idle();
  // then ungroup it again and count what stays selected
  const ungrouped = nextRender("ungroup");
  run("ungroup");
  // the render, then one frame for it to be shown
  await ungrouped;
  await frame();
  // how many items are selected once the group is gone
  const afterUngroup = state.selection.length;
  return { selectedForAlign, lefts, alignMs, groupMs, newGroup, afterUngroup };
}

/** Why the grid checks cannot run on this figure, or null when they can. They were written for one figure: free
 *  panels b to e (no layout grid yet), d and e together wider than the page. */
function gridSkipReason(): string | null {
  // the checks need panels b to e free and d with e too wide for the page; else they cannot run here
  const named = (n: string) => groupNamed(state.model!, n);
  const [pd, pe] = [named("panel_d"), named("panel_e")];
  // the first reason that applies, or null when the grid checks can run
  return Object.keys(state.model!.grids).length
    ? "the layout already has a layout grid"
    : !(named("panel_b") && named("panel_c") && pd && pe)
      ? "the figure has no free panels b, c, d and e"
      : pd.box.w + pe.box.w <= state.model!.page.w
        ? "panels d and e fit side by side on the page"
        : null;
}

/** Every panel target's group and geometry (its frame, else its box), by name. */
const panelGeometry = () =>
  Object.fromEntries(
    state.model!.targets.filter((it) => it.group).map((it) => [it.name, { group: it.group, rect: it.frame ?? it.box }]),
  );

/** Tracks whether grid operations keep panels rigid: after each step every target must have moved exactly as its
 *  panel did and kept its size. The worst change seen is kept for the report and for the error message. */
function panelChecker() {
  // the geometry every later step is compared with
  const panelBefore = panelGeometry();
  panelTrace.push({ step: "before", px_per_mm: state.model!.pxPerMm, geometry: panelBefore });
  const stats = { maxSizeChange: 0, maxInternalDrift: 0, worstPanelChange: null as unknown };
  /** Compare every panel target with its geometry before the grid checks; throws when a panel came apart. */
  const checkPanels = (step: string) => {
    // the first target seen of each panel gives that panel's shift; every other target of it must shift the same
    const now = panelGeometry(),
      shifts = new Map<string, [number, number]>();
    panelTrace.push({ step, px_per_mm: state.model!.pxPerMm, geometry: now });
    for (const [name, old] of Object.entries(panelBefore)) {
      // a target that vanished or changed panels means a panel came apart
      if (!now[name] || now[name].group !== old.group) throw new Error(`Lost panel ownership for ${name}`);
      // how far this target moved, and the move of the first target of its panel
      const a = old.rect,
        b = now[name].rect,
        dx = b.x - a.x,
        dy = b.y - a.y;
      if (!shifts.has(old.group!)) shifts.set(old.group!, [dx, dy]);
      const [gx, gy] = shifts.get(old.group!)!;
      // a target must keep its size and move exactly as its panel did
      const sizeChange = Math.max(Math.abs(b.w - a.w), Math.abs(b.h - a.h));
      const drift = Math.max(Math.abs(dx - gx), Math.abs(dy - gy));
      // remember the worst change seen, for the report and the error
      if (sizeChange > stats.maxSizeChange || drift > stats.maxInternalDrift)
        stats.worstPanelChange = { step, name, before: a, after: b, sizeChange, drift, groupShift: [gx, gy] };
      // the largest change and drift so far, across all steps
      stats.maxSizeChange = Math.max(stats.maxSizeChange, sizeChange);
      stats.maxInternalDrift = Math.max(stats.maxInternalDrift, drift);
    }
    // The render model rounds image geometry to 0.1 px and frame geometry to 0.01 mm.
    if (stats.maxSizeChange > 0.15 || stats.maxInternalDrift > 0.15)
      throw new Error(`Grid operation disconnected a panel's children: ${JSON.stringify(stats.worstPanelChange)}`);
  };
  return { checkPanels, stats };
}

/** An action that must be refused: an error toast saying "Not enough room", no edit sent, the layout unchanged. */
async function refused(label: string, act: () => unknown): Promise<string> {
  // clear old messages and note the layout, then act and give the editor time to answer
  document.querySelectorAll(".toast").forEach((t) => t.remove());
  // the model and grids before the action, to compare with afterwards
  const model = state.model,
    grids = JSON.stringify(state.model!.grids);
  // run the action, then wait long enough for a refused edit's message to appear
  await act();
  await new Promise((res) => setTimeout(res, 1500));
  // the action must have shown the room message and left the model and its grids as they were
  const toastText = document.querySelector(".toast.error")?.textContent ?? "";
  if (!/Not enough room/.test(toastText) || state.model !== model || JSON.stringify(state.model!.grids) !== grids) {
    throw new Error(
      `${label} should be refused with a message and change nothing; toast: ${JSON.stringify(toastText)}`,
    );
  }
  // the message without its close button, for the report
  return toastText.replace(/×$/, "").trim();
}

/** The Layers row that shows the item `name`. */
const layerRow = (name: string) =>
  Array.from(document.querySelectorAll<HTMLButtonElement>("button.row")).find(
    (b) => b.querySelector(".name")?.textContent === name,
  )!;

/** Select the children of `inner` (entered via Layers) plus the whole panel `other`, then open Arrange in grid. */
function openArrange(inner: string, other: string): number {
  // enter `inner` from Layers and select all its children, then Shift-click the whole other panel
  layerRow(inner).dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
  run("selectAll");
  layerRow(other).dispatchEvent(new MouseEvent("click", { shiftKey: true, bubbles: true }));
  // Arrange in grid must lift that selection to the two panels and preview them at their own size
  const raw = state.selection.length;
  run("grid");
  // the preview must hold exactly two items
  const panels = state.preview?.size;
  if (panels !== 2) throw new Error(`Arrange in grid should promote the selection to two panels, got ${panels}`);
  // each previewed item must be a whole panel at its own size
  for (const [it, pr] of state.preview!) {
    if (it.kind !== "group" || pr.w !== it.box.w || pr.h !== it.box.h)
      throw new Error("Arrange in grid preview resized a panel");
  }
  // how many items were selected before the dialog lifted them to panels
  return raw;
}

const apply = () => document.querySelector<HTMLButtonElement>(".gridpop .action")!.click();
const escape = () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
const grp = (n: string) => groupNamed(state.model!, n)!;
const boxOf = (n: string) => gridBoxes(state.model!.grids).get(n)!;

/** Undo and redo come from the host (its text history), not from a canvas edit: run `act` and wait for the new model
 *  itself, failing after 20 s. */
async function newModel(label: string, act: () => void): Promise<void> {
  // a new model object means a new render arrived
  const m0 = state.model,
    t = performance.now();
  act();
  // wait frame by frame until the model changes, failing after 20 s
  while (state.model === m0) {
    if (performance.now() - t > 20000) throw new Error(`no render within 20 s at step "${label}"`);
    await frame();
  }
}

/** Press and release on the centre of a group or target by name, then let one frame pass. */
async function pickItem(c: Ctx, name: string): Promise<void> {
  // a group or a target, pressed and released at its centre
  const it = [...state.model!.groups, ...state.model!.targets].find((x) => x.name === name)!;
  // its centre on screen
  const [x, y] = c.center(it.box);
  c.view.dispatchEvent(
    new PointerEvent("pointerdown", { clientX: x, clientY: y, pointerId: 1, button: 0, bubbles: true }),
  );
  c.view.dispatchEvent(new PointerEvent("pointerup", { clientX: x, clientY: y, pointerId: 1, bubbles: true }));
  // one frame lets the editor react
  await frame();
}

/** What the grid stages share besides the context: the panel check, the refusal messages and what the red cells
 *  said while a refused change was still being made. */
interface GridCtx extends Ctx {
  checkPanels: (step: string) => void;
  refusals: Record<string, string>;
  live: Record<string, string[]>;
}

/** Stages 4a and 4b: Arrange in grid refuses panels d and e (too wide side by side, whatever the selection order, and
 *  "fill cells" must not resize them either), and arranges panels b and c, which fit, keeping them intact. */
async function arrangeDialogStage(c: GridCtx) {
  // d and e side by side do not fit the page: the dialog must refuse them
  const rawGridSelection = openArrange("panel_d", "panel_e");
  const fill = document.querySelector<HTMLInputElement>(".gridpop input[type=checkbox]")!;
  fill.checked = true; // "fill cells" must not resize a panel either
  // none of the previewed panels may have changed size
  fill.dispatchEvent(new Event("change"));
  for (const [it, pr] of state.preview!)
    if (pr.w !== it.box.w || pr.h !== it.box.h) throw new Error("Fill resized a panel");
  // applying must be refused with the room message; then close the dialog
  c.refusals.arrange_d_e = await refused("Arranging d and e", apply);
  escape();
  escape();
  // the dialog opens with a shape that fits, and the arrangement keeps b and c intact
  openArrange("panel_b", "panel_c");
  // this time the arrangement goes through; its render is timed and the panels checked
  const arranged = c.nextRender("arrange dialog by group");
  apply();
  // the panels must still be whole
  const groupGridMs = await arranged;
  c.checkPanels("arrange dialog");
  // close what the dialog left open
  escape();
  escape();
  return { rawGridSelection, groupGridMs };
}

/** Stages 4c and 4d: a grid drawn over d and e would put them side by side and is refused; a grid drawn around b and
 *  c (with room to spare below) holds them as they sit. */
async function drawGridStage(c: GridCtx) {
  const { view, r } = c;
  // a grid over the lower half of the page would put d and e side by side: refused
  run("tool.grid");
  const page = state.model!.page,
    lowMm = rect(2, page.h * 0.45, page.w - 4, page.h * 0.5),
    low = toScreen(state.view, lowMm);
  // what that grid would hold (loose Axes count too: earlier steps may have taken panel a apart)
  const refusedDrawCells = Object.keys(
    drawnGrid(lowMm, panelItems(state.model!, selectable(state.model!))).cells ?? {},
  );
  c.refusals.draw_over_d_e = await refused("A grid over d and e", () =>
    drag(view, r.left + low.x, r.top + low.y, r.left + low.x + low.w, r.top + low.y + low.h, 20),
  );
  // a box around b and c with 1 mm around them, 12 mm spare below, kept inside the page on the right
  const bc = [grp("panel_b").box, grp("panel_c").box];
  // the box's corners in mm
  const x0 = Math.min(...bc.map((q) => q.x)) - 1,
    y0 = Math.min(...bc.map((q) => q.y)) - 1;
  const x1 = Math.min(page.w - 0.5, Math.max(...bc.map((q) => q.x + q.w)) + 1),
    y1 = Math.max(...bc.map((q) => q.y + q.h)) + 12;
  // the same box on screen
  const area = toScreen(state.view, rect(x0, y0, x1 - x0, y1 - y0));
  if (state.tool !== "grid") run("tool.grid"); // each draw returns to the select tool
  // record what the editor plans for that box, for diagnosing a failure
  const planned = drawnGrid(rect(x0, y0, x1 - x0, y1 - y0), panelItems(state.model!, selectable(state.model!)));
  // the plan, the page and the two panels are recorded with the step
  panelTrace.push({
    step: "grid draw plan",
    px_per_mm: state.model!.pxPerMm,
    geometry: {
      drag_mm: [x0, y0, x1 - x0, y1 - y0],
      page: page,
      b: grp("panel_b").box,
      c: grp("panel_c").box,
      grid: planned,
      conflicts: conflicts(state.model!, { ...state.model!.grids, planned }),
    },
  });
  // draw it; the new grid must hold exactly b and c
  const drew = c.nextRender("grid draw");
  await drag(view, r.left + area.x, r.top + area.y, r.left + area.x + area.w, r.top + area.y + area.h, 20);
  // the panels must be intact after the draw
  const gridDrawMs = await drew;
  c.checkPanels("grid draw");
  // the grid just drawn is the selected one
  const gname = state.grid!,
    made = state.model!.grids[gname];
  if (
    Object.keys(made.cells ?? {})
      .sort()
      .join() !== "panel_b,panel_c"
  )
    throw new Error(`grid should hold b and c: ${JSON.stringify(made.cells)}`);
  return { refusedDrawCells, gridDrawMs, gname, made };
}

/** Stage 4e: drag the line between the grid's two tracks: 4 mm toward the spare room, then 40 mm back, which must
 *  stop where the first panel still fits its track. */
async function gridLineStage(c: GridCtx, gname: string, made: LayoutGrid) {
  const { view, r } = c;
  // b and c sit one above the other (two rows) or side by side (two columns)
  const axis = made.rows.length > 1 ? "row" : "col",
    ws = axis === "row" ? made.rows : made.cols;
  /** Drag that line by `mm` across it; returns the frame times and the release-to-view time. */
  const lineDrag = async (mm: number, label: string) => {
    // drag across the line only, along the grid's axis
    const l = gridLineAt(gname, axis),
      d = mm * state.view.zoom,
      done = c.nextRender(label);
    // drag 40 steps; hand back the frame times and the render time
    const gaps = await drag(
      view,
      r.left + l.x,
      r.top + l.y,
      r.left + l.x + (axis === "col" ? d : 0),
      r.top + l.y + (axis === "row" ? d : 0),
      40,
    );
    return { gaps, ms: await done };
  };
  // the line exists only with at least two tracks
  if (ws.length < 2) throw new Error(`grid over b and c should have two ${axis}s`);
  // 4 mm toward the spare room is accepted; its timing is reported
  const down = await lineDrag(4, "grid line");
  const lineGaps = down.gaps,
    lineMs = down.ms,
    gridAfter = state.model!.grids[gname];
  c.checkPanels("grid line");
  // 40 mm back would squeeze the first panel: the line must stop where it still fits
  await lineDrag(-40, "grid line clamp");
  c.checkPanels("grid line clamp");
  // the tracks' sizes now, rounded to 0.01 mm
  const cellAfterClamp = trackSizes(gname, axis);
  // the panel in the first cell must still fit its track
  const firstPanel = grp(
    Object.entries(state.model!.grids[gname].cells!).find(([, c]) => c[0] === 0 && c[1] === 0)![0],
  );
  // the size the panel needs along that axis
  const need = axis === "row" ? firstPanel.box.h : firstPanel.box.w;
  if (cellAfterClamp[0] + 0.05 < need)
    throw new Error(`line drag squeezed ${firstPanel.name}: ${cellAfterClamp[0]} < ${need}`);
  // the panel, what it needs and what the tracks are now, for the report
  const clamp = { panel: firstPanel.name, needs_mm: Math.round(need * 100) / 100, track_mm_after: cellAfterClamp };
  return { lineGaps, lineMs, gridAfter, clamp, firstPanel };
}

/** Where the line between a grid's first two tracks is on screen now, at the middle of the grid's other side. */
function gridLineAt(gname: string, axis: "row" | "col") {
  // the first track's end plus half a gap is the line, taken at the middle of the grid's other side
  const g = state.model!.grids[gname],
    bx = gridBoxes(state.model!.grids).get(gname)!,
    [gx, gy] = g.gap_mm ?? DEFAULT_GAP;
  // the first track's start and size along the grid's axis
  const t = axis === "row" ? tracks(bx.y, bx.h, g.rows, gy)[0] : tracks(bx.x, bx.w, g.cols, gx)[0];
  // the point on the line, on screen
  return toScreen(
    state.view,
    axis === "row"
      ? rect(bx.x + bx.w / 2, t[0] + t[1] + gy / 2, 0, 0)
      : rect(t[0] + t[1] + gx / 2, bx.y + bx.h / 2, 0, 0),
  );
}

/** A grid's track sizes along its axis now, rounded to 0.01 mm. */
function trackSizes(gname: string, axis: "row" | "col"): number[] {
  // the grid, its box and its gaps now
  const g = state.model!.grids[gname],
    bx = gridBoxes(state.model!.grids).get(gname)!,
    [gx, gy] = g.gap_mm ?? DEFAULT_GAP;
  // the tracks' starts and sizes along the grid's axis
  const t = axis === "row" ? tracks(bx.y, bx.h, g.rows, gy) : tracks(bx.x, bx.w, g.cols, gx);
  return t.map(([, sz]) => Math.round(sz * 100) / 100);
}

/** A small drag of a panel inside its own cell shifts it and keeps it in the grid. */
async function shiftInCellStage(c: GridCtx, gname: string, firstPanel: Item) {
  // drag the first panel 2 mm right inside its cell; it must stay in the grid
  run("tool.select");
  const first = firstPanel.name,
    xBefore = firstPanel.box.x,
    [fx, fy] = c.center(firstPanel.box);
  // drag 2 mm to the right and wait for the render
  const shifted = c.nextRender("shift in cell");
  await drag(c.view, fx, fy, fx + 2 * state.view.zoom, fy, 10);
  await shifted;
  // how far the panel moved, and whether it still has its cell
  const shift = {
    item: first,
    dx_mm: grp(first).box.x - xBefore,
    still_in_cell: !!state.model!.grids[gname].cells?.[first],
  };
  c.checkPanels("shift in cell");
  return shift;
}

/** Stage 4f: a cell squeezed by hand (here: a 30 mm gap) is refused; while typing, the cells that would not fit go
 *  red, which is recorded in `live`. */
async function gapStage(c: GridCtx, gname: string): Promise<void> {
  // the grid's bar shows its gap field
  state.grid = gname;
  const gapInput = document.querySelector<HTMLInputElement>(".gridbar input")!;
  // type a 30 mm gap: it must be refused
  c.refusals.gap_30mm = await refused("A 30 mm gap", async () => {
    gapInput.value = "30";
    gapInput.dispatchEvent(new Event("input")); // typing: the cells that would not fit go red
    // one frame later the red cells are listed: keep what they said, then commit
    await frame();
    c.live.gap_30mm = (state.roomProblems ?? []).map((p) => p.text);
    gapInput.dispatchEvent(new Event("change"));
  });
}

/** Stage 4g: add an empty row (the grid grows when a split would squeeze b or c), fit the grid to its panels, then
 *  stack a new grid below it. */
async function fitStage(c: GridCtx, gname: string) {
  // the grid's area in mm², to see that fitting shrinks it
  const areaOf = () => {
    const b = gridBoxes(state.model!.grids).get(gname)!;
    return b.w * b.h;
  };
  // add an empty row, then fit the grid to its panels
  const added = c.nextRender("grid add row");
  run("grid.rowAdd");
  // the panels must still be whole
  await added;
  c.checkPanels("grid add row");
  // the grid's area before fitting, to compare with after
  const areaBefore = areaOf();
  // fit and time it
  const fitted = c.nextRender("grid fit");
  // run it and time the render
  run("grid.fit");
  const fitMs = await fitted;
  c.checkPanels("grid fit");
  // the area before and after, the time, and the new tracks, for the report
  const fit = {
    area_mm2_before: Math.round(areaBefore),
    area_mm2_after: Math.round(areaOf()),
    release_to_view_ms: fitMs,
    tracks: { rows: state.model!.grids[gname].rows, cols: state.model!.grids[gname].cols },
  };
  // stack a new grid below this one, for the undo check
  const stacked = c.nextRender("grid stack");
  // wait for it to be drawn
  run("grid.stackBelow");
  await stacked;
  return fit;
}

/** Stage 4h: undo and redo restore whole, consistent layouts. */
async function undoStage(c: GridCtx) {
  // undo must take the stacked grid away; redo must bring back exactly the same grids
  const withStack = JSON.stringify(state.model!.grids),
    beforeStackCount = Object.keys(state.model!.grids).length - 1;
  await newModel("undo", () => run("undo"));
  // the number of grids after the undo, then redo
  const undoGrids = Object.keys(state.model!.grids).length;
  await newModel("redo", () => run("redo"));
  // the undo must have removed exactly one grid, and the redo restored the same grids
  const undo = {
    grids_after_undo: undoGrids,
    expected: beforeStackCount,
    redo_restores: JSON.stringify(state.model!.grids) === withStack,
  };
  if (undoGrids !== beforeStackCount || !undo.redo_restores) throw new Error(`undo/redo: ${JSON.stringify(undo)}`);
  // the panels must be whole after all this
  c.checkPanels("undo redo");
  return undo;
}

/** Drag a grid's bottom-left corner by `dmm` outward (grid_1 sits against the right edge of the page, where panel
 *  b's labels already reach), waiting for the render named `label` when one is given. */
async function corner(c: GridCtx, n: string, dmm: number, label: string): Promise<void> {
  const { view, r } = c;
  // select the grid, then drag its bottom-left corner down and to the left
  escape();
  state.grid = n;
  await frame();
  const b = boxOf(n),
    p = toScreen(state.view, rect(b.x, b.y + b.h, 0, 0)),
    d = dmm * state.view.zoom;
  // the corner on screen, and the drag in screen pixels
  const done = label ? c.nextRender(label) : null;
  // wait for the render only when the caller named one
  await drag(view, r.left + p.x, r.top + p.y, r.left + p.x - d, r.top + p.y + d, 12);
  // drag 12 steps down and to the left, then wait for its render if asked
  if (done) await done;
}

/** Stage 4i, first part: grow the grid by its corner, then shrink it onto its panels, which is refused. While the
 *  shrink is still being dragged the problem cells must be listed and drawn in the warning colour. */
async function gridBoxStage(c: GridCtx, gname: string) {
  const { view, r, live } = c;
  // grow the grid by 4 mm
  const before4i = boxOf(gname);
  await corner(c, gname, 4, "grid box grow");
  // the grid's box after growing
  const grown = boxOf(gname);
  c.refusals.box_shrink = await refused("Shrinking the grid onto its panels", async () => {
    // drag the corner 30 mm up and right, one frame per step, without releasing yet
    escape();
    state.grid = gname;
    await frame();
    // the bottom-left corner on screen; each step of the drag moves a fraction of 30 mm
    const b = boxOf(gname),
      p = toScreen(state.view, rect(b.x, b.y + b.h, 0, 0)),
      d = 30 * state.view.zoom;
    /** A pointer event `k` steps along the diagonal from the grid's corner. */
    const at = (k: number) => ({
      clientX: r.left + p.x + d * k,
      clientY: r.top + p.y - d * k,
      pointerId: 1,
      button: 0,
      bubbles: true,
    });
    // press, then move one frame per step
    view.dispatchEvent(new PointerEvent("pointerdown", at(0)));
    for (let i = 1; i <= 12; i++) {
      view.dispatchEvent(new PointerEvent("pointermove", at(i / 12)));
      await frame();
    }
    live.box_shrink = (state.roomProblems ?? []).map((q) => q.text); // still dragging: red cells, not yet refused
    // and they are drawn: the first problem cell's outline on the canvas is the warning colour
    const first = state.roomProblems?.[0];
    if (first) {
      const s = toScreen(state.view, first.rect),
        k = view.width / view.getBoundingClientRect().width;
      // the canvas pixels at the left edge of that cell, halfway down, in device pixels
      const px = view
        .getContext("2d")!
        .getImageData(Math.round(s.x * k) - 2, Math.round((s.y + s.h / 2) * k) - 2, 5, 5).data;
      let red = false;
      // is any of those pixels the warning red?
      for (let i = 0; i < px.length; i += 4) red ||= px[i] > 190 && px[i + 1] < 110 && px[i + 2] < 120;
      live.drawn = [String(red)];
    }
    // let go: this is when the change is refused
    view.dispatchEvent(new PointerEvent("pointerup", at(1)));
  });
  // both refused changes must have shown their problem cells while they were made, and in red
  if (!live.gap_30mm?.length || !live.box_shrink?.length || live.drawn?.[0] !== "true")
    throw new Error(`no live room feedback: ${JSON.stringify(live)}`);
  return { before4i, grown };
}

/** Stage 4i, second part: add a row, span a panel down and back, split the empty cell into its own grid
 *  (right-click on it), then take the spanned panel out of the grid. */
async function spanSplitReleaseStage(c: GridCtx, gname: string) {
  const { view, r } = c;
  // add a row so a panel in the second row can span down into it
  state.grid = gname;
  // add the row and wait for it
  const rowAdded = c.nextRender("add row for span");
  run("grid.rowAdd");
  await rowAdded;
  // the panel in the second row spans down, then back
  const spanItem = Object.entries(state.model!.grids[gname].cells!).find(([, c]) => c[0] === 1)![0];
  await pickItem(c, spanItem);
  // span it down and note its cell
  const spanned = c.nextRender("span down");
  run("grid.spanDown");
  // wait for the render, then read the panel's cell
  await spanned;
  const spanCell = [...state.model!.grids[gname].cells![spanItem]];
  // then back to one cell
  const unspanned = c.nextRender("unspan");
  run("grid.unspan");
  // the panels must be back as they were
  await unspanned;
  c.checkPanels("span and back");
  // right-click the middle of the empty last row and split that cell into its own grid
  const empty = gridBoxes(state.model!.grids).get(gname)!,
    emptyRow = state.model!.grids[gname].rows.length - 1;
  // the empty row's start and height
  const [ey0, eh] = tracks(
    empty.y,
    empty.h,
    state.model!.grids[gname].rows,
    (state.model!.grids[gname].gap_mm ?? DEFAULT_GAP)[1],
  )[emptyRow];
  // its centre on screen; Escape first so no item is selected
  const ep = toScreen(state.view, rect(empty.x + empty.w / 2, ey0 + eh / 2, 0, 0));
  escape();
  // the right-click marks that cell; the split command then splits it
  view.dispatchEvent(new MouseEvent("contextmenu", { clientX: r.left + ep.x, clientY: r.top + ep.y, bubbles: true }));
  await frame();
  // split the marked cell and wait for the render
  const splitDone = c.nextRender("split cell");
  run("grid.split");
  await splitDone;
  // close the menu
  escape();
  // the split made a child grid; then the spanned panel is taken out of the grid
  const splitChild = Object.entries(state.model!.grids).find(([, g]) => g.in?.grid === gname)?.[0] ?? null;
  await pickItem(c, spanItem);
  // take the spanned panel out of the grid
  const released = c.nextRender("take out of grid");
  run("grid.release");
  await released;
  // it must no longer have a cell
  const releasedOk = !state.model!.grids[gname].cells?.[spanItem];
  c.checkPanels("release");
  return { spanCell, splitChild, releasedOk };
}

/** Stage 4i, last part: delete the grid that other grids hang on; those grids must keep their boxes. */
async function deleteGridStage(c: GridCtx, gname: string) {
  // the grids that hang on this one, and where they are now
  const kids = Object.entries(state.model!.grids)
    .filter(([, g]) => g.anchor?.to === gname || g.in?.grid === gname)
    .map(([n]) => n);
  const kidBoxes = Object.fromEntries(kids.map((n) => [n, boxOf(n)]));
  // select the grid and delete it
  escape();
  escape();
  state.grid = gname;
  // delete it and wait for the render
  const deleted = c.nextRender("delete grid with children");
  run("grid.delete");
  await deleted;
  // each must still exist, within 0.05 mm of where it was
  const kidsKept = kids.every((n) => {
    // each child's box now, compared with before
    const b = gridBoxes(state.model!.grids).get(n),
      o = kidBoxes[n];
    return !!b && Math.abs(b.x - o.x) + Math.abs(b.y - o.y) + Math.abs(b.w - o.w) + Math.abs(b.h - o.h) < 0.05;
  });
  return { kids, kidsKept };
}

/** Stage 4i as a whole: the remaining grid actions, as a user does them, checked together at the end. */
async function gridActionsStage(c: GridCtx, gname: string) {
  // the three parts in order, then one check of everything they did
  const { before4i, grown } = await gridBoxStage(c, gname);
  const { spanCell, splitChild, releasedOk } = await spanSplitReleaseStage(c, gname);
  const { kids, kidsKept } = await deleteGridStage(c, gname);
  // what the three parts did, in one record
  const gridActions = {
    box_before: before4i,
    box_grown: grown,
    span_cell: spanCell,
    split_child: splitChild,
    released: releasedOk,
    deleted: !(gname in state.model!.grids),
    children: kids,
    children_kept_their_boxes: kidsKept,
  };
  // each part must have done what it should; else the whole record is in the error
  if (
    !(grown.w > before4i.w + 3) ||
    spanCell[2] !== 2 ||
    !splitChild ||
    !releasedOk ||
    !gridActions.deleted ||
    !kidsKept
  ) {
    throw new Error(`grid actions: ${JSON.stringify(gridActions)}`);
  }
  return gridActions;
}

/** Stage 4j: nested groups. Group panels b and c into one panel, enter it (b and c are its children), enter b (its
 *  own objects), go back up, move the outer group as one piece, then ungroup it (b and c come back). */
async function nestedStage(c: GridCtx) {
  const { view, center } = c;
  escape();
  escape();
  // select b, Shift-click c, and group them
  await pickItem(c, "panel_b");
  // Shift-click c's centre to add it
  const pc = [...state.model!.groups].find((x) => x.name === "panel_c")!,
    [qx, qy] = center(pc.box);
  // press and release with Shift, as a Shift-click
  shiftClick(view, qx, qy);
  await frame();
  // group b and c into one panel
  const grouped2 = c.nextRender("nest b and c");
  // the render, then one frame for it to be shown
  run("group");
  await grouped2;
  await frame();
  // the new outer group must be top-level and hold b
  const outer = state.model!.groups.find((x) => x.members?.includes("panel_b"))!;
  const nest = {
    outer: outer?.name,
    outer_parent: outer?.group ?? null,
    members: outer?.members,
    b_parent: state.model!.groups.find((x) => x.name === "panel_b")?.group ?? null,
  } as Record<string, unknown>;
  // enter the outer group, then b, then go back up twice, noting each level
  await nestLevels(c, outer, nest);
  // move the outer group 3 mm down as one piece
  const moved2 = c.nextRender("move nested group");
  // the outer group's centre, dragged 3 mm down
  const [mx, my] = center(state.model!.groups.find((x) => x.name === outer.name)!.box);
  await drag(view, mx, my, mx, my + 3 * state.view.zoom, 10);
  await moved2;
  // its panels must have moved as one
  c.checkPanels("move nested group");
  // ungroup it: b must be top-level again
  await pickItem(c, outer.name);
  // ungroup the outer group
  const ungrouped2 = c.nextRender("ungroup nested");
  run("ungroup");
  await ungrouped2;
  // b's parent after the ungroup
  nest.b_parent_after_ungroup = state.model!.groups.find((x) => x.name === "panel_b")?.group ?? null;
  c.checkPanels("ungroup nested");
  // every step must have gone as expected
  checkNest(nest, outer.name);
  // the record goes into the report
  return nest;
}

/** A Shift-click on the canvas at a screen point: press and release with Shift held. */
function shiftClick(view: HTMLCanvasElement, x: number, y: number): void {
  // press with Shift, then release at the same point
  view.dispatchEvent(
    new PointerEvent("pointerdown", {
      clientX: x,
      clientY: y,
      pointerId: 1,
      button: 0,
      shiftKey: true,
      bubbles: true,
    }),
  );
  view.dispatchEvent(new PointerEvent("pointerup", { clientX: x, clientY: y, pointerId: 1, bubbles: true }));
}

/** Enter the outer group by double-click (b and c are what can be selected), then b (its own objects), then go Up
 *  twice; what can be selected and the entered level at each step go into `nest`. */
async function nestLevels(c: GridCtx, outer: Item, nest: Record<string, unknown>): Promise<void> {
  const { view, center } = c;
  // double-click enters the outer group: b and c are what can be selected
  const [ox, oy] = center(outer.box);
  view.dispatchEvent(new MouseEvent("dblclick", { clientX: ox, clientY: oy, bubbles: true }));
  await frame();
  // what can be selected inside the outer group
  nest.inside_outer = selectable(state.model!)
    .map((x) => x.name)
    .sort();
  // double-click enters b: its own objects
  const pb2 = state.model!.groups.find((x) => x.name === "panel_b")!,
    [bx, by] = center(pb2.box);
  view.dispatchEvent(new MouseEvent("dblclick", { clientX: bx, clientY: by, bubbles: true }));
  await frame();
  // what can be selected inside b, and the entered level
  nest.inside_b = selectable(state.model!).length;
  nest.entered = state.entered;
  // Up twice: back to the outer group, then to the top
  run("up");
  await frame();
  nest.after_up = state.entered;
  // one more level up
  run("up");
  await frame();
  nest.after_up2 = state.entered;
}

/** The nested-groups record must show every step gone as expected; else the whole record is in the error. */
function checkNest(nest: Record<string, unknown>, outer: string): void {
  // the outer group top-level holding b, b and c inside it, b entered, Up twice to the top, b top-level again
  if (
    nest.outer_parent !== null ||
    nest.b_parent !== outer ||
    JSON.stringify(nest.inside_outer) !== '["panel_b","panel_c"]' ||
    nest.entered !== "panel_b" ||
    nest.after_up !== outer ||
    nest.after_up2 !== null ||
    nest.b_parent_after_ungroup !== null
  ) {
    throw new Error(`nested groups: ${JSON.stringify(nest)}`);
  }
}

/** Stage 4 as a whole: arranging whole panels (rigid: never resized) and layout grids, checked after every step.
 *  It needs a figure whose panels d and e are wider together than the page, so their side-by-side arrangements must be refused with
 *  a message (and nothing sent); panels b and c fit, and take the successful path. Returns the grid report. */
async function gridStages(ctx: Ctx) {
  // select d and e, then note every panel's geometry before the first grid step
  await ctx.click("panel_d", false);
  await ctx.click("panel_e", true);
  const { checkPanels, stats } = panelChecker();
  // each stage in order; each checks its own result and throws on a failure
  const c: GridCtx = { ...ctx, checkPanels, refusals: {}, live: {} };
  // 4a/4b: the Arrange in grid dialog
  const { rawGridSelection, groupGridMs } = await arrangeDialogStage(c);
  // 4c/4d: drawing grids
  const { refusedDrawCells, gridDrawMs, gname, made } = await drawGridStage(c);
  // 4e: the line between two tracks, then a move inside a cell
  const { lineGaps, lineMs, gridAfter, clamp, firstPanel } = await gridLineStage(c, gname, made);
  const shift = await shiftInCellStage(c, gname, firstPanel);
  // 4f to 4h: the gap, fitting and stacking, undo and redo
  await gapStage(c, gname);
  const fit = await fitStage(c, gname);
  const undo = await undoStage(c);
  // 4i and 4j: the remaining grid actions, then nested groups
  const gridActions = await gridActionsStage(c, gname);
  const nest = await nestedStage(c);
  await frame();
  await frame(); // let the final state paint before the host takes a screenshot
  // the grid report
  return {
    grid_dialog: { raw_selected: rawGridSelection, panels: 2, release_to_view_ms: groupGridMs },
    grids: {
      drawn: gname,
      rows: made.rows.length,
      cols: made.cols.length,
      cells: Object.keys(made.cells ?? {}),
      draw_release_to_view_ms: gridDrawMs,
      cols_before: made.cols,
      cols_after: gridAfter.cols,
      line: {
        frames: lineGaps.length,
        frame_ms_median: lineGaps.length ? pct(lineGaps, 0.5) : null,
        frame_ms_p95: lineGaps.length ? pct(lineGaps, 0.95) : null,
        release_to_view_ms: lineMs,
      },
      shift,
      fit,
      clamp,
      refusals: c.refusals,
      live_room_feedback: c.live,
      undo,
      refused_draw_cells: refusedDrawCells,
      grid_actions: gridActions,
      nested: nest,
      panel_integrity: {
        max_size_change_mm: stats.maxSizeChange,
        max_internal_drift_mm: stats.maxInternalDrift,
        render_px_per_mm: [...new Set(panelTrace.map((t) => t.px_per_mm))],
      },
      all: Object.fromEntries(Object.entries(state.model!.grids).map(([n, g]) => [n, g.anchor ?? g.rect_mm])),
      selected: state.grid,
    },
  };
}

/**
 * Run the whole script on the open figure: 1. click and drag a whole group by (dx, dy) mm; 2. double-click into
 * panel b and narrow one of its plots with the east handle; 3. align, group and ungroup two panels; 4. the layout
 * grid checks, on the one figure they were written for (else the report says why they were skipped).
 * `nextRender` resolves with the commit-to-view time of the next render.
 */
export async function runSelfTest(
  view: HTMLCanvasElement,
  group: string,
  dxMm: number,
  dyMm: number,
  nextRender: (label?: string) => Promise<number>,
  firstViewMs: () => number,
): Promise<Record<string, unknown>> {
  while (!state.model || firstViewMs() < 0) await frame(); // the first render is decoded and shown
  await new Promise((res) => setTimeout(res, 1500)); // let the view settle (sharper re-render after fitting), as a user would
  // stages 1 to 3, waiting between them until no edit is in flight
  const c = makeContext(view, nextRender);
  // 1: select and move a group
  const m = await moveStage(c, group, dxMm, dyMm);
  await c.idle();
  // 2: resize a plot
  const z = await resizeStage(c);
  await c.idle();
  // 3: align, group and ungroup
  const a = await arrangeStage(c);
  // what every figure with panels reports: the times of a move, a resize, an align, a group and an ungroup
  const timing = timingReport(firstViewMs(), m, z, a);
  // The grid checks were written for one figure; on any other figure they are skipped, and the report says so.
  // the grid stages, or the reason they were skipped
  const why = gridSkipReason();
  if (why) return { ...timing, engine_timing_ms: state.model!.timing, grids: { skipped: why } };
  // run the grid stages and add their report to the timings
  const g = await gridStages(c);
  return {
    ...timing,
    arrange: { ...timing.arrange, grid_dialog: g.grid_dialog },
    grids: g.grids,
    engine_timing_ms: state.model!.timing,
  };
}

/** What every figure with panels reports from stages 1 to 3: the times of a move, a resize, an align, a group and an
 *  ungroup, with the render's width and the screen's pixel ratio. */
function timingReport(
  firstViewMs: number,
  m: Awaited<ReturnType<typeof moveStage>>,
  z: Awaited<ReturnType<typeof resizeStage>>,
  a: Awaited<ReturnType<typeof arrangeStage>>,
) {
  return {
    open_to_first_view_ms: firstViewMs,
    click_to_select_ms: m.clickToSelect,
    move: {
      frames: m.moveGaps.length,
      frame_ms_median: pct(m.moveGaps, 0.5),
      frame_ms_p95: pct(m.moveGaps, 0.95),
      release_to_view_ms: m.moveMs,
      engine_timing_ms: m.moveTiming,
    },
    resize: {
      frames: z.resizeGaps.length,
      frame_ms_median: pct(z.resizeGaps, 0.5),
      frame_ms_p95: pct(z.resizeGaps, 0.95),
      release_to_view_ms: z.resizeMs,
      selected: z.selectedForResize,
      width_mm_before: z.before.w,
      width_mm_after: z.after.w,
      engine_timing_ms: z.resizeTiming,
    },
    arrange: {
      selected: a.selectedForAlign,
      align_left_mm: a.lefts,
      align_release_to_view_ms: a.alignMs,
      group: a.newGroup?.name ?? null,
      group_members: a.newGroup?.members?.length ?? 0,
      group_ms: a.groupMs,
      selected_after_ungroup: a.afterUngroup,
    },
    render_width_px: Math.round(state.model!.page.w * state.model!.pxPerMm),
    device_pixel_ratio: window.devicePixelRatio,
  };
}
