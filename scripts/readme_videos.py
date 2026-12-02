"""Record the two feature videos of the standalone editor on the demo figure (scripts/recorder.py
drives it), each as an MP4 and as the GIF the README shows (assets/video_<name>.gif):

- video_journal.mp4: annotations (an arrow, a text box), a crop, and Nature's single column: the grid rearranged into
  one column, the plots at their size;
- video_look.mp4: the figure's look (despine, a seaborn palette, line width and ticks, one panel's legend hidden, one
  panel's own colours), then new data with a third condition: the same layout, applied by the script alone.

Run on a virtual display: `xvfb-run -a -s "-screen 0 1600x1000x24" python -s
scripts/readme_videos.py [out_dir] [journal|look]` (needs ffmpeg). The demo is copied to a temporary
folder; the example is never changed.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# A private matplotlib cache and a non-interactive backend; recorder.py is imported from this
# folder.
os.environ.setdefault("MPLCONFIGDIR", tempfile.mkdtemp())
import matplotlib  # noqa: E402

matplotlib.use("Agg")
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recorder import Recording, act  # noqa: E402

from panelist.compiler import compile_document  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "assets"
# The videos to record: those named on the command line, else both.
ONLY = sys.argv[2:] or ["journal", "look"]


def demo_copy() -> Path:
    """Copy the demo (its script and layout, in the same folder structure) to a new temporary folder
    and return that folder, so a recording never changes the example."""
    work = Path(tempfile.mkdtemp())
    (work / "panelist-layouts").mkdir()
    for f in ("panelist-layouts/demo.layout.json", "demo_figure.py"):
        shutil.copy(ROOT / "examples/demo" / f, work / f)
    return work


def frame_point(b: dict, name: str, fx: float, fy: float) -> tuple[float, float]:
    """A point at fractions (fx, fy) of a plot's drawn frame, from its top-left (mm)."""
    x, y, w, h = b[f"{name}.frame"]
    return x + fx * w, y + fy * h


def journal(rec):
    """The plan of video_journal.mp4: an arrow and a text box drawn on panels, a crop, then Nature's
    single-column width with the grid rearranged into one column."""
    # Show the figure as it starts.
    yield "caption", "A four-panel figure on a 180 mm page"
    yield "hold", 2.2
    # Where the panels and plot frames are, in page mm, before anything changes.
    _, b = rec.boxes()
    yield "caption", "Draw an arrow on a panel (A): it follows that panel"
    # An arrow inside plot a, from lower middle to upper right.
    (x0, y0), (x1, y1) = (
        rec.to_screen(*frame_point(b, "a", 0.55, 0.8)),
        rec.to_screen(*frame_point(b, "a", 0.85, 0.35)),
    )
    yield "js", act(
        f"key('Escape'); key('a'); await sleep(250); await drag({x0}, {y0}, {x1}, {y1}, 1000);"
    )
    yield "idle", 1.2
    yield "caption", "A text box (T): type into it in the inspector"
    # A text box near plot b's top-left corner.
    tx, ty = rec.to_screen(*frame_point(b, "b", 0.06, 0.12))
    yield "js", act(
        f"key('Escape'); key('t'); await sleep(250); await click({tx}, {ty}); await sleep(900);"
        " await type(q('textarea[aria-label=\"Text\"]'), 'r = 0.62');"
    )
    yield "idle", 1.4
    yield "caption", "Crop a plot like a photo (C): same data scale, less plot"
    # Crop plot d by dragging its right edge to 72 % of its width.
    ex, ey = rec.to_screen(*frame_point(b, "d", 1.0, 0.5))
    cx, _ = rec.to_screen(*frame_point(b, "d", 0.72, 0.5))
    yield "js", act(
        f"key('Escape'); await sleep(150); await press(row('panel_d')); await sleep(400); key('c'); await sleep(400);"
        f" await drag({ex}, {ey}, {cx}, {ey}, 1300); await sleep(300); key('Escape');"
    )
    yield "idle", 1.6
    # Pick Nature's single-column width in the Page section; the popover explains and previews the
    # change.
    yield "caption", "Nature, single column (89 mm): explained and previewed first"
    yield "js", act(
        "key('Escape'); await sleep(150); key('Escape'); await sleep(400);"
        " const r = [...document.querySelectorAll('.journal')].find((x) => x.querySelector('.jname').textContent === 'Nature');"
        " await press(r.querySelectorAll('.seg')[0]);"
    )
    yield "hold", 3.6
    yield "caption", "The grid is rearranged first: one column, every plot at its size"
    # Accept the proposed rearrangement.
    yield "js", act("await press(q('.gridpop.explain .action'));")
    yield "idle", 2.5
    # The page changed size: the view is read again before the next step.
    rec.refit()
    yield "caption", "Scaling is offered only when rearranging is not enough; Ctrl+Z undoes it"
    yield "js", act("await glide(1250, 760, 700);")
    yield "hold", 3.0


