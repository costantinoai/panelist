"""Physical units shared by compilation, inventory and editor rendering."""

import math

MM_PER_INCH = 25.4
PT_PER_MM = 72 / MM_PER_INCH  # typographic points (1/72 inch) in one millimetre


def mm_to_inches(mm: float) -> float:
    """A page length in inches, as matplotlib gets it. matplotlib cuts a page to whole pixels
    (`int(inches * dpi)`), so rounding noise just below a whole pixel costs one: 121.92 mm must give
    exactly 4.8 in."""
    # A length that is a plain number of inches is that number; any other keeps every digit.
    exact = float(mm) / MM_PER_INCH
    plain = round(exact, 10)
    return plain if math.isclose(plain * MM_PER_INCH, mm, rel_tol=1e-15) else exact


def inches_to_mm(inches: float) -> float:
    """The shortest number of millimetres that `mm_to_inches` turns back into exactly `inches`, so a
    layout can hold a script's figure size without changing its pixels."""
    # Try the length with more and more decimals: 4.8 in is 121.92 mm.
    mm = float(inches) * MM_PER_INCH
    for decimals in range(1, 17):
        if mm_to_inches(round(mm, decimals)) == inches:
            return round(mm, decimals)
    # A few sizes have no exact counterpart in millimetres: the next number up loses no pixel.
    return math.nextafter(mm, math.inf)


def rect_mm_to_fraction(rect_mm, page_w: float, page_h: float) -> tuple[float, float, float, float]:
    """Top-left page mm (x, y, w, h) -> matplotlib figure fraction (left, bottom, width, height)."""
    x, y, w, h = rect_mm
    # matplotlib measures from the bottom edge, the layout from the top: the bottom is 1 minus the
    # rect's lower edge.
    return (x / page_w, 1 - (y + h) / page_h, w / page_w, h / page_h)


def rect_fraction_to_mm(bounds, page_w: float, page_h: float) -> list[float]:
    """Matplotlib figure fraction (left, bottom, width, height) -> top-left page mm (x, y, w, h), to
    0.01 mm."""
    x, y, w, h = bounds
    return [round(float(v), 2) for v in (x * page_w, (1 - y - h) * page_h, w * page_w, h * page_h)]
