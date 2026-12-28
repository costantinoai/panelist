"""Adapters: small .py files that build a figure for the editor, outside the plotting script.

An adapter defines `build() -> (fig, targets)`, where `targets` maps layout names to artists.
It lets panelist edit a figure without changing the code that draws it.
"""

from __future__ import annotations

import contextlib
import importlib.util
from pathlib import Path

from .compiler import HELD


def load_adapter(path: str | Path):
    """Import an adapter file and check that it defines build()."""
    path = Path(path).resolve()
    # Import straight from the file, under a module name of its own, without putting the adapter's
    # folder on sys.path.
    spec = importlib.util.spec_from_file_location(f"panelist_adapter_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load adapter {path}")
    # Run the adapter's code; its own imports (the plotting script) happen now.
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # Without build() the editor has no way to get the figure.
    if not callable(getattr(mod, "build", None)):
        raise TypeError(f"{path}: an adapter must define build() -> (fig, targets)")
    return mod


# --- helpers for adapters (they run only in the editor, so they may import panelist; the published
# figure never does)
def capture(draw, intercept=()):
    """Run `draw()`, plotting code that saves or shows a figure, and return that figure without
    writing anything: Figure.savefig, pyplot's savefig, show and close are held for the run, and so
    is each (object, name) in `intercept` (a project's own save function, say), also where a module
    imported it by name. The first figure saved is returned, else the last figure open."""
    import matplotlib.pyplot as plt

    # Every figure the plotting code tried to save, in order.
    caught = []
    # Hold every save, show and close, run the plotting code, and put the originals back.
    with run_held(_capture_swaps(caught, intercept)):
        draw()
    # The first figure saved is the one the plotting code meant to publish; without a save, the
    # newest open one.
    if caught:
        return caught[0]
    # Nothing saved: the plotting code's newest open figure, if it left one.
    if plt.get_fignums():
        return plt.figure(plt.get_fignums()[-1])
    raise RuntimeError("capture: the plotting code made no figure")


def _capture_swaps(caught: list, intercept) -> list:
    """The swaps capture() makes, as (object, attribute, stand-in): each stand-in appends the figure
    it is given to `caught` and writes nothing; `intercept` lists a project's own save functions."""
    import sys

    import matplotlib.figure
    import matplotlib.pyplot as plt

    def keep(*args, **kwargs):
        """Stand-in for an intercepted save function: keep the first Figure among its arguments,
        save nothing."""
        fig = next(
            (x for x in (*args, *kwargs.values()) if isinstance(x, matplotlib.figure.Figure)), None
        )
        if fig is not None:
            caught.append(fig)

    def savefig(self, *args, **kwargs):
        """Stand-in for Figure.savefig: keep the figure, write no file."""
        caught.append(self)

    # show and close do nothing, so the figure stays open and can be returned.
    swaps = [
        *held_swaps(savefig),
        (plt, "show", lambda *a, **k: None),
        (plt, "close", lambda *a, **k: None),
    ]
    # A project's own save function is held both where it is defined and wherever it was imported by
    # name.
    for obj, name in intercept:
        original = getattr(obj, name)
        swaps.append((obj, name, keep))
        for m in list(
            sys.modules.values()
        ):  # `from panels import save` elsewhere gets the hold too
            if m is not obj and getattr(m, "__dict__", {}).get(name) is original:
                swaps.append((m, name, keep))
    return swaps


def held_swaps(savefig) -> list:
    """The swaps every held run makes, as (object, attribute, stand-in): both ways of saving go to
    `savefig(figure, file, ...)`, and a layout the script has adopted is not applied (HELD, asked by
    the compiled module), so panelist starts from the script's own figure, also when the script has
    changed since that layout was compiled."""
    import matplotlib.figure
    import matplotlib.pyplot as plt

    return [
        (matplotlib.figure.Figure, "savefig", savefig),
        (plt, "savefig", lambda *a, **k: savefig(plt.gcf(), *a, **k)),
        (matplotlib.figure.Figure, HELD, True),
    ]


@contextlib.contextmanager
def run_held(swaps: list):
    """Make every swap while the block runs, and put every original back, also when it raises."""
    # The originals, read from the object's own __dict__ where the attribute lives there, so that
    # restoring puts back exactly what was set; an attribute that was not there goes again.
    absent = object()
    saved = [(obj, name, vars(obj).get(name, getattr(obj, name, absent))) for obj, name, _ in swaps]
    try:
        for obj, name, new in swaps:
            setattr(obj, name, new)
        yield
    finally:
        for obj, name, old in reversed(saved):
            if old is absent:
                delattr(obj, name)
            else:
                setattr(obj, name, old)


