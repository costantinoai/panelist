// Known-answer tests for fitting a grid to its panels (npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { offset, rect } from "./geometry";
import type { Grids, LayoutGrid } from "./grids";
import {
  boxAfter,
  canonical,
  cellLeak,
  changeTracks,
  clampToCell,
  conflicts,
  roomProblems,
  withoutCells,
  deleteGrid,
  drawnGrid,
  fitGridToItems,
  freeCell,
  gridsEdit,
  lineLimits,
  newConflicts,
  lettersEdit,
  pagePlan,
  pagePreviewRects,
  offPage,
  reflowPlan,
  trimPlan,
  placedByEdit,
  placeFrom,
  previewRects,
  refitEdit,
  scalePlotsEdit,
  setTracks,
  settleEdit,
  showEdit,
  edgePlan,
  cropPagePlan,
} from "./gridtool";
import type { Edit } from "./protocol";
import type { Item, Model } from "./state";
import { childrenIn, focusNames, inOrder, panelItems, restoreSelection, withoutCovered } from "./state";
import { gridBoxes } from "./grids";

// three panels of one axes each in a 2 x 2 grid: a is smaller than both its column (b is wider) and its row (c is taller)
const panel = (name: string, x: number, y: number, w: number, h: number): Item[] => [
  { name, kind: "group", group: null, box: rect(x, y, w, h), members: [`${name}_ax`] },
  { name: `${name}_ax`, kind: "Axes", group: name, box: rect(x, y, w, h), frame: rect(x, y, w, h) },
];
const [a, aAx] = panel("a", 0, 0, 20, 10),
  [b, bAx] = panel("b", 0, 60, 40, 10),
  [c, cAx] = panel("c", 60, 0, 20, 30);
const grids: Grids = {
  g: {
    rect_mm: [0, 0, 120, 100],
    rows: [1, 1],
    cols: [1, 1],
    gap_mm: [0, 0],
    cells: { a: [0, 0, 1, 1], b: [1, 0, 1, 1], c: [0, 1, 1, 1] },
  },
};
const model = {
  page: rect(0, 0, 200, 200),
  pxPerMm: 1,
  groups: [a, b, c],
  targets: [aAx, bAx, cAx],
  grids,
  timing: {},
} as unknown as Model;
const ops = (e: Edit | null): Edit[] => (!e ? [] : e.op === "batch" ? (e as { edits: Edit[] }).edits : [e]);

test("fit grid hugs the panels: a column is its widest panel, a row its tallest", () => {
  const g = fitGridToItems(model, grids, "g").g;
  assert.deepEqual(
    [g.cols, g.rows, g.rect_mm],
    [
      [40, 20],
      [30, 10],
      [0, 0, 60, 40],
    ],
  );
});

test("fit grid moves the panels into their cells without rescaling them", () => {
  const after = fitGridToItems(model, grids, "g");
  const moved = ops(gridsEdit(model, grids, after, [], true));
  assert.ok(
    moved.every((e) => e.op !== "place_axes"),
    "no panel is resized",
  );
  // a (20 x 10) is centred in its 40 x 30 cell; b and c fill theirs (centred by default since 2026-11-17)
  assert.deepEqual(
    moved.filter((e) => e.op === "translate_group"),
    [
      { op: "translate_group", group: "a", dx_mm: 10, dy_mm: 10 },
      { op: "translate_group", group: "b", dx_mm: 0, dy_mm: -30 },
      { op: "translate_group", group: "c", dx_mm: -20, dy_mm: 0 },
    ],
  );
  assert.ok(
    ops(gridsEdit(model, grids, after)).every((e) => e.op !== "place_axes"),
    "ordinary grid changes also keep groups intact",
  );
});

test("changing a cell moves a whole multi-axes panel, including its label, in one edit", () => {
  const label: Item = { name: "a_label", kind: "Text", group: "a", box: rect(0, 0, 6, 3) };
  const second: Item = { ...aAx, name: "a_second", frame: rect(12, 2, 8, 8), box: rect(12, 2, 8, 8) };
  const m = { ...model, targets: [...model.targets, second, label] };
  const after = { ...grids, g: { ...grids.g, rect_mm: [10, 5, 60, 40] as [number, number, number, number] } };
  const edits = ops(gridsEdit(m, grids, after));
  assert.deepEqual(
    edits.filter((e) => e.op === "translate_group" && e.group === "a"),
    [{ op: "translate_group", group: "a", dx_mm: 15, dy_mm: 10 }],
  ); // centred in its 30 x 20 cell
  assert.ok(!edits.some((e) => "target" in e && ["a_ax", "a_second", "a_label"].includes(e.target)));
  assert.deepEqual(previewRects(m, grids, after).get(a), rect(15, 10, 20, 10));
});

test("deleting a parent detaches its children before sending the delete to the backend", () => {
  const before: Grids = { ...grids, child: { anchor: { to: "g", side: "below", size_mm: 20 }, rows: [1], cols: [1] } };
  const edits = ops(gridsEdit(model, before, deleteGrid(before, "g")));
  const detached = edits.findIndex((e) => e.op === "set_grid" && e.grid === "child");
  const deleted = edits.findIndex((e) => e.op === "delete_grid" && e.grid === "g");
  assert.ok(detached >= 0 && detached < deleted);
});

test("grid selection promotes children once, regardless of selection order", () => {
  assert.deepEqual(panelItems(model, [aAx, b, a]), [a, b]);
  assert.deepEqual(panelItems(model, [a, aAx, bAx]), [a, b]);
  assert.throws(() => panelItems({ ...model, groups: [] }, [aAx]), /Missing parent group/);
});

test("removing a nested grid's containing track leaves its box and descendants intact", () => {
  const before: Grids = {
    ...grids,
    child: { in: { grid: "g", cell: [1, 1] }, rows: [1], cols: [1] },
    grandchild: { anchor: { to: "child", side: "below", size_mm: 20 }, rows: [1], cols: [1] },
  };
  const after = setTracks(before, "g", 1, 1);
  assert.ok(after.child.rect_mm && !after.child.in);
  for (const name of ["child", "grandchild"]) assert.deepEqual(gridBoxes(after).get(name), gridBoxes(before).get(name));
});

test("drawing a grid makes room for whole panels instead of shrinking them", () => {
  const g = drawnGrid(rect(-1, -1, 63, 40), [a, c]);
  assert.ok(g.rect_mm![2] >= a.box.w + c.box.w + 3);
  assert.ok(g.rect_mm![3] >= c.box.h);
});

test("a nested grid reserves its parent's cell against overlapping spans", () => {
  const gs: Grids = { ...grids, nested: { in: { grid: "g", cell: [1, 1] }, rows: [1], cols: [1] } };
  assert.equal(freeCell(gs, "g", [1, 1, 1, 1]), false);
  assert.equal(freeCell(gs, "g", [1, 0, 1, 2], "b"), false);
  assert.equal(freeCell(gs, "g", [1, 0, 1, 1], "b"), true);
});

// --- room for intact panels: one check for every grid command -----------------------------------------------------
const shrunk = (rect_mm: [number, number, number, number]): Grids => ({ ...grids, g: { ...grids.g, rect_mm } });

