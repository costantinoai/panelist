"""File writes that never leave a half-written file behind."""

from __future__ import annotations

import os
from pathlib import Path


def write_atomic(path: str | Path, text: str) -> None:
    """Write `text` to a temporary file next to `path`, then rename it over `path` (atomic on
    POSIX)."""
    path = Path(path)
    # A hidden name in the same folder (so the rename stays on one file system), with the process id
    # so two processes writing the same file do not share a temporary file.
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
