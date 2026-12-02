// Known-answer tests for true crops: a smaller plot at the same data scale, and back.
import assert from "node:assert/strict";
import { test } from "node:test";
import { rect } from "./geometry";
import { cropEdit, cropTarget, dataAt, transformOf, uncropEdit } from "./crop";
import type { Item } from "./state";

const plot = (over: Partial<NonNullable<Item["view"]>> = {}): Item => ({
  name: "a",
  kind: "Axes",
  group: "panel_a",
  box: rect(0, 0, 60, 40),
  frame: rect(10, 10, 40, 20),
  drawn: rect(10, 10, 40, 20),
  view: { xlim: [0, 4], ylim: [0, 2], own_xlim: [0, 4], own_ylim: [0, 2], xscale: "linear", yscale: "linear", ...over },
});
const parts = (e: unknown) => (e as { edits: Array<Record<string, unknown>> }).edits;

test("a crop shrinks the plot to the kept part and sets the limits at the same data scale", () => {
  // 10 mm per x unit, 10 mm per y unit: keep x 1..3 and y 1..2 (the upper half)
  const [place, view] = parts(cropEdit(plot(), rect(20, 10, 20, 10)));
  assert.deepEqual(place, { op: "place_axes", target: "a", rect_mm: [20, 10, 20, 10] });
  assert.deepEqual(view, { op: "set_view", target: "a", xlim: [1, 3], ylim: [1, 2], typed: null });
});

test("a log axis is cropped in log space; an inverted axis keeps its direction", () => {
  const logx = parts(cropEdit(plot({ xlim: [1, 1000], xscale: "log" }), rect(10, 10, 40 / 3, 20)))[1];
  assert.deepEqual(logx.xlim, [1, 10]);
  const image = parts(cropEdit(plot({ ylim: [2, 0] }), rect(10, 10, 40, 10)))[1]; // an image: y grows downward
  assert.deepEqual(image.ylim, [1, 0]);
});

test("reset crop grows the plot back at the same scale and gives the limits back to the script", () => {
  const cropped = { ...plot({ xlim: [1, 3], ylim: [1, 2] }), frame: rect(20, 10, 20, 10), drawn: rect(20, 10, 20, 10) };
  const [place, view] = parts(uncropEdit(cropped));
  assert.deepEqual(place, { op: "place_axes", target: "a", rect_mm: [10, 10, 40, 20] });
  assert.deepEqual(view, { op: "set_view", target: "a", xlim: null, ylim: null });
});

test("typed limits keep the frame; Reset clears only the view; a crop clears typed", async () => {
  const { limitsEdit, cropEdit: crop } = await import("./crop");
  const it = {
    name: "a",
    kind: "Axes",
    group: null,
    box: rect(0, 0, 50, 40),
    frame: rect(10, 5, 40, 30),
    view: { xlim: [0, 10], ylim: [0, 5], own_xlim: [0, 10], own_ylim: [0, 5], xscale: "linear", yscale: "linear" },
  } as unknown as Item;
  assert.deepEqual(limitsEdit(it, "x", "2", "8"), { op: "set_view", target: "a", xlim: [2, 8], typed: true });
  assert.deepEqual(limitsEdit(it, "x", "", "4"), { op: "set_view", target: "a", xlim: [0, 4], typed: true }); // empty end: the shown one
  assert.deepEqual(limitsEdit(it, "x", "8", "2"), { op: "set_view", target: "a", xlim: [2, 8], typed: true }); // ends in any order
  assert.equal(limitsEdit(it, "x", "3", "3"), null);
  const flipped = { ...it, view: { ...it.view!, ylim: [5, 0], own_ylim: [5, 0] } } as Item; // an image's y axis
  assert.deepEqual(limitsEdit(flipped, "y", "1", "4"), { op: "set_view", target: "a", ylim: [4, 1], typed: true });
  const typed = { ...it, view: { ...it.view!, xlim: [2, 8], typed: true } } as Item;
  assert.deepEqual(uncropEdit(typed), { op: "set_view", target: "a", xlim: null, ylim: null, typed: null }); // frame untouched
  assert.deepEqual(limitsEdit(typed, "x", "", ""), { op: "set_view", target: "a", xlim: null });
  const c = crop(it, rect(20, 10, 20, 20)) as { edits: Array<Record<string, unknown>> };
  assert.equal(c.edits[1].typed, null);
});

test("data at a point and the readout, linear, log and flipped", async () => {
  const { dataAt, readout } = await import("./crop");
  const lin = {
    name: "a",
    kind: "Axes",
    group: null,
    box: rect(0, 0, 60, 50),
    frame: rect(10, 10, 40, 20),
    view: { xlim: [0, 10], ylim: [0, 5], own_xlim: [0, 10], own_ylim: [0, 5], xscale: "linear", yscale: "linear" },
  } as unknown as Item;
  assert.deepEqual(dataAt(lin, 30, 20), [5, 2.5]); // the centre of the frame
  assert.equal(dataAt(lin, 5, 20), null); // outside
  const log = { ...lin, view: { ...lin.view!, xlim: [1, 1000], xscale: "log" } } as Item;
  assert.deepEqual(dataAt(log, 30, 20), [31.6227766, 2.5]);
  const img = { ...lin, view: { ...lin.view!, ylim: [5, 0] } } as Item; // an image: y runs down
  assert.deepEqual(dataAt(img, 30, 10), [5, 0]);
  const m = { targets: [lin] } as unknown as import("./state").Model;
  assert.equal(readout(m, 30, 20), "30.0, 20.0 mm · a: 5, 2.5");
  assert.equal(readout(m, 2, 2), "2.0, 2.0 mm");
});

// reference values from matplotlib's own transforms (inverse of the transformed midpoint / quarter point)
test("logit and symlog axes read out and crop through matplotlib's transforms", () => {
  const logit = plot({ xlim: [0.01, 0.9], xscale: "logit" });
  assert.ok(Math.abs(dataAt(logit, 30, 20)![0] - 0.23166247903554) < 1e-9); // the middle of the frame
  assert.ok(Math.abs((parts(cropEdit(logit, rect(10, 10, 20, 20)))[1].xlim as number[])[1] - 0.23166247903554) < 1e-9);
  const p = { linthresh: 17, base: 2, linscale: 0.5 };
  const sym = plot({ xlim: [-500, 2000], xscale: "symlog", xparams: p });
  assert.ok(Math.abs(dataAt(sym, 20, 20)![0] - -46.09772228646444) < 1e-7); // a quarter of the way
  const [f, b] = transformOf("symlog", p);
  for (const v of [-500, -17, -3, 0, 5, 17, 300]) assert.ok(Math.abs(b(f(v)) - v) < 1e-9);
});

test("a scale the canvas cannot invert has no crop and no data readout", () => {
  const odd = plot({ xscale: "function" });
  assert.equal(cropTarget({ targets: [odd] } as never, [odd]), null);
  assert.equal(dataAt(odd, 30, 20), null);
});