test("a cell smaller than its panel is a conflict that names the panel and the missing mm", () => {
  const found = conflicts(model, shrunk([0, 0, 50, 40])); // 25 x 20 cells: b is 40 wide, c is 30 tall
  assert.deepEqual(
    found.map((c) => [c.key, Math.round(c.missing * 100) / 100]),
    [
      ["b:w", 15],
      ["c:h", 10],
    ],
  );
  assert.match(found[0].text, /b needs a wider cell \(15 mm short\)/);
});

test("a hidden (deleted) panel keeps its cell but takes no room; the eye puts it back at its place there", () => {
  const hiddenB = { ...b, targets: ["b_ax"], hidden: true },
    m = { ...model, groups: [a, hiddenB, c] } as unknown as Model;
  assert.deepEqual(
    conflicts(m, shrunk([0, 0, 50, 40])).map((x) => x.key),
    ["c:h"],
  ); // b's 15 mm shortfall is gone
  const moved = ops(gridsEdit(m, grids, shrunk([0, 0, 100, 100])));
  assert.ok(!moved.some((e) => (e as { group?: string }).group === "b")); // never fitted while hidden
  // shown again: b (40 x 10) goes back to the centre of its cell (0, 50, 60, 50) -> (10, 70): it moves by (10, 10)
  assert.deepEqual(ops(showEdit(m, grids, hiddenB)), [
    { op: "set_hidden", names: ["b_ax"], hidden: false },
    { op: "translate_group", group: "b", dx_mm: 10, dy_mm: 10 },
  ]);
});

test("a panel its cell puts off the page is a conflict; the empty rest of the grid is not", () => {
  assert.deepEqual(
    conflicts(model, shrunk([150, 0, 120, 100]))
      .map((c) => c.key)
      .sort(),
    ["c:page"],
  ); // c's cell is off
  const empty: Grids = { e: { rect_mm: [190, 0, 50, 50], rows: [1], cols: [1], cells: {} } };
  assert.deepEqual(conflicts(model, empty), []);
});

test("an edit may keep an old conflict but never add or worsen one", () => {
  const tight = shrunk([0, 0, 50, 40]);
  assert.equal(newConflicts(model, grids, tight).length, 2);
  assert.equal(newConflicts(model, tight, { ...tight, g: { ...tight.g, comment: "renamed" } }).length, 0);
  assert.equal(newConflicts(model, tight, shrunk([0, 0, 48, 40])).length, 1); // b now 17 mm short
  assert.equal(newConflicts(model, tight, grids).length, 0); // fixing is always allowed
});

test("a dragged line is limited by what spans one of its two tracks only", () => {
  const lim = (gs: Grids, name: string, axis: "col" | "row", m = model) =>
    lineLimits(m, gs, name, axis, 0).map((v) => Math.round(v * 100) / 100);
  // each limit is the panel's size plus a 0.05 mm margin (render boxes are measured to 0.1 px)
  assert.deepEqual(lim(grids, "g", "col"), [40.05, 20.05]); // b left of the line, c right
  assert.deepEqual(lim(grids, "g", "row"), [30.05, 10.05]); // c above, b below
  // a panel spanning both columns keeps its room whatever the split, so it limits nothing
  const wide = { ...a, box: rect(0, 0, 80, 10) },
    m = { ...model, groups: [wide, b, c] } as Model;
  const span: Grids = {
    g: { rect_mm: [0, 0, 100, 50], rows: [1], cols: [1, 1], gap_mm: [0, 0], cells: { a: [0, 0, 1, 2] } },
  };
  assert.deepEqual(lim(span, "g", "col", m), [0, 0]);
});

test("a nested grid limits its parent's line by the room its own panels need", () => {
  const nested: Grids = {
    g: { ...grids.g, cells: { a: [0, 0, 1, 1], b: [1, 0, 1, 1] } },
    inner: { in: { grid: "g", cell: [0, 1] }, rows: [1], cols: [1], gap_mm: [0, 0], cells: { c: [0, 0, 1, 1] } },
  };
  const lim = (gs: Grids, axis: "col" | "row") =>
    lineLimits(model, gs, "g", axis, 0).map((v) => Math.round(v * 100) / 100);
  assert.deepEqual(lim(nested, "col"), [40.05, 20.05]);
  assert.deepEqual(lim(nested, "row"), [30.05, 10.05]);
  // the nested grid keeps its weights; c (20 mm) in the first of two equal columns needs 40 mm
  const halves: Grids = { ...nested, inner: { ...nested.inner, cols: [1, 1] } };
  assert.deepEqual(lim(halves, "col"), [40.05, 40.05]);
  const spanning: Grids = { ...nested, inner: { ...nested.inner, cols: [1, 1], cells: { c: [0, 0, 1, 2] } } };
  assert.deepEqual(lim(spanning, "col"), [40.05, 20.05]); // spans both: 20 mm in all
});

test("page overhang is per edge: labels past the right edge never excuse a grid moved off the left", () => {
  const p = { ...b, box: rect(90, 0, 20, 10) },
    m = { ...model, page: rect(0, 0, 100, 200), groups: [p] } as Model;
  const at = (x: number): Grids => ({
    g: { rect_mm: [x, 0, 20, 10], rows: [1], cols: [1], gap_mm: [0, 0], cells: { b: [0, 0, 1, 1] } },
  });
  assert.equal(newConflicts(m, at(90), at(90)).length, 0); // its own 10 mm on the right: allowed
  assert.deepEqual(
    newConflicts(m, at(90), at(-10))
      .map((c) => c.key)
      .sort(),
    ["b:page"],
  );
});

test("adding a row splits free space, but grows the grid when a split would squeeze a panel", () => {
  const roomy: Grids = { g: { ...grids.g, rect_mm: [0, 0, 120, 160] } }; // rows of 80 mm: room to split
  assert.deepEqual(changeTracks(model, roomy, "g", 3, 2).g.rect_mm, [0, 0, 120, 160]);
  const short: Grids = { g: { ...grids.g, rect_mm: [0, 0, 120, 70] } }; // rows of 35 mm: 23.3 would squeeze c
  const tight = changeTracks(model, short, "g", 3, 2).g;
  assert.deepEqual(
    [tight.rows, tight.rect_mm],
    [
      [35, 35, 35],
      [0, 0, 120, 105],
    ],
  );
  assert.equal(newConflicts(model, short, { g: tight }).length, 0);
});

test("a panel already past the page edge may keep that overhang, not add to it", () => {
  const wide = { ...b, box: rect(170, 60, 40, 10) }; // b's labels already reach 33 mm past the page
  const m = { ...model, page: rect(0, 0, 177, 200), groups: [a, wide, c] } as Model;
  const g = (x: number): Grids => ({
    g: {
      rect_mm: [x, 0, 60, 100],
      rows: [1, 1],
      cols: [1, 0.0001],
      cells: { b: [1, 0, 1, 1] },
      place: { b: [0, 0.5] },
    },
  }); // at the cell's left
  assert.deepEqual(conflicts(m, g(170)), []); // stays 33 mm over
  assert.equal(Math.round(conflicts(m, g(180)).find((x) => x.key === "b:page")!.missing), 10);
});

