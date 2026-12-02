"""Preflight: check a laid-out figure against a journal preset before submission. Reports, never
changes anything.

Measured on the live figure (the layout applied by its generated module, as the editor shows it):
the page width against the journal's widths, its height against the page depth, every drawn text
against the preset's `rules` (smallest and largest size; panel letters may have their own cap),
fonts asked for but not installed, and what sticks out of the page. Each issue names what to select
when a target or a layout-owned text carries it.
"""

from __future__ import annotations

import matplotlib.axes
import matplotlib.legend
import matplotlib.text
from matplotlib import font_manager

from .document import OWNED_GID
from .units import MM_PER_INCH

PAGE_TOL_MM = 0.5  # a page this close to a journal width counts as that width
OUT_TOL_MM = (
    0.25  # content poking out of the page by less than this is ignored (antialiasing, rounding)
)
GENERIC = {"serif", "sans-serif", "sans serif", "monospace", "cursive", "fantasy"}


def _axes_of(ax) -> list:
    """A plot's axis objects: x and y, and z for a 3D plot."""
    return [a for a in (ax.xaxis, ax.yaxis, getattr(ax, "zaxis", None)) if a is not None]


def _hidden_tick_labels(fig) -> set[int]:
    """Tick labels matplotlib keeps but does not draw: their tick lies outside the axis's view."""
    out = set()
    # Every axis of every plot, its view's range sorted low to high.
    for ax in fig.findobj(matplotlib.axes.Axes):
        for axis in _axes_of(ax):
            lo, hi = sorted(axis.get_view_interval())
            # A tick whose location lies outside the view (with a tiny tolerance for round-off) is
            # not drawn: both its labels go.
            for ticks, locs in (
                (axis.get_major_ticks(), axis.get_majorticklocs()),
                (axis.get_minor_ticks(), axis.get_minorticklocs()),
            ):
                for tick, loc in zip(ticks, locs):
                    if not lo - 1e-9 * (abs(hi) + 1) <= loc <= hi + 1e-9 * (abs(hi) + 1):
                        out.update({id(tick.label1), id(tick.label2)})
            for tick in axis.get_major_ticks()[
                len(axis.get_majorticklocs()) :
            ]:  # spare ticks beyond the locations
                out.update({id(tick.label1), id(tick.label2)})
    return out


def _drawn(artist) -> bool:
    """Visible itself and inside visible parents (a hidden plot hides its texts)."""
    parent = getattr(artist, "axes", None)  # an Axes' own .axes is itself
    return artist.get_visible() and (parent is None or parent is artist or parent.get_visible())


def _axis_off_texts(fig) -> set[int]:
    """Texts of an axis matplotlib does not draw: the plot is drawn without axes (set_axis_off), or
    that axis is hidden."""
    out = set()
    # An axis that is drawn keeps its texts; on a hidden one, every tick label, its label and its
    # offset text go.
    for ax in fig.findobj(matplotlib.axes.Axes):
        for axis in _axes_of(ax):
            if ax.axison and axis.get_visible():
                continue
            for tick in [*axis.get_major_ticks(), *axis.get_minor_ticks()]:
                out.update({id(tick.label1), id(tick.label2)})
            out.update({id(axis.label), id(axis.get_offset_text())})
    return out


def drawn_texts(fig) -> list[matplotlib.text.Text]:
    """Every text the figure draws: visible, not empty, and (tick labels) inside their axis's view,
    of an axis drawn."""
    # Each text once, skipping the tick labels and axis texts matplotlib does not draw, empty texts
    # and texts on hidden plots.
    hidden = _hidden_tick_labels(fig) | _axis_off_texts(fig)
    seen, out = set(), []
    for t in fig.findobj(matplotlib.text.Text):
        if id(t) in seen or id(t) in hidden or not t.get_text().strip() or not _drawn(t):
            continue
        seen.add(id(t))
        out.append(t)
    return out


def _axis_texts(fig) -> dict[int, matplotlib.axes.Axes]:
    """The plot each tick label, axis label and offset text belongs to (tick labels carry no .axes
    of their own)."""
    out = {}
    # Both labels of every tick, the axis label and the offset text belong to the plot of their
    # axis.
    for ax in fig.findobj(matplotlib.axes.Axes):
        for axis in _axes_of(ax):
            for tick in [*axis.get_major_ticks(), *axis.get_minor_ticks()]:
                out[id(tick.label1)] = out[id(tick.label2)] = ax
            out[id(axis.label)] = out[id(axis.get_offset_text())] = ax
    return out


