// Known-answer tests for the Check section's rows (run: npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { checkable, deep, depthOf, offPageText, preflightRows } from "./preflight";
import type { Model } from "./state";

test("issues point at what to select; presets without page or rules are not offered", () => {
  const a = { name: "a", kind: "Axes" },
    box = { name: "box1", kind: "Shape" };
  const m = { targets: [a], owned: [box] } as unknown as Model;
  const rows = preflightRows(m, {
    journal: "Nature",
    checked: [],
    issues: [
      { level: "error", text: "small", select: "a" },
      { level: "warning", text: "page" },
      { level: "error", text: "out", select: "box1" },
      { level: "error", text: "gone", select: "zz" },
    ],
  });
  assert.deepEqual(
    rows.map((r) => r.item?.name ?? null),
    ["a", null, "box1", null],
  );
  assert.deepEqual(
    checkable([{ id: "x" }, { id: "n", page: {} }, { id: "r", rules: {} }]).map((p) => p.id),
    ["n", "r"],
  );
});

test("a page taller than the journal allows is said: the journal picked, else the preset the layout follows", () => {
  const presets = [
    { id: "nature", name: "Nature", page: { widths_mm: { single: 89 }, max_height_mm: 247 } },
    { id: "plos-one", name: "PLOS ONE", page: { widths_mm: { text: 132 } } },
  ] as never;
  // a typed width: held against the preset the layout follows, when it follows one with a page depth
  assert.equal(deep(depthOf(presets, "nature"), 421), " That is taller than Nature's 247 mm page depth.");
  assert.equal(deep(depthOf(presets, "nature"), 247), "");
  assert.equal(deep(depthOf(presets, "plos-one"), 421), "");
  assert.equal(deep(depthOf(presets, null), 421), "");
  // a width picked from a journal: that journal's depth, whatever the layout follows
  assert.match(deep(depthOf(presets, "nature", { name: "Elsevier", maxHeight: 240 }), 421), /Elsevier's 240 mm/);
  assert.equal(deep(depthOf(presets, "nature", { name: "PLOS ONE" }), 421), "");
});

test("a panel that rearranging leaves off the page is named, with the scale of its own plots that would fit it", () => {
  const i = { name: "panel_i", out: 12.23, scale: 0.86 };
  assert.equal(
    offPageText([i], true),
    "panel_i would still leave the page by 12.2 mm: it lies outside the grid, so rearranging does not fit it. " +
      "Scaling only its plots to 86 % does; text keeps its point size.",
  );
  // two of them, and one that no scale fits
  const both = offPageText([i, { name: "panel_j", out: 3, scale: 0 }], false);
  assert.match(both, /panel_i .* 12\.2 mm, panel_j .* 3 mm: they lie .* Make them smaller, or choose a wider page\.$/);
});
