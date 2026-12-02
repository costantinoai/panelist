// Known-answer tests for the Text panel's edits (run: npm test).
import assert from "node:assert/strict";
import { test } from "node:test";
import type { Preset, TextStyles } from "./protocol";
import {
  coverage,
  figureTextLabel,
  fontEdit,
  matchingPreset,
  overrideEdit,
  overrideOf,
  presetEdit,
  roleEdit,
  scaleEdit,
  sharedFont,
} from "./textstyles";

const styles = (over: Partial<TextStyles> = {}): TextStyles => ({
  roles: { title: { size: 7, weight: "bold" }, tick_label: { size: 6 } },
  apply_to: ["a"],
  reachable: ["a", "b", "a.legend"],
  ...over,
});
const nature: Preset = {
  id: "nature",
  name: "Nature",
  builtin: true,
  roles: { title: { weight: "bold", size: 7 }, tick_label: { size: 6 } },
};

test("picking a preset follows it by reference, clears the layout's own roles and the look keys it sets", () => {
  assert.deepEqual(presetEdit(nature), {
    op: "batch",
    edits: [
      { op: "set_preset", id: "nature" },
      { op: "set_styles", roles: {}, replace: true, apply_to: "all" },
    ],
  });
  const look = { line_width_pt: 0.5, tick_direction: "in" as const };
  assert.deepEqual(presetEdit({ id: "thin", name: "Thin", builtin: false, look }), {
    op: "batch",
    edits: [
      { op: "set_preset", id: "thin" },
      { op: "set_look", scope: "figure", change: { line_width_pt: null, tick_direction: null } },
    ],
  });
  assert.equal(matchingPreset(styles(), [{ id: "thin", name: "Thin", builtin: false, look }]), null); // no roles: never "chosen" by value
  assert.equal(
    matchingPreset(styles({ preset: "thin" }), [{ id: "thin", name: "Thin", builtin: false, look }])?.id,
    "thin",
  ); // the one it follows
});

test("a role change keeps the role's other keys; removing the last key removes the role", () => {
  assert.deepEqual(roleEdit(styles(), "title", { size: 8 }), {
    op: "set_styles",
    roles: { title: { size: 8, weight: "bold" } },
  });
  assert.deepEqual(roleEdit(styles(), "title", { weight: undefined }), {
    op: "set_styles",
    roles: { title: { size: 7 } },
  });
  assert.deepEqual(roleEdit(styles(), "tick_label", { size: undefined }), {
    op: "set_styles",
    roles: { tick_label: null },
  });
});

test("the first style reaches every object; a chosen reach is kept", () => {
  assert.deepEqual(roleEdit(styles({ roles: {}, apply_to: [] }), "legend", { size: 6 }), {
    op: "set_styles",
    roles: { legend: { size: 6 } },
    apply_to: "all",
  });
  assert.equal("apply_to" in roleEdit(styles(), "legend", { size: 6 }), false);
  assert.equal("apply_to" in roleEdit(styles({ apply_to: [], all_text: true }), "legend", { size: 6 }), false);
});

test("all text grows by a step, rounded to 0.1 pt and never below 1 pt", () => {
  assert.deepEqual(scaleEdit(styles(), 0.5), {
    op: "set_styles",
    roles: { title: { size: 7.5, weight: "bold" }, tick_label: { size: 6.5 } },
  });
  assert.deepEqual(scaleEdit(styles({ roles: { title: { size: 1.2 } } }), -0.5)?.roles, { title: { size: 1 } });
  assert.equal(scaleEdit(styles({ roles: { title: { weight: "bold" } } }), 0.5), null);
});

test("one font for every role, and back to the script's fonts", () => {
  const e = fontEdit(styles(), ["Arial", "DejaVu Sans"]);
  assert.deepEqual(e.roles?.title, { size: 7, weight: "bold", family: ["Arial", "DejaVu Sans"] });
  assert.deepEqual(e.roles?.legend, { family: ["Arial", "DejaVu Sans"] });
  const back = fontEdit(styles({ roles: { title: { size: 7, family: ["Arial"] } } }), undefined);
  assert.deepEqual([back.roles?.title, back.roles?.legend], [{ size: 7 }, null]);
});

test("the shared font, the matching preset and the coverage are read from the styles", () => {
  assert.equal(sharedFont(styles()), "");
  assert.deepEqual(
    sharedFont(styles({ roles: { title: { family: ["Arial"] }, legend: { size: 6, family: ["Arial"] } } })),
    ["Arial"],
  );
  assert.equal(matchingPreset(styles(), [nature])?.id, "nature"); // same values, keys in another order
  assert.equal(matchingPreset(styles({ roles: { title: { size: 8 } } }), [nature]), null);
  assert.deepEqual(coverage(styles()), { all: false, styled: 1, reachable: 3 });
  assert.deepEqual(coverage(styles({ all_text: true })), { all: true, styled: 1, reachable: 3 });
});

test("figure texts are named by their kind key", () => {
  assert.equal(figureTextLabel("fig:suptitle"), "Figure title");
  assert.equal(figureTextLabel("fig:supylabel"), "Figure y label");
  assert.equal(figureTextLabel("fig:sub1:suptitle"), "Subfigure 2 title");
  assert.equal(figureTextLabel("fig:text0"), "Figure text 1");
});

test("a text's own colour and rotation are overrides of that target (and role)", () => {
  assert.deepEqual(overrideEdit("note", null, { color: "#112233" }), {
    op: "set_override",
    target: "note",
    change: { color: "#112233" },
  });
  assert.deepEqual(overrideEdit("a", "title", { color: null }), {
    op: "set_override",
    target: "a",
    role: "title",
    change: { color: null },
  });
  const ovs = [
    { target: "a", role: "title", color: "#ff0000" },
    { target: "note", rotation: 30 },
  ];
  assert.equal(overrideOf(ovs, "a", "title")?.color, "#ff0000");
  assert.equal(overrideOf(ovs, "note", null)?.rotation, 30);
  assert.equal(overrideOf(ovs, "a", null), undefined);
});
