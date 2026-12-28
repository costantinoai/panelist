"""`panelist edit`: the standalone host for the shared canvas (PySide6 + QtWebEngine).

Thin by design, with the same contract as the VS Code extension: the layout text is the only source,
layout edits are computed by `panelist serve` (panelist.edits), and this window only moves text and
messages. It adds what VS Code would otherwise provide: undo/redo of the text and an atomic save.

How the pieces talk to each other:

    canvas (web page)  <-- Bridge (Qt WebChannel) -->  Window  <-- Engine (JSON lines) -->  `panelist serve`

- The canvas is the TypeScript editor, built into the package's `canvas_dist/`, shown in a web view.
- The Window keeps the layout text, its undo history and its file.
- The Engine is the backend process: it builds the figure with the user's own code, computes every edit and
  renders the picture the canvas shows.

Only `panelist edit` imports this module, so the rest of panelist works without Qt.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox

from .files import write_atomic
from .log import LEVEL_ENV, level_name
from .paths import CANVAS

log = logging.getLogger(__name__)

DEFAULT_WIDTH_PX = 1400  # render width until the canvas reports its own
WINDOW_SIZE = (1500, 950)  # the window's first size, in pixels
ENGINE_CLOSE_MS = 2000  # how long the backend gets to shut down before it is killed
SHOT_DELAY_MS = 1000  # the web view composites asynchronously: a screenshot waits for it
SERVE = [
    "-m",
    "panelist.cli",
    "serve",
]  # the arguments that start the backend in the plotting Python

# What a self-test run (an automated run of the real window, on a virtual display) is told through
# the environment.
SELFTEST_OUT = (
    "PANELIST_SELFTEST_OUT"  # where the canvas's metrics are written; set: this is a self-test
)
SELFTEST_ENGINE = "PANELIST_SELFTEST_ENGINE"  # passed on to the canvas
SELFTEST_SHOW = "PANELIST_SELFTEST_SHOW"  # passed on to the canvas
SELFTEST_SAVE = (
    "PANELIST_SELFTEST_SAVE"  # keep the edited layout, for a check of the published route
)
SELFTEST_SHOT = "PANELIST_SELFTEST_SHOT"  # a picture of the window, for review
SELFTEST_COMPILE = "PANELIST_SELFTEST_COMPILE"  # also save and compile at the end, and report it


def page_html() -> str:
    """The canvas page with a nonce, local URLs and the Qt WebChannel bridge filled in."""
    # A fresh random value per page: the page's content security policy only runs scripts that carry
    # it.
    nonce = secrets.token_hex(12)
    # index.html is a template shared with the VS Code host; each host fills in its own four
    # placeholders.
    return (
        (CANVAS / "index.html")
        .read_text(encoding="utf-8")
        # where scripts and styles may come from: local files and Qt's built-in resources
        .replace("{{cspSource}}", "file: qrc:")
        .replace("{{nonce}}", nonce)
        # the built canvas, as a file:// URL
        .replace("{{script}}", (CANVAS / "canvas.js").as_uri())
        # Qt's own script that gives the page its `bridge` object (VS Code leaves this empty)
        .replace(
            "{{bridge}}",
            f'<script nonce="{nonce}" src="qrc:///qtwebchannel/qwebchannel.js"></script>',
        )
    )


def python_path(extra: str, inherited: str | None) -> str:
    """`extra` in front of the PYTHONPATH already set: the plotting Python must find the figure's
    code first."""
    # Empty parts are left out, so no stray separator ends up in the result.
    return os.pathsep.join(p for p in (extra, inherited) if p)


def starter_text(
    script: Path, python: str, pythonpath: str, figure: str | None = None
) -> tuple[str | None, int]:
    """A first layout for a figure script (its `figure`, when it draws several) that has none yet,
    made by the plotting Python (it imports the figure's code, which this process may not be able
    to). Returns the text, or None and that Python's exit code.
    """
    # The plotting Python gets this process's environment, plus the extra PYTHONPATH when one was
    # given.
    env = dict(os.environ)
    if pythonpath:
        env["PYTHONPATH"] = python_path(pythonpath, os.environ.get("PYTHONPATH"))
    # `panelist new <script> --print` draws the figure once and prints a layout for it; nothing is
    # written to disk.
    chosen = ["--figure", figure] if figure else []
    r = subprocess.run(
        [python, "-m", "panelist.cli", "new", str(script), "--print", *chosen],
        capture_output=True,
        text=True,
        env=env,
    )
    # The script failed to draw (an import error, a missing data file): show its own message and
    # give up.
    if r.returncode:
        sys.stderr.write(r.stderr)
        return None, r.returncode
    return r.stdout, 0


def as_message(r: dict, ok: Callable[[dict], dict]) -> dict:
    """A backend answer as the message for the canvas: its error as an error message, else
    `ok(result)`."""
    # The canvas shows an error message in its status line; every relayed request reports failure
    # this one way.
    if "error" in r:
        return {"type": "error", "message": r["error"]}
    return ok(r["result"])


class Page(QWebEnginePage):
    """Forward the canvas's console messages (errors, warnings) to the log, for diagnosis."""

    def javaScriptConsoleMessage(self, level, message, line, source):  # noqa: N802 - Qt name
        """Qt calls this for every console line of the page."""
        # Without this a JavaScript error in the canvas would be invisible: the page has no
        # developer console here.
        log.warning("[canvas] %s (%s:%s)", message, source, line)


