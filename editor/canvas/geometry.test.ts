// Known-answer tests for the pure geometry (run: npm test; esbuild bundles this file for node --test).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  fit,
  pick,
  rect,
  resize,
  snapMove,
  snapMovePreferring,
  snapResize,
  toMm,
  toScreen,
  withEqualGaps,
  zoomAt,
} from "./geometry";

test("view transform round-trips and zoom keeps the anchor point fixed", () => {
  const v = fit(180, 120, 1000, 800, 20);
  const s = toScreen(v, rect(18, 12, 36, 24));
  const [x, y] = toMm(v, s.x, s.y);
  assert.ok(Math.abs(x - 18) < 1e-9 && Math.abs(y - 12) < 1e-9);
  const z = zoomAt(v, 300, 200, 2);
  assert.deepEqual(
    toMm(z, 300, 200).map((n) => +n.toFixed(9)),
    toMm(v, 300, 200).map((n) => +n.toFixed(9)),
  );
});

test("pick returns the smallest rect under the point", () => {
  const items = [{ r: rect(0, 0, 100, 100) }, { r: rect(10, 10, 20, 20) }, { r: rect(50, 50, 5, 5) }];
  assert.equal(
    pick(items, (i) => i.r, 15, 15),
    items[1],
  );
  assert.equal(
    pick(items, (i) => i.r, 80, 80),
    items[0],
  );
  assert.equal(
    pick(items, (i) => i.r, 200, 0),
    null,
  );
});

test("snapMove aligns a left edge within tolerance and reports a guide", () => {
  const base = rect(10, 10, 20, 10),
    other = rect(40, 40, 20, 10);
  const s = snapMove(base, 29.4, 0, [other], 1); // left edge would land at 39.4, snaps to 40
  assert.ok(Math.abs(s.dx - 30) < 1e-9 && s.dy === 0);
  assert.equal(s.guides.length, 1);
  assert.equal(s.guides[0].axis, "x");
  assert.equal(s.guides[0].at, 40);
  const far = snapMove(base, 25, 0, [other], 1); // 5 mm away: no snap
  assert.equal(far.dx, 25);
  assert.equal(far.guides.length, 0);
});

test("resize respects the minimum size and moves only the dragged edges", () => {
  const r = rect(10, 10, 20, 10);
  assert.deepEqual(resize(r, "se", 5, 2), rect(10, 10, 25, 12));
  assert.deepEqual(resize(r, "w", -3, 99), rect(7, 10, 23, 10));
  assert.deepEqual(resize(r, "n", 0, 50, 2), rect(10, 18, 20, 2));
});

test("snapResize snaps the moved edge only", () => {
  const out = snapResize(rect(10, 10, 29.6, 10), "e", [rect(40, 0, 5, 5)], 1);
  assert.ok(Math.abs(out.rect.x + out.rect.w - 40) < 1e-9 && out.rect.x === 10);
  assert.equal(out.guides[0].at, 40);
});

test("resize with keepRatio keeps proportions and anchors the opposite corner", () => {
  const r = rect(10, 10, 20, 20); // square, like an RDM
  const se = resize(r, "se", 10, 2, 2, true); // larger relative change wins: width +10
  assert.deepEqual(se, rect(10, 10, 30, 30));
  const nw = resize(r, "nw", -5, 0, 2, true); // grows up-left, bottom-right stays
  assert.deepEqual(nw, rect(5, 5, 25, 25));
  const e = resize(rect(0, 0, 40, 20), "e", 20, 0, 2, true); // edge: other side scales around its centre
  assert.deepEqual(e, rect(0, -5, 60, 30));
});

import { align, autoGrid, contain, distribute, equalGaps, gridArrange, matchSize, readingOrder } from "./geometry";

test("align to a reference rect", () => {
  const rs = [rect(10, 10, 20, 10), rect(40, 30, 10, 20)],
    ref = rect(10, 10, 40, 40);
  assert.deepEqual(
    align(rs, "left", ref).map((r) => r.x),
    [10, 10],
  );
  assert.deepEqual(
    align(rs, "right", ref).map((r) => r.x + r.w),
    [50, 50],
  );
  assert.deepEqual(
    align(rs, "vcenter", ref).map((r) => r.y + r.h / 2),
    [30, 30],
  );
});

