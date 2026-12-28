"""List the objects of a figure that a layout can bind: Axes, figure-level texts and legends.

Positions are page millimetres from the top-left corner, so they can be pasted into a layout.
"""

from __future__ import annotations

import matplotlib.image
import matplotlib.text

from .apply import runtime
from .units import MM_PER_INCH, rect_fraction_to_mm


def _rect_mm(fig, bounds) -> tuple:
    """An Axes position (figure fraction) as top-left page mm."""
    return tuple(rect_fraction_to_mm(bounds, *(v * MM_PER_INCH for v in fig.get_size_inches())))


def inventory(fig) -> dict:
    """Return {'page_mm', 'axes', 'texts', 'legends'} describing fig, in creation order."""
    # A layout engine of the script places the plots only when it runs: the positions listed are the
    # ones a layout starts from.
    runtime()._lay_out(fig)
    W, H = (round(float(v * MM_PER_INCH), 2) for v in fig.get_size_inches())
    # Each Axes with the rect it is given (by the script, or by a locator of its own; before a fixed
    # aspect shrinks the drawn box) and a summary of what it draws, to recognise it when choosing names.
    axes = []
    for i, ax in enumerate(fig.axes):
        axes.append(
            {
                "index": i,
                "class": type(ax).__name__,
                "rect_mm": _rect_mm(fig, runtime()._allocated(ax)),
                "title": ax.get_title(),
                "xlabel": ax.get_xlabel(),
                "ylabel": ax.get_ylabel(),
                "n_images": sum(
                    isinstance(a, matplotlib.image.AxesImage) for a in ax.get_children()
                ),
                "n_lines": len(ax.lines),
                "n_collections": len(ax.collections),
                "n_patches": len(ax.patches),
                "legend": ax.get_legend() is not None,
            }
        )
    # Figure texts that show something; `index` stays the position in fig.texts. A position is given
    # in mm only for texts placed in figure coordinates, since other transforms do not map to the
    # page this simply.
    texts = []
    for i, t in enumerate(fig.texts):
        # Empty texts (placeholders matplotlib makes) are left out.
        if not t.get_text().strip():
            continue
        # Position in figure fractions, turned into page mm from the top-left corner below.
        x, y = t.get_position()
        texts.append(
            {
                "index": i,
                "text": t.get_text(),
                "at_mm": (
                    (round(float(x * W), 2), round(float((1 - y) * H), 2))
                    if t.get_transform() is fig.transFigure
                    else None
                ),
                "size": t.get_fontsize(),
                "weight": t.get_fontweight(),
            }
        )
    # Figure legends by their labels.
    legends = []
    for i, lg in enumerate(fig.legends):
        legends.append({"index": i, "labels": [t.get_text() for t in lg.get_texts()]})
    return {"page_mm": (W, H), "axes": axes, "texts": texts, "legends": legends}


def format_inventory(inv: dict) -> str:
    """The inventory as plain text for `panelist inspect`: the page, then one line per Axes, text
    and legend, long titles and texts cut to 60 characters."""
    # The page size first.
    lines = [f"page {inv['page_mm'][0]} x {inv['page_mm'][1]} mm"]
    # One line per Axes: class, rect, what it draws, and its title and labels.
    for a in inv["axes"]:
        lab = " | ".join(s for s in (a["title"], a["xlabel"], a["ylabel"]) if s)
        lines.append(
            f"axes[{a['index']:>2}] {a['class']:<8} rect_mm={a['rect_mm']} img={a['n_images']} "
            f"lines={a['n_lines']} coll={a['n_collections']} patches={a['n_patches']}"
            f"{' legend' if a['legend'] else ''}  {lab[:60]!r}"
        )
    # Then the figure texts and the figure legends.
    for t in inv["texts"]:
        lines.append(
            f"text[{t['index']:>2}] at_mm={t['at_mm']} {t['size']:.3g}pt {t['weight']} {t['text'][:60]!r}"
        )
    for lg in inv["legends"]:
        lines.append(f"legend[{lg['index']}] {lg['labels']}")
    return "\n".join(lines)
