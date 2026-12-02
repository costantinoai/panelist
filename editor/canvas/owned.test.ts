// Known-answer tests for shapes and texts the layout owns: model items and the edits that move, resize and create them.
import assert from "node:assert/strict";
import { test } from "node:test";
import { rect } from "./geometry";
import {
  endpointEdit,
  endpoints,
  followAt,
  followEdit,
  newShapeEdit,
  newTextEdit,
  nextId,
  ownedItems,
  ownedMoveEdit,
  ownedRect,
  ownedRectEdit,
  ownedStyleEdit,
  textEdit,
} from "./owned";
import type { ServerOwned } from "./protocol";
import type { Item, Model } from "./state";

const k = 2; // px per mm
const arrow: ServerOwned = {
  id: "arrow1",
  kind: "arrow",
  box: [40, 40, 40, 20],
  follows: "panel_b",
  shift_mm: [9, 0],
  spec: {
    id: "arrow1",
    kind: "arrow",
    points_mm: [
      [11, 20],
      [31, 30],
    ],
    follow: "panel_b",
  },
};
const box: ServerOwned = {
  id: "box1",
  kind: "rect",
  box: [200, 20, 60, 40],
  follows: null,
  shift_mm: [0, 0],
  spec: { id: "box1", kind: "rect", rect_mm: [100, 10, 30, 20] },
};
const letter: ServerOwned = {
  id: "letter_a",
  kind: "text",
  box: [10, 10, 6, 8],
  follows: "a",
  shift_mm: [0, 0],
  spec: {
    id: "letter_a",
    text: "a",
    role: "panel_letter",
    anchor: { target: "a", point: [0, 1], offset_mm: [-12, -4] },
  },
};
const [A, B, L] = ownedItems([arrow, box, letter], k);
const panel: Item = {
  name: "panel_b",
  kind: "group",
  group: null,
  box: rect(0, 0, 60, 40),
  members: [],
  translate: [9, 0],
};
const model = {
  page: rect(0, 0, 180, 110),
  groups: [panel],
  targets: [],
  owned: [A, B, L],
  grids: {},
} as unknown as Model;

test("owned items are selectable items in page mm, with their kind", () => {
  assert.deepEqual([A.kind, A.name, A.box], ["Shape", "arrow1", rect(20, 20, 20, 10)]);
  assert.equal(L.kind, "Note");
});

test("moving a shape or a text changes its own coordinates, never what it follows", () => {
  assert.deepEqual(ownedMoveEdit(A, 2, 3), {
    op: "set_shape",
    shape: {
      ...arrow.spec,
      points_mm: [
        [13, 23],
        [33, 33],
      ],
    },
  });
  assert.deepEqual(ownedMoveEdit(B, -1, 0), { op: "set_shape", shape: { ...box.spec, rect_mm: [99, 10, 30, 20] } });
  assert.deepEqual(ownedMoveEdit(L, 1, 1), {
    op: "set_text",
    text: { ...letter.spec, anchor: { target: "a", point: [0, 1], offset_mm: [-11, -3] } },
  });
});

test("a box is resized on the page and stored without its follow shift; line ends are page points", () => {
  assert.deepEqual(ownedRect(B), rect(100, 10, 30, 20));
  assert.deepEqual(ownedRectEdit(B, rect(100, 10, 40, 25)), {
    op: "set_shape",
    shape: { ...box.spec, rect_mm: [100, 10, 40, 25] },
  });
  assert.deepEqual(endpoints(A), [
    [20, 20],
    [40, 30],
  ]); // + the 9 mm shift of panel_b
  assert.deepEqual(endpointEdit(A, 1, 50, 35), {
    op: "set_shape",
    shape: {
      ...arrow.spec,
      points_mm: [
        [11, 20],
        [41, 35],
      ],
    },
  });
});

test("a new shape gets a fresh id and follows the panel it is drawn on, stored without that panel's shift", () => {
  assert.equal(nextId(model, "arrow"), "arrow2");
  assert.equal(followAt(model, 30, 20), panel);
  assert.equal(followAt(model, 150, 100), null);
  assert.deepEqual(newShapeEdit(model, "rect", 10, 5, 30, 15), {
    op: "set_shape",
    shape: { id: "rect1", kind: "rect", rect_mm: [1, 5, 20, 10], follow: "panel_b" },
  });
  assert.deepEqual(newShapeEdit(model, "line", 150, 100, 160, 105), {
    op: "set_shape",
    shape: {
      id: "line1",
      kind: "line",
      points_mm: [
        [150, 100],
        [160, 105],
      ],
    },
  });
  assert.deepEqual(newTextEdit(model, 150, 100), {
    op: "set_text",
    text: { id: "text1", text: "Text", at_mm: [150, 100], box: { fill: "#ffffff", edge: "#000000", pad_mm: 1 } },
  });
});

