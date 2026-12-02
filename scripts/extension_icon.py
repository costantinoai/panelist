"""Draw the VS Code extension's icon (editor/icon.png): a page with three panels, in the editor's
accent colour.

The Marketplace wants a PNG of at least 128 px (256 px for dense screens). The picture is drawn
here, so it can be changed and made again:

    python scripts/extension_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 256  # the icon's side in pixels
SCALE = 4  # drawn this many times larger, then reduced: smooth edges
ACCENT = (59, 108, 255, 255)  # the editor's accent colour (--accent in canvas/index.html)
PAPER = (255, 255, 255, 255)
# The panels on the page, as (left, top, right, bottom) in icon pixels: one wide plot, a narrow one
# beside it, and a row of the full width below, as in a typical figure.
PANELS = [(44, 48, 150, 132), (164, 48, 212, 132), (44, 146, 212, 208)]


def draw() -> Image.Image:
    """The icon as an image: a rounded square in the accent colour with the panels in white."""
    big = Image.new("RGBA", (SIZE * SCALE, SIZE * SCALE), (0, 0, 0, 0))
    pen = ImageDraw.Draw(big)
    # The page: a rounded square that fills the icon, on a transparent background.
    pen.rounded_rectangle(
        (0, 0, SIZE * SCALE - 1, SIZE * SCALE - 1), radius=52 * SCALE, fill=ACCENT
    )
    # Each panel: a white rectangle with slightly rounded corners.
    for box in PANELS:
        pen.rounded_rectangle([v * SCALE for v in box], radius=8 * SCALE, fill=PAPER)
    # Reduced to the final size with a filter that keeps the edges smooth.
    return big.resize((SIZE, SIZE), Image.LANCZOS)


if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "editor" / "icon.png"
    draw().save(out)
    print(f"wrote {out}")