// --- nested groups: one level at a time; grid and arrange act on the top-level panel -----------------
test("nested groups: children per level, the top panel of any item, every object inside", () => {
  const outer: Item = {
    name: "outer",
    kind: "group",
    group: null,
    box: rect(0, 0, 100, 50),
    members: ["a", "c"],
    targets: ["a_ax", "c_ax"],
  };
  const inA = { ...a, group: "outer" },
    inC = { ...c, group: "outer" };
  const m = { ...model, groups: [outer, inA, inC, b] } as Model;
  assert.deepEqual(
    childrenIn(m, null).map((x) => x.name),
    ["outer", "b"],
  );
  assert.deepEqual(
    childrenIn(m, "outer").map((x) => x.name),
    ["a", "c"],
  );
  assert.deepEqual(
    childrenIn(m, "a").map((x) => x.name),
    ["a_ax"],
  );
  assert.deepEqual(
    panelItems(m, [aAx, inC, bAx]).map((x) => x.name),
    ["outer", "b"],
  ); // promoted to the top
  assert.deepEqual(focusNames([outer]), ["a_ax", "c_ax"]); // all objects inside
});

test("a panel nudged inside its own cell stays inside the cell", () => {
  // grids.g: 60 x 50 cells; a (20 x 10) sits at the top-left of [0, 0]
  assert.deepEqual(clampToCell(model, grids, [a], 100, 100), [40, 40]);
  assert.deepEqual(clampToCell(model, grids, [a], -5, 3), [0, 3]);
  const big = { ...a, box: rect(0, 0, 70, 10) }; // wider than its cell: no sideways nudge
  assert.deepEqual(clampToCell(model, grids, [big], 5, 5), [0, 5]);
  assert.deepEqual(clampToCell(model, grids, [aAx], 100, 100), [40, 40]); // a part of a held panel: same cell
});

test("typed positions and resize handles cannot push a panel, or a part of it, out of its cell", () => {
  // the audit's case: a 20 x 20 mm panel filling a 20 x 20 mm cell; X offset 1 kept the cell and stuck out 1 mm
  const [p, pAx] = panel("p", 0, 0, 20, 20);
  const g: Grids = { g: { rect_mm: [0, 0, 20, 20], rows: [1], cols: [1], gap_mm: [0, 0], cells: { p: [0, 0, 1, 1] } } };
  const m = { ...model, groups: [p], targets: [pAx], grids: g } as Model;
  assert.match(cellLeak(m, g, p, offset(p.box, 1, 0))?.text ?? "", /p would stick out of its cell by 1 mm/);
  assert.match(
    cellLeak(m, g, pAx, boxAfter(pAx, pAx.frame!, { ...pAx.frame!, w: 22 }))?.text ?? "",
    /p_ax would stick out of p's cell by 2 mm/,
  );
  assert.deepEqual(clampToCell(m, g, [pAx], 1, -1), [0, 0]); // a drag or nudge is clamped instead
  assert.equal(cellLeak(m, g, p, p.box), null); // in place: fine
  assert.equal(cellLeak(model, grids, a, offset(a.box, 30, 30)), null); // room left in its cell: fine
  const out = { ...pAx, box: rect(-3, 0, 20, 20) }; // already 3 mm out: moving back in is fine
  assert.equal(cellLeak(m, g, out, offset(out.box, 1, 0)), null);
  assert.equal(cellLeak({ ...m, grids: {} } as Model, {}, p, offset(p.box, 50, 0)), null); // not in a grid: no limit
});

test("a selection never holds an item and a group around it (a move would apply twice)", () => {
  const outer: Item = {
    name: "outer",
    kind: "group",
    group: null,
    box: rect(0, 0, 100, 50),
    members: ["a", "c"],
    targets: ["a_ax", "c_ax"],
  };
  const inA = { ...a, group: "outer" },
    inC = { ...c, group: "outer" };
  const m = { ...model, groups: [outer, inA, inC, b] } as Model;
  assert.deepEqual(
    withoutCovered(m, [outer, inA, aAx, b]).map((x) => x.name),
    ["outer", "b"],
  );
  assert.deepEqual(
    withoutCovered(m, [inA, inC]).map((x) => x.name),
    ["a", "c"],
  ); // siblings stay
});

test("moving panels away takes them out of their cells and leaves the rest", () => {
  const out = withoutCells(grids, ["b", "zz"])!;
  assert.deepEqual(out.g.cells, { a: [0, 0, 1, 1], c: [0, 1, 1, 1] });
  assert.equal(withoutCells(grids, ["zz"]), null);
});

test("a grid anchored to a nested grid limits the parent's line by its own panels", () => {
  const wide = { ...b, box: rect(0, 0, 80, 10) },
    m = { ...model, groups: [a, wide, c] } as Model;
  const gs: Grids = {
    g: { rect_mm: [0, 0, 200, 100], rows: [1], cols: [1, 1], gap_mm: [0, 0], cells: { a: [0, 0, 1, 1] } },
    inner: { in: { grid: "g", cell: [0, 1] }, rows: [1], cols: [1], gap_mm: [0, 0], cells: {} },
    under: { anchor: { to: "inner", side: "below", size_mm: 20 }, rows: [1], cols: [1], cells: { b: [0, 0, 1, 1] } },
  };
  assert.equal(Math.round(lineLimits(m, gs, "g", "col", 0)[1] * 100) / 100, 80.05); // the right track keeps 80 mm
});

test("stored grids are the grids that were checked: weights keep their ratio when rounded", () => {
  const g: Grids = {
    g: { rect_mm: [0, 0, 100, 50], rows: [1], cols: [0.204, 0.796], gap_mm: [0, 0], cells: { a: [0, 0, 1, 1] } },
  };
  const wideA = { ...a, box: rect(0, 0, 20.3, 10) },
    m = { ...model, groups: [wideA, b, c] } as Model;
  const stored = canonical(g);
  assert.deepEqual(stored.g.cols, [20.4, 79.6]);
  assert.deepEqual(conflicts(m, stored), []);
  assert.deepEqual(canonical(stored), stored); // idempotent
});

test("canonical weights stay positive and canonicalising twice changes nothing", () => {
  for (const cols of [
    [1, 0.000001],
    [66.664, 16.664, 16.672],
    [0.204, 0.796],
    [1, 1],
    [30.85, 29.23],
    [9.996, 0.004],
  ]) {
    const once = canonical({ g: { rect_mm: [0, 0, 100, 50], rows: [1], cols } });
    assert.ok(
      once.g.cols.every((w) => w > 0),
      JSON.stringify(once.g.cols),
    );
    assert.deepEqual(canonical(once), once, JSON.stringify(cols));
  }
});

test("canonical weights are idempotent at the scaling boundary (sum near 10)", () => {
  // [3.334, 3.334, 3.334] sums just over 10 (left unscaled) but rounds to 9.99, so a second pass scaled it to 333
  const cases: number[][] = [[3.334, 3.334, 3.334]];
  for (let n = 2; n <= 7; n++)
    for (const total of [9.9, 9.97, 9.995, 9.999, 10, 10.001, 10.004, 10.01, 10.03, 99.99, 100.004])
      cases.push(Array.from({ length: n }, (_, i) => total / n + (i % 2 ? 1e-3 : -1e-3) * (n % 2 ? 0 : 1)));
  for (const cols of cases) {
    const once = canonical({ g: { rect_mm: [0, 0, 100, 50], rows: [1], cols } });
    assert.deepEqual(canonical(once), once, JSON.stringify(cols));
    const k = 10 ** Math.round(Math.log10(once.g.cols[0] / cols[0])); // the power of ten used; ratios kept
    once.g.cols.forEach((w, i) =>
      assert.ok(Math.abs(w - cols[i] * k) <= 0.006, `${JSON.stringify(cols)} -> ${JSON.stringify(once.g.cols)}`),
    );
  }
});

