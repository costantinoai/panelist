// A new page size and trimming the page: planned in the canvas (gridtool.ts), explained and previewed first in a
// popover, sent as one edit only when a choice is made (one undo step in the standalone window).
import { rect } from "./geometry";
import {
  cropPagePlan,
  edgePlan,
  gridsEdit,
  offPage,
  SAME_SCALE,
  pagePlan,
  pagePreviewRects,
  reflowPlan,
  scalePlotsEdit,
  trimPlan,
  type PagePlan,
  type ReflowPlan,
} from "./gridtool";
import { deep, depthOf, offPageText, type Depth } from "./preflight";
import type { Edit } from "./protocol";
import { invalidate, state, type Model } from "./state";
import { explainPopover, toast } from "./ui";

/** What a page change needs from the editor: commit an edit, and start the measured refit passes after scaling. */
export interface PageCtx {
  commit(e: Edit): void;
  refit(passes: number): void;
}

const mmText = (v: number) => `${+v.toFixed(1)}`;
const edits = (e: Edit | null): Edit[] => (!e ? [] : e.op === "batch" ? e.edits : [e]);

/** The journal a page width was picked from: its name, its width's label and its page depth. */
type Journal = { name: string; size: string; maxHeight?: number };

/** A new page size (typed, or a journal's width). Grids follow the page; panels that would not fit are named, and
 *  scaling the plots (text keeps its point size) is offered; nothing changes before a choice, Ctrl+Z undoes it. */
export function pageTo(ctx: PageCtx, w: number, h: number, journal?: Journal): void {
  const m = state.model;
  if (!m || state.busy || !(w > 0 && h > 0)) return;
  // a typed size with an edge chosen (Page section): that edge moves, nothing scales; a journal width always plans
  const fromX = Math.abs(w - m.page.w) > 1e-6 ? state.pageFrom.x : "scale",
    fromY = Math.abs(h - m.page.h) > 1e-6 ? state.pageFrom.y : "scale";
  if (
    !journal &&
    (fromX !== "scale" || fromY !== "scale") &&
    (fromX !== "scale" || w === m.page.w) &&
    (fromY !== "scale" || h === m.page.h)
  ) {
    // the edge plan, sent at once as one edit; content pushed off is reported
    edgeChange(ctx, m, w, h, fromX, fromY);
    return;
  }
  // otherwise plan the new size keeping the grids, and preview the rearranged plan when one is needed
  const kept = pagePlan(m, m.grids, w, h);
  // panels that no longer fit: rearrange the grid first, plots at their size; scale only if needed
  const reflow = kept.problems.length ? reflowPlan(m, m.grids, w, h) : null;
  // the rearranged plan is previewed when there is one, else the kept one
  previewPlan(m, reflow ?? kept);
  /** Send the chosen plan as one edit (see `sendPlan`). */
  const send: PageTalk["send"] = (plan, scale, own) => sendPlan(ctx, m, w, plan, scale, own);
  // the explanation shown in the popover, and the choices offered
  // the first line: the old page and the new width (and the journal's name)
  const lines = [
    `Page ${mmText(m.page.w)} × ${mmText(m.page.h)} mm → ${mmText(w)} mm wide` +
      (journal ? ` (${journal.name}, ${journal.size}).` : "."),
  ];
  const choices: Array<{ label: string; run: () => void }> = [];
  const talk: PageTalk = {
    m,
    w,
    h,
    depth: depthOf(state.text.presets, state.text.styles?.preset, journal),
    kept,
    reflow,
    lines,
    choices,
    send,
  };
  // everything fits: say what moves and offer Apply; else say what does not fit and what can be done
  if (!kept.problems.length) explainFits(talk);
  else explainMisfit(talk);
  lines.push("Ctrl+Z undoes it.");
  // nothing is sent until a choice is made; closing the popover clears the preview
  explainPopover("Page size", lines, choices, clearPreview);
}

/** A typed page size with an edge chosen: that edge moves and nothing scales, sent at once as one edit; content
 *  pushed off the page gets a note. */
function edgeChange(
  ctx: PageCtx,
  m: Model,
  w: number,
  h: number,
  fromX: (typeof state.pageFrom)["x"],
  fromY: (typeof state.pageFrom)["y"],
): void {
  // the edge plan, sent at once as one edit; content pushed off is reported
  const plan = edgePlan(m, m.grids, w, h, fromX === "scale" ? "far" : fromX, fromY === "scale" ? "far" : fromY);
  const e = gridsEdit(m, m.grids, plan.grids, [
    { op: "set_page", width_mm: plan.page.w, height_mm: plan.page.h },
    ...plan.pins,
    ...plan.moves,
  ]);
  // sent as one edit; content pushed off the page gets a note
  if (e) ctx.commit(e);
  if (plan.overhang > 0.05)
    toast(`Some content now sticks out of the page by ${mmText(plan.overhang)} mm (Ctrl+Z undoes it)`);
}

/** Take the previews of a new page off the canvas. */
function clearPreview(): void {
  state.gridDraft = state.fitPreview = state.pagePreview = null;
  invalidate();
}