class Bridge(QObject):
    """The two-way channel between this window and the canvas page (Qt WebChannel): `message`
    carries JSON to the canvas, `post` receives JSON from it."""

    message = Signal(str)  # host -> canvas: the page listens to this signal

    def __init__(self, on_post: Callable[[dict], None]):
        """`on_post` is what the window does with each message from the canvas."""
        super().__init__()
        self._on_post = on_post  # what the window does with a message from the canvas

    @Slot(str)
    def post(self, s: str) -> None:  # canvas -> host: the page calls this method
        """Called by the canvas with one JSON message."""
        # Messages cross the channel as text; the window works with the decoded object.
        self._on_post(json.loads(s))


class Engine(QObject):
    """`panelist serve` in a QProcess; each request gets a callback with the decoded answer."""

    def __init__(
        self, parent, python: str, pythonpath: str, cwd: Path, on_progress: Callable[[str], None]
    ):
        """Start the backend with `python` in the folder `cwd`; `on_progress` gets its progress
        notes."""
        super().__init__(parent)
        self._on_progress = on_progress  # called with each progress note while a layout opens
        self._next = 1  # the id the next request gets
        self._buf = b""  # output read so far that does not end in a newline yet
        self._waiting: dict[int, Callable[[dict], None]] = (
            {}
        )  # the callback of each request not answered yet

        # The backend's environment: this process's own, with a few changes.
        env = QProcessEnvironment.systemEnvironment()
        env.insert(
            "PYTHONDONTWRITEBYTECODE", "1"
        )  # no __pycache__ folders beside the user's scripts
        env.insert(
            "PYTHONNOUSERSITE", "1"
        )  # the environment's own packages, never ~/.local (as tested)
        env.insert(LEVEL_ENV, level_name())  # the backend logs as much as this window does (-v)
        if pythonpath:
            env.insert("PYTHONPATH", python_path(pythonpath, env.value("PYTHONPATH")))

        # Start it in the folder the figure's code expects, and listen to both of its output
        # streams.
        self.proc = QProcess(self)
        self.proc.setProcessEnvironment(env)
        self.proc.setWorkingDirectory(str(cwd))
        self.proc.readyReadStandardOutput.connect(
            self._read
        )  # stdout: the protocol, one JSON per line
        self.proc.readyReadStandardError.connect(
            self._relay_stderr
        )  # stderr: its log and tracebacks
        log.info("starting the backend: %s %s (in %s)", python, " ".join(SERVE), cwd)
        self.proc.start(python, SERVE)

    def request(self, method: str, params: dict, done: Callable[[dict], None]) -> None:
        """Send one request; `done` is called with the answer ({"result": ...} or {"error":
        ...})."""
        # Number the request, so the answer (which carries the same id) finds its callback.
        i, self._next = self._next, self._next + 1
        self._waiting[i] = done
        # One JSON object per line is the whole wire format.
        self.proc.write((json.dumps({"id": i, "method": method, "params": params}) + "\n").encode())

    def _read(self) -> None:
        """Take the complete lines the backend has written: progress notes, and answers matched to
        their request."""
        # Output arrives in arbitrary chunks: collect it, and handle only lines that are complete.
        self._buf += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self._buf:
            line, self._buf = self._buf.split(b"\n", 1)
            if not line.strip():  # an empty line carries nothing
                continue
            msg = json.loads(line)
            if "progress" in msg:
                # A note such as "drawing the figure…", sent while a slow request runs: show it,
                # keep waiting.
                self._on_progress(msg["progress"])
            else:
                # An answer: hand it to the callback of its request (an answer nobody waits for is
                # dropped).
                self._waiting.pop(msg.get("id"), lambda m: None)(msg)

    def _relay_stderr(self) -> None:
        """The backend's own log and tracebacks go to this process's stderr unchanged."""
        # Bytes that are not valid text are replaced, never a reason to crash the window.
        sys.stderr.write(bytes(self.proc.readAllStandardError()).decode(errors="replace"))

    def close(self) -> None:
        """Ask the backend to stop, and kill it when it does not."""
        # The polite way first: the backend closes its figure and exits by itself.
        self.proc.write(b'{"id": 0, "method": "shutdown"}\n')
        # A backend stuck in the user's plotting code would otherwise outlive the window.
        if not self.proc.waitForFinished(ENGINE_CLOSE_MS):
            self.proc.kill()


