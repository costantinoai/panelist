"""panelist command line: validate | compile | inspect | apply | styles | serve | new | edit.

Every subcommand is one function, registered with `@command` together with its help text and its
arguments, so a command's interface and what it does sit in one place. Heavy imports (matplotlib,
Qt) happen inside the commands that need them: `panelist validate` starts without either.
"""

from __future__ import annotations

import argparse
import functools
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple


class Command(NamedTuple):
    """One subcommand: its help line, its arguments (each the positional and keyword arguments of
    `ArgumentParser.add_argument`) and the function that runs it and returns the exit code."""

    help: str
    arguments: tuple[tuple[tuple, dict], ...]
    run: Callable[[argparse.Namespace], int]


COMMANDS: dict[str, Command] = {}  # by name; "styles new" is the subcommand `new` of `styles`


def arg(*names, **options) -> tuple[tuple, dict]:
    """One argument of a command, written as for `ArgumentParser.add_argument`."""
    return names, options


def command(name: str, help: str, *arguments: tuple[tuple, dict]):
    """Register the function as the subcommand `name` (a name with a space is a subcommand of the
    first word)."""

    def register(fn: Callable[[argparse.Namespace], int]):
        """Store the function under the command's name."""
        # The function itself is returned unchanged: it can still be called and tested directly.
        COMMANDS[name] = Command(help, arguments, fn)
        return fn

    return register


# Every command that draws a script's figure takes this one.
FIGURE = arg("--figure", help="which figure, for a script that draws several (its saved name)")


def reports_layout_errors(fn: Callable[[argparse.Namespace], int]):
    """A layout document with problems is not a crash: every problem is printed by JSON path and the
    exit code is 2. A script whose figure still has to be chosen says which there are: 1."""

    @functools.wraps(fn)
    def run(args: argparse.Namespace) -> int:
        """Run the command; a layout with problems or a missing choice is reported, not raised."""
        from .document import LayoutDocumentError
        from .scripts import FigureChoice

        try:
            return fn(args)
        except LayoutDocumentError as e:
            # The error's text is the full list of problems, one per line, each with its JSON path.
            print(e, file=sys.stderr)
            return 2
        except FigureChoice as e:
            # The figures to choose from, one per line (the VS Code extension reads them).
            print(e, file=sys.stderr)
            return 1

    return run


@command("validate", "check a layout document", arg("layout"))
@reports_layout_errors
def validate(args: argparse.Namespace) -> int:
    """Load the layout: loading checks everything and reports every problem at once."""
    from .document import load

    # A layout with problems raises here; the decorator above prints them and returns 2.
    load(args.layout)
    print(f"{args.layout}: valid")
    return 0


@command(
    "compile",
    "write the plain-matplotlib layout module (a folder: every layout in it, with one shared runtime)",
    arg(
        "layout",
        help="a .layout.json, or a folder: every *.layout.json in it, sharing one runtime module",
    ),
    arg(
        "-o",
        "--output",
        help="output .py (default: <layout name>_layout.py beside the figure script for a layout "
        "in panelist-layouts/, else next to the JSON; dots as _)",
    ),
    arg(
        "--runtime",
        metavar="MODULE",
        help="write the helpers once to MODULE.py beside the output and import "
        "them, instead of copying them into every layout module; on by default (MODULE panelist_runtime) "
        "when panelist_runtime.py is already there",
    ),
)
@reports_layout_errors
def compile_layouts(args: argparse.Namespace) -> int:
    """Compile one layout, or every layout of a folder, to its module. Nothing is written unless all
    of it can be."""
    from .layouts import SUFFIX, module_path
    from .publish import DEFAULT_RUNTIME, CompileRefused, plan, plan_one, write_all

    src = Path(args.layout)
    # Plan first: every layout is compiled and every destination checked before a single file is
    # touched.
    try:
        if src.is_dir():
            # A folder: each layout to its own module, all importing one shared runtime.
            # -o names a single file, which makes no sense for several layouts.
            if args.output:
                print(
                    "-o names one module; with a folder every layout is compiled to its own",
                    file=sys.stderr,
                )
                return 1
            # Sorted, so the same folder is always compiled in the same order.
            layouts = sorted(src.glob(f"*{SUFFIX}"))
            if not layouts:
                print(f"no *{SUFFIX} in {args.layout}", file=sys.stderr)
                return 1
            outputs = [module_path(p) for p in layouts]
            files = plan(layouts, outputs, args.runtime or DEFAULT_RUNTIME)
        else:
            # One layout: self-contained, unless a shared runtime is asked for or already lies
            # beside the output (publish.plan_one, the rule the editor's Compile uses too).
            files = plan_one(src, Path(args.output) if args.output else None, args.runtime)
    except CompileRefused as e:
        # For example a destination that holds a file panelist did not generate: it is never written
        # over.
        print(e, file=sys.stderr)
        return 1
    # Then write: all files are swapped in, or none.
    write_all(files)
    for path, _ in files:
        print(f"wrote {path}")
    return 0


