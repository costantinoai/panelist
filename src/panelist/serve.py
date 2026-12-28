"""`panelist serve`: the editor's Python side, one JSON object per line over stdin/stdout.

Hosts (VS Code extension, standalone window) own the layout *text* and stay thin: they forward
canvas edits to `edit` (the single implementation of layout edits, in panelist.edits) and every
text change to `update`, which applies the layout to the live figure through the same generated
code the published figure runs, and returns a render (panelist.render).

Requests:  open    {"path": <layout file>, "text": <layout JSON>, "width_px"?}  -> render
           update  {"text": <layout JSON>, "width_px"?, "exact"?: bool, "have"?: n}       -> render
                   (partial when only the prepared targets moved; no image when the picture cannot have changed;
                   "have": the "picture" number of the last render the host passed on to its canvas: when that is
                   not the last one made, the whole page is sent again; when it is, a full draw sends only the
                   rectangle of pixels that changed, as "patch")
           edit    {"text": <layout JSON>, "edit": {...}}   -> {"text": <new layout JSON>}  (no render)
           prepare {"names": [targets]}   the canvas selection: the next edits are expected to move these
           export  {"path", "text", "format"?, "dpi"?, "overwrite"?} -> {"path", "bytes"} or {"path", "exists": true}
           compile {"path": <saved layout file>} -> {"written": [paths]}  (its module, as `panelist compile`;
                   a refusal is the error)
           preflight {"preset": id} -> {"journal", "issues": [{"level", "text", "select"?}], "checked"}  (the shown figure)
           shutdown
           The open render also carries the text style presets ("presets": {"presets", "errors"}) and the
           installed font families ("fonts"), and the palette catalogue ("palettes"), read once per open.
Responses: {"id": n, "result": {...}} or {"id": n, "error": "<message>"}.
Progress:  {"progress": "<text>"} (no id) while `open` runs: each step, and once a second the line of
           the plotting code that is executing, so the editor can say what it is waiting for.
Between requests the server does idle work (the background for partial redraws), never while a
request is waiting.
The plotting code may print: everything except protocol lines goes to stderr.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import sys
import sysconfig
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

from matplotlib import font_manager  # noqa: E402
from matplotlib.axes import Axes  # noqa: E402

from . import __version__  # noqa: E402
from .apply import load_module, runtime  # noqa: E402
from .compiler import compile_document  # noqa: E402
from .document import dump, total_offset, validate  # noqa: E402
from .edits import apply_edit  # noqa: E402
from .export import export  # noqa: E402
from .preflight import preflight  # noqa: E402
from .publish import compile_layout  # noqa: E402
from .layouts import new_layout, same_figure, stem  # noqa: E402
from .diff import changed_targets, same_module  # noqa: E402
from .render import DEFAULT_WIDTH_PX, Renderer  # noqa: E402
from .palettes import catalogue  # noqa: E402
from .sources import build_figure, layout_source  # noqa: E402
from .styles import effective, load_presets  # noqa: E402

log = logging.getLogger(__name__)

ENGINE = {"version": __version__, "source": str(Path(__file__).resolve().parent)}
IDLE_GRACE_S = 0.1  # batch rapid selection changes before paying for a speculative background
WATCH_EVERY_S = 1.0  # how often the progress watcher looks at what the plotting code is doing

# code that is not the user's: the standard library, panelist itself and any installed package (also
# the user site, ~/.local/..., which an environment without PYTHONNOUSERSITE imports from)
_LIBRARY_DIRS = tuple(
    str(Path(p).resolve()) for p in {sysconfig.get_path("stdlib"), str(Path(__file__).parent)}
)
_PACKAGE_DIRS = ("site-packages", "dist-packages")


def user_frame(frame) -> str | None:
    """'file.py:line in function' for the innermost frame of the user's own code, or None."""
    # Walk out from the innermost frame; the first one in a file outside the libraries is the
    # user's.
    while frame is not None:
        name = frame.f_code.co_filename
        path = Path(name).resolve()
        # Not generated code, not the standard library or panelist, not an installed package.
        if (
            not name.startswith("<")
            and not str(path).startswith(_LIBRARY_DIRS)
            and not any(p in _PACKAGE_DIRS for p in path.parts)
        ):
            # The function's qualified name (Class.method) where Python has it (3.11 and later).
            code = frame.f_code
            return f"{Path(name).name}:{frame.f_lineno} in {getattr(code, 'co_qualname', code.co_name)}"
        frame = frame.f_back
    return None


