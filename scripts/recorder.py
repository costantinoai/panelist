"""Record the standalone editor as a video: the engine shared by the README videos
(readme_walkthrough.py, readme_videos.py).

A plan is a generator that yields steps; the recording drives the real editor with pointer and
keyboard events on its page, one step at a time, and grabs a frame every tick:

    ("caption", text)   the caption from now on (no wait)
    ("hold", s)         wait s seconds
    ("js", act(body))   run a page step (the helper's glide, click, drag, press, choose, type, key, ...) to its end
    ("idle", s)         wait at least s seconds and until no edit is in flight
    ("still", path, s)  show an image (a figure rendered outside the editor) for s seconds, with the caption

Between steps the plan reads where things are with `rec.boxes()` (panelist's own renderer on the
editor's current layout text) and turns page mm into window pixels with `rec.to_screen`. The cursor
and captions are drawn on the frames afterwards, and ffmpeg makes the video (and a GIF when asked).
Run on a virtual display: `xvfb-run -a -s "-screen 0 1600x1000x24" python -s scripts/<script>.py`
(needs ffmpeg).
"""

import json
import subprocess
import sys
import time
from pathlib import Path

import matplotlib
from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from panelist.adapters import load_adapter
from panelist.apply import apply_document
from panelist.editor_window import main
from panelist.render import Renderer

WIN_W, WIN_H, GIF_W, MARGIN = (
    1600,
    900,
    1040,
    72,
)  # MARGIN: the editor's fit margin (main.ts fitView)
FRAME_MS = 66  # about 15 frames a second

# --- the page-side helper: cursor, pointer events, keys ----------------------------------------------------------------
HELPER = r"""window.__wt = window.__wt || (() => {
  const view = () => [...document.querySelectorAll('canvas')].sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0];
  const st = { cur: [1250, 760], down: false, over: false, done: 0 };   // done: the number of the last step that finished
  const frame = () => new Promise((r) => requestAnimationFrame(r));
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const ease = (k) => (k < 0.5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2);
  // as a real pointer: with no button held, a move reaches the canvas only while over it (not over a card), and
  // leaving it sends pointerleave, so hover and the position readout end where a user's would
  const pe = (type, x, y, buttons, o = {}) => {
    if (type === 'pointermove' && !buttons && document.elementFromPoint(x, y) !== view()) {
      if (st.over) { view().dispatchEvent(new PointerEvent('pointerleave', { pointerId: 1 })); st.over = false; }
      return;
    }
    st.over = true;
    view().dispatchEvent(new PointerEvent(type,
      { clientX: x, clientY: y, pointerId: 1, button: 0, buttons, bubbles: true, cancelable: true, ...o }));
  };
  async function glide(x, y, ms = 650, o = {}) {
    const [x0, y0] = st.cur, t0 = performance.now();
    for (;;) {
      const k = Math.min(1, (performance.now() - t0) / ms), e = ease(k);
      st.cur = [x0 + (x - x0) * e, y0 + (y - y0) * e];
      pe('pointermove', st.cur[0], st.cur[1], st.down ? 1 : 0, o);
      if (k >= 1) break;
      await frame();
    }
  }
  async function click(x, y, o = {}) { await glide(x, y); st.down = true; pe('pointerdown', x, y, 1, o); await sleep(110);
    pe('pointerup', x, y, 0, o); st.down = false; await sleep(200); }
  async function dbl(x, y) { await click(x, y); st.down = true; pe('pointerdown', x, y, 1); await sleep(60); pe('pointerup', x, y, 0);
    st.down = false; view().dispatchEvent(new MouseEvent('dblclick', { clientX: x, clientY: y, bubbles: true })); await sleep(250); }
  async function drag(x0, y0, x1, y1, ms = 1100, o = {}) { await glide(x0, y0); st.down = true; pe('pointerdown', x0, y0, 1, o);
    await sleep(160); await glide(x1, y1, ms, o); await sleep(160); pe('pointerup', x1, y1, 0, o); st.down = false; await sleep(200); }
  async function press(el) { el.scrollIntoView({ block: 'nearest' }); await sleep(120); const r = el.getBoundingClientRect();
    await glide(r.left + r.width / 2, r.top + r.height / 2); st.down = true; await sleep(120); el.click(); st.down = false; await sleep(200); }
  async function choose(el, value) { const r = el.getBoundingClientRect(); await glide(r.left + r.width / 2, r.top + r.height / 2);
    st.down = true; await sleep(150); el.value = value; el.dispatchEvent(new Event('change')); st.down = false; await sleep(200); }
  async function type(el, value) { el.scrollIntoView({ block: 'nearest' }); await sleep(120); const r = el.getBoundingClientRect();
    await glide(r.left + r.width / 2, r.top + r.height / 2);
    st.down = true; await sleep(120); st.down = false; el.focus(); el.value = ''; await sleep(150);
    for (const ch of String(value)) { el.value += ch; await sleep(140); } await sleep(200); el.dispatchEvent(new Event('change')); el.blur(); }
  const key = (k, o = {}) => window.dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true, ...o }));
  const q = (sel) => document.querySelector(sel);
  const row = (name) => [...document.querySelectorAll('button.row')].find((b) => b.querySelector('.name')?.textContent === name);
  const button = (text) => [...document.querySelectorAll('button')].find((b) => b.textContent === text);
  return { st, glide, click, dbl, drag, press, choose, type, key, sleep, q, row, button };
})(); 0"""