@command(
    "inspect",
    "list the bindable objects of a script's figure",
    arg("script", help="a figure script, or an adapter (a .py file with build())"),
    FIGURE,
)
@reports_layout_errors
def inspect(args: argparse.Namespace) -> int:
    """Draw the script's figure and list what a layout can bind in it."""
    from .inventory import format_inventory, inventory
    from .sources import build_figure, source_of

    # Run the plotting code; only the figure matters here, not the names of its targets.
    fig, _ = build_figure(source_of(args.script, args.figure))
    # Every Axes, figure text and legend, with its position: what a layout's `targets` can name.
    print(format_inventory(inventory(fig)))
    return 0


@command(
    "apply",
    "draw the script's figure, apply the layout, save it",
    arg("layout"),
    arg("script", help="a figure script, or an adapter (a .py file with build())"),
    FIGURE,
    arg(
        "-o",
        "--output",
        required=True,
        help="figure file to write (.pdf/.png/.svg/.tiff); fonts are embedded",
    ),
    arg(
        "--dpi",
        type=float,
        default=300,
        help="resolution for raster formats and images (default 300)",
    ),
)
@reports_layout_errors
def apply(args: argparse.Namespace) -> int:
    """Build the figure, apply the layout through the same generated code a script would import, and
    save it."""
    from .apply import apply_document
    from .document import load
    from .export import save
    from .sources import build_figure, source_of

    # The figure as the plotting code draws it, with the objects the layout names. Of several
    # figures it is the one the layout is for, unless another is asked for.
    chosen = args.figure or load(args.layout).get("source", {}).get("figure")
    fig, targets = build_figure(source_of(args.script, chosen))
    # The layout is compiled and that compiled module is run: exactly what a published script does.
    apply_document(args.layout, fig, targets)
    # The output's suffix chooses the format (.tif is the same as .tiff).
    fmt = Path(args.output).suffix.lower().lstrip(".")
    save(fig, Path(args.output), "tiff" if fmt == "tif" else fmt, args.dpi)
    print(f"wrote {args.output}")
    return 0


@command("styles", "the style presets: list them (default), start one, check one")
def styles(args: argparse.Namespace) -> int:
    """List every style preset found (built-in, then the user's), and every preset file that is
    broken."""
    from .styles import load_presets, user_dirs

    found = load_presets()
    indent = f"{'':<16} "  # detail lines sit under the preset's name
    for p in found["presets"]:
        # One line per preset: its id, its name, and where it comes from.
        print(
            f"{p['id']:<16} {p['name']}" + ("  (built-in)" if p["builtin"] else f"  ({p['path']})")
        )
        # A journal preset says which guide its values follow and when that guide was read.
        if p.get("source"):
            print(f"{indent}source: {p['source']} (checked {p.get('checked', '?')})")
        # What the preset sets beyond text styles: the figure's look, and the journal's page sizes.
        if p.get("look"):
            print(f"{indent}look: " + ", ".join(f"{k} {v}" for k, v in p["look"].items()))
        if p.get("page"):
            pg = p["page"]
            sizes = ", ".join(f"{k} {v:g} mm" for k, v in pg["widths_mm"].items())
            tall = f"; max height {pg['max_height_mm']:g} mm" if "max_height_mm" in pg else ""
            print(f"{indent}widths: {sizes}{tall} ({pg.get('source') or 'no source'})")
    print("your own presets: one .json file each in " + ", ".join(str(d) for d in user_dirs()))
    # A preset file that could not be read is not silently missing from the list: it is named, and
    # the exit code says something is wrong.
    for e in found["errors"]:
        print(e, file=sys.stderr)
    return 1 if found["errors"] else 0


@command(
    "styles new",
    "write a starter preset in your styles folder (never overwrites)",
    arg("id", help="the preset's id, also its file name (letters, digits, - and _)"),
    arg(
        "--from",
        dest="base",
        metavar="PRESET",
        help="start from this preset (its source and dates emptied)",
    ),
    arg("--dir", help="the folder to write to (default: your first styles folder)"),
)
def styles_new(args: argparse.Namespace) -> int:
    """Write a starter preset file and say how to check it."""
    from .styles import new_preset

    try:
        path = new_preset(args.id, args.base, args.dir)
    except ValueError as e:
        # Refused: the id is a built-in's, the file exists already, or the preset to start from is
        # unknown.
        print(e, file=sys.stderr)
        return 1
    print(f"wrote {path}\nedit it, then: panelist styles check {path}")
    return 0