class Channel:
    """The protocol output, shared by the request loop and the progress watcher (hence the lock)."""

    def __init__(self, stream):
        """Write protocol lines to `stream`; the lock keeps lines from two threads whole."""
        self.stream, self.lock = stream, threading.Lock()

    def send(self, obj: dict) -> None:
        """Write one protocol message as one JSON line."""
        with self.lock:
            self.stream.write(json.dumps(obj) + "\n")

    def progress(self, text: str) -> None:
        """Tell the host what the server is doing now (a line without an id)."""
        self.send({"progress": text})

    @contextmanager
    def watch(self, label: str):
        """While the block runs, report once a second which line of the user's code is executing."""
        # The thread to watch (this one) and the signal that ends the watcher.
        main, stop = threading.get_ident(), threading.Event()

        def run() -> None:
            """The watcher thread: once a second, find the innermost line of the user's code the
            main thread is running, and report it when it changed."""
            # Only a change of line is reported, so the host is not flooded.
            last = None
            while not stop.wait(WATCH_EVERY_S):
                where = user_frame(sys._current_frames().get(main))
                if where != last:
                    self.progress(f"{label} · {where}" if where else label)
                    last = where

        # Report the label now, then watch while the block runs; stop and join the watcher
        # afterwards.
        self.progress(label)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        try:
            yield
        finally:
            stop.set()
            t.join()


def _steps_set(before: dict, doc: dict):
    """The tick steps a layout holds that the layout before it did not, as (target, axis name,
    step): what an edit set or changed. Steps it already had are left out, so a layout that came
    with a step too small for its axis can still be edited."""
    for name, per_axis in doc.get("ticks", {}).items():
        for axis_name, spec in per_axis.items():
            had = before.get("ticks", {}).get(name, {}).get(axis_name, {}).get("step")
            if spec.get("step") not in (None, had):
                yield name, axis_name, spec["step"]


