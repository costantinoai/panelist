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


def test_requests_are_read_without_blocking_on_any_system():
    """The server asks whether a request is waiting before it does idle work. That must work on a
    pipe on every system (Windows cannot `select` on one): a waiting line is seen and handed out
    once, an empty pipe is not waited for, and a closed one ends the input."""
    import os

    # A pipe stands in for the host's end of stdin.
    read_end, write_end = os.pipe()
    requests = serve.Requests(read_end)
    # Nothing was sent: nothing waits, and asking does not block.
    t0 = time.perf_counter()
    assert requests.waiting(0.05) is False
    assert time.perf_counter() - t0 < 2
    # Two requests in one write, and the start of a third: the two full lines come out in order.
    os.write(write_end, b'{"id": 1}\n{"id": 2}\n{"id"')
    assert requests.waiting(2) is True
    assert requests.waiting() is True  # asking again does not lose the line
    assert requests.next() == '{"id": 1}'
    assert requests.next() == '{"id": 2}'
    assert requests.waiting(0.05) is False  # the third is not complete yet
    # The rest of the third line; then the host closes its end: the line, then the end of input.
    os.write(write_end, b": 3}\n")
    os.close(write_end)
    assert requests.next() == '{"id": 3}'
    assert requests.waiting(2) is True
    assert requests.next() is None
    os.close(read_end)


def test_the_server_answers_over_real_pipes_and_survives_idle_work():
    """`panelist serve` as the editors start it: a process with pipes. It opens a layout, takes a
    selection (which leaves idle work, so the loop asks whether a request is waiting), renders
    again and shuts down. On Windows the wait on the pipe used to end the server here."""
    import os
    import subprocess
    import sys
    import threading
    from pathlib import Path

    demo = Path(__file__).parent.parent / "examples" / "demo" / "panelist-layouts"
    layout = demo / "demo.layout.json"
    text = layout.read_text(encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "panelist.cli", "serve"],
        cwd=demo,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "MPLBACKEND": "Agg", "PYTHONDONTWRITEBYTECODE": "1"},
    )
    # A server that hangs must not hang the test run: it is stopped after two minutes.
    watchdog = threading.Timer(120, proc.kill)
    watchdog.start()

    def ask(request_id: int, method: str, params: dict | None = None) -> dict:
        """Send one request and return its answer, passing over progress lines."""
        line = json.dumps({"id": request_id, "method": method, "params": params or {}})
        proc.stdin.write(line.encode("utf-8") + b"\n")
        proc.stdin.flush()
        while True:
            answer = proc.stdout.readline()
            # No line: the server ended. Its error output says why.
            assert answer, proc.stderr.read().decode("utf-8", "replace")[-2000:]
            message = json.loads(answer)
            if message.get("id") == request_id:
                return message

    try:
        opened = ask(1, "open", {"path": str(layout), "text": text, "width_px": 600})
        assert "result" in opened, opened
        # A selection: the server now has a background to draw when no request is waiting.
        assert "result" in ask(2, "prepare", {"names": ["panel_a"]})
        time.sleep(1.0)  # the idle work runs in this pause
        again = ask(
            3, "update", {"text": text, "width_px": 600, "have": opened["result"]["picture"]}
        )
        assert "result" in again, again
        assert ask(4, "shutdown")["result"] == "bye"
        assert proc.wait(timeout=30) == 0
    finally:
        watchdog.cancel()
        proc.kill()
        proc.wait()
        # Close our ends of the pipes, so nothing is left open when the test ends.
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream.close()
