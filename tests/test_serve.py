"""The server's progress reports while a layout opens: steps, and which line of the user's code
runs."""

import io
import json
import time

from panelist import serve


def slow_step():
    time.sleep(0.6)  # stands in for a slow plotting function


def test_watch_reports_the_running_line_of_user_code(monkeypatch):
    monkeypatch.setattr(serve, "WATCH_EVERY_S", 0.1)
    out = io.StringIO()
    channel = serve.Channel(out)
    with channel.watch("Running fig.py"):
        slow_step()
    lines = [json.loads(x)["progress"] for x in out.getvalue().splitlines()]
    assert lines[0] == "Running fig.py"
    assert any(
        x.startswith("Running fig.py · test_serve.py:") and x.endswith("in slow_step")
        for x in lines
    )


def test_library_frames_are_skipped():
    import json as library_module  # standard library: never reported as the user's code

    frame = type(
        "F", (), {"f_code": library_module.dumps.__code__, "f_lineno": 1, "f_back": None}
    )()
    assert serve.user_frame(frame) is None


def test_installed_packages_are_skipped():
    code = compile(
        "pass", "/home/x/.local/lib/python3.12/site-packages/scipy/stats/_kde.py", "exec"
    )
    frame = type("F", (), {"f_code": code, "f_lineno": 1, "f_back": None})()
    assert serve.user_frame(frame) is None


def test_the_engine_reports_which_panelist_it_is():
    """Hosts can point at another tree (VS Code's panelist.pythonPath); the open render says which
    ran."""
    from pathlib import Path

    import panelist

    assert serve.ENGINE == {
        "version": panelist.__version__,
        "source": str(Path(panelist.__file__).resolve().parent),
    }
