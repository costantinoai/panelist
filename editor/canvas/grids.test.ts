// Known-answer tests for the layout-grid geometry (npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { rect } from "./geometry";
import {
  cellAt,
  cellFree,
  cellRect,
  clipCells,
  dragLine,
  fitPanel,
  gridBoxes,
  lineAt,
  resizeTracks,
  tracks,
  withTrackSize,
  type Grids,
} from "./grids";

const near = (a: number, b: number) => Math.abs(a - b) < 1e-6;
const grids: Grids = {
  top: { rect_mm: [10, 10, 103, 63], rows: [1, 1], cols: [1, 1], gap_mm: [3, 3] },
  row: { anchor: { to: "top", side: "below", size_mm: 30, gap_mm: 4 }, rows: [1], cols: [2, 1], gap_mm: [3, 3] },
  sub: { in: { grid: "top", cell: [1, 1] }, rows: [1], cols: [1, 1], gap_mm: [2, 2] },
};

test("tracks share the length left by the gaps by weight", () => {
  assert.deepEqual(tracks(0, 103, [1, 1], 3), [
    [0, 50],
    [53, 50],
  ]);
  assert.deepEqual(tracks(0, 100, [3, 1], 0), [
    [0, 75],
    [75, 25],
  ]);
});

test("a 2x2 grid with a long row anchored below and a split cell", () => {
  const b = gridBoxes(grids);
  assert.deepEqual(b.get("top"), rect(10, 10, 103, 63));
  assert.deepEqual(b.get("row"), rect(10, 77, 103, 30)); // same width, 4 mm below
  assert.deepEqual(b.get("sub"), rect(63, 43, 50, 30)); // the bottom-right cell
  assert.deepEqual(cellRect(b.get("top")!, grids.top, [0, 0, 1, 2]), rect(10, 10, 103, 30)); // spanning the top row
  const moved = gridBoxes({ ...grids, top: { ...grids.top, rect_mm: [20, 10, 103, 63] } });
  assert.equal(moved.get("row")!.x, 20); // anchored grids follow
});

test("cell and line under the pointer", () => {
  const b = gridBoxes(grids).get("top")!;
  assert.deepEqual(cellAt(b, grids.top, 12, 12), [0, 0]);
  assert.deepEqual(cellAt(b, grids.top, 100, 60), [1, 1]);
  assert.equal(cellAt(b, grids.top, 0, 0), null);
  assert.deepEqual(lineAt(b, grids.top, 61.5, 30, 1), { axis: "col", index: 0 });
  assert.deepEqual(lineAt(b, grids.top, 30, 41.5, 1), { axis: "row", index: 0 });
  assert.equal(lineAt(b, grids.top, 30, 30, 1), null);
});

test("dragging a line changes only its two neighbours, never below the minimum", () => {
  const w = dragLine([1, 1, 1], 0, 10, 106, 3);
  assert.ok(near(w[0], 43.33) && near(w[1], 23.33) && near(w[2], 33.33));
  assert.equal(dragLine([1, 1], 0, 500, 103, 3)[1], 4);
});

test("dragging a line in a tiny grid never creates nonpositive weights", () => {
  for (const [length, gap] of [
    [5, 3],
    [5, 8],
    [6, 5.99],
  ]) {
    const result = dragLine([1, 1], 0, 0.1, length, gap);
    assert.ok(
      result.every((w) => Number.isFinite(w) && w > 0),
      String(result),
    );
  }
});

test("an anchor inherits its parent's gap on the axis it extends", () => {
  const gs: Grids = {
    top: { ...grids.top, gap_mm: [8, 3] },
    right: { rows: [1], cols: [1], anchor: { to: "top", side: "right", size_mm: 20 } },
  };
  assert.equal(gridBoxes(gs).get("right")!.x, 121);
});

test("a dragged line stops where a panel would no longer fit", () => {
  assert.deepEqual(dragLine([1, 1], 0, -45, 100, 0, [30, 10]), [30, 70]);
  assert.deepEqual(dragLine([1, 1], 0, 45, 100, 0, [30, 10]), [90, 10]);
  assert.deepEqual(dragLine([1, 1], 0, 10, 100, 0, [60, 50]), [1, 1]); // already too small: nothing moves
});

test("changing rows or columns keeps items that still fit", () => {
  assert.deepEqual(resizeTracks([2, 1], 3), [2, 1, 1.5]);
  assert.deepEqual(resizeTracks([2, 1], 1), [2]);
  assert.deepEqual(clipCells({ a: [0, 0, 1, 2], b: [1, 1, 1, 1] }, 1, 3), { a: [0, 0, 1, 2] });
  assert.ok(cellFree({ rows: [1, 1], cols: [1, 1], cells: { a: [0, 0, 1, 2] } }, [1, 0, 1, 1]));
  assert.ok(!cellFree({ rows: [1, 1], cols: [1, 1], cells: { a: [0, 0, 1, 2] } }, [0, 1, 1, 1]));
});