test("distribute makes gaps equal, or uses a fixed gap", () => {
  const rs = [rect(0, 0, 10, 5), rect(50, 0, 10, 5), rect(13, 0, 10, 5)]; // unsorted on purpose
  const eq = distribute(rs, "x");
  assert.deepEqual(
    eq.map((r) => r.x),
    [0, 50, 25],
  ); // gaps 15 and 15
  const fixed = distribute(rs, "x", 2);
  assert.deepEqual(
    fixed.map((r) => r.x),
    [0, 24, 12],
  );
});

test("match size uses the largest and keeps top-left", () => {
  const out = matchSize([rect(0, 0, 10, 5), rect(20, 3, 30, 8)], "w");
  assert.deepEqual(out, [rect(0, 0, 30, 5), rect(20, 3, 30, 8)]);
});

test("reading order groups rows by centre, then left to right", () => {
  const rs = [rect(60, 1, 10, 10), rect(0, 0, 10, 10), rect(5, 30, 10, 10), rect(30, 2, 10, 10)];
  assert.deepEqual(readingOrder(rs), [1, 3, 0, 2]);
});

test("grid arrange: cells as large as the largest item, fill or keep size", () => {
  const rs = [rect(50, 50, 10, 10), rect(0, 0, 20, 8), rect(30, 0, 10, 10), rect(0, 40, 10, 10)];
  const out = gridArrange(rs, { rows: 2, cols: 2, gapX: 5, gapY: 3, fill: false });
  // reading order: (0,0) (30,0) | (0,40) (50,50); bounds start at (0,0); cells 20 x 10
  assert.deepEqual(out[1], rect(0, 0, 20, 8));
  assert.deepEqual(out[2], rect(25, 0, 10, 10));
  assert.deepEqual(out[3], rect(0, 13, 10, 10));
  assert.deepEqual(out[0], rect(25, 13, 10, 10));
  const filled = gridArrange(rs, { rows: 2, cols: 2, gapX: 5, gapY: 3, fill: true });
  assert.deepEqual(filled[2], rect(25, 0, 20, 10));
  assert.deepEqual(autoGrid(5), { rows: 2, cols: 3 });
  assert.deepEqual(contain(rect(0, 0, 40, 20), 1), rect(10, 0, 20, 20));
});

test("equalGaps centres a rect between its neighbours and labels both gaps", () => {
  const left = rect(0, 0, 10, 10),
    right = rect(40, 0, 10, 10);
  const out = equalGaps(rect(19.5, 2, 10, 5), [left, right], 1)!; // gaps 9.5 and 10.5 -> both 10
  assert.ok(Math.abs(out.dx - 0.5) < 1e-9 && out.dy === 0);
  assert.equal(out.guides.length, 2);
  assert.equal(out.guides[0].label, "10.0 mm");
  assert.equal(equalGaps(rect(14, 2, 10, 5), [left, right], 1), null); // 4 vs 16: too far from equal
});

test("snapMove also lines up the moving plot frames with other frames", () => {
  // a panel box 0..40 whose frame starts at 8 (labels on the left); another frame starts at 58: moving by 49.6
  // brings the moving frame to 57.6, within tolerance of 58, though no box edge is near anything
  const s = snapMove(rect(0, 0, 40, 20), 49.6, 0, [], 0.5, {
    moving: [rect(8, 2, 30, 15)],
    others: [rect(58, 100, 30, 20)],
  });
  assert.ok(Math.abs(s.dx - 50) < 1e-9);
  assert.equal(s.guides[0].at, 58);
});