def figure_png(work: Path, layout_text: str, script: str, out: Path) -> Path:
    """The figure as `script` draws it, with the layout applied by its compiled module alone
    (panelist blocked)."""
    # Compile the editor's layout text to a module, and a script that blocks panelist, builds the
    # figure, applies the layout and saves a PNG; run it in a fresh interpreter, as a user's script
    # would run.
    (work / "still_layout.py").write_text(
        compile_document(json.loads(layout_text), "demo.layout.json")
    )
    (work / "still.py").write_text(
        "import sys, warnings\nsys.modules['panelist'] = None\nimport matplotlib; matplotlib.use('Agg')\n"
        f"from {script} import build\nfrom still_layout import apply_layout\nfig, t = build()\n"
        f"apply_layout(fig, t)\nfig.savefig({str(out)!r}, dpi=160, facecolor='white')\n"
    )
    subprocess.run([sys.executable, "-s", "still.py"], cwd=work, check=True)
    return out


def side_by_side(left: Path, right: Path, labels: tuple[str, str], out: Path) -> Path:
    """Put two pictures next to each other on the editor's dark background, each with a label above
    it, and save the result to `out`."""
    # A canvas wide enough for both pictures, with a band for the labels.
    a, b = Image.open(left).convert("RGB"), Image.open(right).convert("RGB")
    font = ImageFont.truetype(
        str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSans-Bold.ttf"), 30
    )
    gap, head = 50, 60
    im = Image.new("RGB", (a.width + b.width + gap, max(a.height, b.height) + head), (24, 26, 32))
    # The pictures below the label band, then each label above its picture.
    im.paste(a, (0, head))
    im.paste(b, (a.width + gap, head))
    d = ImageDraw.Draw(im)
    for x, label in ((0, labels[0]), (a.width + gap, labels[1])):
        d.text((x + 4, 12), label, font=font, fill=(235, 235, 240))
    im.save(out)
    return out


def look(rec):
    """The plan of video_look.mp4: despine, a seaborn palette, line width and tick direction, one
    panel's legend hidden and one panel's own colours; then the same layout on new data with a third
    condition, shown as a still.
    """
    yield "caption", "The script's own look"
    yield "hold", 2.2
    _, b = rec.boxes()
    # The whole figure's look, then one panel's.
    yield from look_figure(rec)
    yield from look_panels(rec, b)
    # The same layout on new data, shown as a still.
    pair = new_data_pair(rec)
    # End on the side-by-side still.
    yield "caption", "New data: rerun the script, the same layout and look apply"
    yield "still", str(pair), 5.5


