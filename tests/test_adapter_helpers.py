"""Adapter helpers: capture the figure plotting code saves (writing nothing) and name targets by
panel letter."""

import types

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from panelist.adapters import (
    capture,
    head_by_size,
    letter_by_gid,
    letter_by_size,
    targets_by_letter,
)  # noqa: E402


def _draw(path, close=True):
    fig = plt.figure(figsize=(6, 4))
    fig.add_axes([0.1, 0.1, 0.35, 0.6])
    fig.add_axes([0.55, 0.1, 0.35, 0.6])
    fig.text(0.05, 0.8, "a", fontsize=8, fontweight="bold")
    fig.text(0.5, 0.8, "b", fontsize=8, fontweight="bold")
    fig.text(0.5, 0.97, "Title", fontsize=7, ha="center")
    fig.text(0.6, 0.75, "note", fontsize=6)
    fig.text(0.6, 0.72, "note", fontsize=6)
    fig.legend([plt.Line2D([], [])], ["x"])
    fig.savefig(path)
    if close:
        plt.close(fig)


def test_capture_returns_the_saved_figure_and_writes_nothing(tmp_path):
    out = tmp_path / "fig.png"
    fig = capture(lambda: _draw(out))
    assert not out.exists() and len(fig.axes) == 2
    assert plt.fignum_exists(fig.number)  # plt.close was held
    saved = []
    project = types.SimpleNamespace(
        save=lambda f, name: saved.append(name)
    )  # a project's own save (makes folders)

    def draw():
        f = plt.figure()
        project.save(f, "x")

    fig2 = capture(draw, intercept=[(project, "save")])
    assert saved == [] and isinstance(fig2, matplotlib.figure.Figure)
    assert project.save.__name__ == "<lambda>"  # put back after the run
    plt.close("all")


def test_names_by_panel_letter_head_and_duplicates(tmp_path):
    fig = capture(lambda: _draw(tmp_path / "x.png"))
    names = targets_by_letter(fig, letter=letter_by_size(8), head=head_by_size({7}, above=0.95))
    assert sorted(names) == [
        "a.ax00",
        "a.t_a",
        "b.ax00",
        "b.t_b",
        "b.t_note",
        "b.t_note_1",
        "head.t_title",
        "legend0",
    ]
    default = targets_by_letter(fig)  # default letters: bold one-character texts
    assert {"a.ax00", "b.ax00", "a.t_a", "b.t_b", "legend0"} <= set(default)
    plt.close("all")


def test_letters_by_gid_keep_hidden_panels_named():
    fig = plt.figure(figsize=(6, 4))
    fig.add_axes([0.1, 0.1, 0.35, 0.6])
    fig.add_axes([0.55, 0.1, 0.35, 0.6])
    fig.text(0.05, 0.8, "a", gid="letter:a")
    hidden = fig.text(0.5, 0.8, "b", gid="letter:b")
    hidden.set_visible(False)
    names = targets_by_letter(fig, letter=letter_by_gid())
    assert {"a.ax00", "b.ax00", "a.t_a", "b.t_b"} <= set(names)
    plt.close(fig)
