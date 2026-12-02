// Known-answer tests for the Look panel's edits (npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  colormapChange,
  customChange,
  gradient,
  lookEdit,
  lookScope,
  ownSpec,
  paletteChange,
  paletteGroups,
  repeats,
  showState,
} from "./look";
import type { PaletteEntry, ServerLook } from "./protocol";
import type { Item } from "./state";

const item = (name: string, kind: Item["kind"]): Item => ({ name, kind, group: null, box: { x: 0, y: 0, w: 1, h: 1 } });

test("the scope is the figure with nothing selected, else the one selected panel or plot", () => {
  assert.equal(lookScope([]), "figure");
  assert.equal(lookScope([item("panel_a", "group")]), "panel_a");
  assert.equal(lookScope([item("a", "Axes")]), "a");
  assert.equal(lookScope([item("note", "Text")]), null);
  assert.equal(lookScope([item("a", "Axes"), item("b", "Axes")]), null);
});

test("each change is one set_look edit; a palette goes as a name and a series count, reversed with _r", () => {
  assert.deepEqual(lookEdit("figure", { line_width_pt: 1 }), {
    op: "set_look",
    scope: "figure",
    change: { line_width_pt: 1 },
  });
  assert.deepEqual(paletteChange("viridis", true, 5), { palette: { name: "viridis_r", n: 5 } });
  assert.deepEqual(paletteChange("tab10", false, 0), { palette: { name: "tab10", n: 1 } });
  assert.deepEqual(customChange(["#112233", "#445566"]), {
    palette: { name: "Custom", colors: ["#112233", "#445566"] },
  });
  assert.deepEqual(ownSpec({ figure: { line_width_pt: 2 }, panels: { p: { tick_direction: "in" } } }, "p"), {
    tick_direction: "in",
  });
  assert.deepEqual(ownSpec({ figure: { line_width_pt: 2 } }, "figure"), { line_width_pt: 2 });
  assert.deepEqual(ownSpec({}, "q"), {});
});

const CAT: PaletteEntry[] = [
  { name: "tab10", group: "Categorical", source: "matplotlib", discrete: true, colors: ["#1f77b4", "#ff7f0e"] },
  { name: "Paired", group: "Paired", source: "matplotlib", discrete: true, colors: ["#a6cee3"] },
  { name: "viridis", group: "Sequential", source: "matplotlib", discrete: false, colors: ["#440154", "#fde725"] },
  { name: "deep", group: "Categorical", source: "seaborn", discrete: true, colors: ["#4c72b0"] },
];

test("palettes are grouped by kind in the catalogue's order", () => {
  const g = paletteGroups(CAT);
  assert.deepEqual([...g.keys()], ["Categorical", "Paired", "Sequential"]);
  assert.deepEqual(
    g.get("Categorical")!.map((p) => p.name),
    ["tab10", "deep"],
  );
});

test("more colour groups than palette colours is reported, with a re-sample for a gradient", () => {
  const sl = (palette: { name: string; colors: string[] }, n: number): ServerLook => ({
    look: { figure: { palette } },
    series: { figure: n },
    effective: { figure: { palette } },
  });
  assert.equal(repeats(sl({ name: "viridis", colors: ["#111111", "#222222", "#333333"] }, 3), "figure", CAT), null);
  assert.deepEqual(repeats(sl({ name: "viridis", colors: ["#111111", "#222222", "#333333"] }, 5), "figure", CAT), {
    groups: 5,
    colors: 3,
    resample: "viridis",
  });
  assert.deepEqual(repeats(sl({ name: "viridis_r", colors: ["#111111"] }, 2), "figure", CAT), {
    groups: 2,
    colors: 1,
    resample: "viridis_r",
  });
  assert.deepEqual(repeats(sl({ name: "tab10", colors: ["#111111"] }, 2), "figure", CAT), {
    groups: 2,
    colors: 1,
    resample: null,
  });
  assert.deepEqual(repeats(sl({ name: "Custom", colors: ["#111111"] }, 2), "figure", CAT), {
    groups: 2,
    colors: 1,
    resample: null,
  });
});

test("show is as drawn, shown or hidden; a gradient swatch spans its stops", () => {
  assert.equal(showState(undefined), "");
  assert.equal(showState(true), "show");
  assert.equal(showState(false), "hide");
  assert.equal(gradient(["#000000", "#ffffff"]), "linear-gradient(to right, #000000 0%, #ffffff 100%)");
  assert.equal(gradient(["#123456"]), "#123456");
});

test("a colour map is sent by name (reversed: _r); the backend stores its stops", () => {
  assert.deepEqual(colormapChange("cividis", false), { colormap: { name: "cividis" } });
  assert.deepEqual(lookEdit("panel_i", colormapChange("magma", true)), {
    op: "set_look",
    scope: "panel_i",
    change: { colormap: { name: "magma_r" } },
  });
});
