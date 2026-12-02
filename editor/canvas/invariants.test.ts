// Seeded random grids: the separate solver pieces (line limits, adding tracks, fitting) must agree with
// the one room check, whatever the panels and the grid. Fixed seeds, so a failure always reproduces.
import assert from "node:assert/strict";
import { test } from "node:test";
import { rect } from "./geometry";
import { dragLine, gridBoxes, type Cell, type Grids } from "./grids";
import { canonical, changeTracks, conflicts, fitGridToItems, lineLimits } from "./gridtool";
import type { Item, Model } from "./state";

/** mulberry32: a small seeded generator. */
const prng = (seed: number) => () => {
  seed |= 0;
  seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};
const sizeOnly = (cs: ReturnType<typeof conflicts>) =>
  cs
    .filter((c) => !c.key.endsWith(":page"))
    .map((c) => c.key)
    .sort();

/** A random feasible grid: panels of random sizes in distinct cells, fitted, then given some slack. */
function randomCase(rnd: () => number): { m: Model; grids: Grids } {
  const rows = 1 + Math.floor(rnd() * 3),
    cols = 1 + Math.floor(rnd() * 3),
    cells: Record<string, Cell> = {},
    groups: Item[] = [];
  for (let r = 0; r < rows; r++)
    for (let c = 0; c < cols; c++) {
      if (rnd() < 0.25) continue;
      const name = `p${r}${c}`;
      groups.push({ name, kind: "group", group: null, box: rect(0, 0, 10 + rnd() * 50, 10 + rnd() * 30), members: [] });
      cells[name] = [r, c, 1, 1];
    }
  const m = {
    page: rect(0, 0, 2000, 2000),
    pxPerMm: 1,
    groups,
    targets: [],
    grids: {},
    timing: {},
  } as unknown as Model;
  const g0: Grids = {
    g: { rect_mm: [10, 10, 50, 50], rows: Array(rows).fill(1), cols: Array(cols).fill(1), gap_mm: [3, 3], cells },
  };
  const fitted = fitGridToItems(m, g0, "g"),
    r = fitted.g.rect_mm!;
  return { m, grids: { g: { ...fitted.g, rect_mm: [r[0], r[1], r[2] + rnd() * 40, r[3] + rnd() * 40] } } };
}

test("random grids: clamped line drags, added tracks and fitting never squeeze a panel", () => {
  let checks = 0;
  for (let seed = 1; seed <= 300; seed++) {
    const rnd = prng(seed),
      { m, grids } = randomCase(rnd);
    assert.deepEqual(sizeOnly(conflicts(m, grids)), [], `seed ${seed}: the random case itself`);
    const g = grids.g,
      box = gridBoxes(grids).get("g")!;
    for (const axis of ["col", "row"] as const) {
      const ws = axis === "col" ? g.cols : g.rows;
      for (let i = 0; i + 1 < ws.length; i++) {
        const delta = (rnd() - 0.5) * 200,
          gap = (g.gap_mm ?? [3, 3])[axis === "col" ? 0 : 1];
        const lim = lineLimits(m, grids, "g", axis, i);
        const next = dragLine(ws, i, delta, axis === "col" ? box.w : box.h, gap, lim);
        const after = canonical({ g: { ...g, [axis === "col" ? "cols" : "rows"]: next } }, grids);
        assert.deepEqual(sizeOnly(conflicts(m, after)), [], `seed ${seed}: ${axis} line ${i} by ${delta.toFixed(1)}`);
        checks++;
      }
    }
    const grown = canonical(changeTracks(m, grids, "g", g.rows.length + 1, g.cols.length + 1), grids);
    assert.deepEqual(sizeOnly(conflicts(m, grown)), [], `seed ${seed}: adding a row and a column`);
    const fitted = canonical(fitGridToItems(m, grids, "g"), grids);
    assert.deepEqual(sizeOnly(conflicts(m, fitted)), [], `seed ${seed}: fit`);
    assert.deepEqual(canonical(fitted), fitted, `seed ${seed}: canonical is stable`);
    assert.ok(
      [...fitted.g.rows, ...fitted.g.cols].every((w) => w > 0),
      `seed ${seed}: positive weights`,
    );
    checks += 3;
  }
  assert.ok(checks > 1000);
});
