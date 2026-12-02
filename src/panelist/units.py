"""Physical units shared by compilation, inventory and editor rendering."""

MM_PER_INCH = 25.4
PT_PER_MM = 72 / MM_PER_INCH  # typographic points (1/72 inch) in one millimetre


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
