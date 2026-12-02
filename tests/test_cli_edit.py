"""`panelist edit` without a built canvas says how to build it."""

from panelist import cli, paths


def test_edit_without_a_built_canvas_says_how_to_build_it(tmp_path, monkeypatch, capsys):
    # A package folder without the canvas, as in a clone where `npm run build` never ran.
    monkeypatch.setattr(paths, "CANVAS", tmp_path / "canvas_dist")
    # The command fails with a message naming the build step, before any window is opened.
    assert cli.main(["edit", "fig.layout.json"]) == 1
    err = capsys.readouterr().err
    assert "canvas is not built" in err and "npm run build" in err


def test_the_canvas_is_looked_up_inside_the_package():
    # An installed panelist has no repository around it: the canvas must sit beside the modules.
    assert paths.CANVAS.parent == paths.PACKAGE and paths.PACKAGE.name == "panelist"
