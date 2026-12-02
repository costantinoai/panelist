"""Colour palettes for a figure's series: what the editor's picker shows, and the colour list a
layout stores.

The picker groups matplotlib's colormaps as matplotlib's own colormap reference does
(galleries/examples/color/colormap_reference.py, v3.10.9), and adds seaborn's categorical palettes
and colormaps when seaborn is installed (seaborn 0.13.2: palettes.SEABORN_PALETTES; its tutorial
"Choosing color palettes" calls rocket, mako, flare and crest sequential, vlag and icefire
diverging). matplotlib's qualitative maps are split into categorical ones and the paired ones
(colours in light/dark pairs or quartets).

A layout stores a palette as the resolved list of colours, never a name to look up, so the compiled
module needs neither seaborn nor a given matplotlib version. A discrete palette is its whole list; a
continuous colormap is sampled for n series as seaborn does (mpl_palette: n evenly spaced colours,
the two ends left out). A name ending in "_r" is the palette reversed.
"""

from __future__ import annotations

import matplotlib
import matplotlib.colors

GROUPS = ("Categorical", "Paired", "Sequential", "Diverging", "Cyclic", "Other")

# matplotlib's colormap reference, v3.10.9, group by group
MPL_GROUPS = {
    "Perceptually Uniform Sequential": ["viridis", "plasma", "inferno", "magma", "cividis"],
    "Sequential": [
        "Greys",
        "Purples",
        "Blues",
        "Greens",
        "Oranges",
        "Reds",
        "YlOrBr",
        "YlOrRd",
        "OrRd",
        "PuRd",
        "RdPu",
        "BuPu",
        "GnBu",
        "PuBu",
        "YlGnBu",
        "PuBuGn",
        "BuGn",
        "YlGn",
    ],
    "Sequential (2)": [
        "binary",
        "gist_yarg",
        "gist_gray",
        "gray",
        "bone",
        "pink",
        "spring",
        "summer",
        "autumn",
        "winter",
        "cool",
        "Wistia",
        "hot",
        "afmhot",
        "gist_heat",
        "copper",
    ],
    "Diverging": [
        "PiYG",
        "PRGn",
        "BrBG",
        "PuOr",
        "RdGy",
        "RdBu",
        "RdYlBu",
        "RdYlGn",
        "Spectral",
        "coolwarm",
        "bwr",
        "seismic",
        "berlin",
        "managua",
        "vanimo",
    ],
    "Cyclic": ["twilight", "twilight_shifted", "hsv"],
    "Qualitative": [
        "Pastel1",
        "Pastel2",
        "Paired",
        "Accent",
        "Dark2",
        "Set1",
        "Set2",
        "Set3",
        "tab10",
        "tab20",
        "tab20b",
        "tab20c",
    ],
    "Miscellaneous": [
        "flag",
        "prism",
        "ocean",
        "gist_earth",
        "terrain",
        "gist_stern",
        "gnuplot",
        "gnuplot2",
        "CMRmap",
        "cubehelix",
        "brg",
        "gist_rainbow",
        "rainbow",
        "jet",
        "turbo",
        "nipy_spectral",
        "gist_ncar",
    ],
}
PAIRED = ("Paired", "tab20", "tab20b", "tab20c")
SNS_CATEGORICAL = ("deep", "muted", "pastel", "bright", "dark", "colorblind")
SNS_MAPS = {
    "rocket": "Sequential",
    "mako": "Sequential",
    "flare": "Sequential",
    "crest": "Sequential",
    "vlag": "Diverging",
    "icefire": "Diverging",
}

DISPLAY_STOPS = (
    32  # colours sent for a continuous map's swatch (display only; a layout stores exact samples)
)
COLORMAP_STOPS = (
    64  # colours a layout stores for a colour map: rebuilt by the published module as a smooth map
)

# matplotlib's reference group -> the picker's group (its qualitative maps are sorted separately in
# _entries)
_KIND = {
    "Perceptually Uniform Sequential": "Sequential",
    "Sequential": "Sequential",
    "Sequential (2)": "Sequential",
    "Diverging": "Diverging",
    "Cyclic": "Cyclic",
    "Miscellaneous": "Other",
}


def _seaborn():
    """seaborn's palette table (importing it registers its colormaps with matplotlib), or None when
    not installed."""
    # seaborn is optional: without it, its palettes are not offered.
    try:
        import seaborn.palettes
    except ImportError:
        return None
    # Its table of named categorical palettes (deep, muted, ...).
    return seaborn.palettes.SEABORN_PALETTES