test("snapping prefers the cell's centre and edges, axis by axis, over other lines in reach", () => {
  // moving a 20-wide box by 39.4 puts its centre at 49.4: the cell centre (50) is 0.6 away, another panel's edge
  // (49.5) only 0.1 away; the cell wins on x. On y nothing of the cell is in reach, so the panel edge (y 30) wins.
  const s = snapMovePreferring(rect(0, 0, 20, 10), 39.4, 19.8, [rect(0, 0, 100, 100)], [rect(49.5, 30, 10, 10)], 1);
  assert.ok(Math.abs(s.dx - 40) < 1e-9 && Math.abs(s.dy - 20) < 1e-9);
  assert.deepEqual(
    s.guides.map((g) => [g.axis, g.at]),
    [
      ["x", 50],
      ["y", 30],
    ],
  );
});

test("equal gaps never move an axis that already snapped to a line", () => {
  const line = { dx: 40, dy: 3, guides: [{ axis: "x" as const, at: 50, from: 0, to: 10 }] };
  const gaps = {
    dx: 0.7,
    dy: 0.4,
    guides: [
      { axis: "x" as const, at: 1, from: 0, to: 1 },
      { axis: "y" as const, at: 2, from: 0, to: 1 },
    ],
  };
  const s = withEqualGaps(line, gaps);
  assert.equal(s.dx, 40); // x kept its line
  assert.ok(Math.abs(s.dy - 3.4) < 1e-9); // y had none: the equal gap applies
  assert.deepEqual(
    s.guides.map((g) => g.axis),
    ["x", "y"],
  );
});

test("a moving plot frame never snaps to a box or a cell: the panel box is what centres in a cell", () => {
  // the frame's centre (49.6) is 0.4 from the cell centre (50), the box centre (46.6) is out of reach: no snap
  const frame = { moving: [rect(11, 2, 30, 15)], others: [] };
  const s = snapMovePreferring(rect(0, 0, 40, 20), 26.6, 0, [rect(0, 0, 100, 100)], [], 1, frame);
  assert.equal(s.dx, 26.6);
  assert.ok(!s.guides.some((g) => g.axis === "x")); // (its top edge does sit on the cell top: a y guide)
});

test("an equal-gap correction refused because its axis snapped to a line leaves no gap guides behind", () => {
  // x gaps 10 and 20 would want dx 5, but x snapped to a line (dx 0): no "15.0 mm" labels
  const gaps = equalGaps(rect(20, 0, 10, 10), [rect(0, 0, 10, 10), rect(50, 0, 10, 10)], 10);
  const s = withEqualGaps({ dx: 0, dy: 0, guides: [{ axis: "x", at: 5, from: 0, to: 20 }] }, gaps);
  assert.equal(s.dx, 0);
  assert.equal(s.guides.filter((g) => g.label).length, 0);
  // not snapped on x: the correction and its two labelled guides are kept
  const free = withEqualGaps({ dx: 0, dy: 0, guides: [] }, gaps);
  assert.equal(free.dx, 5);
  assert.deepEqual(
    free.guides.map((g) => g.label),
    ["15.0 mm", "15.0 mm"],
  );
});

test("a resize with no edge to meet snaps to another plot's width, from the edge that stays", () => {
  const other = { x: 100, y: 0, w: 40, h: 30 };
  const s = snapResize({ x: 0, y: 50, w: 41, h: 20 }, "e", [other], 1.5);
  assert.deepEqual([s.rect.x, s.rect.w], [0, 40]);
  assert.equal(s.guides[0].label, "= 40.0 mm wide");
  const w = snapResize({ x: 10, y: 50, w: 39, h: 20 }, "w", [other], 1.5);
  assert.deepEqual([w.rect.x + w.rect.w, w.rect.w], [49, 40]); // the right edge stays
  const far = snapResize({ x: 0, y: 50, w: 45, h: 20 }, "e", [other], 1.5);
  assert.equal(far.rect.w, 45);
});

test("size candidates can come from elsewhere than the edges (every other plot frame)", () => {
  const s = snapResize({ x: 0, y: 50, w: 70.8, h: 20 }, "e", [], 1.5, [{ x: 200, y: 0, w: 70, h: 30 }]);
  assert.equal(s.rect.w, 70);
});
