"""Plain figure scripts: run one as `python fig.py` would, and give back the figures it draws.

The script runs in its own folder, with that folder first on the import path, as `__main__`, with no
arguments and with no figure open: what Python gives it. A process runs plotting code once (the
export and a reopened editor start another), so nothing an earlier run changed is left.
No figure is written to a file or shown: `savefig` and `show` only note the figure (a save into
memory is made, since the script goes on with it). Anything else the script does (reading data,
writing a table) happens as usual.
"""

from __future__ import annotations

import ast
import contextlib
import io
import os
import re
import runpy
from collections import OrderedDict
from pathlib import Path

from .adapters import held_swaps, run_held


class FigureChoice(ValueError):
    """The script draws no figure, several with none chosen, or not the one asked for. The message
    lists the names there are, one per line."""


def defines_build(path: Path) -> bool:
    """Does this file define build() at its top level (an adapter), read without running it?"""
    # Top-level statements, also those inside an `if` or a `try` there.
    todo = list(ast.parse(path.read_bytes(), filename=str(path)).body)
    while todo:
        node = todo.pop()
        # `def build`, `build = ...`, or `from figures import build`.
        if isinstance(node, ast.FunctionDef):
            names = [node.name]
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.ImportFrom):
            names = [n.asname or n.name for n in node.names]
        else:
            names = []
        if "build" in names:
            return True
        if isinstance(node, (ast.If, ast.Try, ast.With)):
            handlers = [s for h in getattr(node, "handlers", []) for s in h.body]
            todo += [*node.body, *getattr(node, "orelse", []), *handlers]
    return False


def script_figure(path: Path, figure: str | None = None):
    """The figure a plain script draws; of several, the one named `figure` (FigureChoice when the
    name is missing or not among them)."""
    drawn = script_figures(path)
    # One figure needs no name; a name always has to fit.
    if figure is None and len(drawn) == 1:
        return next(iter(drawn.values()))
    if figure in drawn:
        return drawn[figure]
    if not drawn:
        raise FigureChoice(f"{path.name} draws no figure (and defines no build())")
    raise FigureChoice(choice_message(path, list(drawn), figure))


def choice_message(path: Path, names: list[str], asked: str | None = None) -> str:
    """What to do when a script draws several figures, with their names one per line."""
    # The VS Code extension reads the names from the indented lines and offers them.
    head = f"{path.name} draws no figure {asked!r}" if asked else f"{path.name} draws several"
    return f"{head}; choose one with --figure:\n" + "\n".join(f"  {n}" for n in names)


def script_figures(path: Path) -> dict:
    """Run the script and return its figures by name, in the order they were finished. A figure is
    named after the file it is saved to (fig2.pdf: "fig2"), else after its label
    (plt.figure("maps")), else by its pyplot number ("figure1")."""
    import matplotlib.pyplot as plt

    path = path.resolve()
    notes = _Notes()
    # Loaded before the run, which cannot change it: drawing without a window.
    plt.switch_backend("Agg")
    with _as_main(path), run_held(notes.swaps()):
        try:
            runpy.run_path(str(path), run_name="__main__")
        except SystemExit as end:
            # `sys.exit(main())` ends many scripts: only a failure is one.
            if end.code not in (None, 0):
                raise RuntimeError(f"{path.name} ended with exit code {end.code}") from end
        # What the script left open counts too.
        for number in plt.get_fignums():
            notes.finished(plt.figure(number))
    return notes.by_name()


@contextlib.contextmanager
def _as_main(path: Path):
    """The working folder, import path and arguments Python gives a script it runs; the process's
    own come back afterwards."""
    import sys

    before = Path.cwd(), sys.path[:], sys.argv
    os.chdir(path.parent)
    sys.path[:], sys.argv = [str(path.parent), *sys.path], [str(path)]
    try:
        yield
    finally:
        os.chdir(before[0])
        sys.path[:], sys.argv = before[1:]


class _Notes:
    """The figures a running script saves, closes, shows or leaves open."""

    def __init__(self):
        """Nothing drawn yet."""
        self.figures: list = []  # each figure once, in the order they were finished
        self.saves: list[tuple] = []  # (figure, file name's stem, what it held when it was saved)

    def swaps(self) -> list:
        """The stand-ins for the run (adapters.run_held). pyplot starts without figures and gets its
        own back afterwards, so the script never draws on a figure that is open here."""
        import matplotlib
        import matplotlib.pyplot as plt
        from matplotlib._pylab_helpers import Gcf
        from matplotlib.figure import Figure

        close, save = plt.close, Figure.savefig

        def closing(fig=None):
            """Stand-in for plt.close: note what it closes. pyplot forgets it, as it should: the
            next plt.plot starts a new figure."""
            before = list(Gcf.figs.values())
            close(fig)
            for manager in before:
                if manager not in Gcf.figs.values():
                    self.finished(manager.canvas.figure)

        def show(*args, block=None, **kwargs):
            """Stand-in for plt.show: the windows are closed when it returns, unless it does not
            wait for them."""
            if block is not False:
                closing("all")

        def savefig(fig, fname=None, *args, **kwargs):
            """Stand-in for Figure.savefig: note the figure and the file's name, write no file."""
            self.finished(fig)
            if isinstance(fname, (io.BytesIO, io.StringIO)):
                save(fig, fname, *args, **kwargs)
            stem = Path(fname).stem if isinstance(fname, (str, os.PathLike)) else ""
            self.saves.append((fig, stem, set(fig.findobj())))

        def nothing(*args, **kwargs):
            """Stand-in for what needs a window: Figure.show, and choosing a backend."""

        return [
            *held_swaps(savefig),
            (plt, "show", show),
            (plt, "close", closing),
            (Figure, "show", nothing),
            (matplotlib, "use", nothing),
            (plt, "switch_backend", nothing),
            (Gcf, "figs", OrderedDict()),
        ]

    def finished(self, fig) -> None:
        """Note a figure once, unless it is empty (plt.savefig after plt.show saves such a one)."""
        # Every figure holds its background patch.
        if len(fig.get_children()) > 1 and not any(fig is f for f in self.figures):
            self.figures.append(fig)

    def by_name(self) -> dict:
        """The figures by name; a second figure of the same name gets _2, a third _3."""
        named: dict = {}
        for fig in self.figures:
            # What the script's compiled module noted on the figure (targets(fig) looks at its plots)
            # may come from another version of panelist: this one starts from the script's figure.
            for note in [k for k in vars(fig) if k.startswith("_panelist")]:
                delattr(fig, note)
            # A figure that is changed and saved again under another name is the one it was last.
            held = set(fig.findobj())
            saves = [(stem, then) for f, stem, then in self.saves if f is fig and stem]
            stems = [stem for stem, then in saves if then == held] or [s for s, _ in saves[-1:]]
            # A figure made without pyplot has no number.
            number = getattr(fig, "number", "")
            name = _word(next(iter(stems), "") or str(fig.get_label())) or f"figure{number}"
            again = sum(n == name or re.fullmatch(rf"{name}_\d+", n) is not None for n in named)
            named[f"{name}_{again + 1}" if again else name] = fig
        return named


def _word(text: str) -> str:
    """A file or label as one plain word, as layout files are named: other characters become _."""
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_")