test("style changes merge into the shape's style; a key set to undefined goes back to the default", () => {
  assert.deepEqual(ownedStyleEdit(A, { color: "#d62728", width_pt: 1.5 }), {
    op: "set_shape",
    shape: { ...arrow.spec, style: { color: "#d62728", width_pt: 1.5 } },
  });
  const styled = ownedItems([{ ...arrow, spec: { ...arrow.spec, style: { dash: "dashed" } } }], k)[0];
  assert.deepEqual(ownedStyleEdit(styled, { dash: undefined }), {
    op: "set_shape",
    shape: { ...arrow.spec, style: {} },
  });
});

test("a text's words and its box change in place", () => {
  const T = ownedItems(
    [
      {
        id: "text1",
        kind: "text",
        box: [0, 0, 10, 4],
        follows: null,
        shift_mm: [0, 0],
        spec: { id: "text1", text: "Text", at_mm: [5, 5], box: { fill: "#ffffff", edge: "#000000", pad_mm: 1 } },
      },
    ],
    k,
  )[0];
  assert.deepEqual(textEdit(T, { text: "n = 12" }), { op: "set_text", text: { ...T.owned!.spec, text: "n = 12" } });
  const plain = textEdit(T, { box: undefined });
  assert.equal("box" in (plain as { text: object }).text, false);
});

test("switching what an item follows keeps it where it is on the page", () => {
  // the arrow follows panel_b (shift 9 mm): to the page, its stored points gain the 9 mm; back again, they lose it
  assert.deepEqual(followEdit(A, null), {
    op: "set_shape",
    shape: {
      id: "arrow1",
      kind: "arrow",
      points_mm: [
        [20, 20],
        [40, 30],
      ],
    },
  });
  const free = ownedItems([{ ...box, spec: { ...box.spec } }], k)[0];
  assert.deepEqual(followEdit(free, panel), {
    op: "set_shape",
    shape: { ...box.spec, rect_mm: [91, 10, 30, 20], follow: "panel_b" },
  });
});

test("Delete removes owned items and hides what the script draws (a panel: every target in it)", async () => {
  const { deleteEdit } = await import("./state");
  const owned = {
    name: "box1",
    kind: "Shape",
    group: null,
    box: rect(0, 0, 1, 1),
    owned: { kind: "rect" },
  } as unknown as Item;
  const panel = {
    name: "panel_a",
    kind: "group",
    group: null,
    box: rect(0, 0, 1, 1),
    targets: ["ax_a", "title_a"],
  } as Item;
  const text = { name: "suptitle", kind: "Text", group: null, box: rect(0, 0, 1, 1) } as Item;
  assert.deepEqual(deleteEdit([text]), { op: "set_hidden", names: ["suptitle"], hidden: true });
  assert.deepEqual(deleteEdit([owned, panel, text]), {
    op: "batch",
    edits: [
      { op: "delete_owned", id: "box1" },
      { op: "set_hidden", names: ["ax_a", "title_a", "suptitle"], hidden: true },
    ],
  });
  assert.equal(deleteEdit([]), null);
  const letter = {
    name: "letter_a",
    kind: "Note",
    group: null,
    box: rect(0, 0, 1, 1),
    owned: { kind: "text", follows: "ax_a" },
  } as unknown as Item;
  const other = {
    name: "letter_b",
    kind: "Note",
    group: null,
    box: rect(0, 0, 1, 1),
    owned: { kind: "text", follows: "ax_b" },
  } as unknown as Item;
  assert.deepEqual(deleteEdit([panel], [letter, other]), {
    op: "batch",
    edits: [
      { op: "delete_owned", id: "letter_a" }, // its letter goes too
      { op: "set_hidden", names: ["ax_a", "title_a"], hidden: true },
    ],
  });
});

test("connect inset: the smaller plot is the inset; an inset shape never moves, scales or follows a panel", async () => {
  const { insetEdit, ownedMoveEdit, scaleOwnedEdit, followEdit } = await import("./owned");
  const big = { name: "main", kind: "Axes", frame: { x: 0, y: 0, w: 80, h: 60 } },
    small = { name: "zoom", kind: "Axes", frame: { x: 90, y: 0, w: 20, h: 20 } };
  const m = { targets: [big, small], owned: [], groups: [] } as unknown as import("./state").Model;
  assert.deepEqual(insetEdit(m, [big, small] as never), {
    op: "set_shape",
    shape: { id: "inset1", kind: "inset", inset: "zoom", parent: "main" },
  });
  assert.equal(insetEdit(m, [big] as never), null);
  const spec = { id: "inset1", kind: "inset", inset: "zoom", parent: "main" };
  const it = {
    name: "inset1",
    kind: "Shape",
    group: null,
    box: { x: 0, y: 0, w: 1, h: 1 },
    owned: { kind: "inset", spec, shift: [0, 0], follows: null },
  } as never;
  assert.equal(ownedMoveEdit(it, 1, 1), null);
  assert.equal(scaleOwnedEdit(it, 0, 0, 0.5), null);
  assert.deepEqual(followEdit(it, null), { op: "set_shape", shape: spec });
});
