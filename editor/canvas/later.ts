// Input made while an edit is being rendered (a press on the canvas, arrow keys, a command that changes the layout)
// is neither run on the picture about to be replaced nor dropped: it waits here and is run, in order, once the
// render is shown, so it is checked and computed against the new picture. The one queue for all of it.
import { state } from "./state";

const waiting: Array<() => void> = [];

/** Run `f` once no edit is being rendered: at once when none is. */
export function later(f: () => void): void {
  if (state.busy) waiting.push(f);
  else f();
}

/** A render was shown: run what waited. One that sends an edit leaves the rest for that edit's render. */
export function runWaiting(): void {
  while (waiting.length && !state.busy) waiting.shift()!();
}

/** Forget what waited (an edit failed: its message comes first). */
export function dropWaiting(): void {
  waiting.length = 0;
}