def letter_by_size(size: float):
    """Panel letters are one-character texts at this size (pt)."""
    return lambda t: (
        t.get_text().strip()
        if len(t.get_text().strip()) == 1 and t.get_fontsize() == size
        else None
    )


def letter_by_gid(prefix: str = "letter:"):
    """Panel letters carry the gid "<prefix><panel>" (hidden ones too, so every panel keeps its
    letter)."""
    return lambda t: t.get_gid()[len(prefix) :] if str(t.get_gid()).startswith(prefix) else None


def head_by_size(sizes, above: float | None = None):
    """Headings go to the "head" group: texts at one of these sizes (pt), and with `above`, only
    when their centre lies above that figure fraction."""
    sizes = set(sizes)
    return lambda t, xy: t.get_fontsize() in sizes and (above is None or xy[1] > above)


def _slug(s: str) -> str:
    """A short name part made from a text's content: lower case, runs of other characters turned
    into one "_", at most 24 characters, "text" when nothing is left."""
    import re

    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:24] or "text"


def _bold_letter(t):
    """A one-character bold text's letter, else None: the panel-letter rule when no text carries a
    letter gid."""
    return (
        t.get_text().strip()
        if len(t.get_text().strip()) == 1 and t.get_fontweight() in ("bold", 700)
        else None
    )


def _panel_of(letters: dict, xy) -> str:
    """The panel letter for a point in figure fractions. Of the letters above the point and not to
    its right (0.01 tolerance), keep the nearest row (letters within 0.02 of the lowest of them) and
    in that row the letter furthest right, the one nearest to the point's left. "head" when no
    letter is above."""
    above = {k: p for k, p in letters.items() if p[1] >= xy[1] - 0.01 and p[0] <= xy[0] + 0.01}
    # No letter above or to the left: the text heads the figure.
    if not above:
        return "head"
    # The lowest of those letters is the nearest row above the point.
    row = min(p[1] for p in above.values())
    return max((p[0], k) for k, p in above.items() if p[1] - row < 0.02)[1]


def targets_by_letter(fig, letter=None, head=None) -> dict:
    """Layout names for every Axes, figure text and figure legend, by panel: each belongs to the
    panel whose letter is in the nearest letter row above it, nearest to its left ("<letter>.ax00",
    "<letter>.t_<text>"; the letter itself "<letter>.t_<letter>"); what has no letter above, or what
    `head(text, centre)` claims, is "head"; legends are "legend0", ... Names follow creation order
    within a panel, so they stay as long as the plotting code does. `letter(text)` gives a text's
    panel letter or None (default: letter_by_gid(), else one-character bold texts).
    """
    import numpy as np

    # Draw once so every artist's window extent is known, then work in figure fractions (0 at the
    # bottom).
    fig.canvas.draw()
    inv = fig.transFigure.inverted()
    centre = lambda a: inv.transform(a.get_window_extent().get_points().mean(0))  # noqa: E731
    texts = [t for t in fig.texts if t.get_text().strip()]
    # Without a rule, use gids when any text carries a letter gid, else one-character bold texts.
    if letter is None:
        by_gid = letter_by_gid()
        letter = by_gid if any(by_gid(t) for t in texts) else _bold_letter
    # Each letter text and its letter, and where each letter sits, in figure fractions.
    letter_of = {id(t): letter(t) for t in texts if letter(t)}
    letters = {
        letter_of[id(t)]: np.asarray(t.get_position(), float) for t in texts if id(t) in letter_of
    }
    # Number the Axes of each panel in creation order: a.ax00, a.ax01, ...
    targets, count = {}, {}
    for ax in fig.axes:
        # The panel holding the Axes' centre, and the Axes' number within that panel.
        p = _panel_of(letters, centre(ax))
        k = count[p, "ax"] = count.get((p, "ax"), -1) + 1
        targets[f"{p}.ax{k:02d}"] = ax
    # A letter is named after its own panel; another text after its panel (or "head") and its
    # content, with _1, _2, ... added when two texts would get the same name.
    for t in texts:
        if id(t) in letter_of:
            # A letter text: named after its own panel.
            p = letter_of[id(t)]
            name = f"{p}.t_{p}"
        else:
            # Any other text: a heading if `head` claims it, else by the panel it lies in.
            xy = centre(t)
            p = "head" if head is not None and head(t, xy) else _panel_of(letters, xy)
            name = f"{p}.t_{_slug(t.get_text())}"
        # A second text with the same name gets _1, a third _2, and so on.
        n = count[name] = count.get(name, -1) + 1
        targets[name if n == 0 else f"{name}_{n}"] = t
    # Figure legends are numbered in creation order.
    for i, lg in enumerate(fig.legends):
        targets[f"legend{i}"] = lg
    return targets
