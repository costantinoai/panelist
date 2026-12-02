"""Take the README screenshots of the standalone editor on the demo figure.

Run on a virtual display, e.g. `xvfb-run -a -s "-screen 0 1600x1000x24" python -s
scripts/readme_screenshots.py`. It opens examples/demo/panelist-layouts/demo.layout.json (on a
temporary copy, so the example is never changed), then saves pictures to assets/: the page, the
command palette, the Text styles panel with a journal preset, a crop, a journal's column width (the
explain-first popover) and the palette picker. Steps in between that save no picture (a selected
grid, drawn annotations, the journal width applied) are what the later pictures show.
"""

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

# A private matplotlib cache, so the run never depends on (or writes to) the user's.
os.environ.setdefault("MPLCONFIGDIR", tempfile.mkdtemp())
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from panelist.editor_window import main  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets"
OUT.mkdir(exist_ok=True)
# Work on a copy of the demo in a temporary folder, so the example is never changed.
work = Path(tempfile.mkdtemp())
(work / "panelist-layouts").mkdir()
for f in ("panelist-layouts/demo.layout.json", "demo_figure.py"):
    shutil.copy(ROOT / "examples/demo" / f, work / f)

app = QApplication.instance() or QApplication(sys.argv)
ROW = "Array.from(document.querySelectorAll('button.row')).find(b => b.querySelector('.name')?.textContent === %r).click()"
# fit the page to the window as it is now (the first fit can happen before the window has its final
# size), then zoom out one step, so the cards leave the page clear
ZOOM_OUT = (
    "window.dispatchEvent(new KeyboardEvent('keydown', {key: '0', ctrlKey: true, bubbles: true}));"
    " setTimeout(() => document.querySelector('button[aria-label=\"Zoom out\"]').click(), 500)"
)
# Ctrl+K: the command palette with its full list
PALETTE = (
    "window.dispatchEvent(new KeyboardEvent('keydown', {key: 'k', ctrlKey: true, bubbles: true}))"
)
# close the palette, select every panel (Ctrl+A), then right-click inside panel a (window pixels)
CONTEXT = """document.querySelector('.paletteinput')?.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
  setTimeout(() => window.dispatchEvent(new KeyboardEvent('keydown', {key: 'a', ctrlKey: true, bubbles: true})), 100);
  setTimeout(() => { const x = 560, y = 290, t = document.elementFromPoint(x, y);
    t.dispatchEvent(new MouseEvent('contextmenu', {clientX: x, clientY: y, bubbles: true, cancelable: true, button: 2})); }, 400)"""
# close the menu, clear the selection (Esc twice), open the Text panel (Alt+3) and choose the Nature
# preset
TEXT = """document.dispatchEvent(new MouseEvent('pointerdown', {bubbles: true}));
  for (const d of [100, 250]) setTimeout(() => window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})), d);
  setTimeout(() => window.dispatchEvent(new KeyboardEvent('keydown', {key: '3', altKey: true, bubbles: true})), 400);
  setTimeout(() => { const s = document.querySelector('select[aria-label="Style preset"]'); s.value = 'nature';
    s.dispatchEvent(new Event('change')); }, 800)"""
# (what to do, picture to save): the page, a panel picked in the layers list, the grid, the palette,
# the menu, text styles an arrow and a box drawn with the A and R tools (window pixels from the
# page's fitted view, zoomed out one step)
ANNOT = """const Z = Math.min((1600 - 144) / 180, (900 - 144) / 110) / 1.25, OX = (1600 - 180 * Z) / 2, OY = (900 - 110 * Z) / 2;
  const v = [...document.querySelectorAll('canvas')].sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0];
  const P = (t, x, y, b) => v.dispatchEvent(new PointerEvent(t, {clientX: OX + x * Z, clientY: OY + y * Z, pointerId: 1, button: 0, buttons: b, bubbles: true}));
  const key = (k) => window.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true}));
  const drag = (x0, y0, x1, y1) => { P('pointerdown', x0, y0, 1); for (let i = 1; i <= 8; i++) P('pointermove', x0 + (x1 - x0) * i / 8, y0 + (y1 - y0) * i / 8, 1); P('pointerup', x1, y1, 0); };
  key('Escape'); key('a'); drag(40, 34, 58, 22);
  setTimeout(() => { key('Escape'); key('r'); drag(130, 15, 150, 25); }, 1500)"""