test("after a render the selection is the same items in the new model, never a group with its own child", () => {
  const outer: Item = {
    name: "outer",
    kind: "group",
    group: null,
    box: rect(0, 0, 100, 50),
    members: ["a", "c"],
    targets: ["a_ax", "c_ax"],
  };
  const before = [a, b, cAx]; // a and b were siblings; c_ax an object
  const m = { ...model, groups: [outer, { ...a, group: "outer" }, { ...c, group: "outer" }, b] } as Model;
  assert.deepEqual(
    restoreSelection(m, [...before, outer]).map((x) => x.name),
    ["b", "outer"],
  ); // a and c_ax are inside outer
  assert.deepEqual(restoreSelection(m, [{ ...a, name: "gone" }]), []); // deleted: dropped
  assert.ok(restoreSelection(m, [b])[0] === m.groups[3]); // the new model's item
});

test("room problems name each panel that would not fit and mark its cell, before anything is committed", () => {
  const problems = roomProblems(model, grids, shrunk([0, 0, 50, 40])); // 25 x 20 cells
  assert.deepEqual(
    problems.map((p) => p.text),
    ["b needs a wider cell (15 mm short)", "c needs a taller cell (10 mm short)"],
  );
  assert.deepEqual(problems[0].rect, rect(0, 20, 25, 20)); // b's cell [1, 0]
  assert.deepEqual(roomProblems(model, grids, grids), []);
});

test("renders are applied in arrival order even when an older image decodes last", async () => {
  // the audit's case: render 1 (document at 10 mm) still decoding when render 2 (30 mm) arrives and decodes at
  // once; applied as they finished, the canvas went back to 10 mm while the document said 30
  let release!: () => void;
  const slow = new Promise<void>((r) => {
    release = r;
  });
  const shown: number[] = [];
  const apply = inOrder(async (gen: number, decode: Promise<void>) => {
    await decode;
    shown.push(gen);
  });
  const first = apply(1, slow),
    second = apply(2, Promise.resolve());
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(shown.length, 0); // 2 waits for 1: never shown before its base
  release();
  await Promise.all([first, second]);
  assert.deepEqual(shown, [1, 2]); // the newest render is the one left on screen
  const failing = inOrder(async (gen: number) => {
    if (gen === 1) throw new Error("bad image");
    shown.push(gen);
  });
  await assert.rejects(failing(1));
  await failing(2); // a failed render does not stop the next one
  assert.deepEqual(shown, [1, 2, 2]);
});

// --- a panel's place in its cell: stored in the grid (centred by default), kept, set by moves and drops ---------------
const loose: Grids = {}; // the same three panels, in no grid yet
const moves = (e: Edit | null) =>
  Object.fromEntries(
    ops(e)
      .filter((x) => x.op === "translate_group")
      .map((x) => {
        const t = x as { group: string; dx_mm: number; dy_mm: number };
        return [t.group, [t.dx_mm, t.dy_mm]];
      }),
  );
const withA = (place: [number, number]): Grids => ({ g: { ...grids.g, place: { a: place } } });

test("panels that enter a grid are centred in their cells, so rows share vertical centres and columns horizontal ones", () => {
  // cells are 60 x 50: a (20 x 10) and c (20 x 30) share row 0, a and b (40 x 10) share column 0
  const got = moves(gridsEdit(model, loose, grids));
  assert.deepEqual(got, { a: [20, 20], b: [10, 10], c: [20, 10] });
  const centre = (it: Item, [dx, dy]: number[]) => [it.box.x + dx + it.box.w / 2, it.box.y + dy + it.box.h / 2];
  const [ca, cb, cc] = [centre(a, got.a), centre(b, got.b), centre(c, got.c)];
  assert.equal(ca[1], cc[1], "row 0: same vertical centre");
  assert.equal(ca[0], cb[0], "column 0: same horizontal centre");
});

test("a grid change places each panel at its stored place, whatever its current position", () => {
  const m = { ...model, groups: [{ ...a, box: rect(7, 3, 20, 10) }, b, c] } as Model; // off its place
  const taller = { g: { ...withA([0, 0.5]).g, rect_mm: [0, 0, 120, 120] as [number, number, number, number] } }; // cells 60 x 60
  assert.deepEqual(moves(gridsEdit(m, withA([0, 0.5]), taller)).a, [-7, 22]); // left, half-way down: (0, 25)
});

test("moving a panel inside its cell stores its new place, and the grid edit makes the move", () => {
  const placed = placedByEdit(model, grids, { op: "translate_group", group: "a", dx_mm: 10, dy_mm: 40 })!;
  assert.deepEqual(placed.g.place, { a: [0.25, 1] }); // room 40 x 40 in a 60 x 50 cell
  assert.deepEqual(moves(gridsEdit(model, grids, placed)).a, [10, 40]);
  assert.equal(placedByEdit(model, grids, { op: "translate_target", target: "a_ax", dx_mm: 1, dy_mm: 0 }), null); // not a panel move
  assert.equal(placedByEdit(model, loose, { op: "translate_group", group: "a", dx_mm: 1, dy_mm: 0 }), null); // not in a grid
});

test("a drop keeps the panel where it was released, inside the cell", () => {
  const into = { g: { ...grids.g, cells: { ...grids.g.cells, a: [1, 1, 1, 1] as [number, number, number, number] } } }; // cell 60, 50, 60 x 50
  const dropped = placeFrom(into, "a", rect(70, 55, 20, 10));
  assert.deepEqual(dropped.g.place, { a: [0.25, 0.125] });
  assert.deepEqual(moves(gridsEdit(model, grids, dropped)).a, [70, 55]);
  assert.deepEqual(placeFrom(into, "a", rect(200, 0, 20, 10)).g.place, { a: [1, 0] }); // clamped to the cell
  const edit = moves(gridsEdit(model, grids, dropped)).a;
  assert.deepEqual(previewRects(model, grids, dropped).get(a), offset(a.box, edit[0], edit[1]));
});

test("a panel whose size changed is put back at its stored place; unchanged panels are left alone", () => {
  // a sits centred (20, 20) in its 60 x 50 cell; its labels shrink: 16 wide now, the box still starts at x 20
  const m = { ...model, groups: [{ ...a, box: rect(20, 20, 16, 10) }, b, c] } as Model;
  const prev = new Map([
    ["a", [20, 10] as [number, number]],
    ["b", [40, 10] as [number, number]],
    ["c", [20, 30] as [number, number]],
  ]);
  assert.deepEqual(moves(settleEdit(m, grids, prev)), { a: [2, 0] }); // centred again: x 22
  assert.equal(
    settleEdit(
      model,
      grids,
      new Map([
        ["a", [20, 10]],
        ["b", [40, 10]],
        ["c", [20, 30]],
      ]),
    ),
    null,
  );
});

