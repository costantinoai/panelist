"""Several layouts of one figure: each is its own file next to the others (`fig.layout.json`,
`fig.compact.layout.json`, ...) naming the same figure in `source`, and each compiles to its own
module (`fig_layout.py`, `fig_compact_layout.py`). The editor lists them to switch between them and
makes a new one from the one open. Decided once here, for both hosts (through `panelist serve`) and
the CLI.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .files import write_atomic

SUFFIX = ".layout.json"
FOLDER = (
    "panelist-layouts"  # a figure's layouts live with its project: <script dir>/panelist-layouts/
)
NAME = re.compile(
    r"^[A-Za-z0-9_-]+$"
)  # a new layout's name: one word, so file and module names stay plain


def stem(path: Path) -> str:
    """A layout's name: its file name without `.layout.json` ("fig", "fig.compact"); other files
    lose their suffix."""
    n = path.name
    return n[: -len(SUFFIX)] if n.endswith(SUFFIX) else Path(n).stem


def module_path(path: Path) -> Path:
    """Where `panelist compile` writes a layout's module by default: fig.layout.json ->
    fig_layout.py, fig.compact.layout.json -> fig_compact_layout.py (a module name has no dots). A
    layout in a figure's panelist-layouts/ folder compiles beside the figure's script, so the script
    imports it plainly (`from fig_layout import apply_layout`); elsewhere, beside the layout."""
    path = Path(path)
    home = path.parent.parent if path.parent.name == FOLDER else path.parent
    return home / (stem(path).replace(".", "_").replace("-", "_") + "_layout.py")


def default_layout(script: Path, figure: str | None = None) -> Path:
    """The layout of a figure script: <script dir>/panelist-layouts/<script name>.layout.json, or
    <script name>.<figure>.layout.json for a chosen figure of a script that draws several."""
    script = Path(script).resolve()
    name = f"{script.stem}.{figure}" if figure else script.stem
    return script.parent / FOLDER / f"{name}{SUFFIX}"


def layout_of(script: Path, figure: str | None = None) -> Path:
    """The layout `panelist edit <script>` opens: the default one of the script (or of its `figure`)
    when it exists, else the first layout in the script's panelist-layouts/ that draws it (fewest
    dots in its name first, then by name: the figure's main layout before its variants), else the
    default path (not written yet). Layouts of several figures and none chosen: FigureChoice."""
    from .scripts import FigureChoice, choice_message

    script, path = Path(script).resolve(), default_layout(script, figure)
    # The script's own layout, when it exists.
    if path.exists():
        return path
    # Else any layout in the folder that draws this script, and the figure asked for.
    found = {p: _source(p) for p in sorted(path.parent.glob("*" + SUFFIX))}
    drawing = [p for p, s in found.items() if s and s.file == script and figure in (None, s.figure)]
    figures = sorted({found[p].figure for p in drawing if found[p].figure})
    if len(figures) > 1:
        raise FigureChoice(choice_message(script, figures))
    return min(drawing, key=lambda p: (stem(p).count("."), stem(p))) if drawing else path


def starter(script: Path, figure: str | None = None) -> dict:
    """A first layout for a figure script (its `figure`, when it draws several): its page size and
    its targets as the script draws them, and nothing else, so applying it changes nothing but the
    layout engine. An adapter names its targets itself, a plain script's are named by panelist.
    """
    # Imported here: matplotlib and the script are needed only when a starter is made.
    from matplotlib.axes import Axes
    from matplotlib.legend import Legend
    from matplotlib.text import Text

    # Build the figure through the script, as `panelist edit` would.
    from .sources import build_figure, source_of
    from .units import inches_to_mm

    source = source_of(script, figure)
    fig, targets = build_figure(source)
    # Each target's type, from its artist; anything else cannot be bound, so it is refused here,
    # before any file.
    kinds = []
    for name, artist in targets.items():
        kind = (
            "Axes"
            if isinstance(artist, Axes)
            else (
                "Legend"
                if isinstance(artist, Legend)
                else "Text" if isinstance(artist, Text) else None
            )
        )
        # Anything else cannot be bound by a layout: refuse before any file is written.
        if kind is None:
            raise TypeError(
                f"target {name!r} is a {type(artist).__name__}: only Axes, Text and Legend can be bound"
            )
        kinds.append((name, kind))
    # The page is the figure's own size, to the pixel, and the script is named relative to where the
    # layout will be written.
    w, h = (inches_to_mm(v) for v in fig.get_size_inches())
    return {
        "panelist": 1,
        "source": source.entry(default_layout(script, figure)),
        "page": {"width_mm": w, "height_mm": h},
        "targets": {n: {"type": k} for n, k in kinds},
    }


def _source(path: Path):
    """The figure a layout file draws (sources.Source); None when the file is not a layout with a
    source."""
    from .sources import layout_source

    # A file that cannot be read or does not hold such a layout counts as no layout of a figure.
    try:
        return layout_source(path, json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return None


def same_figure(path: Path) -> list[Path]:
    """Every layout in `path`'s folder that draws the same figure (the same source), `path`
    included, the main layout first (fewest dots in its name), then by name."""
    path = Path(path).resolve()
    own = _source(path)
    # A layout that names no figure has no siblings.
    if own is None:
        return [path]
    found = {p.resolve() for p in path.parent.glob("*" + SUFFIX) if _source(p) == own} | {path}
    return sorted(found, key=lambda p: (stem(p).count("."), stem(p)))


def new_layout(path: Path, name: str, text: str) -> Path:
    """Write `text` (the open layout, as it is now) as a new layout of the same figure, named
    `<figure>.<name>`; never overwrites. Returns its path."""
    # One word only, so the file and module names stay plain.
    if not NAME.match(name):
        raise ValueError(f"a layout name is one word of letters, digits, '_' or '-', got {name!r}")
    # The figure's name is the part of the current layout's name before the first dot; a chosen
    # figure of a script that draws several has its own name after that dot.
    first, *rest = stem(Path(path)).split(".")
    figure = json.loads(text).get("source", {}).get("figure")
    base = f"{first}.{figure}" if figure and rest[:1] == [figure] else first
    out = Path(path).resolve().with_name(f"{base}.{name}{SUFFIX}")
    # Never overwrite another layout.
    if out.exists():
        raise ValueError(f"{out.name} already exists")
    out.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(out, text)
    return out