class Window(QMainWindow):
    """The editor window: the canvas in a web view, the layout text with its undo history, and the
    backend."""

    def __init__(self, layout_path: Path, starter: str | None, python: str, pythonpath: str):
        """Read the layout (or take the starter text of a new one), start the backend and load the
        canvas."""
        super().__init__()
        # The layout shown, and the other layouts of the same figure opened in this window
        # (layouts.py): each keeps its text, saved text and undo history here; switching re-renders
        # the same figure, nothing is rebuilt.
        self.path, self.previous = layout_path, None
        self.others: dict[Path, tuple[str, str, list[str], list[str]]] = {}

        # The text being edited, and the text as it is on disk. A new layout (no file yet) has no
        # saved text: it counts as unsaved, is written on the first save, and closing asks about it.
        self.text = starter if starter is not None else layout_path.read_text(encoding="utf-8")
        self.saved = None if starter is not None else self.text

        # Undo and redo are whole earlier texts: the layout is small, and this can never get out of
        # step with it.
        self.undo: list[str] = []
        self.redo: list[str] = []

        # The state of rendering: nothing rendered yet.
        self._init_render_state()

        # A self-test (an automated run) is recognised by its output path in the environment.
        self.selftest_out = os.environ.get(SELFTEST_OUT)

        # The backend runs where the figure's code expects to: beside the layout, or one up
        # (panelist-layouts/) when the layout's own folder does not exist yet (a new, unsaved
        # layout).
        cwd = next(p for p in (layout_path.parent, layout_path.parent.parent) if p.is_dir())
        self.engine = Engine(
            self, python, pythonpath, cwd, lambda text: self.send({"type": "busy", "text": text})
        )

        # What each message of the canvas does, by the message's "type".
        self.handlers = self._canvas_handlers()

        # The canvas page in a web view, connected to this window through the bridge.
        self._build_view()

        # Save, undo and redo also work while the keyboard focus is outside the page.
        QShortcut(QKeySequence.StandardKey.Save, self, self.save)
        QShortcut(QKeySequence.StandardKey.Undo, self, lambda: self.step(self.undo, self.redo))
        QShortcut(QKeySequence.StandardKey.Redo, self, lambda: self.step(self.redo, self.undo))
        self.retitle()

    def _init_render_state(self) -> None:
        """Set the state of rendering as it is before the figure is first built: no render asked
        for, none queued, no picture shown."""
        self.width_px = DEFAULT_WIDTH_PX  # the width in pixels the canvas wants its picture at
        self.opened = False  # the figure is built and its first render shown
        self.in_flight = False  # a render was asked for and has not come back
        self.queued = False  # the text changed while a render was in flight: render again after it
        self.queued_exact = False  # ... and that next render must be a full, exact one
        self.edit_seq = (
            0  # the canvas's number of the last edit in self.text, echoed on each render
        )
        self.picture = None  # number of the last render passed on to the canvas: the engine patches only that one

    def _canvas_handlers(self) -> dict[str, Callable[[dict], None]]:
        """What each message of the canvas does, by the message's "type"."""
        return {
            "ready": self.on_ready,  # the page finished loading
            "view": self.on_view,  # the canvas was resized or zoomed
            "focus": self.on_focus,  # the selection changed
            "refresh": lambda m: self.update_render(
                exact=True
            ),  # the user asked for a clean redraw
            "save": lambda m: self.save(),
            "undo": lambda m: self.step(self.undo, self.redo),
            "redo": lambda m: self.step(self.redo, self.undo),
            "edit": self.on_edit,  # a change to the layout
            "switchLayout": lambda m: self.switch_to(
                Path(m["path"])
            ),  # another layout of this figure
            "newLayout": self.on_new_layout,
            "preflight": self.on_preflight,  # check against a journal's rules
            "export": self.on_export,  # save the figure as PDF, PNG, ...
            "compile": self.on_compile,  # save the layout and write its module
            "metrics": self.on_metrics,  # the end of a self-test
        }

    def _build_view(self) -> None:
        """Show the canvas page in a web view, connected to this window through the bridge."""
        self.bridge = Bridge(self.on_canvas)
        channel = QWebChannel(self)
        channel.registerObject("bridge", self.bridge)  # the page sees it under the name "bridge"
        view = QWebEngineView(self)
        view.setPage(Page(view))
        view.page().setWebChannel(channel)
        # The base URL lets the page load its script from the build folder.
        view.setHtml(page_html(), QUrl.fromLocalFile(str(CANVAS) + "/"))
        self.setCentralWidget(view)
        self.resize(*WINDOW_SIZE)

    # --- canvas and backend ---------------------------------------------------------------------------------------
    def send(self, m: dict) -> None:
        """Send one message to the canvas."""
        # Messages cross the channel as JSON text.
        self.bridge.message.emit(json.dumps(m))

    def show_result(self, r: dict, seq: int = 0) -> None:
        """Pass a render (or its error) on to the canvas, and note which picture the canvas now
        shows."""
        # Remember the render's number: the next request tells the backend which picture the canvas
        # has, so the backend can send only the pixels that changed since then.
        if "error" not in r:
            self.picture = r["result"].get("picture")
        # `seq` tells the canvas which of its edits this picture already contains.
        self.send(as_message(r, lambda result: {"type": "render", "render": result, "seq": seq}))

    def update_render(self, exact: bool = False) -> None:
        """Render the current text. At most one render is in flight; while one runs, only the latest
        text is rendered next."""
        # Nothing to render before the figure is built.
        if not self.opened:
            return
        # A render is already running: remember that another one is needed, and whether it must be
        # exact. However many edits arrive meanwhile, only one more render follows, of the newest
        # text.
        if self.in_flight:
            self.queued, self.queued_exact = True, self.queued_exact or exact
            return
        # Ask for the render, keeping what it was asked for to recognise a stale answer.
        self.in_flight = True
        text, width, seq = self.text, self.width_px, self.edit_seq

        def done(r: dict) -> None:
            """The render came back: show it unless it is stale, then start the queued one."""
            self.in_flight = False
            # Show the picture only if it is still the picture of the current text at the current
            # width.
            if self.text == text and self.width_px == width:
                self.show_result(r, seq)
            # Something changed while this one ran: render the newest state now.
            if self.queued:
                ex, self.queued, self.queued_exact = self.queued_exact, False, False
                self.update_render(ex)

        self.engine.request(
            "update", {"text": text, "width_px": width, "exact": exact, "have": self.picture}, done
        )

    def on_canvas(self, m: dict) -> None:
        """One message from the canvas: run its handler (a kind this host does not know is
        ignored)."""
        handler = self.handlers.get(m["type"])
        if handler:
            handler(m)

    def on_ready(self, m: dict) -> None:
        """The canvas is loaded: build the figure with its own code and show it."""
        self.width_px = m["width_px"]
        # Building runs the user's plotting script, which can take long: say so on the canvas
        # meanwhile.
        self.send(
            {
                "type": "busy",
                "text": "Building the figure with its own code (this can take a while)…",
            }
        )

        def opened(r: dict) -> None:
            """The figure is built (or failed to): show the result and, in a self-test, start or end
            the run."""
            # Show the first picture, or the error that kept the figure from building.
            self.opened = "error" not in r
            self.show_result(r)
            # The layout switcher needs the list of this figure's layouts.
            if self.opened:
                self.send_layouts()
            if self.opened and self.selftest_out:
                # A self-test: tell the canvas to run its scripted gestures and report timings
                # ("metrics").
                self.send(
                    {
                        "type": "selftest",
                        "group": "panel_d",
                        "dx_mm": 0,
                        "dy_mm": 5,
                        "engine": os.environ.get(SELFTEST_ENGINE),
                        "show": os.environ.get(SELFTEST_SHOW),
                    }
                )
            elif self.selftest_out:
                # A self-test whose figure did not build: write the reason and quit, never wait
                # forever.
                Path(self.selftest_out).write_text(
                    json.dumps(
                        {"host": "standalone", "error": f"open: {r['error']}", "step": "open"},
                        indent=1,
                    )
                )
                QTimer.singleShot(0, QApplication.quit)

        self.engine.request(
            "open", {"path": str(self.path), "text": self.text, "width_px": self.width_px}, opened
        )

    def on_view(self, m: dict) -> None:
        """The canvas shows the page at another size: render at that width."""
        self.width_px = m["width_px"]
        self.update_render()

    def on_focus(self, m: dict) -> None:
        """The selection changed: the backend prepares a partial redraw of it."""
        # The backend draws everything except the selection once and keeps it, so that moving the
        # selection later redraws only the selection. There is nothing to do with the answer.
        self.engine.request("prepare", {"names": m["names"]}, lambda r: None)

    def on_edit(self, m: dict) -> None:
        """A layout edit from the canvas: the backend computes the new text, which becomes the
        window's."""
        # The edit is computed on the text as it is now; keep it to notice if it changes before the
        # answer comes.
        text = self.text

        def edited(r: dict) -> None:
            """The backend computed the edit: take the new text, unless the edit was refused or came
            too late."""
            if self.text != text:
                # The text changed meanwhile (an undo, a switch): the answer no longer fits, drop
                # it.
                self.send(
                    {"type": "error", "message": "Edit cancelled because the layout changed."}
                )
            elif "error" in r:
                # The edit was refused (for example a panel that would not fit): nothing is stored.
                self.send({"type": "error", "message": r["error"]})
            else:
                # The edit's number goes back to the canvas with the render that shows it.
                self.edit_seq = m.get("seq", 0)
                self.set_text(r["result"]["text"], merge=bool(m.get("merge")))

        self.engine.request("edit", {"text": text, "edit": m["edit"]}, edited)

    def on_new_layout(self, m: dict) -> None:
        """Make another layout of this figure from the open text, and show it."""

        def made(r: dict) -> None:
            """The backend wrote the new layout (or refused the name): show it, or the error."""
            if "error" in r:
                # For example a name already taken: a layout is never written over.
                self.send({"type": "error", "message": r["error"]})
            else:
                # The backend wrote the new file: show it.
                self.switch_to(Path(r["result"]["path"]))

        self.engine.request(
            "new_layout", {"path": str(self.path), "name": m["name"], "text": self.text}, made
        )

    def on_preflight(self, m: dict) -> None:
        """Check the shown figure against a preset (preflight.py); the host only relays."""
        # The answer goes to the canvas as it is: the list of issues, or the error.
        self.engine.request(
            "preflight",
            {"preset": m["preset"]},
            lambda r: self.send(
                as_message(r, lambda result: {"type": "preflight", "result": result})
            ),
        )

    def on_export(self, m: dict) -> None:
        """Save the figure of the shown text (export.py); the host only relays."""
        # The backend exports the text as shown (saved or not) and answers with the file it wrote,
        # or with a question when a file is already there (`overwrite` is the user's "replace it").
        self.engine.request(
            "export",
            {
                "path": str(self.path),
                "text": self.text,
                "format": m["format"],
                "dpi": m["dpi"],
                "overwrite": bool(m.get("overwrite")),
            },
            lambda r: self.send(as_message(r, lambda result: {"type": "exported", **result})),
        )

    def on_compile(self, m: dict) -> None:
        """Save the shown layout and write its module (publish.py, as `panelist compile`); the host
        only saves and relays."""
        # The module is compiled from the file, so the file must hold the shown text first.
        self.save()
        # The backend answers with the files it wrote, or with the refusal as an error.
        self.engine.request(
            "compile",
            {"path": str(self.path)},
            lambda r: self.send(as_message(r, lambda result: {"type": "compiled", **result})),
        )

    def on_metrics(self, m: dict) -> None:
        """The end of a self-test: write what the canvas measured, keep what was asked for, and
        quit."""
        # Outside a self-test the canvas never sends this; ignore it if it does.
        if not self.selftest_out:
            return
        metrics = {"host": "standalone", **m["metrics"]}
        # Asked to compile too: save and compile as the canvas's Compile does, and end the run with
        # what the backend answered.
        if os.environ.get(SELFTEST_COMPILE):
            self.save()
            self.engine.request(
                "compile",
                {"path": str(self.path)},
                lambda r: self.end_selftest(
                    {
                        **metrics,
                        "compiled": r.get("result", {}).get("written"),
                        "compile_error": r.get("error"),
                    }
                ),
            )
        else:
            self.end_selftest(metrics)

    def end_selftest(self, metrics: dict) -> None:
        """Write a self-test's result, keep the layout and a picture when asked, and quit."""
        # The timings and checks of the run, for whoever started it.
        Path(self.selftest_out).write_text(json.dumps(metrics, indent=1))
        # Keep the edited layout when asked, so the same layout can be checked through `panelist
        # compile`.
        if os.environ.get(SELFTEST_SAVE):
            self.save()
        # A screenshot when asked, taken after the web view has caught up with the last render; then
        # quit.
        shot = os.environ.get(SELFTEST_SHOT)
        QTimer.singleShot(
            SHOT_DELAY_MS, lambda: (shot and self.grab().save(shot), QApplication.quit())
        )

    # --- the layout text: undo, save, title -----------------------------------------------------------------------
    def set_text(self, new: str, merge: bool = False) -> None:
        """Make `new` the layout text, as one undo step; a follow-up edit (`merge`) joins the
        previous step."""
        # The text being replaced becomes an undo step. A follow-up edit (the canvas putting a panel
        # back in its cell after the edit before) adds none, so one Ctrl+Z undoes both.
        if not merge or not self.undo:
            self.undo.append(self.text)
        # A new edit ends the chance to redo what was undone before it.
        self.redo.clear()
        self.text = new
        self.retitle()
        self.update_render()

    def step(self, src: list, dst: list) -> None:
        """Undo (from the undo stack to the redo stack) or redo (the other way round)."""
        # Nothing to step to: do nothing.
        if not src:
            return
        # The current text goes onto the other stack, so the step can be taken back.
        dst.append(self.text)
        self.text = src.pop()
        self.retitle()
        self.update_render()

    def save(self) -> None:
        """Write the shown layout to its file, in one step (a crash never leaves half a file)."""
        # A new layout's folder (panelist-layouts/) may not exist yet.
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_atomic(self.path, self.text)
        # From now on "unsaved" means: different from this text.
        self.saved = self.text
        self.retitle()

    def retitle(self) -> None:
        """Show the layout's name in the title, with a dot while it has unsaved changes."""
        dirty = self.text != self.saved
        self.setWindowTitle(f"{'● ' if dirty else ''}{self.path.name} — panelist")
        # The canvas's layout switcher marks unsaved layouts too: tell it, but only when that state
        # changed.
        if self.opened and dirty != getattr(self, "_dirty", None):
            self._dirty = dirty
            self.send_layouts()

    # --- several layouts of one figure ----------------------------------------------------------------------------
    def send_layouts(self) -> None:
        """Tell the canvas which layouts of this figure exist, which is shown and which have unsaved
        changes."""
        # Which layouts are unsaved is known only here: taken now, before the backend answers.
        unsaved = [str(p) for p in self.unsaved()]

        def listed(r: dict) -> None:
            """The backend listed the layout files: pass them on with what this window knows."""
            # The backend lists the layout files; this window adds what only it knows. A failed
            # listing leaves the switcher as it was.
            if "result" in r:
                self.send(
                    {
                        "type": "layouts",
                        **r["result"],
                        "unsaved": unsaved,
                        "previous": str(self.previous) if self.previous else None,
                    }
                )

        self.engine.request("layouts", {"path": str(self.path)}, listed)

    def switch_to(self, path: Path) -> None:
        """Show another layout of the same figure: this one's text and history are kept for coming
        back."""
        path = path.resolve()
        # Already shown, or the figure is not built yet: nothing to switch.
        if path == self.path or not self.opened:
            return
        # Put the layout being left aside, with its unsaved text and its undo history.
        self.others[self.path] = (self.text, self.saved, self.undo, self.redo)
        if path in self.others:
            # Seen before in this window: take it up where it was left.
            self.text, self.saved, self.undo, self.redo = self.others.pop(path)
        else:
            # First time: read it from its file, with an empty history.
            self.text = self.saved = path.read_text(encoding="utf-8")
            self.undo, self.redo = [], []
        # `previous` is what "flip to the last layout" goes back to. edit_seq stays: the canvas
        # numbers its edits across layouts.
        self.previous, self.path = self.path, path
        # Forget the last "unsaved" state sent, so retitle tells the canvas about the new layout's.
        self._dirty = None
        self.retitle()
        # The same figure, another layout: one full render, nothing is rebuilt.
        self.update_render(exact=True)

    def unsaved(self) -> list[Path]:
        """The layouts open in this window whose text differs from their file."""
        # The layouts set aside, then the one shown.
        aside = [p for p, (text, saved, _, _) in self.others.items() if text != saved]
        return aside + ([self.path] if self.text != self.saved else [])

    def save_all(self) -> None:
        """Save the shown layout and every other open layout with unsaved changes."""
        self.save()
        # The layouts set aside are written directly; each keeps its undo history.
        for p, (text, saved, undo, redo) in list(self.others.items()):
            if text != saved:
                p.parent.mkdir(parents=True, exist_ok=True)
                write_atomic(p, text)
                self.others[p] = (text, text, undo, redo)

    def closeEvent(self, e):  # noqa: N802 - Qt name
        """Qt calls this when the window is about to close. Edits live in this window until saved
        (Ctrl+S, or Save in the palette), so closing with unsaved layouts asks first."""
        pending = self.unsaved()
        # A self-test run has no one to ask: it closes without the question.
        if pending and not self.selftest_out:
            # Ask once for all unsaved layouts, naming them: Save, Discard or Cancel (Save is the
            # default button).
            names = "\n".join(f"  {p.name}" for p in pending)
            buttons = (
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel
            )
            box = QMessageBox(
                QMessageBox.Icon.Warning,
                "panelist",
                f"Save changes before closing?\n\n{names}",
                buttons,
                self,
            )
            box.setDefaultButton(QMessageBox.StandardButton.Save)
            choice = box.exec()
            # Cancel: the window stays open and nothing is lost.
            if choice == QMessageBox.StandardButton.Cancel:
                e.ignore()
                return
            # Save: write every unsaved layout. Discard: fall through and close without writing.
            if choice == QMessageBox.StandardButton.Save:
                self.save_all()
        # Closing for real: stop the backend first, then let Qt close the window.
        self.engine.close()
        super().closeEvent(e)


def main(layout: str, python: str, pythonpath: str = "", figure: str | None = None) -> int:
    """Open the editor window and run until it closes; returns the exit code.

    `layout` is a layout file, or a figure script: then the script's own layout is opened, and when
    the script has none yet a first one is made and shown unsaved. `python` is the interpreter that
    can import the plotting code (it runs the backend); `pythonpath` is extra PYTHONPATH for it.
    `figure` is which figure of a script that draws several."""
    layout_path, starter = Path(layout).resolve(), None
    if layout_path.suffix == ".py":
        # A figure script was given: its layout is <script folder>/panelist-layouts/<script
        # name>.layout.json.
        from .layouts import layout_of

        script, layout_path = layout_path, layout_of(layout_path, figure)
        if not layout_path.exists():
            # No layout yet: start one from what the script draws. It stays in memory until the user
            # saves.
            starter, code = starter_text(script, python, pythonpath, figure)
            # The script could not be drawn: its error is already on stderr; pass its exit code on.
            if starter is None:
                return code
    # One Qt application per process (a test or script may have made it already).
    app = QApplication.instance() or QApplication(sys.argv)
    w = Window(layout_path, starter, python, pythonpath)
    w.show()
    # Runs until the window is closed.
    return app.exec()
