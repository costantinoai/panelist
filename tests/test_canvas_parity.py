"""The value lists the canvas offers are the ones validation accepts: written in TypeScript and
Python, kept equal here (a choice the canvas offers that the layout refuses, or the reverse, would
be a silent bug)."""

import re
from pathlib import Path

from panelist import document

CANVAS = Path(__file__).resolve().parents[1] / "editor/canvas"


def _ts(file: str, name: str) -> str:
    """The text of `export const NAME ... = <value>;` in a canvas file."""
    src = (CANVAS / file).read_text(encoding="utf-8")  # not the system's own encoding (Windows)
    m = re.search(rf"export const {name}\b[^=]*=\s*(.*?);\s*(//.*)?$", src, re.S | re.M)
    assert m, f"{name} not found in {file}"
    return m.group(1)


def _strings(text: str) -> list[str]:
    return re.findall(r'"([^"]*)"', text)


def test_role_names():
    assert _strings(_ts("textstyles.ts", "ROLES"))[0::2] == list(document.ROLES)


def test_series_line_styles_and_markers():
    assert _strings(_ts("series.ts", "LINE_STYLES"))[0::2] == list(document.LINESTYLES)
    assert _strings(_ts("series.ts", "MARKERS"))[0::2] == list(document.MARKERS)


def test_legend_corners():
    assert _strings(_ts("legend.ts", "LEGEND_LOCS")) == list(document.LEGEND_LOCS)


def test_axis_scales_and_tick_sides():
    assert _strings(_ts("crop.ts", "SCALES")) == list(document.AXIS_SCALES)
    sides = _ts("ticks.ts", "TICK_SIDES")
    for axis, want in document.TICK_SIDES.items():
        assert _strings(re.search(rf"{axis}: \[([^\]]*)\]", sides).group(1)) == list(want)


def test_tick_number_formats():
    src = (CANVAS / "ticks.ts").read_text()
    offered = _strings(re.search(r"export type Format = (.*?);", src).group(1))
    assert offered == [
        "script",
        "decimals",
        *document.TICK_FORMATS,
    ]  # plus the script's own and decimals alone