def act(body: str) -> str:
    """One step for the page: runs `body` with the helper's names in scope, then marks its number
    done (the number is filled in when it is sent, so a late answer about an earlier step cannot end
    this one).
    """
    return (
        "(async () => { const w = window.__wt; const {glide, click, dbl, drag, press, choose, type, key, sleep, q, row, button} = w;"
        f" try {{ {body} }} catch (e) {{ console.error(e); }} finally {{ w.st.done = STEP; }} }})(); 0"
    )


class Recording:
    """One editor session on `layout` (whose source adapter is next to it), recorded while
    `plan(rec)` runs."""

    def __init__(self, layout: Path, zoom_out: int = 0):
        """`zoom_out`: steps zoomed out from the fitted page at the start (so the cards leave the
        page clear)."""
        # Each zoom-out step shrinks the view by 1.25. The page size is read from the layout; frames
        # go to a folder beside it.
        self.layout, self.zoom_out, self.factor = layout, zoom_out, 1.25**-zoom_out
        self.page = json.loads(layout.read_text())["page"]
        self.frames_dir = layout.parent / "frames"
        self.frames_dir.mkdir(exist_ok=True)
        # The view geometry, the grabbed frames and the editor window, all filled in while running.
        self.view, self.frames, self.window = {}, [], None
        self._fig = self._targets = self._renderer = None
        sys.path.insert(
            0, str(layout.parent)
        )  # the adapter imports its neighbours (relative to the layout)

    # --- where things are -------------------------------------------------------------------------------------------
    @property
    def text(self) -> str:
        """The layout text open in the editor now (with its unsaved edits)."""
        return self.window.text

    def boxes(self) -> tuple[dict, dict]:
        """The layout and every group's and target's drawn box in page mm (x, y, w, h); an Axes'
        frame as "<name>.frame"."""
        # Build the figure once from the layout's adapter, with a renderer like the editor's.
        doc = json.loads(self.text)
        if self._fig is None:
            self._fig, self._targets = load_adapter(
                self.layout.parent / doc["source"]["adapter"]
            ).build()
            self._renderer = Renderer(self._fig, self._targets)
        # Lay it out as the editor's current text says, then render at the editor's width.
        apply_document(doc, self._fig, self._targets)
        out = self._renderer.render(
            doc, self.window.width_px
        )  # the editor's own render width: the same text extents
        # Boxes come in pixels: turn them into page mm, for groups, targets, plot frames and owned
        # items.
        k = out["px_per_mm"]
        found = {g["name"]: [v / k for v in g["box"]] for g in out["groups"]}
        found |= {n: [v / k for v in t["box"]] for n, t in out["targets"].items() if t.get("box")}
        found |= {
            f"{n}.frame": t["drawn_mm"] for n, t in out["targets"].items() if t.get("drawn_mm")
        }
        found |= {o["id"]: [v / k for v in o["box"]] for o in out.get("owned", []) if o.get("box")}
        return doc, found

    def to_screen(self, x_mm: float, y_mm: float) -> tuple[float, float]:
        """A point in page mm as window pixels, through the view geometry read from the page (see
        set_view)."""
        v = self.view
        return v["left"] + v["ox"] + x_mm * v["zoom"], v["top"] + v["oy"] + y_mm * v["zoom"]

    def centre(self, b) -> tuple[float, float]:
        """The window pixel at the centre of box `b` (x, y, w, h in page mm)."""
        return self.to_screen(b[0] + b[2] / 2, b[1] + b[3] / 2)

    def refit(self) -> None:
        """Forget the page's place in the window: read again before the next step (a page change
        fits it anew)."""
        self.view.clear()
        self.factor = 1.0

    def set_view(self, r) -> None:
        """Work out where the page sits in the window from the canvas's box `r` (JSON [left, top,
        width, height]; empty: not known yet): the editor fits the page with MARGIN all round,
        centred, then zoomed by `factor` about the centre."""
        if not r:
            return
        left, top, w, h = json.loads(r)
        pw, ph = self.page["width_mm"], self.page["height_mm"]
        zoom = (
            max(0.05, min((w - 2 * MARGIN) / pw, (h - 2 * MARGIN) / ph)) * self.factor
        )  # zoomed about the centre
        self.view.update(
            left=left, top=top, zoom=zoom, ox=(w - pw * zoom) / 2, oy=(h - ph * zoom) / 2
        )

    # --- the loop: one step at a time, a frame every tick -------------------------------------------------------------
    def run(self, plan, timeout_s: float = 300) -> None:
        """Open the editor on the layout and play `plan(self)` step by step, grabbing a frame of the
        window every tick, until the plan ends; then close the window without saving. Exits with a
        message when a step waits longer than `timeout_s` seconds."""
        # One Qt application and the plan's steps, played by a player that keeps the run's state.
        player = _Player(self, plan, timeout_s)
        # The timer drives the recording; main() runs the editor's event loop until the window
        # closes.
        player.timer = QTimer()
        player.timer.timeout.connect(player.tick)
        player.timer.start(FRAME_MS)
        main(str(self.layout), sys.executable)

    # --- cursor, captions, video ---------------------------------------------------------------------------------------
    def compose(self, video: Path, gif: Path | None = None) -> None:
        """Draw the cursor and captions on the grabbed frames and make the video with ffmpeg (each
        frame held until the next one's time), and a GIF when `gif` is given."""
        # The caption font ships with matplotlib, so no system font is needed.
        font = ImageFont.truetype(
            str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSans-Bold.ttf"), 25
        )
        lines = []
        # Draw on each frame and save it under a new name for ffmpeg's list.
        for i, (t, src, x, y, down, cap) in enumerate(self.frames):
            im = _composed_frame(src, x, y, down, cap, font)
            # Each frame lasts until the next frame's time (the last one a tenth of a second).
            out = self.frames_dir / f"c{i:05d}.jpg"
            im.save(out, quality=95)
            nxt = self.frames[i + 1][0] if i + 1 < len(self.frames) else t + 0.1
            lines += [f"file '{out}'", f"duration {max(0.02, nxt - t):.3f}"]
        # ffmpeg's concat format ignores the last duration unless the last file is listed again.
        lines.append(lines[-2])
        listing = self.frames_dir / "frames.txt"
        listing.write_text("\n".join(lines) + "\n")
        # The video, and the GIF when asked for.
        _encode(listing, video, gif)
        # Report each file made, its size and length.
        for out in (video, gif):
            if out is not None:
                print(
                    f"saved {out} ({out.stat().st_size / 1e6:.1f} MB, {len(self.frames)} frames,"
                    f" {self.frames[-1][0] - self.frames[0][0]:.0f} s)"
                )


