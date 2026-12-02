"""Export a figure with its layout: a fresh run of the plotting code, the layout applied by the same
generated module the published figure runs, saved with its fonts embedded. The editor's Export and
`panelist apply` both use it.

Fonts are kept as text: TrueType in PDF and PostScript (fonttype 42, as journals such as Nature ask)
and real text in SVG, so a journal can still edit them. Nothing is written over an existing file
unless asked, and only files with an image format's suffix are ever written (never a script).
"""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

import matplotlib

from .adapters import load_adapter
from .apply import load_module
from .compiler import compile_document
from .layouts import FOLDER, stem

log = logging.getLogger(__name__)

FORMATS = ("pdf", "png", "svg", "tiff")
DPI_RANGE = (
    50,
    2400,
)  # what export accepts (the canvas's EXPORT_DPI in protocol.ts; a test keeps them equal)
EMBEDDED_FONTS = {"pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none"}


def export_path(layout: Path, fmt: str) -> Path:
    """Where the editor exports by default: beside the figure's script for a layout in its
    panelist-layouts/ folder (fig.layout.json -> fig.pdf, fig.compact.layout.json ->
    fig_compact.pdf), else beside the layout.
    """
    layout = Path(layout)
    home = layout.parent.parent if layout.parent.name == FOLDER else layout.parent
    return home / f"{stem(layout).replace('.', '_')}.{fmt}"


def save(fig, out: Path, fmt: str, dpi: float) -> None:
    """Save `fig` as `fmt` at `dpi` with its fonts embedded as text (TIFF: LZW-compressed)."""
    # LZW keeps TIFF files small without losing anything; the other formats need no extra options.
    extra = {"pil_kwargs": {"compression": "tiff_lzw"}} if fmt == "tiff" else {}
    with matplotlib.rc_context(EMBEDDED_FONTS):
        fig.savefig(out, format=fmt, dpi=dpi, **extra)


def export(
    layout: Path,
    doc: dict,
    fmt: str = "pdf",
    dpi: float = 300,
    out: Path | None = None,
    overwrite: bool = False,
) -> dict:
    """Build the figure from the layout's adapter, apply `doc` and save it. Returns {"path",
    "bytes"}, or {"path", "exists": True} without writing when the file exists and `overwrite` is
    false."""
    # Refuse an unknown format and a resolution outside what the editor offers.
    if fmt not in FORMATS:
        raise ValueError(f"export: format must be one of {FORMATS}, got {fmt!r}")
    if not (isinstance(dpi, (int, float)) and DPI_RANGE[0] <= dpi <= DPI_RANGE[1]):
        raise ValueError(f"export: dpi must be from {DPI_RANGE[0]} to {DPI_RANGE[1]}, got {dpi!r}")
    # The destination must carry the format's suffix (.tif is accepted for TIFF), so an export can
    # never land on a script or another non-image file.
    out = Path(out) if out is not None else export_path(layout, fmt)
    if out.suffix.lower().lstrip(".") not in (fmt, "tif" if fmt == "tiff" else fmt):
        raise ValueError(f"export: {out.name} does not end in .{fmt}")
    # A file already there is replaced only when the user said so: report it instead.
    if out.exists() and not overwrite:
        return {"path": str(out), "exists": True}
    # Without an adapter there is no way to build the figure.
    if "source" not in doc:
        raise ValueError("the layout has no 'source.adapter': export needs it to build the figure")
    import matplotlib.pyplot as plt

    # A fresh figure from the adapter, laid out by the same generated module the published figure
    # imports, rendered to a hidden file beside the destination and only then moved into place.
    fig, targets = load_adapter(Path(layout).parent / doc["source"]["adapter"]).build()
    tmp = out.with_name(f".{out.name}.{os.getpid()}.tmp")
    try:
        # Lay the figure out, then render it to the staged file.
        load_module(compile_document(doc, layout=layout)).apply_layout(fig, targets)
        out.parent.mkdir(parents=True, exist_ok=True)
        save(fig, tmp, fmt, dpi)
        log.info("rendered %s at %g dpi for %s", fmt, dpi, out)
        # Replacing was asked for: swap the staged file in. Otherwise publish it only if the name is
        # still free.
        if overwrite:
            os.replace(tmp, out)
        elif not _publish_new(
            tmp, out
        ):  # a file appeared there while the figure was built: never replaced
            log.warning(
                "%s appeared while the figure was built: left as it is, nothing written", out
            )
            return {"path": str(out), "exists": True}
    finally:
        # Whatever happened, no staged file is left behind and the figure is closed.
        tmp.unlink(missing_ok=True)
        plt.close(fig)
    return {"path": str(out), "bytes": out.stat().st_size}


def _publish_new(tmp: Path, out: Path) -> bool:
    """Put `tmp` at `out` only if nothing is there, in one step (a hard link fails when `out`
    exists); False when something is. Where hard links are not supported, an exclusive create does
    the same."""
    # os.link refuses to replace an existing file, which makes the check and the write one step.
    try:
        # The staged file now also has the final name; it is removed from its staged name
        # afterwards.
        os.link(tmp, out)
        return True
    # Something is already at `out`: leave it alone.
    except FileExistsError:
        return False
    # No hard links here (some network or FAT file systems): an exclusive create gives the same
    # guarantee.
    except OSError:
        try:
            with open(out, "xb") as dst, open(tmp, "rb") as src:
                shutil.copyfileobj(src, dst)
            return True
        except FileExistsError:
            return False
