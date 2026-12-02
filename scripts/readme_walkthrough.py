"""Record the walkthrough of the standalone editor: assets/walkthrough.mp4 (full size) and
assets/walkthrough.gif (README).

Run on a virtual display: `xvfb-run -a -s "-screen 0 1600x1000x24" python -s
scripts/readme_walkthrough.py [out_dir]` (needs ffmpeg). It works on a temporary five-panel figure:
the demo's four panels plus a wide image, placed untidily. The editor is driven with real pointer
and keyboard events on its page (scripts/recorder.py): draw a layout grid around four panels, attach
a one-row grid below and drop the image into it, move a legend, apply a journal text style and
fine-tune it, then squeeze both grids to their panels.
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

# A private matplotlib cache and a non-interactive backend; recorder.py is imported from this
# folder.
os.environ.setdefault("MPLCONFIGDIR", tempfile.mkdtemp())
import matplotlib  # noqa: E402

matplotlib.use("Agg")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from recorder import Recording, act  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "assets"
VIDEO, GIF = OUT / "walkthrough.mp4", OUT / "walkthrough.gif"
# Everything is written to a temporary folder, so the example is never changed.
work = Path(tempfile.mkdtemp())

# --- the untidy figure: the demo's four panels and a wide image -------------------------------------------------------
shutil.copy(ROOT / "examples/demo/demo_figure.py", work / "demo_figure.py")
(work / "walk_figure.py").write_text("""import numpy as np
from demo_figure import build as build_demo


def build():
    fig, targets = build_demo()
    a = targets["a"]
    targets["a.legend"].remove()
    targets["a.legend"] = a.legend(loc="center")        # on top of the data, to be moved off it
    targets["b"].text(0.04, 0.9, "r = 0.62", transform=targets["b"].transAxes)   # a note inside a plot
    e = fig.add_axes((0.1, 0.05, 0.75, 0.15))
    y, x = np.mgrid[0:1:40j, 0:4:160j]
    im = e.imshow(np.sin(3 * x) * np.cos(4 * y) + 0.3 * x, aspect="auto", cmap="viridis", extent=(0, 40, 0, 10))
    e.set(title="Field map", xlabel="Position (mm)", ylabel="Depth")
    fig.colorbar(im, cax=e.inset_axes((1.03, 0, 0.03, 1)), label="Height")   # moves with its panel
    return fig, {**targets, "e": e}
""")
# The starting layout: every panel placed by hand at an untidy spot, each in its own group with its
# letter.
LAYOUT = {
    "panelist": 1,
    "source": {"adapter": "walk_figure.py"},
    "page": {"width_mm": 180, "height_mm": 170},
    "targets": {n: {"type": "Axes"} for n in "abcde"} | {"a.legend": {"type": "Legend"}},
    "place": [
        {"target": "a", "rect_mm": [32, 10, 48, 30]},
        {"target": "b", "rect_mm": [112, 26, 54, 22]},
        {"target": "c", "rect_mm": [12, 82, 40, 28]},
        {"target": "d", "rect_mm": [86, 72, 64, 30]},
        {"target": "e", "rect_mm": [96, 142, 62, 14]},
    ],
    "groups": {f"panel_{n}": {"members": [n, "a.legend"] if n == "a" else [n]} for n in "abcde"},
    "texts": [
        {
            "id": f"letter_{n}",
            "text": n,
            "role": "panel_letter",
            "anchor": {"target": n, "point": [0, 1], "offset_mm": [-13, -3]},
        }
        for n in "abcde"
    ],
}
(work / "walk.layout.json").write_text(json.dumps(LAYOUT, indent=1) + "\n")


def centres(label: str, b: dict) -> None:
    """Print each panel's centre (mm): the row and column alignment the grid gives, for the log."""
    print(
        f"  {label}: "
        + "  ".join(
            f"{n[-1]} ({(x + w / 2):.1f}, {(y + h / 2):.1f})"
            for n, (x, y, w, h) in sorted(b.items())
            if n.startswith("panel_")
        ),
        flush=True,
    )