def _namer(doc: dict, targets: dict, fig):
    """What to select for an artist: its target, the target plot it belongs to, or the layout's own
    text."""
    # Targets by artist, and each axis text's plot, looked up once.
    by_id = {id(o): n for n, o in targets.items()}
    owner = _axis_texts(fig)

    def name(a):
        """The name to select for artist `a`: the layout's own text by its id, a target by its name,
        else the target plot the artist belongs to (None when that plot is not a target)."""
        # The layout's own text, by the id in its gid.
        gid = a.get_gid() or ""
        if gid.startswith(OWNED_GID):
            return gid[len(OWNED_GID) :]
        # A target itself.
        if id(a) in by_id:
            return by_id[id(a)]
        # Else its plot (an axis text's comes from the lookup), when that plot is a target.
        ax = getattr(a, "axes", None) or owner.get(id(a))
        return by_id.get(id(ax)) if ax is not None else None

    return name


def _issue(level: str, text: str, who: str = "") -> dict:
    """One row of the report. `who` (a target or an owned text) is what the row's Select button
    selects."""
    return {"level": level, "text": text, **({"select": who} if who else {})}


def _page_issues(doc: dict, page: dict | None, journal: str, checked: list[str]) -> list[dict]:
    """The page's width against the journal's column widths, and its height against the journal's
    page depth."""
    # A preset without page sizes (a pure text style) has nothing to check here.
    if not page:
        return []
    issues = []
    w_mm, h_mm = doc["page"]["width_mm"], doc["page"]["height_mm"]

    # Width: it should be one of the journal's widths (single column, double column, ...).
    widths = page["widths_mm"]
    checked.append("page width")
    if not any(abs(w_mm - v) <= PAGE_TOL_MM for v in widths.values()):
        listed = ", ".join(f"{k} {v:g} mm" for k, v in widths.items())
        # Wider than the widest is an error (it cannot be printed at size); any other width is only
        # unusual.
        wide = w_mm > max(widths.values()) + PAGE_TOL_MM
        issues.append(
            _issue(
                "error" if wide else "warning",
                f"The page is {w_mm:g} mm wide; {journal} widths: {listed}"
                + (" (wider than all)" if wide else ""),
            )
        )

    # Height: only when the journal states how tall a figure may be.
    if "max_height_mm" in page:
        checked.append("page height")
        if h_mm > page["max_height_mm"] + PAGE_TOL_MM:
            issues.append(
                _issue(
                    "error",
                    f"The page is {h_mm:g} mm tall; {journal}'s page depth is {page['max_height_mm']:g} mm",
                )
            )
    return issues


def _text_size_issues(
    doc: dict, texts: list, rules: dict, name, journal: str, checked: list[str]
) -> list[dict]:
    """Every drawn text against the journal's smallest and largest size; panel letters against their
    own cap."""
    lo, hi, letter_hi = (
        rules.get("min_text_pt"),
        rules.get("max_text_pt"),
        rules.get("letter_max_pt"),
    )
    # A preset without size rules has nothing to check here.
    if lo is None and hi is None and letter_hi is None:
        return []
    checked.append("text sizes")

    # Panel letters may be larger than other text: the layout's own letters and the script's texts
    # with that role.
    letters = {tx["id"] for tx in doc.get("texts", []) if tx.get("role") == "panel_letter"} | {
        n for n, s in doc.get("targets", {}).items() if s.get("role") == "panel_letter"
    }

    def cap_of(who: str):
        """The largest size allowed for what `who` names."""
        return letter_hi if who in letters and letter_hi is not None else hi

    # Collect the offending texts by (size, where), so forty tick labels of one plot give one row,
    # not forty.
    small, big = {}, {}
    for t in texts:
        size, who = round(float(t.get_fontsize()), 2), name(t)
        cap = cap_of(who)
        if lo is not None and size < lo - 1e-6:
            small.setdefault((size, who), []).append(t.get_text())
        if cap is not None and size > cap + 1e-6:
            big.setdefault((size, who), []).append(t.get_text())

    # Too small is an error (unreadable in print), smallest first; too large is a warning, largest
    # first.
    issues = []
    for (size, who), words in sorted(small.items(), key=lambda kv: kv[0][0]):
        issues.append(
            _issue(
                "error",
                f"{len(words)} text(s) at {size:g} pt, below {journal}'s {lo:g} pt"
                f" (e.g. “{words[0][:30]}”)" + (f" in {who}" if who else ""),
                who,
            )
        )
    for (size, who), words in sorted(big.items(), key=lambda kv: -kv[0][0]):
        issues.append(
            _issue(
                "warning",
                f"{len(words)} text(s) at {size:g} pt, above {journal}'s {cap_of(who):g} pt"
                f" (e.g. “{words[0][:30]}”)" + (f" in {who}" if who else ""),
                who,
            )
        )
    return issues


