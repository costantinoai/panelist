// Known-answer tests for the layout switcher: which layout a flip shows, the label, valid names.
import assert from "node:assert/strict";
import { test } from "node:test";
import type { LayoutsInfo } from "./protocol";
import { currentLabel, flipTarget, validName } from "./layoutlist";

const info = (current: string, unsaved: string[] = []): LayoutsInfo => ({
  current,
  unsaved,
  previous: null,
  layouts: [
    { path: "/f/fig.layout.json", name: "fig" },
    { path: "/f/fig.compact.layout.json", name: "fig.compact" },
    { path: "/f/fig.wide.layout.json", name: "fig.wide" },
  ],
});

test("a flip goes back to the layout shown before, else to the next one in the list", () => {
  assert.equal(flipTarget(info("/f/fig.wide.layout.json"), "/f/fig.layout.json"), "/f/fig.layout.json");
  assert.equal(flipTarget(info("/f/fig.layout.json"), null), "/f/fig.compact.layout.json");
  assert.equal(flipTarget(info("/f/fig.wide.layout.json"), "/f/gone.layout.json"), "/f/fig.layout.json"); // wraps
  assert.equal(
    flipTarget({ ...info("/f/fig.layout.json"), layouts: [{ path: "/f/fig.layout.json", name: "fig" }] }, null),
    null,
  );
});

test("the label is the layout's name, with a dot when it has unsaved changes; names are one word", () => {
  assert.equal(currentLabel(info("/f/fig.compact.layout.json")), "fig.compact");
  assert.equal(currentLabel(info("/f/fig.layout.json", ["/f/fig.layout.json"])), "fig ●");
  assert.deepEqual(["compact", "two-col", "v_2", "two words", "a.b", ""].map(validName), [
    true,
    true,
    true,
    false,
    false,
    false,
  ]);
});
