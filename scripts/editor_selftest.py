"""Run the editor's own self-test on a copy of the testbed figure, in one of its two hosts.

    python scripts/editor_selftest.py window                        # the standalone window
    python scripts/editor_selftest.py vscode --vscode /path/to/code # the extension built in editor/

The self-test drives the real editor (select, move, resize, align, group) and ends with Save and
compile. This script starts the host, waits for it to end and reads the result: exit code 0 when the
self-test reported no error and the layout's module was written, 1 otherwise.

It needs a display. On Linux run it on a virtual one, never on a desktop in use:

    xvfb-run -a -s "-screen 0 1600x1000x24" python scripts/editor_selftest.py window

`window` needs panelist with its editor extra in the Python that runs this script, and the built
canvas. `vscode` needs the built extension (`npm run build` in editor/) and the path of the VS Code
program itself (not the `code` command-line wrapper); the Python given with `--python` draws the
figure and needs only matplotlib and numpy, since the extension carries panelist.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTBED = ROOT / "examples" / "testbed"  # the figure every change is tested on
LAYOUT = "testbed.full.layout.json"  # its layout that uses every layout key


def copy_of_testbed(work: Path) -> Path:
    """Copy the testbed figure into `work` and return the layout to open there: the self-test saves
    and compiles, and the repository's own files must stay as they are."""
    figure = work / "testbed"
    shutil.copytree(TESTBED, figure, ignore=shutil.ignore_patterns("__pycache__", "*_layout.py"))
    return figure / "panelist-layouts" / LAYOUT


def window_command(layout: Path) -> tuple[list[str], dict[str, str]]:
    """The command that opens `layout` in the standalone window, and the variables it needs."""
    return [sys.executable, "-m", "panelist.cli", "-v", "edit", str(layout)], {}


def vscode_command(
    layout: Path, work: Path, program: str, python: str
) -> tuple[list[str], dict[str, str]]:
    """The command that opens `layout` in VS Code with the extension built in editor/, and the
    variables it needs. VS Code gets its own empty profile in `work`, so no setting or extension of
    the person running this takes part."""
    profile = work / "profile"
    settings = profile / "User" / "settings.json"
    settings.parent.mkdir(parents=True)
    # The Python that draws the figure, and nothing that asks a question or reaches the network.
    settings.write_text(
        json.dumps(
            {
                "panelist.python": python,
                "security.workspace.trust.enabled": False,
                "telemetry.telemetryLevel": "off",
                "update.mode": "none",
                "extensions.autoUpdate": False,
            },
            indent=1,
        ),
        encoding="utf-8",
    )
    command = [
        program,
        str(layout.parents[1]),
        f"--extensionDevelopmentPath={ROOT / 'editor'}",
        f"--user-data-dir={profile}",
        f"--extensions-dir={work / 'extensions'}",
        "--disable-gpu",
    ]
    # Chromium's sandbox needs rights a Linux test machine often does not give.
    if sys.platform.startswith("linux"):
        command.append("--no-sandbox")
    return command, {"PANELIST_SELFTEST_FILE": str(layout)}


def report(result_file: Path) -> int:
    """Print what the self-test reported and return the exit code: 0 when it passed and the module
    it compiled exists."""
    # No result: the host ended (or was stopped) before the self-test finished.
    if not result_file.is_file():
        print("FAILED: the editor ended without a self-test result")
        return 1
    result = json.loads(result_file.read_text(encoding="utf-8"))
    # The parts that say what ran and how it ended; the timings stay in the file.
    for key in ("host", "python", "python_from", "step", "error", "compiled", "compile_error"):
        if key in result:
            print(f"{key}: {result[key]}")
    # The self-test itself failed, or its Save and compile was refused: show everything it
    # measured up to there, which says how far it came.
    if result.get("error") is not None or result.get("compile_error") is not None:
        print(json.dumps(result, indent=1))
        print("FAILED: the self-test reported an error")
        return 1
    # It passed: the module it says it wrote must be there.
    written = [Path(p) for p in result.get("compiled") or []]
    if not written or not all(p.is_file() for p in written):
        print("FAILED: no compiled module was written")
        return 1
    print("PASSED")
    return 0


def main() -> int:
    """Read the arguments, run the chosen host on a copy of the testbed and report the result."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("host", choices=["window", "vscode"], help="which editor host to run")
    parser.add_argument("--vscode", help="the VS Code program (for the host vscode)")
    parser.add_argument(
        "--python", default=sys.executable, help="the Python that draws the figure in VS Code"
    )
    parser.add_argument("--work", help="an empty or new folder to work in (default: a new one)")
    parser.add_argument("--timeout", type=float, default=300, help="seconds before giving up")
    args = parser.parse_args()
    # A display is needed; on Linux its absence would otherwise show as an unclear crash.
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        print("no display: run this under xvfb-run (see the top of this file)")
        return 1
    if args.host == "vscode" and not args.vscode:
        parser.error("the host vscode needs --vscode <the VS Code program>")
    # A work folder of its own: the figure's copy, the result and (VS Code) the profile.
    work = Path(args.work).resolve() if args.work else Path(tempfile.mkdtemp(prefix="panelist-"))
    work.mkdir(parents=True, exist_ok=True)
    layout = copy_of_testbed(work)
    result_file = work / "selftest.json"
    # The host's command, and the variables that make it run the self-test and end with a compile.
    if args.host == "window":
        command, extra = window_command(layout)
    else:
        command, extra = vscode_command(layout, work, args.vscode, args.python)
    env = {
        **os.environ,
        **extra,
        "PANELIST_SELFTEST_OUT": str(result_file),
        "PANELIST_SELFTEST_COMPILE": "1",
    }
    # Run it to its end; a host that hangs is stopped, and the missing result is the failure.
    print("running:", " ".join(command))
    try:
        code = subprocess.run(command, env=env, timeout=args.timeout).returncode
        print(f"the editor ended with exit code {code}")
    except subprocess.TimeoutExpired:
        print(f"the editor did not end within {args.timeout:g} s and was stopped")
    return report(result_file)


if __name__ == "__main__":
    sys.exit(main())
