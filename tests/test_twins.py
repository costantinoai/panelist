"""Twinned Axes (twinx, twiny) have one position: what moves one moves the other, in the diff and
in the render's report."""

import matplotlib

matplotlib.use("Agg")
import pytest  # noqa: E402

from panelist.apply import apply_document  # noqa: E402
from panelist.diff import changed_targets  # noqa: E402
from panelist.edits import apply_edit  # noqa: E402
from panelist.render import Renderer  # noqa: E402


def twin_fig():
    """A plot with a twin axis that has a legend of its own: matplotlib gives the two one position,
    so placing the host moves the twin and what the twin draws."""
    import matplotlib.pyplot as plt

    fig, host = plt.subplots(figsize=(5, 3))
    host.plot([0, 1], [0, 1])
    twin = host.twinx()
    twin.plot([0, 1], [5, 0], color="C1", label="right")
    legend = twin.legend(loc="upper right")
    return fig, {"host": host, "twin": twin, "twin.legend": legend}


TWIN_DOC = {
    "panelist": 1,
    "page": {"width_mm": 127, "height_mm": 76.2},
    "targets": {
        "host": {"type": "Axes"},
        "twin": {"type": "Axes"},
        "twin.legend": {"type": "Legend"},
    },
}


def test_a_placed_plot_takes_its_twin_and_what_the_twin_draws_along():
    """Twins have one position: with both placed, the later placement in the layout holds for both.
    Placing that one moves the other and what each draws, so the change names them all, and the
    report gives each the box a fresh figure reports. (Only the placed plot was named, so the
    other twin's box stayed where the two had been.)"""
    fig, t = twin_fig()
    here = [20, 10, 60, 40]
    both = {**TWIN_DOC, "place": [{"target": n, "rect_mm": here} for n in ("host", "twin")]}
    apply_document(both, fig, t)
    rend = Renderer(fig, t)
    rend.render(both, 600)
    assert rend.dependents == {
        "host": {"twin", "twin.legend"},
        "twin": {"host", "twin.legend"},
    }
    new = apply_edit(both, {"op": "place_axes", "target": "twin", "rect_mm": [60, 30, 50, 30]})
    changed = changed_targets(both, new, rend.dependents)
    assert changed == {"host", "twin", "twin.legend"}
    apply_document(new, fig, t)
    out = rend.render(new, 600, changed)
    fresh_fig, fresh_t = twin_fig()
    apply_document(new, fresh_fig, fresh_t)
    fresh = Renderer(fresh_fig, fresh_t).render(new, 600)
    for name in ("host", "twin", "twin.legend"):
        assert out["targets"][name]["box"] == pytest.approx(fresh["targets"][name]["box"], abs=0.01)
    # the host did move with its twin: the comparison above means something
    assert out["targets"]["host"]["rect_mm"] == pytest.approx([60, 30, 50, 30], abs=0.01)


def test_a_moved_legend_of_a_twin_names_both_twins():
    """What a twin draws is carried by both twins: moving it changes the drawn extent of its own
    Axes, and the diff names every carrier."""
    fig, t = twin_fig()
    # what each plot carries is asked of the figure at its first render
    rend = Renderer(fig, t)
    rend.render(TWIN_DOC, 600)
    carries = rend.dependents
    new = apply_edit(
        TWIN_DOC, {"op": "translate_target", "target": "twin.legend", "dx_mm": 3, "dy_mm": 0}
    )
    assert changed_targets(TWIN_DOC, new, carries) == {"host", "twin", "twin.legend"}
