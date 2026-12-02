"""Preflight against a journal preset: page size, text sizes (panel letters by their own cap),
fonts, off-page."""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from panelist.preflight import drawn_texts, preflight  # noqa: E402
from panelist.styles import load_presets  # noqa: E402

NATURE = next(p for p in load_presets([])["presets"] if p["id"] == "nature")


def _doc(w=89, h=60, texts=()):
    return {
        "panelist": 1,
        "page": {"width_mm": w, "height_mm": h},
        "targets": {"a": {"type": "Axes"}},
        "texts": list(texts),
    }


def _fig(w=89, h=60, tick=6):
    fig = plt.figure(figsize=(w / 25.4, h / 25.4))
    a = fig.add_axes([0.25, 0.25, 0.6, 0.6])
    a.plot([0, 1], [0, 1])
    a.set_xlim(0, 1)
    a.tick_params(labelsize=tick)
    a.set_xlabel("time", fontsize=6)
    a.set_ylabel("value", fontsize=6)
    return fig, {"a": a}


def _texts(r):
    return [i["text"] for i in r["issues"]]


def test_a_clean_figure_passes():
    fig, t = _fig()
    r = preflight(fig, t, _doc(), NATURE)
    assert r["issues"] == [] and {
        "page width",
        "page height",
        "text sizes",
        "fonts",
        "content on the page",
    } <= set(r["checked"])
    plt.close(fig)


def test_page_width_and_depth():
    fig, t = _fig(180, 260)
    r = preflight(fig, t, _doc(180, 260), NATURE)
    assert any("180 mm wide" in x and "Single column 89 mm" in x for x in _texts(r))
    assert any("260 mm tall" in x and "247 mm" in x for x in _texts(r))
    plt.close(fig)


def test_small_and_large_text_name_their_plot():
    fig, t = _fig(tick=4)
    t["a"].set_title("big title", fontsize=9)
    r = preflight(fig, t, _doc(), NATURE)
    small = next(i for i in r["issues"] if "below" in i["text"])
    assert "4 pt" in small["text"] and small["level"] == "error" and small["select"] == "a"
    assert any("9 pt, above Nature's 7 pt" in x for x in _texts(r))
    plt.close(fig)


def test_panel_letters_have_their_own_cap():
    fig, t = _fig()
    fig.text(0.01, 0.95, "a", fontsize=8, gid="panelist:letter_a")
    fig.text(0.5, 0.95, "b", fontsize=9, gid="panelist:letter_b")
    letters = [
        {"id": i, "text": i[-1], "role": "panel_letter", "at_mm": [1, 1]}
        for i in ("letter_a", "letter_b")
    ]
    r = preflight(fig, t, _doc(texts=letters), NATURE)
    assert not any("letter_a" in x for x in _texts(r))  # 8 pt: Nature's letter size
    assert any("9 pt, above Nature's 8 pt" in x and "letter_b" in x for x in _texts(r))
    plt.close(fig)


def test_missing_fonts_and_content_off_the_page():
    fig, t = _fig()
    fig.text(0.5, 0.5, "x", fontsize=6, family=["No Such Font 123", "DejaVu Sans"])
    fig.text(0.98, 0.5, "far too long a note", fontsize=6)
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        r = preflight(fig, t, _doc(), NATURE)
    assert any("No Such Font 123" in x for x in _texts(r))
    assert any("far too long a note" in x and "sticks out" in x for x in _texts(r))
    plt.close(fig)


def test_tick_labels_outside_the_view_are_not_counted():
    fig, t = _fig()
    t["a"].set_xticks([-1, 0, 0.5, 1, 2])  # -1 and 2 lie outside the 0..1 view
    t["a"].set_xlim(0, 1)
    fig.canvas.draw()
    shown = [x.get_text() for x in drawn_texts(fig) if x in t["a"].get_xticklabels()]
    assert len(shown) == 3
    plt.close(fig)