class Session:
    """One open layout: its live figure, bound targets, renderer and the last render."""

    def __init__(self, channel: Channel | None = None):
        """Nothing open yet; `channel` receives progress reports while a layout opens."""
        self.channel = channel  # progress reports while opening (None: silent)
        self.renderer: Renderer | None = None
        self.last_doc: dict | None = None
        self.last_key: tuple | None = None  # (text, width, exact) of the last render
        self.last_render: dict | None = None
        self._applied: str | None = None  # source of the compiled layout last applied to the figure
        self._compiled: tuple[str, str] | None = (
            None  # the layout text last compiled and its module source
        )
        self.path: Path | None = None  # the open layout's file

    def open(self, path: str, text: str, width_px: int = DEFAULT_WIDTH_PX) -> dict:
        """Open layout `path` with its current `text`: build the figure through the layout's source
        (reporting progress), apply the layout and render it. The result also carries what the
        editor needs once per open: the engine, the presets, the installed fonts and the palette
        catalogue."""
        self.path = Path(path)  # the layout file: finds the project's presets (styles.load_presets)
        # A layout without a source cannot be opened: there is no figure to build.
        doc = self._parse(text)
        source = layout_source(path, doc)
        # Build the figure, reporting the user's code line by line while it
        # runs.
        t0 = time.perf_counter()
        with self.channel.watch(f"Running {source.file.name}") if self.channel else _quiet():
            fig, targets = build_figure(source)
        if self.channel:
            self.channel.progress(f"Applying the layout to {len(targets)} objects and drawing")
        # A new figure: nothing applied or compiled for it yet. Render, then count the build time
        # apart from the render's.
        self.renderer, self._applied, self._compiled = Renderer(fig, targets), None, None
        out = self._render(text, doc, width_px, None)
        out["timing_ms"]["build"] = round(
            (time.perf_counter() - t0) * 1000 - sum(out["timing_ms"].values()), 1
        )
        out["engine"] = ENGINE  # which panelist runs: a host's settings can point elsewhere
        out["presets"] = load_presets(
            layout=self.path
        )  # for the Text panel: built-in, the project's and the user's
        out["fonts"] = sorted({f.name for f in font_manager.fontManager.ttflist})
        out["palettes"] = (
            catalogue()
        )  # for the Look panel: matplotlib's and seaborn's, grouped by kind
        log.info(
            "opened %s: %d targets, figure built in %.0f ms",
            self.path.name,
            len(targets),
            out["timing_ms"]["build"],
        )
        return out

    def update(
        self,
        text: str,
        width_px: int = DEFAULT_WIDTH_PX,
        exact: bool = False,
        have: int | None = None,
    ) -> dict:
        """Render the layout `text` on the open figure. A request for exactly the last render (same
        text and width, no new need for an exact picture, and a canvas in step) returns that render
        again without drawing; otherwise the diff against the last layout decides what may have
        moved."""
        # Nothing open: there is no figure to render on.
        if self.renderer is None:
            raise RuntimeError("open a layout first")
        key = (text, width_px)
        if (
            self.last_key
            and self.last_key[:2] == key
            and (self.last_key[2] or not exact)
            and self.renderer.in_step(have)
        ):
            # nothing changed (or already exact): a host that says what it shows is not sent the
            # image again
            return (
                self.last_render
                if have is None
                else {k: v for k, v in self.last_render.items() if k not in ("png", "patch")}
            )
        doc = self._parse(text)
        changed = changed_targets(
            self.last_doc, doc, self.renderer.dependents
        )  # what may have moved: decides partial and geometry work
        return self._render(text, doc, width_px, changed, exact, have)

    def prepare(self, names: list[str]) -> dict:
        """The canvas selection changed: prepare those targets for partial redraws (nothing to do
        before a layout is open)."""
        if self.renderer is not None:
            self.renderer.prepare(names, self.last_doc)
        return {}

    def edit(self, text: str, edit: dict) -> dict:
        """The layout after `edit`; refused (ValueError, nothing stored) when the open figure could
        not take it, the same check apply_layout makes, so a host never keeps a text the next render
        would refuse."""
        # Apply the edit (validated); with a figure open, also check that the figure can take it.
        before = Session._parse(text)
        doc = apply_edit(before, edit)
        if self.renderer is not None:
            self._keep_followers(doc, edit)  # may drop places from doc
            self._check_binding(doc)
            self._check_tick_steps(before, doc)
        return {"text": dump(doc)}

    def _keep_followers(self, doc: dict, edit: dict) -> None:
        """A plot that the plotting code keeps beside or inside another one (the colorbar of
        make_axes_locatable, an inset) has no place of its own: it goes where that one goes. An edit
        that only moves or resizes such plots is refused; any other (a new page size places every
        plot, a crop also sets limits) is made without a place for them."""
        followers = {
            n
            for n, o in self.renderer.targets.items()
            if isinstance(o, Axes) and runtime()._follower(o)
        }
        if not followers:
            return
        # The single steps of the edit, those inside batches too.
        steps, todo = [], [edit]
        while todo:
            step = todo.pop()
            todo += step.get("edits", [])
            steps += [step] if step["op"] != "batch" else []
        if steps and all(s["op"] == "place_axes" and s["target"] in followers for s in steps):
            raise ValueError(
                f"cannot move or resize {steps[-1]['target']!r}: the plotting code keeps it beside "
                "or inside another plot; move or resize that one"
            )
        # Without their places, also those an earlier version stored (they never had an effect).
        if "place" in doc:
            doc["place"] = [p for p in doc["place"] if p["target"] not in followers]
            if not doc["place"]:
                doc.pop("place")

    def _check_tick_steps(self, before: dict, doc: dict) -> None:
        """A tick step the edit sets must not ask for more ticks than matplotlib allows on one axis:
        0.5 typed for an axis that runs to a million is refused with the numbers, where the
        generated module would warn and draw automatic ticks (the same rule, runtime
        `_tick_overflow`)."""
        for name, axis_name, step in _steps_set(before, doc):
            # The axis as the figure shows it now (a plot without that axis: nothing to check).
            axis = getattr(self.renderer.targets.get(name), axis_name + "axis", None)
            if axis is None:
                continue
            low, high = sorted(float(v) for v in axis.get_view_interval())
            count = runtime()._tick_overflow(step, low, high)
            if count is not None:
                raise ValueError(
                    f"a tick every {step:g} would be {count:,.0f} ticks on the {axis_name} axis of "
                    f"{name!r}, which runs from {low:g} to {high:g}: choose a larger step"
                )

    def _check_binding(self, doc: dict) -> None:
        """A text in plot coordinates moves only as far as its plot (a panel moved as a whole
        carries it); the generated module's _check makes the same test."""
        fig, targets = self.renderer.fig, self.renderer.targets
        names = {id(o): n for n, o in targets.items()}
        # Each Text target drawn in a plot's coordinates must move exactly as far as its plot;
        # figure texts may move freely.
        for name, spec in doc["targets"].items():
            obj = targets.get(name)
            if spec["type"] != "Text" or obj is None or obj.get_transform() is fig.transFigure:
                continue
            # Its plot's total offset (none when the plot is not a target) must equal the text's
            # own.
            owner = names.get(id(getattr(obj, "axes", None)))
            carried = total_offset(doc, owner) if owner in doc["targets"] else (0.0, 0.0)
            if tuple(total_offset(doc, name)) != tuple(carried):
                raise ValueError(
                    f"cannot move text {obj.get_text()[:30]!r}: it is not in figure coordinates "
                    "(it moves with its plot)"
                )

    def preflight(self, preset_id: str) -> dict:
        """Check the figure as last rendered against a preset's page and rules (preflight.py)."""
        # Nothing rendered yet: nothing to check.
        if self.renderer is None or self.last_doc is None:
            raise RuntimeError("open a layout first")
        # The preset by id, from the built-ins, the project's and the user's.
        preset = next(
            (p for p in load_presets(layout=self.path)["presets"] if p["id"] == preset_id), None
        )
        if preset is None:
            raise ValueError(f"no preset {preset_id!r}")
        return preflight(self.renderer.fig, self.renderer.targets, self.last_doc, preset)

    def has_idle_work(self) -> bool:
        """Whether a background for partial redraws is still to be drawn."""
        return self.renderer is not None and self.renderer.has_idle_work()

    def idle(self) -> None:
        """Draw that background now; the request loop calls it only when no request is waiting."""
        self.renderer.idle()

    @staticmethod
    def _parse(text: str) -> dict:
        """Parse a layout text and validate it; any problem raises before anything is applied."""
        doc = json.loads(text)
        validate(doc)
        return doc

    def _render(
        self,
        text: str,
        doc: dict,
        width_px: int,
        changed,
        exact: bool = False,
        have: int | None = None,
    ) -> dict:
        """Apply the layout to the live figure through its compiled module (skipped when the module
        does what the applied one did) and render it; remember the layout, the render and its key
        for the next update.
        """
        # Compile only a text not compiled before (a refresh or a new width reuses the module).
        t0 = time.perf_counter()
        r = self.renderer
        if (
            self._compiled is None or self._compiled[0] != text
        ):  # the same text again (a refresh, another width)
            self._compiled = (text, compile_document(doc, layout=self.path))
        source = self._compiled[1]
        same = same_module(
            self._applied, source
        )  # the figure already is what this layout makes it: nothing to apply
        # Apply the new module to the live figure; until it succeeds, no layout counts as applied.
        if not same:
            self._applied = None  # an apply that fails part-way leaves no layout applied
            load_module(source).apply_layout(r.fig, r.targets)
            self._applied = source
        # Render with the preset resolved, as the compiled module applied it.
        apply_ms = (time.perf_counter() - t0) * 1000
        shown = (
            effective(doc, self.path) if "preset" in doc else doc
        )  # the preset's styles and look, resolved
        out = r.render(shown, width_px, changed, exact, unchanged=same, have=have)
        out["styles"]["preset"] = doc.get("preset")  # the preset the layout follows (the menu)
        out["timing_ms"]["apply"] = round(apply_ms, 1)
        # The key marks a full draw as exact, so a later exact request for it is served from here.
        self.last_doc, self.last_render = doc, out
        self.last_key = (text, width_px, not out["partial"])
        return out