test("fit grid keeps a centred panel centred in its smaller cell", () => {
  const m = { ...model, groups: [{ ...a, box: rect(20, 20, 20, 10) }, b, c] } as Model;
  const after = fitGridToItems(m, grids, "g"); // column 0 is 40 wide, row 0 is 30 tall
  assert.deepEqual(moves(gridsEdit(m, grids, after, [], true)).a, [-10, -10]);
});

// --- a new page size: grids keep their proportional margins; what does not fit; the plot scale that fits ------------
const page = (w: number, h: number) => rect(0, 0, w, h);

test("a narrower page rescales the grids across, keeping their margins in proportion", () => {
  const m = { ...model, page: page(200, 200) } as Model;
  const plan = pagePlan(m, grids, 100, 200); // half as wide: the 120-wide grid at x 0 becomes 60 wide
  assert.deepEqual(plan.grids.g.rect_mm, [0, 0, 60, 100]);
  assert.deepEqual(plan.page, rect(0, 0, 100, 200));
});

test("when the panels no longer fit, the plan names them and gives the plot scale that makes them fit", () => {
  // half width: cells 30 x 50; b is 40 wide (its frame too, no label margin) -> needs 0.75 to fit 30
  const m = { ...model, page: page(200, 200) } as Model;
  const plan = pagePlan(m, grids, 100, 200);
  assert.ok(plan.problems.some((p) => p.text.includes("b")));
  assert.equal(plan.scale, 0.75);
  const fits = pagePlan(m, grids, 200, 200); // same size: nothing to do
  assert.deepEqual([fits.problems, fits.scale], [[], 1]);
});

test("scaling plots shrinks the frames inside each panel, label margins and text unchanged", () => {
  // a panel whose box has a 5 mm label margin left of a 20 x 10 frame
  const [p, pAx] = [
    { ...a, box: rect(0, 0, 25, 10) },
    { ...aAx, box: rect(5, 0, 20, 10), frame: rect(5, 0, 20, 10) },
  ];
  const m = { ...model, groups: [p, b, c], targets: [pAx, bAx, cAx] } as Model;
  const edits = ops(scalePlotsEdit(m, 0.5));
  const placeA = edits.find((e) => e.op === "place_axes" && e.target === "a_ax") as { rect_mm: number[] };
  assert.deepEqual(placeA.rect_mm, [5, 0, 10, 5]); // about the frame's top-left: the label margin stays 5 mm
});

test("after scaling, a panel still wider than its cell gets its plots scaled a little more, from its measured box", () => {
  // cell 60 x 50; panel a measured 64 wide after a first scaling: a 4 mm label margin and a 60-wide frame
  // (the plot's own box, its tight bbox, holds its labels: 64 wide, as the render reports it)
  const [p, pAx] = [
    { ...a, box: rect(0, 0, 64, 10) },
    { ...aAx, box: rect(0, 0, 64, 10), frame: rect(4, 0, 60, 10) },
  ];
  const m = { ...model, groups: [p, b, c], targets: [pAx, bAx, cAx] } as Model;
  const e = ops(refitEdit(m, grids, 0.3)).find((x) => x.op === "place_axes" && x.target === "a_ax") as {
    rect_mm: number[];
  };
  assert.ok(e && e.rect_mm[2] + 4 <= 60 - 0.3 + 1e-9, `frame ${e?.rect_mm} leaves the box within the cell`);
  assert.deepEqual(e.rect_mm.slice(0, 2), [4, 0]); // about the frame's top-left
  assert.equal(refitEdit(model, grids, 0.3), null); // everything fits: nothing to do
});

test("the page preview shows panels at the size the chosen plot scale gives, centred in their new cells", () => {
  const m = { ...model, page: page(200, 200) } as Model;
  const plan = pagePlan(m, grids, 100, 200); // cells 30 x 50; scale 0.75 (b's 40-wide frame)
  const shown = pagePreviewRects(m, plan, plan.scale);
  assert.deepEqual(shown.get(b), rect(0, 50 + (50 - 7.5) / 2, 30, 7.5)); // b (row 1, col 0): 40 x 10 -> 30 x 7.5, centred in its cell at (0, 50)
});

test("a fixed-aspect plot is measured by what it draws, not by its larger allocated frame", () => {
  // c keeps its aspect: allocated 40 x 30, drawn 20 x 30 (its box); half scale must give a 10 x 15 box, not a sliver
  const cFixed = { ...cAx, frame: rect(50, 0, 40, 30), drawn: rect(60, 0, 20, 30), fixedAspect: true };
  const m = { ...model, page: page(200, 200), targets: [aAx, bAx, cFixed] } as Model;
  const shown = pagePreviewRects(m, pagePlan(m, grids, 200, 200), 0.5);
  assert.deepEqual([shown.get(c)!.w, shown.get(c)!.h], [10, 15]);
});

// --- panel letters -----------------------------------------------------------------------------------------------------
test("panel letters go a, b, c in reading order, each at its panel's top-left, and replace the old ones", () => {
  // a (0, 0) and c (60, 0) share the first row, b (0, 60) is below: reading order a, c, b
  const old: Item = {
    name: "letter_x",
    kind: "Note",
    group: null,
    box: rect(0, 0, 3, 3),
    owned: {
      kind: "text",
      follows: "a_ax",
      shift: [0, 0],
      spec: { id: "letter_x", text: "x", role: "panel_letter", anchor: { target: "a_ax", point: [0, 1] } },
    },
  };
  const note: Item = {
    ...old,
    name: "note",
    owned: { ...old.owned!, spec: { id: "note", text: "n = 3", at_mm: [5, 5] } },
  };
  const m = { ...model, owned: [old, note] } as unknown as Model;
  const edits = ops(lettersEdit(m));
  assert.deepEqual(
    edits.filter((e) => e.op === "delete_owned"),
    [{ op: "delete_owned", id: "letter_x" }],
  ); // the note stays
  const made = edits
    .filter((e) => e.op === "set_text")
    .map((e) => (e as { text: { id: string; text: string; anchor: unknown } }).text);
  assert.deepEqual(
    made.map((t) => [t.id, t.text]),
    [
      ["letter_a", "a"],
      ["letter_b", "b"],
      ["letter_c", "c"],
    ],
  );
  assert.deepEqual(made[1].anchor, { target: "c_ax", point: [0, 1], offset_mm: [0, 0] }); // c is second in reading order
});

test("scaling plots scales the shapes that follow the panel with them, about the same corner", () => {
  // panel a: 20 x 10 frame at (0, 0); an arrow following it from (10, 5) to (20, 10), page coordinates
  const arrowItem: Item = {
    name: "arrow1",
    kind: "Shape",
    group: null,
    box: rect(10, 5, 10, 5),
    owned: {
      kind: "arrow",
      follows: "a",
      shift: [0, 0],
      spec: {
        id: "arrow1",
        kind: "arrow",
        points_mm: [
          [10, 5],
          [20, 10],
        ],
        follow: "a",
      },
    },
  };
  const m = { ...model, owned: [arrowItem] } as unknown as Model;
  const e = ops(scalePlotsEdit(m, 0.5)).find((x) => x.op === "set_shape") as { shape: { points_mm: number[][] } };
  assert.deepEqual(e.shape.points_mm, [
    [5, 2.5],
    [10, 5],
  ]);
});

