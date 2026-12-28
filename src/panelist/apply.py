"""Preview a layout on a live figure through the same generated code the public figure runs."""

from __future__ import annotations

import functools
import types
from pathlib import Path

from .compiler import compile_document, module_parts
from .document import load


@functools.lru_cache(maxsize=8)
def _compiled(part: str, filename: str, line: int) -> types.CodeType:
    """Compile `part` of a module as the text that starts at `line` of `filename` (blank lines stand
    in for what is above it, so its line numbers are the whole module's). Kept for the parts seen
    last: the helpers are the same text in every layout module and most of it, so they are compiled
    once and each further layout costs only its own lines."""
    return compile("\n" * (line - 1) + part, filename, "exec")


def load_module(source: str, name: str = "panelist_layout") -> types.ModuleType:
    """Execute generated layout source as a fresh module (no file written)."""
    mod = types.ModuleType(name)
    # The module runs part by part in one namespace, each part compiled at its own line. Compiling
    # under a pseudo file name makes tracebacks from the generated code name the module.
    line = 1
    for part in module_parts(source):
        exec(_compiled(part, f"<{name}>", line), mod.__dict__)
        line += part.count("\n")
    return mod


def apply_document(doc_or_path, fig, targets):
    """Compile the document and apply the generated `apply_layout` to `fig` with `targets`."""
    # A path is loaded and validated, and its location is passed on (a preset is looked up beside
    # the layout); a document already in memory is compiled under a generic source name.
    if isinstance(doc_or_path, (str, Path)):
        path = Path(doc_or_path)
        doc, source_name = load(path), path.name
    else:
        doc, source_name = doc_or_path, "layout.json"
    # Compile and run the module in memory, then apply it exactly as the published figure would.
    mod = load_module(
        compile_document(
            doc, source_name, layout=path if isinstance(doc_or_path, (str, Path)) else None
        )
    )
    return mod.apply_layout(fig, targets)


@functools.lru_cache(maxsize=1)
def runtime() -> types.ModuleType:
    """The generated module's helpers (no layout): what the editor asks of a figure is answered by
    the same code that styles it, e.g. how many series colours a plot has (`_series_keys`)."""
    # The smallest valid document: an empty one-millimetre page with no targets, compiled once and
    # cached.
    return load_module(
        compile_document({"panelist": 1, "page": {"width_mm": 1, "height_mm": 1}, "targets": {}}),
        "panelist_runtime",
    )
