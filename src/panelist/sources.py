"""Where a layout's figure comes from: an adapter (a .py file with `build() -> (fig, targets)`) or a
plain figure script, of whose figures one is named. The one place that builds a figure for the
editor, the command line and the export, whichever it is.

In a layout, `source` is {"adapter": path} or {"script": path, "figure"?: name}, the path relative
to the layout file.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import NamedTuple

from .apply import runtime


class Source(NamedTuple):
    """A .py file that draws a figure. `plain`: a script without build(), whose plots panelist names
    itself; `figure`: which of its figures, when it draws several."""

    file: Path
    plain: bool
    figure: str | None = None

    def entry(self, layout: Path) -> dict:
        """This source as the `source` of the layout file `layout`."""
        # A path with forward slashes on every system, so a layout can be shared.
        path = Path(os.path.relpath(self.file, layout.parent)).as_posix()
        chosen = {"figure": self.figure} if self.figure else {}
        return {"script" if self.plain else "adapter": path, **chosen}


def source_of(file: str | Path, figure: str | None = None) -> Source:
    """The source a .py file is, read from the file: an adapter when it defines build()."""
    from .scripts import FigureChoice, defines_build

    # Read, not run: what kind of file it is must not depend on what it does.
    file = Path(file).resolve()
    plain = not defines_build(file)
    # build() returns one figure: there is nothing to choose.
    if figure and not plain:
        raise FigureChoice(f"{file.name} defines build(), which returns one figure: no --figure")
    return Source(file, plain, figure)


def layout_source(layout: str | Path, doc: dict) -> Source:
    """The source the layout `doc`, kept in the file `layout`, names."""
    # Said here once, for the editor and the export: without a source nothing can be drawn.
    entry = doc.get("source")
    if entry is None:
        raise ValueError(
            "the layout has no 'source': it must name the script or adapter that draws the figure"
        )
    # The layout says which kind of file it is, so that is not looked up in the file again.
    plain = "script" in entry
    file = Path(layout).parent / entry["script" if plain else "adapter"]
    return Source(file.resolve(), plain, entry.get("figure"))


def build_figure(source: Source):
    """Draw the figure: (fig, targets). A plain script's plots, texts and legends are named by the
    rule its compiled module uses too (the runtime's _named), so both always agree."""
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    from .adapters import load_adapter
    from .scripts import script_figure

    # Nothing here is shown in a window of matplotlib's.
    matplotlib.use("Agg")
    if source.plain:
        fig = script_figure(source.file, source.figure)
        targets = runtime()._named(fig)
    else:
        # An adapter names its targets itself.
        fig, targets = load_adapter(source.file).build()
    # A figure made without pyplot has a canvas that cannot draw: the editor needs its pixels.
    if not isinstance(fig.canvas, FigureCanvasAgg):
        FigureCanvasAgg(fig)
    return fig, targets