def _entries(sns) -> list[tuple[str, str, str, bool]]:
    """(name, group, source, discrete) in the order the picker shows them."""
    out = []
    # Discrete palettes first (matplotlib's qualitative maps, then seaborn's), then the continuous
    # maps; the final sort only brings the groups into GROUPS order.
    for name in MPL_GROUPS["Qualitative"]:
        out.append((name, "Paired" if name in PAIRED else "Categorical", "matplotlib", True))
    # seaborn's categorical palettes, when it is installed.
    if sns is not None:
        out += [(n, "Categorical", "seaborn", True) for n in SNS_CATEGORICAL]
    # Then matplotlib's continuous maps, then seaborn's.
    for mpl_group, names in MPL_GROUPS.items():
        if mpl_group != "Qualitative":
            out += [(n, _KIND[mpl_group], "matplotlib", False) for n in names]
    if sns is not None:
        out += [(n, g, "seaborn", False) for n, g in SNS_MAPS.items()]
    # Bring the groups into the picker's order; within a group the order above stays.
    order = {g: i for i, g in enumerate(GROUPS)}
    return sorted(out, key=lambda e: order[e[1]])  # stable: each group keeps the reference's order


def _hex(colors) -> list[str]:
    """Any matplotlib colours as '#rrggbb' strings (alpha dropped), the form a layout stores."""
    return [matplotlib.colors.to_hex(c) for c in colors]


def _discrete(name: str, sns) -> list[str]:
    """All colours of a discrete palette: seaborn's from its palette table `sns`, matplotlib's from
    the listed map."""
    if name in SNS_CATEGORICAL:
        return _hex(sns[name])
    return _hex(matplotlib.colormaps[name].colors)


def catalogue() -> list[dict]:
    """Every palette the picker offers: {name, group, source, discrete, colors}. A discrete palette
    shows all its colours, a continuous one DISPLAY_STOPS stops across the map."""
    # Each palette with its colours: a discrete one whole, a continuous one sampled for display.
    sns = _seaborn()
    out = []
    for name, group, source, discrete in _entries(sns):
        if (
            not discrete and name not in matplotlib.colormaps
        ):  # a newer map than this matplotlib has
            continue
        colors = (
            _discrete(name, sns)
            if discrete
            else _hex(
                matplotlib.colormaps[name]([i / (DISPLAY_STOPS - 1) for i in range(DISPLAY_STOPS)])
            )
        )
        out.append(
            {"name": name, "group": group, "source": source, "discrete": discrete, "colors": colors}
        )
    return out


def resolve(name: str, n: int) -> list[str]:
    """The colours a layout stores for palette `name` used by `n` series (hex, '#rrggbb')."""
    # A palette for no series makes no sense: refuse it.
    if n < 1:
        raise ValueError(f"palette {name!r}: at least one colour is needed, got n={n}")
    # A '_r' name is its base palette reversed.
    base, rev = (name[:-2], True) if name.endswith("_r") else (name, False)
    entries = {e[0]: e for e in _entries(_seaborn())}
    # A known seaborn name that is missing only because seaborn is not installed gets its own
    # message.
    if base not in entries:
        if base in SNS_CATEGORICAL or base in SNS_MAPS:
            raise ValueError(f"palette {name!r} needs seaborn, which is not installed")
        raise ValueError(f"unknown palette {name!r}")
    # A discrete palette is stored whole, whatever `n` is; a continuous map is sampled for n series.
    if entries[base][3]:
        colors = _discrete(base, _seaborn())
    else:
        cmap = matplotlib.colormaps[base]
        colors = _hex(
            cmap([(i + 1) / (n + 1) for i in range(n)])
        )  # seaborn: linspace(0, 1, n + 2)[1:-1]
    return colors[::-1] if rev else colors


def colormap_stops(name: str) -> list[str]:
    """The colours a layout stores for colour map `name` (a continuous one, `_r` reversed):
    COLORMAP_STOPS evenly spaced samples, from which the published module rebuilds the map with
    matplotlib alone."""
    # A '_r' name is its base map reversed.
    base, rev = (name[:-2], True) if name.endswith("_r") else (name, False)
    entries = {e[0]: e for e in _entries(_seaborn())}
    # Unknown here: say whether seaborn is the reason.
    if base not in entries:
        if base in SNS_MAPS:
            raise ValueError(f"colour map {name!r} needs seaborn, which is not installed")
        raise ValueError(f"unknown colour map {name!r}")
    # A discrete palette has no continuous stops to store.
    if entries[base][3]:
        raise ValueError(f"{name!r} is a categorical palette, not a colour map")
    # Samples from 0 to 1 inclusive, so the rebuilt map spans the whole original.
    colors = _hex(
        matplotlib.colormaps[base]([i / (COLORMAP_STOPS - 1) for i in range(COLORMAP_STOPS)])
    )
    return colors[::-1] if rev else colors
