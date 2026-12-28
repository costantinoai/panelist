"""Logging for panelist's own tools: the command line, the editor backend and the editor window.

Every module logs through `logging.getLogger(__name__)`, so all of it hangs under the one logger
"panelist". `setup` is called once per process, by the command line. Log lines go to stderr, never
stdout: stdout belongs to a command's own output, and for `panelist serve` it is the protocol the
editor reads.

What a user is told as the result of a command (`wrote fig_layout.py`, a list of problems) is
printed, not logged. Logging is for following what panelist does: which figure is being built, how
long a request took, a traceback.

The compiled layout module and its runtime never log: a published figure needs matplotlib only, and
reports through `warnings`.
"""

from __future__ import annotations

import logging
import os
import sys

ROOT = "panelist"  # the logger every panelist module's logger hangs under
LEVEL_ENV = "PANELIST_LOG"  # a level name (DEBUG, INFO, ...) in the environment; processes panelist starts inherit it
FORMAT = "panelist %(levelname)s %(name)s: %(message)s"
LEVELS = (logging.WARNING, logging.INFO, logging.DEBUG)  # no -v, -v, -vv
FONTS = "matplotlib.font_manager"  # matplotlib's logger for fonts it looks up (not panelist's)


def level_for(verbosity: int) -> int:
    """The log level for a number of `-v` flags; with none, the level named in the environment, else
    warnings."""
    # An explicit -v on the command line wins over the environment.
    if verbosity > 0:
        return LEVELS[min(verbosity, len(LEVELS) - 1)]
    # Else a level name from the environment, when it is one logging knows.
    named = logging.getLevelName(os.environ.get(LEVEL_ENV, "").upper())
    return named if isinstance(named, int) else logging.WARNING


def level_name() -> str:
    """The name of the level panelist logs at now: what a process panelist starts is given in its
    environment."""
    return logging.getLevelName(logging.getLogger(ROOT).getEffectiveLevel())


class _Stderr(logging.StreamHandler):
    """Writes to whatever `sys.stderr` is at the moment of each line. A plain StreamHandler keeps
    the stream it was made with, which goes stale when stderr is redirected later (the backend does
    that, and so do test runners).
    """

    def __init__(self):
        """Set up as a plain handler, without a stored stream."""
        # Only the base handler's set-up: StreamHandler's own would store a stream, and here it is
        # looked up.
        logging.Handler.__init__(self)

    @property
    def stream(self):
        """The stream StreamHandler writes to: looked up anew for every line."""
        return sys.stderr


class _Once(logging.Filter):
    """Lets a warning through the first time it is said and drops its repeats. matplotlib warns
    "findfont: Font family 'Arial' not found." for every text of every draw that names a font this
    machine lacks (a preset names several; the first one found is used): hundreds of equal lines
    per draw, each formatted and written while the editor waits for its picture."""

    def __init__(self):
        """Start with nothing said."""
        super().__init__()
        self.said = set()

    def filter(self, record: logging.LogRecord) -> bool:
        """True for a line not said before, and for everything below a warning (debug lines are
        asked for, and there is no end of different ones to remember)."""
        if record.levelno < logging.WARNING:
            return True
        line = record.getMessage()
        new = line not in self.said
        self.said.add(line)
        return new


def setup(verbosity: int = 0) -> None:
    """Send panelist's log lines to stderr at the level asked for, and matplotlib's font warnings
    once each. Safe to call again: it only changes the level."""
    logger = logging.getLogger(ROOT)
    logger.setLevel(level_for(verbosity))
    # matplotlib's own logger for fonts: one filter, however often this is called.
    fonts = logging.getLogger(FONTS)
    if not any(isinstance(f, _Once) for f in fonts.filters):
        fonts.addFilter(_Once())
    # One handler only, however often this is called (tests call the command line many times in one
    # process).
    if not logger.handlers:
        handler = _Stderr()
        handler.setFormatter(logging.Formatter(FORMAT))
        logger.addHandler(handler)
        # panelist's lines are printed here once; they do not also go to a handler the host
        # application set up.
        logger.propagate = False
