"""panelist's logging: one logger on stderr, its level from -v or the environment, and never on
stdout."""

import json
import logging
import subprocess
import sys

from panelist import log
from panelist.cli import main


def test_the_level_comes_from_v_flags_then_the_environment(monkeypatch):
    monkeypatch.delenv(log.LEVEL_ENV, raising=False)
    assert log.level_for(0) == logging.WARNING
    assert log.level_for(1) == logging.INFO
    assert log.level_for(2) == log.level_for(5) == logging.DEBUG
    monkeypatch.setenv(log.LEVEL_ENV, "debug")
    assert log.level_for(0) == logging.DEBUG
    assert log.level_for(1) == logging.INFO  # a flag wins over the environment
    monkeypatch.setenv(log.LEVEL_ENV, "chatty")  # not a level: ignored
    assert log.level_for(0) == logging.WARNING


def test_setup_adds_one_handler_and_lines_go_to_the_current_stderr(capsys, monkeypatch):
    monkeypatch.delenv(log.LEVEL_ENV, raising=False)
    log.setup(1)
    log.setup(1)
    own = [
        h for h in logging.getLogger(log.ROOT).handlers if isinstance(h, log._Stderr)
    ]  # pytest adds its own too
    assert len(own) == 1 and log.level_name() == "INFO"
    logging.getLogger("panelist.some.module").info("figure built")
    captured = capsys.readouterr()  # stderr as it is now, not as it was when setup ran
    assert captured.out == "" and "panelist INFO panelist.some.module: figure built" in captured.err
    log.setup(0)
    logging.getLogger("panelist.some.module").info("not shown")
    assert capsys.readouterr().err == ""


def test_the_command_line_takes_v_before_the_subcommand(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv(log.LEVEL_ENV, raising=False)
    layout = tmp_path / "f.layout.json"
    layout.write_text(
        json.dumps({"panelist": 1, "page": {"width_mm": 80, "height_mm": 60}, "targets": {}})
    )
    assert main(["-vv", "validate", str(layout)]) == 0
    assert log.level_name() == "DEBUG"
    assert main(["validate", str(layout)]) == 0
    assert log.level_name() == "WARNING"
    assert capsys.readouterr().out.count("valid") == 2


def test_the_backend_answers_a_failed_request_on_stdout_and_logs_its_traceback_on_stderr():
    r = subprocess.run(
        [sys.executable, "-m", "panelist.cli", "serve"],
        capture_output=True,
        text=True,
        timeout=120,
        input='{"id": 7, "method": "no_such_method"}\n{"id": 8, "method": "shutdown"}\n',
    )
    answers = [json.loads(line) for line in r.stdout.splitlines()]
    assert answers == [
        {"id": 7, "error": "ValueError: unknown method 'no_such_method'"},
        {"id": 8, "result": "bye"},
    ]
    assert "panelist ERROR panelist.serve: request failed" in r.stderr and "Traceback" in r.stderr


def test_setup_puts_one_filter_on_matplotlibs_font_logger():
    log.setup(0)
    log.setup(0)
    filters = logging.getLogger(log.FONTS).filters
    assert len([f for f in filters if isinstance(f, log._Once)]) == 1


def test_a_font_warning_matplotlib_repeats_is_shown_once(caplog, monkeypatch):
    fonts = logging.getLogger(log.FONTS)
    monkeypatch.setattr(fonts, "filters", [log._Once()])  # a filter that has let nothing through
    # matplotlib says this for every text of every draw that names a missing font.
    with caplog.at_level(logging.DEBUG, logger=log.FONTS):
        for family in ("Arial", "Arial", "Helvetica", "Arial"):
            fonts.warning("findfont: Font family %r not found.", family)
        # Lines below a warning are not held back: someone asked for them.
        fonts.debug("findfont: Matching sans.")
        fonts.debug("findfont: Matching sans.")
    assert [r.getMessage() for r in caplog.records if r.name == log.FONTS] == [
        "findfont: Font family 'Arial' not found.",
        "findfont: Font family 'Helvetica' not found.",
        "findfont: Matching sans.",
        "findfont: Matching sans.",
    ]


def test_a_draw_with_a_missing_font_writes_one_line_to_stderr():
    # A figure whose texts name a font no machine has, drawn twice in a process set up like the
    # command line's: matplotlib warns for every text of both draws.
    code = (
        "import matplotlib; matplotlib.use('Agg')\n"
        "import matplotlib.pyplot as plt\n"
        "from panelist import log\n"
        "log.setup(0)\n"
        "fig, ax = plt.subplots()\n"
        "ax.set_title('t', family=['No Such Font 1234', 'DejaVu Sans'])\n"
        "ax.set_xlabel('x', family=['No Such Font 1234', 'DejaVu Sans'])\n"
        "fig.canvas.draw(); fig.canvas.draw()\n"
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0
    assert r.stderr.count("findfont: Font family 'No Such Font 1234' not found.") == 1