def look_figure(rec):
    """Steps of video_look.mp4 that set the whole figure's look: despine, a seaborn palette, a
    thinner line and ticks pointing in."""
    # Clear the selection, so the look applies to the whole figure.
    yield "caption", "Despine every plot in one click"
    yield "js", act("key('Escape'); await sleep(300); await press(button('Despine'));")
    yield "idle", 1.4
    # Open the palette picker and choose seaborn's colorblind palette.
    yield "caption", "Palettes from matplotlib and seaborn, grouped by kind"
    yield "js", act(
        "await press(q('.palbtn')); await sleep(1400);"
        " const p = [...document.querySelectorAll('.palentry')].find((x) => x.querySelector('.palname').textContent === 'colorblind');"
        " await press(p);"
    )
    yield "idle", 1.6
    # A 1 pt line width, then ticks pointing in.
    yield "caption", "Thinner lines, ticks pointing in"
    yield "js", act("await type(q('input[aria-label=\"Line width (pt)\"]'), '1');")
    yield "idle", 1.0
    yield "js", act(
        "await press([...q('[aria-label=\"Tick direction\"]').querySelectorAll('button')].find((x) => x.textContent === 'In'));"
    )
    yield "idle", 1.4


def look_panels(rec, b: dict):
    """Steps of video_look.mp4 that set one panel's look: panel a's legend hidden, panel b's own
    colour; `b` holds the panels' boxes."""
    yield "caption", "One panel only: hide its legend"
    # Select panel a and hide its legends in the Look section.
    ax, ay = rec.centre(b["panel_a"])
    yield "js", act(
        f"await click({ax}, {ay}); await sleep(700);"
        " const r = [...document.querySelectorAll('.prop')].find((x) => x.querySelector('.plabel')?.textContent === 'Legends');"
        " await press([...r.querySelectorAll('button')].find((x) => x.textContent === 'Hide'));"
    )
    yield "idle", 1.6
    yield "caption", "Or your own colours, for one panel"
    # Select panel b and give it a colour of its own in the palette picker.
    bx, by = rec.centre(b["panel_b"])
    yield "js", act(
        f"key('Escape'); await sleep(200); await click({bx}, {by}); await sleep(700); await press(q('.palbtn')); await sleep(900);"
        " const own = q('.palown input[type=color]'); own.scrollIntoView({block: 'center'}); await sleep(300);"
        " const r = own.getBoundingClientRect(); await glide(r.left + 10, r.top + 10); own.value = '#c0392b';"
        " own.dispatchEvent(new Event('input')); await sleep(400); await press(button('Use these colours'));"
    )
    yield "idle", 1.6
    # Clear the selection and park the pointer off the page.
    yield "js", act("key('Escape'); await sleep(200); await glide(1250, 760, 600);")
    yield "hold", 1.6


def new_data_pair(rec) -> Path:
    """Run the figure again on new data with a third condition, through the same compiled layout
    (panelist blocked), and return the picture of before and after side by side."""
    work = rec.layout.parent.parent  # the figure script's folder (layouts sit in panelist-layouts/)
    # new data with a third condition: the script runs again and applies the same layout (compiled,
    # panelist blocked)
    src = (work / "demo_figure.py").read_text()
    (work / "demo_new_data.py").write_text(
        src.replace("default_rng(0)", "default_rng(7)")
        .replace('["slow", "fast"]', '["slow", "medium", "fast"]')
        .replace("2 + 4 * k", "2 + 2 * k")
    )
    # The figure before and after, both laid out by the compiled module alone, shown side by side.
    before = figure_png(work, rec.text, "demo_figure", work / "before.png")
    after = figure_png(work, rec.text, "demo_new_data", work / "after.png")
    return side_by_side(
        before, after, ("Today's data", "New data, a third condition"), work / "pair.png"
    )


if len(ONLY) > 1:  # one process per video: a second editor session in one process crashes on exit
    for name in ONLY:
        subprocess.run([sys.executable, "-s", __file__, str(OUT), name], check=True)
    sys.exit()
for name in ONLY:
    rec = Recording(demo_copy() / "panelist-layouts/demo.layout.json", zoom_out=1)
    rec.run({"journal": journal, "look": look}[name])
    # The MP4 is the full-quality video; the GIF is what the README shows.
    rec.compose(OUT / f"video_{name}.mp4", OUT / f"video_{name}.gif")
