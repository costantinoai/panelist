// Known-answer tests for z-order moves (run: npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import { rect } from "./geometry";
import type { Item, Model } from "./state";
import { zItems, zorderEdit } from "./zorder";

const item = (name: string, kind: Item["kind"], z: number, x: number, extra: Partial<Item> = {}): Item =>
  ({ name, kind, group: null, box: rect(x, 0, 10, 10), zorder: z, ...extra }) as Item;
const a = item("a", "Axes", 0, 0),
  b = item("b", "Axes", 0, 5),
  far = item("far", "Axes", 1, 100);
const box = item("box1", "Shape", 1, 2, {
  owned: { kind: "rect", spec: {} as never, shift: [0, 0], follows: "panel_a" },
});
const panel = {
  name: "panel_a",
  kind: "group",
  group: null,
  box: rect(0, 0, 10, 10),
  targets: ["a"],
} as unknown as Item;
const m = { targets: [a, b, far], owned: [box], groups: [panel] } as unknown as Model;

test("front and back pass everything; the selection keeps its order", () => {
  assert.deepEqual(zorderEdit(m, [a], "front"), { op: "set_zorder", names: { a: 2 } });
  assert.deepEqual(zorderEdit(m, [box], "back"), { op: "set_zorder", names: { box1: -1 } });
  assert.deepEqual(zorderEdit(m, [far], "front"), { op: "set_zorder", names: { far: 2 } }); // past box1 (1)
});

test("forward and backward pass the nearest overlapping item only", () => {
  assert.deepEqual(zorderEdit(m, [a], "forward"), { op: "set_zorder", names: { a: 1 } }); // past b (0), not far away 'far'
  assert.deepEqual(zorderEdit(m, [box], "backward"), { op: "set_zorder", names: { box1: -1 } });
  assert.equal(zorderEdit(m, [far], "backward"), null); // nothing overlaps it
});

test("a panel moves its plots and what follows it together", () => {
  assert.deepEqual(
    zItems(m, [panel])
      .map((it) => it.name)
      .sort(),
    ["a", "box1"],
  );
  assert.deepEqual(zorderEdit(m, [panel], "front"), { op: "set_zorder", names: { a: 2, box1: 3 } });
});
