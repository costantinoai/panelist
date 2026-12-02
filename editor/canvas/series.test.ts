// Known-answer tests for the Series section (run: npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { seriesEdit, sizeChange } from "./series";

test("series edits and typed sizes", () => {
  assert.deepEqual(seriesEdit("a", "slow", { marker: "o" }), {
    op: "set_series",
    target: "a",
    key: "slow",
    change: { marker: "o" },
  });
  assert.deepEqual(sizeChange("linewidth_pt", "1.5"), { linewidth_pt: 1.5 });
  assert.deepEqual(sizeChange("markersize_pt", ""), { markersize_pt: null });
  assert.equal(sizeChange("linewidth_pt", "-1"), null);
});
