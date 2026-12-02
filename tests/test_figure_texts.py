"""Figure texts no target names (a suptitle, supxlabel, a subfigure's title, fig.text) rewritten
through `content` by their kind key; the script's text comes back when the key is removed."""

import subprocess
import sys
import warnings

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from panelist.apply import load_module, runtime  # noqa: E402
from panelist.compiler import compile_document  # noqa: E402
from panelist.document import LayoutDocumentError, validate  # noqa: E402
from panelist.edits import set_content  # noqa: E402


def _doc(content=None):
    d = {
        "panelist": 1,
        "page": {"width_mm": 152.4, "height_mm": 101.6},
        "targets": {"a": {"type": "Axes"}},
    }
    if content:
        d["content"] = content
    return d


def _fig():
    fig = plt.figure(figsize=(6, 4))
    a = fig.add_axes([0.1, 0.1, 0.3, 0.3])
    fig.suptitle("script title")
    fig.supxlabel("script x")
    fig.text(0.9, 0.05, "note one")
    fig.text(0.9, 0.10, "note two")
    sub = fig.subfigures(1, 2)[1]
    sub.suptitle("sub title")
    return fig, {"a": a}


def test_the_kinds_of_figure_texts():
    fig, _ = _fig()
    texts = runtime()._figure_texts(fig)
    assert {k: t.get_text() for k, t in texts.items()} == {
        "fig:suptitle": "script title",
        "fig:supxlabel": "script x",
        "fig:sub1:suptitle": "sub title",
        "fig:text0": "note one",
        "fig:text1": "note two",
    }
    plt.close(fig)


def test_content_rewrites_figure_texts_and_removing_it_gives_the_script_back():
    fig, t = _fig()
    content = {"fig:suptitle": "New title", "fig:sub1:suptitle": "New sub", "fig:text1": "New note"}
    apply = load_module(compile_document(_doc(content))).apply_layout
    apply(fig, t)
    apply(fig, t)  # idempotent
    now = {k: v.get_text() for k, v in runtime()._figure_texts(fig).items()}
    assert (
        now["fig:suptitle"] == "New title"
        and now["fig:sub1:suptitle"] == "New sub"
        and now["fig:text1"] == "New note"
    )
    assert now["fig:text0"] == "note one" and now["fig:supxlabel"] == "script x"
    load_module(compile_document(_doc())).apply_layout(
        fig, t
    )  # the key removed: the script's own again
    assert runtime()._figure_texts(fig)["fig:suptitle"].get_text() == "script title"
    assert runtime()._figure_texts(fig)["fig:text1"].get_text() == "note two"
    plt.close(fig)


def test_a_figure_without_that_text_warns_and_changes_nothing():
    fig = plt.figure()
    a = fig.add_axes([0.1, 0.1, 0.3, 0.3])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        load_module(compile_document(_doc({"fig:supylabel": "y"}))).apply_layout(fig, {"a": a})
    assert any("fig:supylabel" in str(w.message) for w in caught)
    plt.close(fig)


@pytest.mark.parametrize(
    "key, value",
    [("fig:title", "x"), ("fig:sub:suptitle", "x"), ("fig:text", "x"), ("fig:suptitle", 3)],
)
def test_bad_figure_text_keys_are_refused(key, value):
    with pytest.raises(LayoutDocumentError, match="content"):
        validate(_doc({key: value}))


def test_set_content_takes_a_figure_text_key():
    doc = set_content(_doc(), "fig:suptitle", "Hello")
    assert doc["content"] == {"fig:suptitle": "Hello"}
    assert "content" not in set_content(doc, "fig:suptitle", None)


def test_figure_texts_run_with_panelist_blocked(tmp_path):
    (tmp_path / "fig_layout.py").write_text(compile_document(_doc({"fig:suptitle": "Published"})))
    probe = (
        "import sys; sys.modules['panelist'] = None\n"
        "import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt\n"
        "from fig_layout import apply_layout\n"
        "fig = plt.figure(); a = fig.add_axes([0.1, 0.1, 0.3, 0.3]); fig.suptitle('script')\n"
        "apply_layout(fig, {'a': a}); print(fig.get_suptitle())\n"
    )
    r = subprocess.run([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "Published"


def test_the_private_route_still_finds_the_suptitle_texts():
    # matplotlib keeps a suptitle's Text only in Figure._suptitle (and _supxlabel, _supylabel); this
    # fails loudly if a matplotlib release renames them, before published figures quietly fall back
    # to the public lookup
    fig, _ = _fig()
    assert all(
        isinstance(getattr(fig, "_" + k, None), matplotlib.text.Text)
        for k in ("suptitle", "supxlabel")
    )
    plt.close(fig)


def test_without_the_private_attribute_the_public_getter_finds_it(monkeypatch):
    fig, t = _fig()
    text = fig._suptitle
    fig._suptitle = None  # as if matplotlib had renamed it: its own getter still answers
    monkeypatch.setattr(fig, "get_suptitle", lambda: text.get_text())
    texts = runtime()._figure_texts(fig)
    assert texts["fig:suptitle"].get_text() == "script title"
    load_module(compile_document(_doc({"fig:suptitle": "New"}))).apply_layout(fig, t)
    assert text.get_text() == "New"
    plt.close(fig)