/** Show on the canvas what a page plan would do, before anything is sent. */
function previewPlan(m: Model, plan: PagePlan): void {
  // as the choice would make it
  // the grids, the panels and the page outline as the plan would make them
  state.gridDraft = plan.grids;
  state.fitPreview = pagePreviewRects(m, plan, "arrangement" in plan || plan.problems.length ? plan.scale : 1);
  // the outline of the new page; then redraw
  state.pagePreview = plan.page;
  invalidate();
}

/** Send the chosen plan as one edit: the page size, the pinned plots and moved panels, the frame moved in
 *  proportion, and the plots scaled when the plan scales them, or a panel in `own` by its own scale (then measured
 *  fitting passes follow). */
function sendPlan(
  ctx: PageCtx,
  m: Model,
  w: number,
  plan: PagePlan,
  scale: number,
  own: Record<string, number> = {},
): void {
  clearPreview();
  // what no target names (an unnamed suptitle, colorbars) keeps its place on the page in proportion, as panels do
  const frame: Edit = { op: "move_frame", kx: w / m.page.w, ky: plan.page.h / m.page.h };
  // the page, pins, moves and frame, and the plots scaled when the plan scales them
  const scaled = edits(scalePlotsEdit(m, scale, own, plan.freeTo));
  const extra: Edit[] = [
    { op: "set_page", width_mm: w, height_mm: plan.page.h },
    ...plan.pins,
    ...plan.moves,
    frame,
    ...scaled,
  ];
  // one edit for the grids and all of the above; when every plot is scaled, up to two measured refits fit the panels
  // to their cells (a panel scaled on its own lies outside the grid)
  const e = gridsEdit(m, m.grids, plan.grids, extra);
  ctx.refit(Math.abs(scale - 1) > SAME_SCALE ? 2 : 0);
  if (e) ctx.commit(e);
}

/** What the page-size popover explains and offers: the model and the new size, the page depth allowed, the kept and the
 *  rearranged plans, the lines and choices being built, and how a chosen plan is sent. */
interface PageTalk {
  m: Model;
  w: number;
  h: number;
  depth: Depth | undefined;
  kept: PagePlan;
  reflow: ReflowPlan | null;
  lines: string[];
  choices: Array<{ label: string; run: () => void }>;
  send: (plan: PagePlan, scale: number, own?: Record<string, number>) => void;
}

/** A scale as a whole percentage. */
const pct = (s: number) => Math.round(s * 100);

/** Everything fits the new page: say which grids keep their place and which panels move, and offer Apply. */
function explainFits({ m, h, depth, kept, lines, choices, send }: PageTalk): void {
  // the grids on the page, which keep their place in proportion
  const resized = Object.entries(m.grids)
    .filter(([, g]) => g.rect_mm)
    .map(([n]) => n);
  // say which grids keep their place and which panels move
  if (resized.length)
    lines.push(
      `${resized.join(", ")} ${resized.length > 1 ? "keep their" : "keeps its"} place on the page in proportion; panels keep their place in their cells.`,
    );
  if (kept.moves.length)
    lines.push(`${kept.moves.length} panel${kept.moves.length > 1 ? "s" : ""} outside grids move with the page.`);
  // the first line gets the height too
  lines[0] = lines[0].replace(" mm wide", ` × ${mmText(h)} mm`) + deep(depth, h);
  choices.push({ label: "Apply", run: () => send(kept, 1) });
}

/** Something does not fit the new page: say what, then offer rearranging, keeping the grid with scaled plots, or
 *  neither. */
function explainMisfit(t: PageTalk): void {
  const { m, h, depth, kept, reflow, lines, choices, send } = t;
  // something does not fit: say what, then offer rearranging, keeping the grid with scaled plots, or neither
  const n = new Set(kept.problems.map((p) => p.key.split(":")[0])).size;
  const grid = reflow ? m.grids[reflow.arrangement.grid] : null;
  lines.push(
    `As ${grid ? `a ${grid.rows.length} × ${grid.cols.length} grid` : "they are"}, ${n} panel${n > 1 ? "s do" : " does"} not fit: ${kept.problems[0].text}${kept.problems.length > 1 ? `, and ${kept.problems.length - 1} more` : ""}.`,
  );
  const keepScale = kept.scale > 0.05 && kept.scale < 1; // only a scale that changes something, and makes it fit
  if (reflow) explainReflow(t, reflow, keepScale);
  else if (keepScale) {
    // no rearranging possible, but scaling fits: offer that
    lines.push(
      `Scaling every plot to ${pct(kept.scale)} % makes them fit: plot areas shrink, text keeps its point size, and panels are centred in their cells again.${deep(depth, h)}`,
    );
    choices.push({ label: `Scale plots to ${pct(kept.scale)} % and apply`, run: () => send(kept, kept.scale) });
  } else
    lines.push(
      kept.scale >= 1
        ? "Scaling the plots would not help: the panels do not fit where their cells put them. Choose another page size or change the grid first."
        : "Even scaled, they would not fit: choose a wider page.",
    );
}

