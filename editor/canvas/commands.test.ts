import assert from "node:assert/strict";
import test from "node:test";

Object.defineProperty(globalThis, "navigator", { value: { platform: "Linux" }, configurable: true });
test("repeated inspector rebuilds only notify controls still attached", async () => {
  const { changed, onCommandsChanged } = await import("./commands");
  let calls = 0;
  let previous: Array<{ isConnected: boolean }> = [];
  for (let refresh = 0; refresh < 200; refresh++) {
    for (const owner of previous) owner.isConnected = false;
    previous = Array.from({ length: 20 }, () => ({ isConnected: true }));
    for (const owner of previous)
      onCommandsChanged(() => {
        calls++;
      }, owner as HTMLElement);
    changed();
  }
  assert.equal(calls, 4000);
  for (const owner of previous) owner.isConnected = false;
  changed();
  assert.equal(calls, 4000);
});

test("menus show a command's short name; the rest is its explanation", async () => {
  const { splitTitle } = await import("./commands");
  assert.deepEqual(splitTitle("Delete the selection (what the script draws is hidden: Layers shows it again)"), [
    "Delete the selection",
    "what the script draws is hidden: Layers shows it again",
  ]);
  assert.deepEqual(splitTitle("Connect inset: a box on the larger plot"), [
    "Connect inset",
    "a box on the larger plot",
  ]);
  assert.deepEqual(splitTitle("Arrange in grid…"), ["Arrange in grid…", ""]);
});

test("a command that changes the layout waits for the render in flight; a view command does not", async () => {
  const { register, run, handleKey } = await import("./commands");
  const { runWaiting } = await import("./later");
  const { state } = await import("./state");
  const ran: string[] = [];
  let selected = 1;
  state.busy = true; // an edit is being rendered
  register([
    { id: "t.group", title: "Group", keys: ["Ctrl+G"], enabled: () => selected > 1, run: () => ran.push("group") },
    { id: "t.zoom", title: "Zoom in", keys: ["Ctrl+="], anytime: true, run: () => ran.push("zoom") },
  ]);
  const key = (k: string) =>
    handleKey({ key: k, ctrlKey: true, metaKey: false, altKey: false, shiftKey: false } as KeyboardEvent);
  run("t.zoom");
  assert.equal(key("g"), true); // taken, though nothing ran yet
  run("t.group");
  assert.deepEqual(ran, ["zoom"]);
  state.busy = false;
  selected = 2; // the render arrived, and with it a selection of two
  runWaiting();
  assert.deepEqual(ran, ["zoom", "group", "group"]); // enabled is decided on the new picture, not when pressed
  run("t.group");
  assert.deepEqual(ran, ["zoom", "group", "group", "group"]);
});
