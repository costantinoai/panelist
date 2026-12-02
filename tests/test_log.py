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