/** The rearranged grid's offer: its shape, the new page height and the plot scale, with keeping the grid and scaling
 *  its plots offered beside it when that fits; with no usable scale, a wider page is asked for. */
function explainReflow(
  { m, w, h, depth, kept, lines, choices, send }: PageTalk,
  reflow: ReflowPlan,
  keepScale: boolean,
): void {
  // the rearranged grid's shape, the new page height and the plot scale
  const { cols, rows } = reflow.arrangement,
    H = reflow.page.h,
    s = reflow.scale,
    shape = `${cols} column${cols > 1 ? "s" : ""} × ${rows} row${rows > 1 ? "s" : ""}`;
  const same = Math.abs(s - 1) <= SAME_SCALE;
  // a usable scale: offer the rearranged grid, and keeping the grid with scaled plots
  if (s > 0.05) {
    lines.push(
      `Rearranged into ${shape}${same ? ", every plot keeps its size" : `: even one column is too wide, so plots are scaled to ${pct(s)} %`}; the page becomes ${mmText(w)} × ${mmText(H)} mm.${deep(depth, H)}`,
    );
    // a panel outside the grid that is wider than the page: said, and scaling only its plots offered when that fits it
    const off = offPage(m, reflow, s),
      fits = off.length > 0 && off.every((x) => x.scale > 0.05);
    if (off.length) lines.push(offPageText(off, fits));
    // keeping the grid is offered only when scaling it fits; its page has the height asked for
    if (keepScale && deep(depth, h)) lines.push(`Keeping the grid, the page is ${mmText(h)} mm tall.${deep(depth, h)}`);
    if (keepScale)
      choices.push({ label: `Keep the grid, plots ${pct(kept.scale)} %`, run: () => send(kept, kept.scale) });
    const rearrange = `Rearrange (${cols} × ${rows})${same ? "" : `, plots ${pct(s)} %`}`;
    if (fits)
      choices.push({
        label: `${rearrange}, ${off.map((x) => `${x.name} ${pct(x.scale)} %`).join(", ")}`,
        run: () => send(reflow, s, Object.fromEntries(off.map((x) => [x.name, x.scale]))),
      });
    choices.push({ label: rearrange, run: () => send(reflow, s) });
  } else lines.push("Even rearranged and scaled, they would not fit: choose a wider page.");
}

const TRIM_MARGIN_MM = 1;

/** Trim the page to its content plus a margin: explained and previewed first, one undo step. */
export function trimPage(ctx: PageCtx, axes: "both" | "x" | "y" = "both"): void {
  // no figure, or an edit running: nothing to trim
  const m = state.model;
  if (!m || state.busy) return;
  // the trim plan; nothing drawn: nothing to trim
  const plan = trimPlan(m, m.grids, TRIM_MARGIN_MM, axes);
  if (!plan) return;
  // the outline shows the new page, with handles to crop elsewhere
  const clear = () => {
    state.pagePreview = null;
    state.pageCropping = false;
    invalidate();
  };
  state.pagePreview = rect(
    axes === "y" ? 0 : plan.content.x - TRIM_MARGIN_MM,
    axes === "x" ? 0 : plan.content.y - TRIM_MARGIN_MM,
    plan.page.w,
    plan.page.h,
  );
  // the outline is in cropping mode, so its handles can be dragged
  state.pageCropping = true;
  invalidate();
  // how far everything moves, and which sides are trimmed
  const dir = (v: number, pos: string, neg: string) =>
    Math.abs(v) < 0.05 ? "" : `${mmText(Math.abs(v))} mm ${v > 0 ? pos : neg}`;
  const shift = [dir(plan.dx, "right", "left"), dir(plan.dy, "down", "up")].filter(Boolean).join(" and ");
  const what = axes === "x" ? "left and right of" : axes === "y" ? "above and below" : "around";
  // the explanation, then Trim or Cancel
  explainPopover(
    axes === "x" ? "Trim page width" : axes === "y" ? "Trim page height" : "Trim page",
    [
      `Page ${mmText(m.page.w)} × ${mmText(m.page.h)} mm → ${mmText(plan.page.w)} × ${mmText(plan.page.h)} mm, with a ${TRIM_MARGIN_MM} mm margin ${what} everything on it.`,
      shift
        ? `Everything moves ${shift}; grids, panels and annotations keep their arrangement.`
        : "Nothing needs to move.",
      "Drag the outline's handles to crop elsewhere (edges snap to panels; Alt: no snapping). Ctrl+Z undoes it.",
    ],
    [
      {
        label: "Trim",
        run: () => {
          const crop = state.pagePreview ? cropPagePlan(m, m.grids, state.pagePreview) : plan; // the outline as dragged
          // the preview goes away, then the page and moves go as one edit
          clear();
          const e = gridsEdit(m, m.grids, crop.grids, [
            { op: "set_page", width_mm: crop.page.w, height_mm: crop.page.h },
            ...crop.pins,
            ...crop.moves,
          ]);
          // sent only when there is something to change
          if (e) ctx.commit(e);
        },
      },
    ],
    clear,
  );
}

// --- layout grids: commands act on the selected grid (or the item / cell the menu was opened on) --------------
