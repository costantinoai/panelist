// Known-answer tests for the Legend section (run: npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { columnsChange, frameOf, legendEdit } from "./legend";

test("columns, frame and the edit", () => {
  assert.deepEqual(columnsChange("2"), { ncols: 2 });
  assert.deepEqual(columnsChange(" "), { ncols: null });
  assert.equal(columnsChange("0"), null);
  assert.equal(columnsChange("1.5"), null);
  assert.equal(frameOf(undefined), "script");
  assert.equal(frameOf({ frame: false }), "off");
  assert.deepEqual(legendEdit("a.legend", { frame: true }), {
    op: "set_legend",
    target: "a.legend",
    change: { frame: true },
  });
});