@command(
    "styles check",
    "check preset files: every problem by JSON path, fonts not installed here",
    arg("files", nargs="+"),
)
def styles_check(args: argparse.Namespace) -> int:
    """Check each preset file; a file with problems has them all on stderr, a valid one its notes on
    stdout."""
    from .styles import check_file

    bad = False
    for f in args.files:
        # Problems make the file invalid; notes (a font not installed here, an empty source) do not.
        errs, notes = check_file(Path(f))
        for line in errs + notes:
            print(line, file=sys.stderr if errs else sys.stdout)
        if not errs:
            print(f"{f}: valid")
        bad |= bool(errs)
    # One bad file is enough for a failing exit code; every file is still checked.
    return 1 if bad else 0


@command("serve", "editor backend: JSON lines on stdin/stdout")
def serve(args: argparse.Namespace) -> int:
    """Run the editor backend until its host closes it."""
    from .serve import main as serve_main

    return serve_main()


@command(
    "new",
    "write a first layout for a figure script: <script dir>/panelist-layouts/<name>.layout.json",
    arg("script", help="the plotting script as it is, or an adapter (a .py file with build())"),
    FIGURE,
    arg("--print", action="store_true", help="print the layout instead of writing it"),
)
@reports_layout_errors
def new(args: argparse.Namespace) -> int:
    """Write (or print) the starter layout of a figure script: the page and targets as the script
    draws them."""
    import json

    from .files import write_atomic
    from .layouts import default_layout, starter

    # Draw the script's figure once and describe it: the page as large as the figure, every object a
    # target.
    text = json.dumps(starter(Path(args.script), args.figure), indent=1) + "\n"
    # --print: the editor asks for the text only (it shows a new layout unsaved); nothing is
    # written.
    if args.print:
        sys.stdout.write(text)
        return 0
    # Else it goes to the script's own layouts folder.
    out = default_layout(Path(args.script), args.figure)
    if out.exists():  # a layout is the user's work: never written over
        print(f"{out} already exists", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(out, text)
    print(f"wrote {out}")
    return 0


@command(
    "edit",
    "open a layout (or a figure script's layout, made unsaved when missing) in a window",
    arg(
        "layout", help="a .layout.json, or a figure script: its panelist-layouts/<name>.layout.json"
    ),
    FIGURE,
    arg(
        "--python",
        default=sys.executable,
        help="Python that can import the plotting code and panelist",
    ),
    arg("--pythonpath", default="", help="extra PYTHONPATH for that Python"),
)
@reports_layout_errors
def edit(args: argparse.Namespace) -> int:
    """Open the standalone editor window on the layout."""
    from .paths import CANVAS

    # Without the built canvas the window would have nothing to show: say how to build it, instead
    # of failing later on a missing file.
    if not (CANVAS / "index.html").exists():
        print(
            f"the editor's canvas is not built ({CANVAS} has no index.html): in a clone of the "
            "repository run `npm ci && npm run build` in editor/",
            file=sys.stderr,
        )
        return 1
    # Imported here: this is the only command that needs Qt.
    from .editor_window import main as edit_main

    return edit_main(args.layout, args.python, args.pythonpath, args.figure)


def parser() -> argparse.ArgumentParser:
    """The argument parser built from the registered commands."""
    ap = argparse.ArgumentParser(prog="panelist")
    # Given before the subcommand (`panelist -v edit fig.py`): how much panelist says on stderr
    # about what it does.
    ap.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="log what panelist does to stderr (-v: steps and timings, -vv: every request)",
    )
    top = ap.add_subparsers(dest="cmd", required=True)
    parsers: dict[str, argparse.ArgumentParser] = {}
    nested: dict[str, argparse._SubParsersAction] = (
        {}
    )  # a command's own subcommands, made on first use
    for name, cmd in COMMANDS.items():
        # "styles new" is the subcommand `new` of the command `styles` (registered before it).
        parent, _, leaf = name.rpartition(" ")
        if parent:
            # The parent's own subcommands are optional: `panelist styles` alone still lists the
            # presets.
            if parent not in nested:
                nested[parent] = parsers[parent].add_subparsers(dest=f"{parent}_cmd")
            parsers[name] = nested[parent].add_parser(leaf, help=cmd.help)
        else:
            parsers[name] = top.add_parser(name, help=cmd.help)
        # The command's own arguments, exactly as written beside its function.
        for names, options in cmd.arguments:
            parsers[name].add_argument(*names, **options)
        # Each parser stores its function as `run`; the innermost subcommand given is the one that
        # runs.
        parsers[name].set_defaults(run=cmd.run)
    return ap


def main(argv=None) -> int:
    """Parse the command line and run the subcommand it names; returns the exit code."""
    args = parser().parse_args(argv)
    # Logging first, so the command itself can already log (imported here: `panelist --help` needs
    # none of it).
    from .log import setup

    setup(args.verbose)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