class _Player:
    """Plays a plan on the editor a Recording opened: one timer tick at a time it grabs a frame and,
    when the current step is over, sends the next one. Keeps the run's state between ticks."""

    def __init__(self, rec: Recording, plan, timeout_s: float):
        """Make the Qt application (or take the running one) and start the plan's steps for `rec`;
        a step that waits longer than `timeout_s` seconds ends the run."""
        # One Qt application, and the plan's steps.
        self.rec, self.timeout_s = rec, timeout_s
        self.app = QApplication.instance() or QApplication(sys.argv)
        self.steps, self.wait, self.started = plan(rec), ("start",), time.monotonic()
        # The caption shown, the pointer (x, y, pressed, last step done), the number of the last
        # page step sent, and the still image shown.
        self.caption, self.cursor, self.sent = "", [1250.0, 760.0, False, 0], 0
        self.still = None
        # The timer that calls tick(), set by Recording.run.
        self.timer = None

    def poll(self, r) -> None:
        """Keep the page's pointer state (position, button held, last step done) for the next
        frame."""
        # An empty answer means the helper is not loaded yet.
        if r:
            s = json.loads(r)
            self.cursor[:] = [s["cur"][0], s["cur"][1], s["down"], s["done"]]

    def tick(self) -> None:
        """One timer tick: find the window, start the page helper, grab a frame, and when the
        current step is over send the next one."""
        rec = self.rec
        # Wait for the editor window to appear, then give it the recording size.
        if rec.window is None and not self._find_window():
            return
        # A step that never ends stops the recording with what it waited for.
        if time.monotonic() - self.started > self.timeout_s:
            sys.exit(
                f"timed out waiting for {self.wait} (in flight: {rec.window.in_flight}, page done: {self.cursor[3]})"
            )
        # Nothing to do until the editor has opened the layout.
        page = rec.window.centralWidget().page()
        if not rec.window.opened:
            return
        if self.wait[0] == "start":  # ready: the page helper, the zoom, then the view geometry
            self._start_page(page)
            return
        if not rec.view:  # the page's place in the window (read again after refit())
            self._ask_view(page)
        # Ask for the pointer state on every tick.
        page.runJavaScript("window.__wt ? JSON.stringify(window.__wt.st) : ''", 0, self.poll)
        # A frame for this tick; a still image shown in its place holds the step until its time is
        # up.
        now = time.monotonic()
        if not self._frame(now):
            return
        # Stay on the current step while it is not over.
        if self._step_running(now):
            return
        # The view geometry is not known yet: the next step may need it.
        if not rec.view:
            return
        self._send_next(page, now)

    def _find_window(self) -> bool:
        """Find the editor window among the application's windows and give it the recording size;
        False while it has not appeared."""
        found = [
            w for w in self.app.topLevelWidgets() if hasattr(w, "engine") and hasattr(w, "text")
        ]
        # Not open yet: try again on the next tick.
        if not found:
            return False
        self.rec.window = found[0]
        self.rec.window.resize(WIN_W, WIN_H)
        return True

    def _start_page(self, page) -> None:
        """Load the page helper and zoom out the asked number of steps, then hold while the zoom
        settles."""
        page.runJavaScript(HELPER)
        page.runJavaScript(
            "(async () => { const key = (k) => window.dispatchEvent(new KeyboardEvent('keydown',"
            " {key: k, ctrlKey: true, bubbles: true})); key('0'); for (let i = 0; i < %d; i++) {"
            " await new Promise((r) => setTimeout(r, 500)); key('-'); } })(); 0" % self.rec.zoom_out
        )
        self.wait = ("hold", time.monotonic() + 1.0 + 0.6 * self.rec.zoom_out)

    def _ask_view(self, page) -> None:
        """Read the page size from the open text and ask the page for the canvas's box, which
        Recording.set_view turns into the view geometry."""
        self.rec.page = json.loads(self.rec.text)["page"]
        page.runJavaScript(
            "JSON.stringify((() => { const v = [...document.querySelectorAll('canvas')].sort((a, b) =>"
            " b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0].getBoundingClientRect();"
            " return [v.left, v.top, v.width, v.height]; })())",
            0,
            self.rec.set_view,
        )

    def _frame(self, now: float) -> bool:
        """Add this tick's frame: the still image while one is shown (then False: the step holds),
        else a grab of the window with the pointer and caption of the moment (True)."""
        rec = self.rec
        # A still image is shown in place of grabbed frames until its time is up.
        if self.still is not None and now < self.wait[1]:
            rec.frames.append((now, self.still, None, None, False, self.caption))
            return False
        self.still = None
        # Grab the window as the next frame, with the pointer and caption of the moment.
        path = rec.frames_dir / f"{len(rec.frames):05d}.jpg"
        rec.window.grab().toImage().save(str(path), "JPG", 95)
        rec.frames.append((now, path, self.cursor[0], self.cursor[1], self.cursor[2], self.caption))
        return True

    def _step_running(self, now: float) -> bool:
        """Whether the current step is not over yet: a hold's time, a page step not done, an edit
        in flight."""
        kind = self.wait[0]
        if kind == "hold" and now < self.wait[1]:
            return True
        if kind == "js" and self.cursor[3] < self.wait[1]:
            return True
        # An idle step: its least time, no edit in flight, and its full time.
        return kind == "idle" and (
            now < self.wait[1] or self.rec.window.in_flight or now < self.wait[2]
        )

    def _send_next(self, page, now: float) -> None:
        """Take the next step(s) of the plan: captions run at once, the first other step is sent
        and sets what the recording waits for. No step left: stop, and close the window without a
        save prompt."""
        window = self.rec.window
        while True:  # next step(s): captions run at once, the rest wait
            # No step left: stop, and close the temporary session without a save prompt.
            try:
                step = next(self.steps)
            except StopIteration:
                self.timer.stop()
                window.saved, window.others = (
                    window.text,
                    {},
                )  # a temporary copy: discard its edits, no save prompt
                window.close()
                return
            # Log each step with its time, for following a run.
            print(f"{now - self.started:6.1f} s  {step[0]:<7} {str(step[1])[:90]!r}", flush=True)
            # A caption changes at once and the next step follows in the same tick.
            if step[0] == "caption":
                self.caption = step[1]
                continue
            # Every other step sets what the recording waits for next.
            if step[0] == "hold":
                self.wait = ("hold", now + step[1])
            # A page step gets the next number, so only its own end (not an earlier one's) counts.
            elif step[0] == "js":
                self.sent += 1
                page.runJavaScript(step[1].replace("STEP", str(self.sent)))
                self.wait = ("js", self.sent)
            elif step[0] == "idle":
                self.wait = ("idle", now + 0.5, now + step[1])
            elif step[0] == "still":
                self.still = Path(step[1])
                self.wait = ("hold", now + step[2])
            return


