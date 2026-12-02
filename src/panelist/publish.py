"""Write compiled layout modules: one plan for `panelist compile` of a file or a folder, checked
before any write.

Guarantee 1 (scripts stay unchanged) holds here: a module is only ever written over an earlier
generated module of the same kind (a layout module over a layout module, the runtime over a
runtime), never over a plotting script, an adapter or any other file. Two layouts that would write
the same module are refused. Everything is compiled and every destination checked first; the files
are then staged beside their destinations and swapped in, and if a swap fails the ones already
swapped get their earlier content back, so a compile writes all its files or none.
"""

from __future__ import annotations

import keyword
import logging
import os
from pathlib import Path

from .compiler import LAYOUT_HEADER, RUNTIME_HEADER, compile_document, compile_runtime
from .document import load
from .layouts import module_path

log = logging.getLogger(__name__)

# The shared helpers module `compile` writes for a folder of layouts.
DEFAULT_RUNTIME = "panelist_runtime"


class CompileRefused(ValueError):
    """A compile that would overwrite something it must not, or write two layouts to one module."""


def runtime_name_problem(runtime: str) -> str | None:
    """Why `runtime` cannot name the shared runtime module (it must be importable as `from <runtime>
    import ...`)."""
    if not runtime.isidentifier() or keyword.iskeyword(runtime):
        return f"--runtime {runtime!r}: not a Python module name"
    return None


def _replaceable(path: Path, header: str) -> str | None:
    """Why `path` must not be written as a module with `header`, or None (absent, or an earlier
    module of that kind)."""
    # Only .py files, and only a missing file or a plain file whose first bytes are the generated
    # header; a symlink or a folder could point at something else, so it is refused.
    if path.suffix != ".py":
        return f"{path}: a module is written to a .py file"
    # Nothing there yet: free to write.
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_file():
        return f"{path} exists and is not a plain file"
    # Read only as much as the header, so a large unrelated file is not loaded.
    with open(path, encoding="utf-8", errors="replace") as fh:
        start = fh.read(len(header))
    # Anything else (a script, an adapter, a hand-written module) is never overwritten.
    if start != header:
        what = "a panelist runtime" if header == RUNTIME_HEADER else "a panelist layout module"
        return (
            f"{path} exists and is not {what}: panelist never writes over it; choose another output"
        )
    return None


def plan(layouts: list[Path], outputs: list[Path], runtime: str | None) -> list[tuple[Path, str]]:
    """Every file a compile writes, as (path, text): each layout's module, and the runtime once per
    folder when `runtime` is given. Raises CompileRefused (or LayoutDocumentError) before anything
    is written.
    """
    # A runtime name must be importable.
    if runtime is not None and (problem := runtime_name_problem(runtime)):
        raise CompileRefused(problem)
    seen: dict[Path, Path] = {}  # each resolved module path -> the layout that writes it
    files: list[tuple[Path, str]] = []
    # Each layout's module: refused if another layout already writes there, if it would carry the
    # runtime's name, or if the file there is not an earlier layout module.
    for layout, out in zip(layouts, outputs):
        key = out.resolve()
        # Two layouts, one module: refuse rather than let one overwrite the other.
        if key in seen:
            raise CompileRefused(
                f"{seen[key].name} and {layout.name} would both compile to {out}; rename one of them"
            )
        seen[key] = layout
        # The runtime cannot take the name of a layout module.
        if runtime is not None and runtime == out.stem:
            raise CompileRefused(
                f"--runtime {runtime!r}: the same name as the layout module {out.name}"
            )
        # The destination must be free or an earlier layout module.
        if problem := _replaceable(out, LAYOUT_HEADER):
            raise CompileRefused(problem)
        # Compile now: a layout that does not validate stops the whole compile before any write.
        files.append((out, compile_document(load(layout), layout.name, runtime, layout=layout)))
    # One runtime module per folder the modules go to, put at the front of the list (it is written
    # first).
    if runtime is not None:
        for home in sorted({out.parent.resolve() for out in outputs}):
            # Refuse a runtime that would land on one of the layout modules or on a file that is not
            # a runtime.
            path = home / f"{runtime}.py"
            if path.resolve() in seen:
                raise CompileRefused(f"--runtime {runtime!r}: {path.name} is also a layout module")
            if problem := _replaceable(path, RUNTIME_HEADER):
                raise CompileRefused(problem)
            files.insert(0, (path, compile_runtime()))
    return files


def plan_one(
    layout: Path, output: Path | None = None, runtime: str | None = None
) -> list[tuple[Path, str]]:
    """The files compiling one layout writes: its module at `output` (default: the module the
    layout's name maps to), self-contained unless a runtime is asked for or the shared runtime
    already lies beside the module. Raises like `plan`, before anything is written."""
    out = output or module_path(layout)
    # The figures of a folder that already share one runtime keep doing so: this one joins them.
    shared = (out.parent / f"{DEFAULT_RUNTIME}.py").exists()
    return plan([layout], [out], runtime or (DEFAULT_RUNTIME if shared else None))


def compile_layout(layout: Path) -> list[Path]:
    """Compile one saved layout to its module, as `panelist compile LAYOUT` does, and return the
    files written (the editor's Compile). All of them are written, or none."""
    # Plan first (every refusal is raised here), then swap the files in.
    files = plan_one(layout)
    write_all(files)
    return [path for path, _ in files]


def write_all(files: list[tuple[Path, str]]) -> None:
    """Write every (path, text), all or none: stage each beside its destination, then swap them in;
    when a swap fails, put back what the earlier swaps replaced and remove what they added."""
    # Stage every file first; a failure here leaves the destinations untouched and removes the
    # staged files.
    staged: list[tuple[Path, Path]] = []
    try:
        for path, text in files:
            # A hidden temporary file beside its destination, on the same file system.
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            # "\n" line ends on every system, so a layout compiles to the same bytes everywhere.
            tmp.write_text(text, encoding="utf-8", newline="\n")
            staged.append((tmp, path))
    # A staging write failed: remove the staged files and report the error; nothing was replaced.
    except OSError:
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
        raise
    # Swap the staged files in, remembering each destination's earlier text (None: there was no
    # file) to undo it.
    done: list[tuple[Path, str | None]] = []
    try:
        for tmp, path in staged:
            # Keep what was there, then swap the new file in.
            before = path.read_text(encoding="utf-8") if path.is_file() else None
            os.replace(tmp, path)
            done.append((path, before))
    # A swap failed: put every destination back as it was, and remove the staged files left.
    except OSError:
        log.warning(
            "writing failed after %d of %d files: putting the earlier files back",
            len(done),
            len(staged),
        )
        # Undo the swaps already made, newest first: remove new files, put old text back.
        for path, before in reversed(done):
            if before is None:
                path.unlink(missing_ok=True)
            else:
                path.write_text(before, encoding="utf-8", newline="\n")
        for tmp, _ in staged:
            tmp.unlink(missing_ok=True)
        raise