test("the plot scale that fits counts followers as they scale with the plots, and the panel's own labels as they stay", () => {
  // panel b's box grows to 60 wide because an arrow following it sticks out; its own artists are 40 wide.
  // Ignoring the arrow gave 0.75, at which b (with its arrow, 45 mm) still overflows its 30 mm cell
  const arrowItem: Item = {
    name: "arrow1",
    kind: "Shape",
    group: null,
    box: rect(30, 60, 30, 5),
    owned: {
      kind: "arrow",
      follows: "b",
      shift: [0, 0],
      spec: {
        id: "arrow1",
        kind: "arrow",
        points_mm: [
          [30, 60],
          [60, 65],
        ],
        follow: "b",
      },
    },
  };
  const wide = { ...b, box: rect(0, 60, 60, 10) };
  const m = { ...model, page: page(200, 200), groups: [a, wide, c], owned: [arrowItem] } as unknown as Model;
  assert.equal(pagePlan(m, grids, 100, 200).scale, 0.5); // b and its arrow, 60 mm at full size, into a 30 mm cell
  assert.equal(pagePlan({ ...m, owned: [] } as unknown as Model, grids, 100, 200).scale, 0.75); // without it: 40 into 30
});

// --- trim the page to its content ----------------------------------------------------------------------------------
test("trimming puts the page around everything on it plus a margin, and shifts it all to that margin", () => {
  // content: a (0,0,20,10), b (0,60,40,10), c (60,0,20,30) plus a free box at (90, 80, 10, 5) -> union (0,0)-(100,85)
  const free: Item = {
    name: "box1",
    kind: "Shape",
    group: null,
    box: rect(90, 80, 10, 5),
    owned: { kind: "rect", follows: null, shift: [0, 0], spec: { id: "box1", kind: "rect", rect_mm: [90, 80, 10, 5] } },
  };
  const m = { ...model, page: page(200, 200), owned: [free] } as unknown as Model;
  const plan = trimPlan(m, grids, 2)!;
  assert.deepEqual([plan.page.w, plan.page.h, plan.dx, plan.dy], [104, 89, 2, 2]);
  assert.deepEqual(plan.grids.g.rect_mm, [2, 2, 120, 100]);
  assert.ok(
    plan.moves.some((e) => e.op === "set_shape" && (e as { shape: { rect_mm: number[] } }).shape.rect_mm[0] === 92),
  );
});

test("a hidden (deleted) panel takes no room when the page is trimmed", () => {
  // as above without the free box: union (0,0)-(80,70); c (60,0,20,30) hidden -> b alone sets the width: (0,0)-(40,70)
  const hidden = model.groups.map((g) => (g.name === "c" ? { ...g, hidden: true } : g));
  const plan = trimPlan({ ...model, page: page(200, 200), owned: [], groups: hidden } as unknown as Model, grids, 2)!;
  assert.deepEqual([plan.page.w, plan.page.h], [44, 74]);
});

test("trimming counts what no target names (an unnamed suptitle) as content", () => {
  // content (0,0)-(80,70) plus an unnamed title from y -6 to -1 above it: the page reaches it, 1 mm margin
  const m = { ...model, page: page(200, 200), owned: [], unbound: [rect(10, -6, 60, 5)] } as unknown as Model;
  const p = trimPlan(m, grids, 1, "y")!;
  assert.deepEqual([p.page.h, p.dy], [78, 7]);
});

test("trimming one axis keeps the other's size and moves nothing along it", () => {
  // content without the free box: union (0,0)-(80,70) on a 200 x 200 page
  const m = { ...model, page: page(200, 200), owned: [] } as unknown as Model;
  const w = trimPlan(m, grids, 2, "x")!,
    h = trimPlan(m, grids, 2, "y")!;
  assert.deepEqual([w.page.w, w.page.h, w.dx, w.dy], [84, 200, 2, 0]);
  assert.deepEqual([h.page.w, h.page.h, h.dx, h.dy], [200, 74, 0, 2]);
  assert.deepEqual(h.grids.g.rect_mm, [0, 2, 120, 100]);
  assert.deepEqual(h.moves.at(-1), { op: "move_frame", dx_mm: 0, dy_mm: 2 }); // unnamed items shift along
});

test("a typed page size moves the chosen edge: content stays, shifts by the change, or by half of it", () => {
  const m = { ...model, page: page(200, 200), owned: [] } as unknown as Model;
  const far = edgePlan(m, grids, 160, 200, "far", "far"),
    near = edgePlan(m, grids, 160, 200, "near", "far");
  const both = edgePlan(m, grids, 200, 180, "far", "both");
  assert.deepEqual([far.dx, far.moves.length, far.overhang], [0, 0, 0]); // right edge in: nothing moves
  assert.deepEqual([near.dx, near.grids.g.rect_mm![0]], [-40, -40]); // left edge in: all 40 mm left
  assert.equal(near.overhang, 40); // a (x 0) now 40 mm off the left
  assert.deepEqual([both.dx, both.dy, both.grids.g.rect_mm![1]], [0, -10, -10]);
});

test("the trim outline as dragged becomes the page: its corner is the new origin", () => {
  const m = { ...model, page: page(200, 200), owned: [] } as unknown as Model;
  const p = cropPagePlan(m, grids, rect(-5, 3, 90, 60));
  assert.deepEqual(
    [p.page.w, p.page.h, p.dx, p.dy, p.grids.g.rect_mm![0], p.grids.g.rect_mm![1]],
    [90, 60, 5, -3, 5, -3],
  );
});

test("trimming shifts panels exactly, even ones that are not at their cell's stored place", () => {
  // a sits at its cell's top-left (no place stored: the default would centre it); a trim must not re-centre it
  const m = { ...model, page: page(200, 200), owned: [] } as unknown as Model;
  const plan = trimPlan(m, grids, 2)!;
  const e = gridsEdit(m, grids, plan.grids, plan.moves);
  assert.deepEqual(moves(e), { a: [2, 2], b: [2, 2], c: [2, 2] });
});

test("the page check uses where a panel lands in its cell (centred by default), not the cell's corner", () => {
  // a 20 x 20 panel centred in a 50 x 50 cell at x 80 lands at x 95, 15 mm off a 100 mm page
  const [p, pAx] = panel("p", 0, 0, 20, 20);
  const m = {
    page: rect(0, 0, 100, 100),
    pxPerMm: 1,
    groups: [p],
    targets: [pAx],
    grids: {},
    timing: {},
  } as unknown as Model;
  const g: Grids = {
    g: { rect_mm: [80, 0, 50, 50], rows: [1], cols: [1], gap_mm: [0, 0], cells: { p: [0, 0, 1, 1] } },
  };
  assert.deepEqual(previewRects(m, {}, g).get(p), rect(95, 15, 20, 20));
  assert.deepEqual(
    conflicts(m, g).map((c) => [c.key, c.missing]),
    [["p:page", 15]],
  );
  // placed at the cell's left edge it fits
  const left: Grids = { g: { ...g.g, place: { p: [0, 0] } } };
  assert.deepEqual(conflicts(m, left), []);
});