def _composed_frame(src, x, y, down: bool, cap: str, font):
    """One grabbed frame (or a still, centred on the editor's dark background) with the caption in
    a rounded dark box at the bottom centre and the cursor arrow (a blue ring while the button is
    held) at (x, y); x None: no cursor."""
    # The cursor is an arrow polygon.
    arrow = [(0, 0), (0, 26), (6.5, 20), (11.5, 31), (16, 29), (11, 18.5), (19, 18.5)]
    im = Image.open(src).convert("RGB")
    if im.size != (WIN_W, WIN_H):  # a still: centred on the editor's dark background
        im.thumbnail((WIN_W - 80, WIN_H - 140))
        bg = Image.new("RGB", (WIN_W, WIN_H), (24, 26, 32))
        bg.paste(im, ((WIN_W - im.width) // 2, (WIN_H - 110 - im.height) // 2 + 10))
        im = bg
    # The caption in a rounded dark box at the bottom centre.
    d = ImageDraw.Draw(im, "RGBA")
    # Caption box sized to its text.
    if cap:
        tw = d.textlength(cap, font=font)
        bx, by = (im.width - tw) / 2 - 24, im.height - 78
        d.rounded_rectangle([bx, by, bx + tw + 48, by + 50], radius=14, fill=(20, 22, 28, 215))
        d.text((bx + 24, by + 10), cap, font=font, fill=(255, 255, 255, 255))
    # The cursor, with a blue ring while the button is held.
    if x is not None:
        if down:
            d.ellipse(
                [x - 19, y - 19, x + 19, y + 19],
                fill=(64, 120, 255, 90),
                outline=(64, 120, 255, 200),
                width=3,
            )
        d.polygon(
            [(x + px, y + py) for px, py in arrow],
            fill=(15, 15, 15, 255),
            outline=(255, 255, 255, 255),
            width=2,
        )
    return im


def _encode(listing: Path, video: Path, gif: Path | None) -> None:
    """Make the video from ffmpeg's frame list `listing`: an H.264 MP4, and a GIF when `gif` is
    given."""
    # An H.264 MP4 that starts playing before it is fully loaded.
    ffmpeg = [
        "ffmpeg",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(listing),
    ]
    subprocess.run(
        [
            *ffmpeg,
            "-vf",
            "fps=30,format=yuv420p",
            "-c:v",
            "libx264",
            "-crf",
            "20",
            "-preset",
            "slow",
            "-movflags",
            "+faststart",
            str(video),
        ],
        check=True,
    )
    # A GIF with its own palette, at 10 frames a second and the README's width.
    if gif is not None:
        subprocess.run(
            [
                *ffmpeg,
                "-vf",
                f"fps=10,scale={GIF_W}:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=160:stats_mode=diff[p];"
                "[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle",
                "-loop",
                "0",
                str(gif),
            ],
            check=True,
        )
