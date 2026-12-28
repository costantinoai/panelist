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


def default_layout(script: Path) -> Path:
    """The layout of a figure script: <script dir>/panelist-layouts/<script name>.layout.json."""
    script = Path(script).resolve()
    return script.parent / FOLDER / f"{script.stem}{SUFFIX}"


def layout_of(script: Path) -> Path:
    """The layout `panelist edit <script>` opens: <name>.layout.json in the script's
    panelist-layouts/ when it exists, else the first layout there that draws this script (fewest
    dots in its name first, then by name: the figure's main layout before its variants), else the
    default path (not written yet)."""
    script, path = Path(script).resolve(), default_layout(script)
    # The script's own layout, when it exists.
    if path.exists():
        return path
    # Else any layout in the folder whose adapter is this script.
    drawing = [p for p in sorted(path.parent.glob("*" + SUFFIX)) if _source(p) == script]
    return min(drawing, key=lambda p: (stem(p).count("."), stem(p))) if drawing else path


def starter(script: Path) -> dict:
    """A first layout for a figure script (an adapter: `build() -> (fig, targets)`): its page size
    and its targets as the script draws them, and nothing else, so applying it changes nothing but
    the layout engine.
    """
    # Imported here: matplotlib and the adapter are needed only when a starter is made.
    import os

    from matplotlib.axes import Axes
    from matplotlib.legend import Legend
    from matplotlib.text import Text

    # Build the figure through the script, as `panelist edit` would.
    from .adapters import load_adapter
    from .units import inches_to_mm

    script = Path(script).resolve()
    fig, targets = load_adapter(script).build()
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
    # The page is the figure's own size, to the pixel, and the adapter is named relative to where the
    # layout will be written.
    w, h = (inches_to_mm(v) for v in fig.get_size_inches())
    rel = os.path.relpath(script, default_layout(script).parent)
    return {
        "panelist": 1,
        "source": {"adapter": Path(rel).as_posix()},
        "page": {"width_mm": w, "height_mm": h},
        "targets": {n: {"type": k} for n, k in kinds},
    }


def _source(path: Path) -> Path | None:
    """The figure a layout file draws: its adapter, resolved; None when the file is not a layout
    with a source."""
    # A file that cannot be read or is not a JSON object with a source counts as no layout of a
    # figure.
    try:
        src = json.loads(path.read_text(encoding="utf-8")).get("source", {}).get("adapter")
    except (OSError, ValueError, AttributeError):
        return None
    # The adapter path is stored relative to the layout file.
    return (path.parent / src).resolve() if isinstance(src, str) else None


def same_figure(path: Path) -> list[Path]:
    """Every layout in `path`'s folder that draws the same figure (the same adapter), `path`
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
    # The figure's name is the part of the current layout's name before the first dot.
    out = Path(path).resolve().with_name(f"{stem(Path(path)).split('.')[0]}.{name}{SUFFIX}")
    # Never overwrite another layout.
    if out.exists():
        raise ValueError(f"{out.name} already exists")
    json.loads(text)  # only a layout's text is written
    out.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(out, text)
    return out
