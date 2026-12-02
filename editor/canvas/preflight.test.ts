// Known-answer tests for the Check section's rows (run: npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { checkable, preflightRows } from "./preflight";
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