def plan(rec):
    """The walkthrough: yields captions, page steps and waits; reads positions between steps."""
    # Show the untidy figure first.
    yield "caption", "A figure straight from the script, panels placed by hand"
    yield "hold", 2.4
    doc, b = rec.boxes()
    # A grid around four panels, a one-row grid below it, the image dropped into that row.
    main_grid = yield from draw_grid(rec)
    low, doc, b = yield from attach_row(rec, main_grid)
    b = yield from place_image(rec, low, doc, b)
    # A legend moved off the data, a journal's text styles, then both grids squeezed.
    yield from move_legend(rec, b)
    yield from text_styles(rec)
    yield from squeeze(rec, main_grid, low)
    yield "caption", "Saved in walk.layout.json; the script applies it with one call"
    # Clear the selection and park the pointer off the page for the last frames.
    yield "js", act("key('Escape'); await sleep(200);")
    yield "idle", 0.6
    yield "js", act("await glide(1250, 760, 700);")
    yield "hold", 3.0


def draw_grid(rec):
    """Draw a layout grid (G, then drag) around the four demo panels; returns the grid's name."""
    # Draw a grid (G) from the top-left of the four panels' area to its bottom-right.
    yield "caption", "Draw a layout grid around four panels (G, then drag)"
    x0, y0 = rec.to_screen(16, 5)  # room on the left for the panel letters
    x1, y1 = rec.to_screen(176, 126)
    yield "js", act(f"key('g'); await sleep(250); await drag({x0}, {y0}, {x1}, {y1}, 1500);")
    yield "idle", 1.6
    doc, b = rec.boxes()
    centres("centres after the grid", b)
    # The grid just drawn is the only one.
    return next(iter(doc["grids"]))


def attach_row(rec, main_grid: str):
    """Attach a grid below `main_grid` and keep one column of it; returns the new grid's name, and
    the layout and boxes read to find it."""
    # Add a grid below the first one.
    yield "caption", "Attach a one-row grid below it"
    yield "js", act(
        f"await press(row({main_grid!r})); await sleep(500);"
        " await press(q('button[aria-label=\"Add a grid below, attached to this one\"]'));"
    )
    yield "idle", 1.0
    # One column is enough for the image.
    yield "js", act("await press(q('button[aria-label=\"Remove the last column\"]'));")
    yield "idle", 1.0
    # Read the layout again to find the new grid and where the image sits.
    doc, b = rec.boxes()
    # The new grid is the one anchored to the first.
    low = next(n for n, g in doc["grids"].items() if g.get("anchor", {}).get("to") == main_grid)
    return low, doc, b


def place_image(rec, low: str, doc: dict, b: dict):
    """Drop the image panel into the row grid `low` (`doc` and `b`: the layout and boxes read
    before), then slide it along the row until it snaps to the centre; logs where it lands and
    returns the boxes after the slide."""
    yield "caption", "Drop the image panel into the new grid: it stays where you let go"
    # Drag the image panel from its centre to near the left end of the new row.
    ex, ey = rec.centre(b["panel_e"])
    gx0, gy0, gw0, gh0 = grid_box(doc, low)
    ew = b["panel_e"][2]
    lx0, ly0 = gx0 + ew / 2 + 5, gy0 + gh0 / 2  # let go near the left of the row
    yield "js", act(
        f"key('Escape'); await sleep(200); await drag({ex}, {ey}, {rec.to_screen(lx0, ly0)[0]}, {rec.to_screen(lx0, ly0)[1]}, 1300);"
    )
    yield "idle", 1.6
    doc, b = rec.boxes()
    # Log where it landed and the place stored for it in its cell.
    x, y, w, h = b["panel_e"]
    print(
        f"  drop: let go at centre ({lx0:.1f}, {ly0:.1f}), landed at centre ({x + w / 2:.1f}, {y + h / 2:.1f}),"
        f" stored place {doc['grids'][low].get('place', {}).get('panel_e', 'centred (default)')}",
        flush=True,
    )
    yield "caption", "Slide it along the row: it snaps to the row's centre"
    # Slide it along the row to just off the middle, where it snaps.
    sx, sy = rec.centre(b["panel_e"])
    tx, _ = rec.to_screen(
        gx0 + gw0 / 2 + 0.6, 0
    )  # let go 0.6 mm off the middle: the snap does the rest
    yield "js", act(f"await drag({sx}, {sy}, {tx}, {sy}, 1600);")
    yield "idle", 1.6
    doc, b = rec.boxes()
    # Log the place stored after the snap.
    x, _, w, _ = b["panel_e"]
    print(
        f"  slide: stored place of panel_e in {low}: {doc['grids'][low].get('place', {}).get('panel_e', 'centred (default)')}",
        flush=True,
    )
    return b


