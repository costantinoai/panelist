// Known-answer tests for rulers, guides and the mm grid (run: npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { rect } from "./geometry";
import { guideAt, guideRects, mmGridStep, rulerAt, rulerSteps, rulerTicks, snapGuide, RULER_PX } from "./rulers";

test("ruler steps: numbers at least 50 px apart, minor ticks at least 5 px", () => {
  assert.deepEqual(rulerSteps(3.78), { major: 20, minor: 2 }); // 100 %: 20 mm labels, 2 mm ticks
  assert.deepEqual(rulerSteps(10), { major: 5, minor: 0.5 });
  assert.deepEqual(rulerSteps(60), { major: 1, minor: 0.1 });
  assert.deepEqual(rulerSteps(0.1), { major: 500, minor: 50 });
});

test("ruler ticks start at the page origin and do not drift", () => {
  const t = rulerTicks(10, 100, 300); // page x = 0 at 100 px; 5 mm labels, 0.5 mm ticks
  assert.equal(t[0].mm, -10);
  assert.equal(t.find((k) => k.mm === 0)!.px, 100);
  assert.ok(t.find((k) => k.mm === 0)!.major && t.find((k) => k.mm === 5)!.major && !t.find((k) => k.mm === 3)!.major);
  assert.equal(t[t.length - 1].mm, 20);
  const fine = rulerTicks(60, 0, 6001); // 0.1 mm steps over 100 mm: exact values
  assert.equal(fine[fine.length - 1].mm, 100);
  assert.ok(fine.every((k) => Math.abs(k.mm * 10 - Math.round(k.mm * 10)) < 1e-9));
});

test("which ruler is under the pointer", () => {
  assert.equal(rulerAt(5, 5), "corner");
  assert.equal(rulerAt(200, 5), "y"); // top ruler: a horizontal guide
  assert.equal(rulerAt(5, 200), "x"); // left ruler: a vertical guide
  assert.equal(rulerAt(RULER_PX, RULER_PX), null);
});

test("guide hit test picks the nearest guide within reach", () => {
  const v = { zoom: 2, ox: 10, oy: 20 };
  const guides = [
    { axis: "x" as const, at: 50 },
    { axis: "y" as const, at: 30 },
    { axis: "x" as const, at: 51 },
  ];
  assert.equal(guideAt(guides, v, 111.6, 400), 2); // x = 51 mm is at 112 px
  assert.equal(guideAt(guides, v, 500, 81), 1); // y = 30 mm is at 80 px
  assert.equal(guideAt(guides, v, 300, 300), -1);
});

test("guides snap to lines in reach, else to 0.1 mm; as snap targets they span the page", () => {
  assert.equal(snapGuide(40.3, [10, 40, 41], 0.5), 40);
  assert.equal(snapGuide(42.34, [10, 40], 0.5), 42.3);
  const page = rect(0, 0, 180, 120);
  assert.deepEqual(
    guideRects(
      [
        { axis: "x", at: 30 },
        { axis: "y", at: 12 },
      ],
      page,
    ),
    [rect(30, 0, 0, 120), rect(0, 12, 180, 0)],
  );
});

test("mm grid spacing follows the zoom", () => {
  assert.equal(mmGridStep(3.78), 5);
  assert.equal(mmGridStep(4), 1);
  assert.equal(mmGridStep(0.5), 10);
  assert.equal(mmGridStep(0.3), null);
});