@contextmanager
def _quiet():
    """A context that does nothing: stands in for the progress watcher when there is no channel."""
    yield


class Requests:
    """Lines from stdin, readable without blocking so idle work runs only when nothing is
    waiting.

    A thread reads the lines and queues them. Waiting on the pipe itself (`select`) would be
    shorter, but Windows can only wait on sockets that way, and the editor runs there too."""

    def __init__(self, fd: int = 0):
        """Start reading lines from file descriptor `fd` (stdin) in the background."""
        self.lines: queue.Queue[str | None] = queue.Queue()  # full lines; None: the host is gone
        self.held: list[str | None] = []  # a line taken off the queue by `waiting`, for `next`
        # A daemon thread: it never keeps the server alive once the main loop has ended.
        threading.Thread(target=self._read, args=(fd,), daemon=True).start()

    def _read(self, fd: int) -> None:
        """Read `fd` to its end and queue each full line; then queue None, the end of input."""
        buf = b""
        while True:
            chunk = os.read(fd, 1 << 16)
            # An empty read means the host closed stdin: say so and stop reading.
            if not chunk:
                self.lines.put(None)
                return
            buf += chunk
            # Queue every complete line and keep the unfinished rest for the next read.
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self.lines.put(line.decode("utf-8"))

    def waiting(self, timeout: float = 0) -> bool:
        """Whether a request (or the end of input) is waiting: already read, or arriving within
        `timeout` seconds."""
        # A line looked at earlier and not yet handed out still waits.
        if self.held:
            return True
        # Take the next line off the queue if one comes in time, and keep it for `next`.
        try:
            self.held.append(
                self.lines.get(timeout=timeout) if timeout else self.lines.get_nowait()
            )
        except queue.Empty:
            return False
        return True

    def next(self) -> str | None:
        """The next request line (blocking until it is complete), or None when the host closed
        stdin."""
        # The line `waiting` already took, else the next one from the reader.
        return self.held.pop() if self.held else self.lines.get()


