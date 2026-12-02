"""Palettes: the grouped catalogue the picker shows, and resolving a palette to the colour list a
layout stores."""

import sys

import matplotlib
import pytest

from panelist import palettes


def entry(name):
    return next(p for p in palettes.catalogue() if p["name"] == name)


def test_groups_follow_matplotlib_and_seaborn():
    cat = palettes.catalogue()
    groups = {p["group"] for p in cat}
    assert groups <= set(palettes.GROUPS)
    assert entry("tab10")["group"] == "Categorical" and entry("Paired")["group"] == "Paired"
    assert entry("viridis")["group"] == "Sequential" and entry("RdBu")["group"] == "Diverging"
    assert entry("twilight")["group"] == "Cyclic" and entry("jet")["group"] == "Other"
    assert entry("deep")["source"] == "seaborn" and entry("deep")["group"] == "Categorical"
    assert entry("rocket")["group"] == "Sequential" and entry("vlag")["group"] == "Diverging"
    names = [p["name"] for p in cat]
    assert len(names) == len(set(names))
    # every colormap matplotlib's own reference lists is offered
    for group in palettes.MPL_GROUPS.values():
        for name in group:
            assert name in names


def test_discrete_palettes_show_all_their_colours():
    tab10 = entry("tab10")
    assert tab10["discrete"] and len(tab10["colors"]) == 10
    assert tab10["colors"][0] == matplotlib.colors.to_hex(matplotlib.colormaps["tab10"](0))
    assert (
        not entry("viridis")["discrete"]
        and len(entry("viridis")["colors"]) == palettes.DISPLAY_STOPS
    )


def test_resolve_discrete_is_the_whole_list():
    assert palettes.resolve("tab10", 3) == [
        matplotlib.colors.to_hex(c) for c in matplotlib.colormaps["tab10"].colors
    ]
    import seaborn

    assert palettes.resolve("colorblind", 2) == [
        matplotlib.colors.to_hex(c) for c in seaborn.color_palette("colorblind")
    ]


def test_resolve_continuous_samples_like_seaborn():
    import seaborn

    for name, n in (("viridis", 4), ("RdBu", 5), ("rocket", 3), ("twilight", 1)):
        assert palettes.resolve(name, n) == seaborn.color_palette(name, n).as_hex(), name


def test_reversed_names():
    assert palettes.resolve("viridis_r", 4) == palettes.resolve("viridis", 4)[::-1]
    assert palettes.resolve("deep_r", 1) == palettes.resolve("deep", 1)[::-1]
    with pytest.raises(ValueError, match="unknown palette"):
        palettes.resolve("nosuch", 3)
    with pytest.raises(ValueError, match="at least one"):
        palettes.resolve("viridis", 0)


def test_without_seaborn_the_matplotlib_palettes_remain(monkeypatch):
    monkeypatch.setitem(sys.modules, "seaborn", None)  # import seaborn now fails
    cat = palettes.catalogue()
    assert not any(p["source"] == "seaborn" for p in cat)
    assert any(p["name"] == "viridis" for p in cat)
    with pytest.raises(ValueError, match="seaborn"):
        palettes.resolve("deep", 3)


def test_display_stops_are_hex():
    for p in palettes.catalogue():
        assert all(isinstance(c, str) and len(c) == 7 and c.startswith("#") for c in p["colors"])
        assert len(p["colors"]) >= 3, p["name"]