# crop panel b like a photo: select it, C, drag its right edge in (the crop marks stay on the
# cropped plot)
CROP = "{" + ANNOT.split("key('Escape'); key('a')")[0] + """key('Escape');
  [...document.querySelectorAll('button.row')].find(b => b.querySelector('.name')?.textContent === 'panel_b').click();
  setTimeout(() => { key('c'); drag(176, 25, 158, 25); }, 400) }"""
ANNOT = "{" + ANNOT + "}"  # each step in its own block: its names do not clash
# a journal's width from the Page section: the explain-first popover with its preview, then the
# result
JOURNAL = (
    "for (const d of [0, 150, 300]) setTimeout(() => window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})), d);"
    " setTimeout(() => "
    "[...document.querySelectorAll('.journal')].find(r => r.querySelector('.jname').textContent === 'Nature')"
    ".querySelectorAll('.seg')[0].click(), 700)"
)
APPLY = "document.querySelector('.gridpop.explain .action').click()"
# the figure's look (nothing selected): Despine, then the palette picker open
LOOK_PICK = (
    "for (const d of [0, 150, 300]) setTimeout(() => window.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true})), d);"
    " setTimeout(() => { const h = [...document.querySelectorAll('.sechead')].find(x => x.textContent === 'Look');"
    " if (h.parentElement.classList.contains('shut')) h.click(); }, 500);"  # the Look section starts folded
    " setTimeout(() => [...document.querySelectorAll('button')].find(b => b.textContent === 'Despine').click(), 600);"
    " setTimeout(() => { const b = document.querySelector('.palbtn'); b.scrollIntoView({block: 'start'}); b.click(); }, 1400)"
)
# A step with no picture is still run: the pictures after it show what it did (the selected grid
# behind the palette, the annotations on the cropped figure, the one-column page behind the picker).
STEPS = [
    (ZOOM_OUT, "editor.png"),
    (ROW % "panel_b", None),
    (ROW % "main", None),
    (PALETTE, "palette.png"),
    (CONTEXT, None),
    (TEXT, "text_styles.png"),
    (ANNOT, None),
    (CROP, "crop.png"),
    (JOURNAL, "journal_width.png"),
    (APPLY, None),
    (LOOK_PICK, "look_picker.png"),
]
# Each step starts as a user's would, with the pointer off the canvas on its way to a button: the
# scripted pointer never leaves it, so without this the readout pill would keep showing the last
# drag's position in later pictures.
LEAVE = "document.querySelector('canvas#view').dispatchEvent(new PointerEvent('pointerleave', {pointerId: 1}));"
STEPS = [(LEAVE + js, png) for js, png in STEPS]
step, since, started = 0, None, time.monotonic()


def tick():
    """One timer tick: once the editor has opened the layout and no edit is in flight, run the next
    step's page script, wait 2.5 s for the view to settle, save the window as that step's picture
    (when it has one), and close the window after the last."""
    global step, since
    # Wait for the editor window, then give it the screenshot size.
    windows = [w for w in app.topLevelWidgets() if hasattr(w, "engine") and hasattr(w, "text")]
    if not windows:
        return
    window = windows[0]
    if window.size().width() != 1600:
        window.resize(1600, 900)
    # Give up when the editor never becomes ready.
    if time.monotonic() - started > 120:
        sys.exit("timed out before the editor was ready")
    # Only act while the layout is open and no edit is being rendered.
    if not window.opened or window.in_flight:
        return
    if since is None:  # first idle moment after a click: let the view settle
        window.centralWidget().page().runJavaScript(STEPS[step][0])
        since = time.monotonic()
    # The step has had time to settle: save its picture and move to the next.
    elif time.monotonic() - since > 2.5:
        # A step that names a picture saves the window as it is now.
        if STEPS[step][1] is not None:
            window.grab().save(str(OUT / STEPS[step][1]))
            print("saved", OUT / STEPS[step][1])
        step, since = step + 1, None
        # All pictures taken: close the window without saving the temporary copy.
        if step == len(STEPS):
            timer.stop()
            window.saved, window.others = (
                window.text,
                {},
            )  # a temporary copy: discard its edits, no save prompt
            window.close()


# The timer drives the steps; main() runs the editor until the window closes.
timer = QTimer()
timer.timeout.connect(tick)
timer.start(200)
sys.exit(main(str(work / "panelist-layouts/demo.layout.json"), sys.executable))