test("a selected panel carries its followers: they are not moved a second time", () => {
  // selecting a panel with its line and letter moved both twice
  const p: Item = {
    name: "p",
    kind: "group",
    group: null,
    box: rect(20, 20, 40, 40),
    members: ["a"],
    targets: ["a"],
    translate: [0, 0],
  };
  const a: Item = { name: "a", kind: "Axes", group: "p", box: p.box, frame: p.box };
  const own = (name: string, follows: string, spec: object): Item => ({
    name,
    kind: name === "l" ? "Note" : "Shape",
    group: null,
    box: rect(25, 25, 10, 1),
    owned: { kind: name === "l" ? "text" : "line", shift: [0, 0], follows, spec: spec as never },
  });
  const s = own("s", "p", {
    id: "s",
    kind: "line",
    points_mm: [
      [25, 25],
      [35, 25],
    ],
    follow: "p",
  });
  const l = own("l", "a", { id: "l", text: "a", anchor: { target: "a", point: [0, 1], offset_mm: [0, -2] } });
  const free = own("f", "", {
    id: "f",
    kind: "line",
    points_mm: [
      [0, 0],
      [5, 0],
    ],
  });
  free.owned!.follows = null;
  const m = {
    page: rect(0, 0, 100, 100),
    groups: [p],
    targets: [a],
    owned: [s, l, free],
    grids: {},
  } as unknown as Model;
  assert.deepEqual(
    withoutCovered(m, [p, s, l, free]).map((x) => x.name),
    ["p", "f"],
  );
  assert.deepEqual(
    withoutCovered(m, [a, l]).map((x) => x.name),
    ["a"],
  ); // the letter rides on its plot
  assert.deepEqual(
    withoutCovered(m, [s, l]).map((x) => x.name),
    ["s", "l"],
  ); // alone they move themselves
});

test("a far follower that scales with the plots decides the scale, and the measured refit still has work to do", () => {
  // a 20 x 20 plot whose line reaches 100 mm, in a cell that shrinks from 100 to 50 mm
  const [p, pAx] = panel("p", 0, 40, 20, 20);
  const far: Item = {
    name: "far",
    kind: "Shape",
    group: null,
    box: rect(0, 40, 100, 1),
    owned: {
      kind: "line",
      shift: [0, 0],
      follows: "p",
      spec: {
        id: "far",
        kind: "line",
        points_mm: [
          [0, 40],
          [100, 40],
        ],
        follow: "p",
      },
    },
  };
  const wide = { ...p, box: rect(0, 40, 100, 20) };
  const g: Grids = {
    g: { rect_mm: [0, 0, 200, 100], rows: [1], cols: [1, 1], gap_mm: [0, 0], cells: { p: [0, 0, 1, 1] } },
  };
  const m = {
    page: rect(0, 0, 200, 100),
    pxPerMm: 1,
    groups: [wide],
    targets: [pAx],
    owned: [far],
    grids: g,
    timing: {},
  } as unknown as Model;
  const plan = pagePlan(m, g, 100, 100);
  assert.equal(plan.scale, 0.5);
  assert.ok(pagePreviewRects(m, plan, plan.scale).get(wide)!.w <= 50 + 1e-6);
  assert.notEqual(refitEdit(m, plan.grids, 0.8), null);
});

test("a page change first pins every plot at its frame, so plots the script placed keep their mm size", () => {
  // a plot without a stored placement is in figure fractions and shrank with a trimmed page
  const [p, pAx] = panel("p", 20, 20, 40, 40);
  const m = {
    page: rect(0, 0, 100, 100),
    pxPerMm: 1,
    groups: [p],
    targets: [pAx],
    owned: [],
    grids: {},
    timing: {},
  } as unknown as Model;
  const pin = { op: "place_axes", target: "p_ax", rect_mm: [20, 20, 40, 40] };
  const trim = trimPlan(m, {}, 1)!;
  assert.deepEqual(trim.pins, [pin]);
  assert.deepEqual(pagePlan(m, {}, 80, 80).pins, [pin]);
});

// --- a narrower page: rearrange the grid first, scale only if that is not enough -----------------
const four = (w: number, h: number) => {
  const items = ["a", "b", "c", "d"].map((n, i) => panel(n, (i % 2) * 90 + 5, Math.floor(i / 2) * 55 + 5, w, h));
  const g: Grids = {
    main: {
      rect_mm: [0, 0, 180, 110],
      rows: [1, 1],
      cols: [1, 1],
      gap_mm: [3, 3],
      cells: { a: [0, 0, 1, 1], b: [0, 1, 1, 1], c: [1, 0, 1, 1], d: [1, 1, 1, 1] },
    },
  };
  const m = {
    page: rect(0, 0, 180, 110),
    pxPerMm: 1,
    groups: items.map((x) => x[0]),
    targets: items.map((x) => x[1]),
    owned: [],
    grids: g,
    timing: {},
  } as unknown as Model;
  return { m, g };
};

test("a 2 x 2 grid that no longer fits a narrower page becomes one column of four rows, plots at their size", () => {
  const { m, g } = four(80, 45);
  assert.ok(pagePlan(m, g, 89, 110).problems.length > 0); // kept as 2 x 2, the panels do not fit
  const r = reflowPlan(m, g, 89, 110)!;
  assert.deepEqual(r.arrangement, { grid: "main", cols: 1, rows: 4 });
  assert.deepEqual(r.problems, []);
  assert.equal(r.scale, 1);
  assert.deepEqual(r.grids.main.cells, { a: [0, 0, 1, 1], b: [1, 0, 1, 1], c: [2, 0, 1, 1], d: [3, 0, 1, 1] }); // reading order
  assert.deepEqual(r.grids.main.rect_mm, [4.5, 1, 80, 4 * 45 + 3 * 3]); // centred across the page, 1 mm from its top
  assert.equal(r.page.w, 89);
  assert.equal(r.page.h, 1 + 189 + 1); // the page holds it with a 1 mm margin
  const shown = pagePreviewRects(m, r, 1);
  assert.deepEqual(shown.get(m.groups[3]), rect(4.5, 1 + 3 * 48, 80, 45));
});

test("rearranging keeps as many columns as fit", () => {
  const items = ["a", "b", "c"].map((n, i) => panel(n, i * 60, 0, 50, 30));
  const g: Grids = {
    main: {
      rect_mm: [0, 0, 180, 40],
      rows: [1],
      cols: [1, 1, 1],
      gap_mm: [3, 3],
      cells: { a: [0, 0, 1, 1], b: [0, 1, 1, 1], c: [0, 2, 1, 1] },
    },
  };
  const m = {
    page: rect(0, 0, 180, 40),
    pxPerMm: 1,
    groups: items.map((x) => x[0]),
    targets: items.map((x) => x[1]),
    owned: [],
    grids: g,
    timing: {},
  } as unknown as Model;
  const r = reflowPlan(m, g, 120, 40)!;
  assert.deepEqual(r.arrangement, { grid: "main", cols: 2, rows: 2 });
  assert.deepEqual(r.grids.main.cells, { a: [0, 0, 1, 1], b: [0, 1, 1, 1], c: [1, 0, 1, 1] });
  assert.deepEqual(r.grids.main.rect_mm, [8.5, 1, 103, 63]); // two rows of 30 and a 3 mm gap, centred
  assert.equal(r.page.h, 65);
});

test("when even one column is too wide, the one-column arrangement comes with the plot scale that fits", () => {
  const { m, g } = four(100, 45);
  const r = reflowPlan(m, g, 89, 110)!;
  assert.deepEqual(r.arrangement, { grid: "main", cols: 1, rows: 4 });
  assert.ok(r.problems.length > 0 && r.scale < 1 && r.scale > 0.5);
});