def move_legend(rec, b: dict):
    """Enter panel a and drag its legend to the plot frame's top-right corner, 1.5 mm in; `b` holds
    the boxes the drag starts from."""
    yield "caption", "Move a legend off the data: double-click into the panel, then drag"
    # Enter panel a (double-click), pick its legend and drag it to the plot frame's top-right
    # corner, 1.5 mm in; the step is turned from mm into window pixels with the view's zoom.
    ax, ay = rec.centre(b["a.frame"])
    lx, ly = rec.centre(b["a.legend"])
    (fx, fy, fw, _), (gx, gy, gw, _) = b["a.frame"], b["a.legend"]
    dx, dy = (fx + fw - 1.5 - (gx + gw)) * rec.view["zoom"], (fy + 1.5 - gy) * rec.view[
        "zoom"
    ]  # to the frame's top-right corner
    yield "js", act(
        f"await dbl({ax}, {ay}); await sleep(400); await click({lx}, {ly}); await sleep(300);"
        f" await drag({lx}, {ly}, {lx + dx}, {ly + dy}, 1000);"
    )
    yield "idle", 1.4


def text_styles(rec):
    """Apply the Nature preset to every text, then make all text a step larger and titles 8 pt."""
    yield "caption", "Text styles: a journal's sizes for every text at once"
    # Leave the panel, open Text styles (Alt+3) and pick the Nature preset.
    yield "js", act(
        "key('Escape'); await sleep(150); key('Escape'); await sleep(300); key('3', {altKey: true}); await sleep(700);"
        " await choose(q('select[aria-label=\"Style preset\"]'), 'nature');"
    )
    yield "idle", 2.0
    yield "caption", "Fine-tune: all text a step larger, titles at 8 pt"
    # One step larger for all text, then 8 pt titles.
    yield "js", act("await press(q('button[title=\"All text 0.5 pt larger\"]'));")
    yield "idle", 1.0
    # Type 8 into the Titles row's size.
    yield "js", act(
        "const r = [...document.querySelectorAll('.tsrow')].find((x) => x.querySelector('.plabel').textContent === 'Titles');"
        " await type(r.querySelector('input'), '8');"
    )
    yield "idle", 1.4


def squeeze(rec, main_grid: str, low: str):
    """Fit each grid to its panels, and log the panels' centres after it."""
    yield "caption", "Squeeze each grid to its panels: no white space left between them"
    # Select each grid in Layers and fit it to its panels.
    fit = "q('button[aria-label^=\"Fit grid to its panels\"]')"
    yield "js", act(f"await press(row({main_grid!r})); await sleep(600); await press({fit});")
    yield "idle", 1.6
    yield "js", act(f"await press(row({low!r})); await sleep(600); await press({fit});")
    yield "idle", 1.6
    # Log the panels' centres after squeezing: rows and columns stay aligned.
    doc, b = rec.boxes()
    centres("centres after squeezing", b)


def grid_box(doc: dict, name: str):
    """A grid's box (mm) as the canvas places it: here only a page grid and one grid anchored below
    it."""
    # A page grid has its own rect; an anchored one sits below the grid it follows, at its gap.
    g = doc["grids"][name]
    if "rect_mm" in g:
        return g["rect_mm"]
    x, y, w, h = grid_box(doc, g["anchor"]["to"])
    return [x, y + h + g["anchor"].get("gap_mm", 0), w, g["anchor"]["size_mm"]]


# Record the plan, then write the video and the GIF.
rec = Recording(work / "walk.layout.json")
rec.run(plan)
rec.compose(VIDEO, GIF)