def _layouts(path: Path) -> dict:
    """The layouts of the figure `path` draws, for the editor's switcher: path and name, the open
    one first marked."""
    return {
        "current": str(Path(path).resolve()),
        "layouts": [{"path": str(p), "name": stem(p)} for p in same_figure(path)],
    }


def _handlers(session: Session) -> dict:
    """The handler of each request method, by name: each takes the request's parameters and returns
    its result."""
    return {
        "open": lambda p: session.open(p["path"], p["text"], p.get("width_px", DEFAULT_WIDTH_PX)),
        "update": lambda p: session.update(
            p["text"], p.get("width_px", DEFAULT_WIDTH_PX), p.get("exact", False), p.get("have")
        ),
        "edit": lambda p: session.edit(p["text"], p["edit"]),
        "prepare": lambda p: session.prepare(p["names"]),
        # several layouts of one figure (layouts.py): list them, make a new one from the open text
        "layouts": lambda p: _layouts(Path(p["path"])),
        "new_layout": lambda p: {"path": str(new_layout(Path(p["path"]), p["name"], p["text"]))},
        # export the shown layout (export.py): a fresh run of the plotting code through the same
        # generated module
        "preflight": lambda p: session.preflight(p["preset"]),
        "export": lambda p: export(
            Path(p["path"]),
            Session._parse(p["text"]),
            p.get("format", "pdf"),
            p.get("dpi", 300),
            overwrite=bool(p.get("overwrite")),
        ),
        # compile the saved layout to its module (publish.py): the same plan and all-or-none write
        # as `panelist compile`
        "compile": lambda p: {"written": [str(f) for f in compile_layout(Path(p["path"]))]},
    }


def _answer(line: str, handlers: dict, proto: Channel) -> bool:
    """Answer one request line on the protocol channel: its handler's result, or an error message
    matched to its id. True when the request was shutdown (the server then ends)."""
    # Known once the request is parsed, so an error can still be matched to its request.
    request_id = None
    try:
        # A request is a JSON object with a method, an id and parameters.
        req = json.loads(line)
        if not isinstance(req, dict):
            raise ValueError("request must be a JSON object")
        request_id = req.get("id")
        # Shutdown answers and ends the loop.
        if req.get("method") == "shutdown":
            proto.send({"id": request_id, "result": "bye"})
            return True
        # Run the method's handler and send its result with the request's id.
        handler = handlers.get(req.get("method"))
        if handler is None:
            raise ValueError(f"unknown method {req.get('method')!r}")
        t0 = time.perf_counter()
        result = handler(req.get("params", {}))
        log.debug(
            "%s (request %s): %.0f ms",
            req.get("method"),
            request_id,
            (time.perf_counter() - t0) * 1000,
        )
        proto.send({"id": request_id, "result": result})
    except Exception as e:  # noqa: BLE001 - every failure goes back to the host as an error message
        # The host shows the one-line message; the full traceback goes to the log (stderr) for
        # diagnosis.
        log.exception("request failed: %s", line.strip()[:200])
        proto.send({"id": request_id, "error": f"{type(e).__name__}: {e}"})
    return False


def main() -> int:
    """Run the server: answer one request per line until shutdown or end of input, and do idle work
    in between. Every failure goes back to the host as an error message; the server keeps
    running."""
    # Keep the real stdout for protocol lines only, and send everything else printed (by the
    # plotting code) to stderr.
    # One "\n" ends each line on every system (Windows would write "\r\n" by default).
    proto = Channel(os.fdopen(os.dup(1), "w", encoding="utf-8", newline="\n", buffering=1))
    os.dup2(2, 1)  # stray prints -> stderr
    sys.stdout = sys.stderr
    # One session, and the handler of each request method.
    session = Session(proto)
    handlers = _handlers(session)
    requests = Requests()
    # Idle work only when no request arrives within a short grace time, so a burst of selections is
    # not slowed.
    while True:
        if session.has_idle_work() and not requests.waiting(IDLE_GRACE_S):
            session.idle()  # e.g. the background for the selected panel
            continue
        # End of input: the host is gone. Blank lines are ignored.
        line = requests.next()
        if line is None:
            return 0
        if not line.strip():
            continue
        # Answer the request; shutdown ends the loop.
        if _answer(line, handlers, proto):
            return 0


if __name__ == "__main__":
    sys.exit(main())