test("a panel fills its cell with its labels kept the same size", () => {
  // frame 40 x 30 at (20, 10); labels take 8 mm left and 6 mm below
  const f = fitPanel(rect(12, 10, 48, 36), [rect(20, 10, 40, 30)], rect(0, 0, 88, 66));
  assert.deepEqual(f.frames[0], rect(8, 0, 80, 60));
  assert.deepEqual(f.map(60, 40), [88, 60]);
  const sq = fitPanel(rect(0, 0, 10, 10), [rect(0, 0, 10, 10)], rect(0, 0, 40, 20), [true]);
  assert.deepEqual(sq.frames[0], rect(10, 0, 20, 20)); // fixed aspect: contained, centred
  // a multi-axes panel keeps its proportions: one scale, placed top-left, labels unchanged
  const k = fitPanel(rect(12, 10, 48, 36), [rect(20, 10, 40, 30)], rect(0, 0, 88, 100), [], true);
  assert.deepEqual(k.frames[0], rect(8, 0, 80, 60));
  assert.deepEqual(k.box, rect(0, 0, 88, 66));
});

test("a drawn grid keeps the arrangement of the panels under it", async () => {
  const { drawnGrid } = await import("./gridtool");
  const it = (name: string, x: number, y: number, w: number, h: number) => ({
    name,
    kind: "group" as const,
    group: null,
    box: rect(x, y, w, h),
  });
  const g = drawnGrid(rect(0, 0, 180, 120), [
    it("e", 0, 0, 100, 60),
    it("d", 105, 5, 70, 50),
    it("f", 0, 70, 170, 40),
    { name: "legend", kind: "Legend", group: null, box: rect(10, 10, 5, 5) },
  ]);
  assert.deepEqual(g.rows, [60, 40]); // two rows, sized for whole panels; the loose legend is not captured
  assert.deepEqual(g.cols, [100, 70]);
  assert.deepEqual(g.cells, { e: [0, 0, 1, 1], d: [0, 1, 1, 1], f: [1, 0, 1, 2] }); // a lone panel spans its row
});

test("fit grid: tracks hug the items, spans widen their last track, empty tracks shrink", async () => {
  const { hugTracks, spanOf } = await import("./grids");
  const g = {
    rows: [1, 1, 1],
    cols: [1, 1],
    gap_mm: [3, 3] as [number, number],
    cells: { a: [0, 0, 1, 1], b: [0, 1, 1, 1], c: [1, 0, 1, 2] } as Record<string, [number, number, number, number]>,
  };
  const t = hugTracks(g, { a: [40, 30], b: [60, 25], c: [120, 20] });
  assert.deepEqual(t.cols, [40, 77]); // 40 + 3 + 60 = 103 < 120: the last spanned column grows
  assert.deepEqual(t.rows, [30, 20, 4]); // the empty third row shrinks to the minimum
  assert.equal(spanOf(t.cols, 3), 120);
});

test("fit drops empty rows and columns, renumbering cells, but keeps split cells", async () => {
  const { compactTracks } = await import("./grids");
  const g = {
    rows: [1, 1, 1],
    cols: [1, 1, 1],
    cells: { a: [0, 0, 1, 1], b: [2, 0, 1, 3] } as Record<string, [number, number, number, number]>,
  };
  const c = compactTracks(g);
  assert.equal(c.grid.rows.length, 2);
  assert.equal(c.grid.cols.length, 3); // b spans all three columns
  assert.deepEqual(c.grid.cells, { a: [0, 0, 1, 1], b: [1, 0, 1, 3] });
  assert.equal(compactTracks(g, [[1, 1]]).grid.rows.length, 3); // row 1 holds a split cell
});

test("a track typed in mm gets that size; the others share the rest in proportion", () => {
  const w = withTrackSize([1, 1, 2], 0, 20, 106, 3)!; // free 100 mm: 25, 25, 50 -> 20, 26.67, 53.33
  const sizes = tracks(0, 106, w, 3).map((t) => +t[1].toFixed(2));
  assert.deepEqual(sizes, [20, 26.67, 53.33]);
  assert.equal(withTrackSize([1, 1], 0, 100, 103, 3), null); // nothing left for the other track
  assert.equal(withTrackSize([1], 0, 50, 100, 3), null);
});