test("no rearrangement for grids with spanning cells, or when the grid already fits", () => {
  const { m, g } = four(80, 45);
  const spanning: Grids = { main: { ...g.main, cells: { a: [0, 0, 1, 2], c: [1, 0, 1, 1], d: [1, 1, 1, 1] } } };
  assert.equal(reflowPlan(m, spanning, 89, 110), null);
  assert.equal(reflowPlan(m, g, 175, 110), null); // 2 x 2 still fits: nothing to rearrange
});

test("rearranging keeps a hidden (deleted) panel's cell after the visible ones, taking no room; the eye puts it there", () => {
  const { m, g } = four(80, 45);
  const hid = { ...m, groups: m.groups.map((x) => (x.name === "c" ? { ...x, hidden: true } : x)) } as unknown as Model;
  const r = reflowPlan(hid, g, 89, 110)!;
  assert.deepEqual(r.arrangement, { grid: "main", cols: 1, rows: 4 });
  assert.deepEqual(r.grids.main.cells, { a: [0, 0, 1, 1], b: [1, 0, 1, 1], d: [2, 0, 1, 1], c: [3, 0, 1, 1] });
  assert.equal(r.grids.main.rows[3], 4); // c's row is an empty track (MIN_TRACK_MM)
  const c = hid.groups.find((x) => x.name === "c")!;
  const two = reflowPlan(
    hid,
    {
      main: {
        ...g.main,
        cols: [1, 1, 1],
        rows: [1, 1],
        cells: { a: [0, 0, 1, 1], b: [0, 1, 1, 1], c: [0, 2, 1, 1], d: [1, 0, 1, 1] },
      },
    },
    170,
    110,
  );
  assert.ok(two);
  assert.equal(two.grids.main.rows.length, Math.ceil(3 / two.arrangement.cols)); // a free cell in the last row: no extra row
  const shown = showEdit({ ...hid, page: r.page } as Model, r.grids, c as never) as { op: string; edits: Edit[] };
  const grid = shown.edits.find((e) => e.op === "set_grid") as { spec: LayoutGrid };
  assert.equal(grid.spec.rows[3], 45); // c's empty row grows to hold it
  assert.equal(grid.spec.rect_mm![3], 4 * 45 + 3 * 3);
  const pageEdit = shown.edits.find((e) => e.op === "set_page") as { height_mm: number };
  assert.equal(pageEdit.height_mm, Math.round((r.page.h + 45 - 4) * 100) / 100); // the page grows below by as much
  assert.ok(shown.edits.some((e) => e.op === "set_hidden"));
});

test("a grid anchored below the rearranged one follows it, and the page holds both", () => {
  const { m, g } = four(80, 45);
  const [e, eAx] = panel("e", 5, 115, 70, 20);
  const grids: Grids = {
    ...g,
    low: { rows: [1], cols: [1], anchor: { to: "main", side: "below", size_mm: 25 }, cells: { e: [0, 0, 1, 1] } },
  };
  const mm = {
    ...m,
    page: rect(0, 0, 180, 140),
    groups: [...m.groups, e],
    targets: [...m.targets, eAx],
    grids,
  } as unknown as Model;
  const r = reflowPlan(mm, grids, 89, 140)!;
  assert.deepEqual(r.problems, []);
  assert.equal(r.page.h, 1 + 189 + 3 + 25 + 2); // main, the anchored row, the old 2 mm bottom margin
});

test("rearranging keeps as many columns as fit the width, even when a panel outside the grid does not fit the page", () => {
  const { m, g } = four(50, 30);
  const [wide, wideAx] = panel("wide", 5, 120, 150, 20); // outside every grid, wider than the page
  const mm = { ...m, groups: [...m.groups, wide], targets: [...m.targets, wideAx] } as unknown as Model;
  const r = reflowPlan(mm, g, 105, 110)!;
  assert.deepEqual(r.arrangement, { grid: "main", cols: 2, rows: 2 }); // 2 x 50 + 3 mm fits 103 mm: two columns
  assert.equal(r.scale, 1); // at their own size
  assert.deepEqual(r.grids.main.rect_mm!.slice(2), [103, 63]);
  // it starts at the left margin, and is named: 1 + 150 mm on a page of 105
  assert.equal(pagePreviewRects(mm, r, 1).get(wide)!.x, 1);
  const [off] = offPage(mm, r, 1);
  assert.deepEqual([off.name, off.out], ["wide", 46]);
  // scaled on its own it ends inside the right margin, at the largest whole percentage that does
  const at = (f: number) => 1 + 150 * f;
  assert.ok(at(off.scale) <= 104 && at(off.scale + 0.01) > 104, `scale ${off.scale}`);
  // that touches its plot only, at the place the plan moves the panel to: the grid's panels keep their size
  const to = r.freeTo.wide,
    e = scalePlotsEdit(mm, r.scale, { wide: off.scale }, r.freeTo);
  assert.deepEqual(e, {
    op: "place_axes",
    target: wideAx.name,
    rect_mm: [to.x, to.y, 150 * off.scale, 20 * off.scale].map((v) => Math.round(v * 100) / 100),
  });
  // the same when every plot is scaled: a panel outside the grid stays where the plan moved it
  const all = scalePlotsEdit(mm, 0.5, {}, r.freeTo) as { edits: Array<{ target: string; rect_mm: number[] }> };
  assert.deepEqual(all.edits.find((x) => x.target === wideAx.name)!.rect_mm.slice(0, 2), [to.x, to.y]);
  assert.equal(scalePlotsEdit(mm, 1), null); // nothing to scale: no edit
  // an image is drawn narrower than its frame: its left edge stays where it was, and the frame moves
  const image = { ...wideAx, drawn: rect(45, 120, 70, 20) },
    mi = { ...mm, targets: [...m.targets, image] } as unknown as Model;
  assert.deepEqual((scalePlotsEdit(mi, 1, { wide: 0.5 }) as { rect_mm: number[] }).rect_mm, [25, 120, 75, 10]);
});

test("rearranging keeps a panel below the grid under it and on the page, whatever height was asked for", () => {
  const { m, g } = four(80, 45);
  // 60 mm wide, 5 mm below the grid (which ends at 110), near the page's right edge
  const [low, lowAx] = panel("low", 115, 115, 60, 30);
  const mm = {
    ...m,
    page: rect(0, 0, 180, 150),
    groups: [...m.groups, low],
    targets: [...m.targets, lowAx],
  } as unknown as Model;
  for (const h of [100, 150]) {
    const r = reflowPlan(mm, g, 89, h)!,
      bottom = r.grids.main.rect_mm![1] + r.grids.main.rect_mm![3];
    const to = pagePreviewRects(mm, r, r.scale).get(low)!;
    // in proportion it would start at 56.9 mm and leave the page; it ends at the right margin instead
    assert.deepEqual(to, rect(28, bottom + 5, 60, 30));
    // the page holds it, also when the height asked for would not; a taller one keeps its margin below the grid
    assert.equal(r.page.h, Math.max(bottom + 5 + 30 + 1, bottom + h - 110));
    assert.deepEqual(offPage(mm, r, r.scale), []);
  }
});
