// Known-answer tests for the plot level: when plots are made, the edits that make, redo and switch them off, where an
// element may be moved, and the breadcrumb path.
import assert from "node:assert/strict";
import { test } from "node:test";
import { rect } from "./geometry";
import {
  levelPath,
  makePlotsEdit,
  moveTargets,
  moveToEdit,
  plotLevel,
  plotNames,
  plotsAgainEdit,
  plotsOffEdit,
} from "./levels";
import type { Item, Model } from "./state";

const R = rect(0, 0, 10, 10);
const grp = (name: string, group: string | null, members: string[], plots: string[][] | false = []): Item => ({
  name,
  kind: "group",
  group,
  box: R,
  members,
  plots,
});
const tgt = (name: string, group: string | null, kind: Item["kind"] = "Axes"): Item => ({ name, kind, group, box: R });
const model = (groups: Item[], targets: Item[]) =>
  ({ page: R, groups, targets, owned: [], grids: {} }) as unknown as Model;

// panel d, flat, as a figure with two plots in one panel has it: two plots proposed
const flatD = grp(
  "panel_d",
  null,
  ["d.ax00", "d.ax01", "d.ax02", "d.t_u", "d.t_d"],
  [
    ["d.ax00", "d.ax01"],
    ["d.ax02", "d.t_u"],
  ],
);
const flat = model(
  [flatD],
  ["d.ax00", "d.ax01", "d.ax02"]
    .map((n) => tgt(n, "panel_d"))
    .concat([tgt("d.t_u", "panel_d", "Text"), tgt("d.t_d", "panel_d", "Text")]),
);

// the same panel once its plots are made
const D = grp("panel_d", null, ["panel_d.plot1", "panel_d.plot2", "d.t_d"]);
const P1 = grp("panel_d.plot1", "panel_d", ["d.ax00", "d.ax01"]),
  P2 = grp("panel_d.plot2", "panel_d", ["d.ax02", "d.t_u"]);
const made = model(
  [D, P1, P2],
  [
    tgt("d.ax00", "panel_d.plot1"),
    tgt("d.ax01", "panel_d.plot1"),
    tgt("d.ax02", "panel_d.plot2"),
    tgt("d.t_u", "panel_d.plot2", "Text"),
    tgt("d.t_d", "panel_d", "Text"),
  ],
);

test("a panel's plot level: pending with two or more plots proposed, made once it holds groups, off when marked", () => {
  assert.equal(plotLevel(flat, flatD), "pending");
  assert.equal(plotLevel(made, D), "made");
  assert.equal(plotLevel(flat, { ...flatD, plots: [["d.ax00"]] }), "none");
  assert.equal(plotLevel(flat, { ...flatD, plots: false }), "off");
  assert.equal(plotLevel(made, P1), "none"); // a plot has no plot level of its own
});

test("the first entry makes the proposed plots in one batch, named after the panel, skipping used names", () => {
  assert.deepEqual(makePlotsEdit(flat, flatD), {
    op: "batch",
    edits: [
      { op: "group", items: ["d.ax00", "d.ax01"], name: "panel_d.plot1" },
      { op: "group", items: ["d.ax02", "d.t_u"], name: "panel_d.plot2" },
    ],
  });
  assert.equal(makePlotsEdit(made, D), null); // already made: entering changes nothing
  assert.equal(makePlotsEdit(flat, { ...flatD, plots: false }), null);
  assert.deepEqual(plotNames(made, "panel_d", 2), ["panel_d.plot3", "panel_d.plot4"]);
});

test("off and again: off dissolves and marks in one edit; again ungroups every plot and clears the mark", () => {
  assert.deepEqual(plotsOffEdit(D), { op: "plot_level", group: "panel_d", on: false });
  assert.deepEqual(plotsAgainEdit(made, D), {
    op: "batch",
    edits: [
      { op: "ungroup", group: "panel_d.plot1" },
      { op: "ungroup", group: "panel_d.plot2" },
      { op: "plot_level", group: "panel_d", on: true },
    ],
  });
});

test("an element moves to a sibling plot or back to its panel; a panel-level element into a plot; groups never", () => {
  const ax02 = made.targets.find((t) => t.name === "d.ax02")!,
    letter = made.targets.find((t) => t.name === "d.t_d")!;
  assert.deepEqual(
    moveTargets(made, ax02).map((g) => g.name),
    ["panel_d", "panel_d.plot1"],
  );
  assert.deepEqual(
    moveTargets(made, letter).map((g) => g.name),
    ["panel_d.plot1", "panel_d.plot2"],
  );
  assert.deepEqual(moveTargets(made, P1), []);
  assert.deepEqual(moveToEdit(ax02, P1), { op: "move_to", item: "d.ax02", group: "panel_d.plot1" });
});

test("the breadcrumb runs from the top level down to the entered group", () => {
  assert.deepEqual(
    levelPath(made, "panel_d.plot2").map((g) => g.name),
    ["panel_d", "panel_d.plot2"],
  );
  assert.deepEqual(levelPath(made, null), []);
});