def _font_issues(texts: list, checked: list[str]) -> list[dict]:
    """Fonts the figure asks for that are not installed on this machine (matplotlib drew another one
    instead)."""
    checked.append("fonts")
    installed = {f.name.lower() for f in font_manager.fontManager.ttflist}
    # A text's first family is the one asked for; generic names ("sans-serif") always resolve to
    # something.
    asked = {t.get_fontfamily()[0] for t in texts if t.get_fontfamily()}
    missing = sorted(f for f in asked if f.lower() not in installed and f.lower() not in GENERIC)
    return [
        _issue("warning", f"Font “{fam}” is not installed here; another font was drawn instead")
        for fam in missing
    ]


def _off_page_issues(fig, texts: list, name, checked: list[str]) -> list[dict]:
    """Texts, plots and legends that reach past the page's edge (they would be cut off in the saved
    figure)."""
    checked.append("content on the page")
    issues = []
    renderer = fig.canvas.get_renderer()
    k = MM_PER_INCH / fig.dpi  # millimetres per pixel
    W, H = fig.bbox.width, fig.bbox.height  # the page, in pixels
    # Legends are checked on their own: a legend's frame can stick out while its plot does not.
    legends = [lg for lg in fig.findobj(matplotlib.legend.Legend) if _drawn(lg)]
    plots = [ax for ax in fig.findobj(matplotlib.axes.Axes) if _drawn(ax)]
    for a in [*texts, *plots, *legends]:
        # Where it was drawn, in pixels: a text's own box; a plot's or legend's box with everything
        # it draws.
        try:
            bb = (
                a.get_window_extent(renderer)
                if isinstance(a, matplotlib.text.Text)
                else a.get_tightbbox(renderer)
            )
        except Exception:  # noqa: BLE001 - something without an extent cannot stick out
            continue
        if bb is None:
            continue
        # How far past the nearest page edge it reaches, in mm (negative: fully on the page).
        out = max(-bb.x0, -bb.y0, bb.x1 - W, bb.y1 - H) * k
        if out > OUT_TOL_MM:
            who = name(a)
            what = (
                f"“{a.get_text()[:30]}”"
                if isinstance(a, matplotlib.text.Text)
                else "a legend" if isinstance(a, matplotlib.legend.Legend) else "a plot"
            )
            issues.append(
                _issue(
                    "error",
                    f"{what} sticks out of the page by {out:.1f} mm" + (f" ({who})" if who else ""),
                    who,
                )
            )
    return issues


def preflight(fig, targets: dict, doc: dict, preset: dict) -> dict:
    """Check the figure as shown against a journal preset. It reports and never changes anything.
    Returns {"journal", "issues": [{"level": "error" | "warning", "text", "select"?}], "checked":
    [what was checked]}.
    """
    checked: list[str] = []  # the name of every check that ran, shown under the report
    name = _namer(doc, targets, fig)  # artist -> the target or owned text the editor can select
    journal = preset.get("name", preset.get("id", "this preset"))

    # The page itself needs no drawing.
    issues = _page_issues(doc, preset.get("page"), journal, checked)

    # Everything else is measured on the drawn figure: sizes and positions exist only after a draw.
    fig.canvas.draw()
    texts = drawn_texts(fig)
    issues += _text_size_issues(doc, texts, preset.get("rules", {}), name, journal, checked)
    issues += _font_issues(texts, checked)
    issues += _off_page_issues(fig, texts, name, checked)

    # One row per thing: a plot's own texts sticking out repeat the plot's row, so equal rows are
    # merged.
    seen, unique = set(), []
    for i in issues:
        key = (i["text"], i.get("select"))
        if key not in seen:
            seen.add(key)
            unique.append(i)
    return {"journal": journal, "issues": unique, "checked": checked}
