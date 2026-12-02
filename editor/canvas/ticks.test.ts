// Known-answer tests for the Ticks section's edits (run: npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  formatChange,
  formatOf,
  minorOf,
  parseValues,
  sideChange,
  sideOf,
  tickEdit,
  whereChange,
  whereOf,
} from "./ticks";

test("where the ticks go, and what choosing a place sends", () => {
  assert.equal(whereOf(undefined), "script");
  assert.equal(whereOf({ at: [0, 1] }), "at");
  assert.equal(whereOf({ step: 0.5, decimals: 1 }), "step");
  assert.equal(whereOf({ max_n: 4 }), "max_n");
  assert.deepEqual(whereChange("script", { step: 1 }), { at: null, step: null, max_n: null });
  assert.deepEqual(whereChange("max_n", undefined), { max_n: 5 });
  assert.equal(whereChange("step", undefined), null); // Every needs a step typed first
  assert.equal(whereChange("at", undefined), null);
});

test("values are parsed from commas, spaces or semicolons; a bad part refuses all", () => {
  assert.deepEqual(parseValues("0, 0.5;1  2"), [0, 0.5, 1, 2]);
  assert.equal(parseValues("0, a"), null);
  assert.equal(parseValues("  "), null);
});

test("format, labels per side and minor ticks", () => {
  assert.equal(formatOf({ decimals: 2 }), "decimals");
  assert.equal(formatOf({ format: "percent", decimals: 0 }), "percent");
  assert.deepEqual(formatChange("script", { format: "sci" }), { format: null, decimals: null });
  assert.deepEqual(formatChange("decimals", undefined), { format: null, decimals: 1 });
  assert.deepEqual(formatChange("thousands", { decimals: 2 }), { format: "thousands" });
  assert.deepEqual(sideChange("top", "show"), { labels: { top: true } });
  assert.deepEqual(sideChange("top", "script"), { labels: { top: null } });
  assert.equal(sideOf({ labels: { bottom: false } }, "bottom"), "hide");
  assert.equal(sideOf({ labels: { bottom: false } }, "top"), "script");
  assert.equal(minorOf({ minor: true }), "on");
  assert.deepEqual(tickEdit("a", "y", { minor: false }), {
    op: "set_ticks",
    target: "a",
    axis: "y",
    change: { minor: false },
  });
});
