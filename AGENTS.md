# panelist: guide for agents

This file is for an agent (or a person) asked to work with panelist: to install it, to lay out someone's matplotlib figure with it, or to change panelist itself. Read it before you run or change anything. The first sections are about using the tool; "Changing panelist itself" and what follows it are for work on this repository. `README.md` is the introduction for people.

## What panelist is

panelist lays out multi-panel matplotlib figures from a separate layout file.

- A layout is a versioned JSON document (`<fig>.layout.json`). It holds the page size, the panels bound by name, groups, layout grids, text styles by role, the figure's look (palette, lines, axes, what is shown), and texts and shapes the layout owns (such as panel letters).
- `panelist compile` turns it into `<fig>_layout.py`. That module uses plain matplotlib only.
- A canvas editor edits the layout with the mouse. It runs as a standalone window or as a VS Code custom editor.

Three guarantees. A change that breaks one of them is a bug:

1. **Scripts stay unchanged.** panelist never writes to the user's plotting script.
2. **The script opts in.** The script adopts a layout only by calling the compiled `apply_layout(fig, targets=...)`.
3. **The published figure needs only matplotlib.** It runs with matplotlib and the script's own dependencies, never panelist. A layout compiled with `--runtime` also needs the generated runtime module beside it (plain matplotlib, written by the same compile).

`apply_layout` is also:

- **strict:** every target is checked before anything changes. A missing, unknown, wrong-type, duplicate or foreign-figure target raises `LayoutBindingError`, and the figure is left untouched.
- **idempotent:** a second call changes nothing.
- **deterministic:** the same document always compiles to the same bytes.

## Install

panelist is on PyPI. The library and the command line need Python ≥ 3.10 and matplotlib 3.10 or 3.11:

```bash
pip install panelist      # in the Python environment that runs the user's plotting code
pip install -e .          # or from a clone of this repository (needed to change panelist itself)
```

Install it into the environment that can import the user's plotting code: panelist draws the figure by running that code.

Check the install (neither command writes anything):

```bash
panelist styles                                                    # lists the built-in presets: elsevier, nature, panelist, plos-one
panelist validate examples/demo/panelist-layouts/demo.layout.json  # in a clone: prints "...: valid"
```

`inspect`, `new`, `validate`, `apply`, `compile` and `styles` need nothing more, and no display. The editor (`panelist edit`, or the VS Code extension) also needs:

- PySide6 with QtWebEngine (the standalone window only). With pip: `pip install "panelist[editor]"`, from a clone `pip install -e ".[editor]"` (tested with PySide6 6.12 from PyPI). From conda-forge: `pyside6 qt6-webengine` (tested with 6.11). Use one of the two in an environment, never both: pip's Qt inside a conda environment that has its own Qt crashes at start.
- The canvas. The package on PyPI and the `.vsix` of a release carry it. In a clone it is built once, with Node.js (tested with Node 22):

```bash
cd editor && npm ci && npm run build      # writes editor/dist/ (the VS Code extension) and src/panelist/canvas_dist/ (the window's canvas)
```

The VS Code extension is installed from a release or from the same build: see "The editor".

`environment.yml` is the tested conda environment with all of it, the developer tools included: `mamba env create -f environment.yml`.

The editor window may run in one Python and draw the figure with another: `panelist edit fig.py --python /path/to/project/python`. That Python must import the plotting code and panelist; `--pythonpath` adds folders to its `PYTHONPATH`.

## Where things are saved

Everything a figure needs lives in the user's project, beside the script that draws it. Nothing of a user's figure belongs in the panelist repository.

| what | where | written by |
|---|---|---|
| a layout | `<script dir>/panelist-layouts/<script name>.layout.json` | `panelist new`, the editor's Save, an agent |
| another layout of the same figure | `<script dir>/panelist-layouts/<script name>.<variant>.layout.json` (one word) | the editor's switcher, an agent |
| the compiled module | `<script dir>/<script name>_layout.py` (a variant: `<script name>_<variant>_layout.py`), so the script imports it plainly; for a layout that is not in a `panelist-layouts/` folder, beside the layout; `-o` names another file | `panelist compile` |
| the shared runtime | `panelist_runtime.py` beside the compiled modules | `panelist compile <folder>`, or `--runtime` |
| an exported figure | the editor: `<script dir>/<script name>.pdf` (or `.png`, `.svg`, `.tiff`; a variant: `<script name>_<variant>.pdf`); `panelist apply -o` writes where you say | the editor's Export, `panelist apply` |
| a project's style presets | `<script dir>/panelist-layouts/presets/<id>.json` | `panelist styles new <id> --dir ...` |
| the user's own style presets | the folders in `$PANELIST_STYLES`, else `$XDG_CONFIG_HOME/panelist/styles` (default `~/.config/panelist/styles`) | `panelist styles new <id>` |
| the built-in presets | `src/panelist/presets/` in the clone | panelist's own: leave them alone for a user's figure |
| the editor's build | `editor/dist/` in the clone (the VS Code extension: `extension.js`, `canvas.js`, `index.html`), `editor/bundled/libs/panelist/` (the Python package the extension carries: a copy of `src/panelist/` without the canvas) and `src/panelist/canvas_dist/` (the canvas the standalone window shows; part of the installed package). None is in git | `npm run build` in `editor/` |
| the extension package | `editor/panelist-editor-<version>.vsix` (not in git) | `npm run package` in `editor/` |

What is not saved anywhere: ruler guides, the selection and the zoom (kept for the session), and edits made in the editor until Save (Ctrl+S). panelist writes no log file: its log lines go to stderr (`panelist -v ...`).

What to put in the user's version control: the layouts and the project's presets always. The compiled modules and `panelist_runtime.py` are generated, yet the script imports them: commit them when the figure must run where panelist is not installed, otherwise run `panelist compile` as a build step. Ask the user which.

## Lay out a figure for a user

The steps below work from a terminal alone. The editor is for the user: an agent starts it, the user arranges the figure with the mouse and saves, and the agent carries on from the saved layout.

What each route covers:

- *From a terminal* (steps below): the page size, each plot at an exact rectangle in mm, groups, text styles and presets, the look, ticks, limits, legends, single lines, texts and shapes one by one, what is hidden, the z-order; then a picture to look at, and the compiled module.
- *Only in the editor*: everything that needs to know how large things are drawn. Fitting panels into layout grids, snapping, rearranging the grid or scaling the plots for a journal's column width, trimming the page to its content, cropping a plot at the same data scale, "Add a, b, c…" and the journal Check. That logic is in the canvas (TypeScript); there is no terminal command for it. For these, open the editor for the user.

1. **Leave the plotting code as it is.** panelist never writes to it, and neither should you, apart from the one call in step 8, which the user agrees to.
2. **Give panelist the figure.** Two ways:
   - *The plotting script as it is.* panelist runs it as `python fig.py` would (in its own folder, which is first on the import path, as `__main__`, with no arguments and matplotlib's default settings), holds `savefig` and `show` so that no figure is written or shown, and names every plot, text and legend itself: `ax1`, `ax2`, … in the order they are made (a plot's label when it has a plain one, as `subplot_mosaic` sets it), `ax1.cbar`, `ax1.twin`, `ax1.inset`, `ax1.legend`, `suptitle`, `text1`, `legend`. Everything else the script does, it does. When it draws several figures, choose one with `--figure NAME`: the name of the file it is saved to (`fig2.pdf`: `fig2`), else its label (`plt.figure("maps")`), else `figure1`; without the option panelist lists them and stops.
   - *An adapter*, to choose the figure and the names yourself: a small `.py` file with `build() -> (fig, targets)`. It draws the figure with the user's own code and returns it with the objects the layout may move: `targets` maps the names the layout uses to artists (Axes, figure texts, legends). A script that already has such a `build()` is its own adapter (`examples/demo/demo_figure.py`). `panelist.adapters` has helpers adapters share:
     - `capture(draw, intercept=[(module, "save")])` runs plotting code that saves or shows its figure and returns that figure while writing nothing (savefig, show, close and the functions you name are held for the run);
     - `targets_by_letter(fig, letter=letter_by_size(8), head=head_by_size({...}, above=0.95))` names every Axes, figure text and legend by the panel letter above-left of it (`<letter>.ax00`, `<letter>.t_<slug>`, `head`, `legend<i>`), so the names stay the same while the plotting code changes.

     An adapter runs only for the editor and the command line, so it may import panelist; the published figure never does.
3. **See what the figure has**: `panelist inspect fig.py` (a script or an adapter) prints the page size and every Axes with its frame in page mm, what it draws and its texts.
4. **Start the layout**: `panelist new fig.py` writes `panelist-layouts/fig.layout.json` beside it (the page and targets as the script draws them; it never overwrites); with `--figure fig2`, `fig.fig2.layout.json`. The layout names its script or adapter in `source`, relative to the layout file.
5. **Change the layout.** Three ways, all of them only ever change that one file:
   - *The user, in the editor*: `panelist edit fig.py` (needs a display). Tell the user what to do there; "The editor" below lists the gestures.
   - *Scripted edits*, the same operations the editor sends, each one validated and refused as a whole when it does not hold:

     ```python
     from pathlib import Path
     from panelist.document import dump, load
     from panelist.edits import apply_edit

     path = Path("panelist-layouts/fig.layout.json")
     doc = load(path)
     doc = apply_edit(doc, {"op": "batch", "edits": [
         {"op": "set_page", "width_mm": 180, "height_mm": 110},
         {"op": "place_axes", "target": "a", "rect_mm": [18, 10, 66, 34]},        # the Axes frame: x, y, width, height
         {"op": "set_styles", "roles": {"tick_label": {"size": 6}}, "apply_to": "all"},
         {"op": "set_text", "text": {"id": "letter_a", "text": "a", "role": "panel_letter",
                                     "anchor": {"target": "a", "point": [0, 1], "offset_mm": [-12, -2]}}},
     ]})
     path.write_text(dump(doc))
     ```

     Every operation and its keys are listed at the top of `src/panelist/edits.py`.
   - *By hand*, following "Layout document (schema 1)" below.

   Lengths are page millimetres from the top-left corner, y down. Place plots with `place` (`place_axes`): `rect_mm` is the Axes frame, without its labels. Leave `grids` to the editor: a grid is editor data, the canvas computes where each panel goes and stores that as `place` and `offsets`, so a grid written by hand moves nothing.
6. **Check it**: `panelist validate fig.layout.json` reports every problem by its JSON path (exit code 2 when there is one).
7. **Look at it**: `panelist apply fig.layout.json fig.py -o preview.png --dpi 150` saves the figure through the same generated code the published figure uses. Open the picture, then repeat steps 5 to 7.
8. **Compile and adopt**: `panelist compile fig.layout.json` writes `fig_layout.py` beside the script. The plotting script then adopts the layout with one call, which is the user's change to make or to approve:

   ```python
   from fig_layout import apply_layout, targets          # a plain script: the module finds the targets
   apply_layout(fig, targets(fig))
   fig.savefig("fig.pdf")
   ```

   ```python
   from fig_layout import apply_layout                   # an adapter: its names, given by hand
   apply_layout(fig, targets={"a": ax_a, "b": ax_b, "a.legend": legend_a})
   fig.savefig("fig.pdf")
   ```

   The names in `targets=` are the layout's `targets`, all of them and no others: a script that gained or lost a plot is refused, and the figure left untouched. (Two plots that change places in the code are not noticed.) `targets(fig)` returns a plain dict, so one name can be given by hand: `{**targets(fig), "ax2": ax}`. While panelist runs a script that has adopted its layout, `apply_layout` does nothing: the editor starts from the script's own figure, also when the script has changed since.

The worked example is `examples/demo/`: a four-panel figure with made-up data, its layout in `examples/demo/panelist-layouts/demo.layout.json`.

## Commands

`panelist` is the one command; `python -m panelist.cli` is the same thing when the script is not on `PATH`. Every command takes `-h`. Results are printed on stdout, problems on stderr.

`panelist [-v | -vv] <command> ...`: `-v` goes before the command and logs what panelist does to stderr (`-v`: steps and timings; `-vv`: every backend request). Without it only warnings and errors are logged.

| command | what it does | writes |
|---|---|---|
| `panelist inspect SCRIPT [--figure NAME]` | Draws the figure of a script or an adapter and lists the page size and every Axes: its index, its frame `rect_mm=(x, y, w, h)` in page mm, what it draws (images, lines, collections, patches, a legend) and its title and axis labels. | nothing |
| `panelist new SCRIPT [--figure NAME] [--print]` | Draws the figure of `SCRIPT` (a plain script or an adapter) and makes its first layout: the page as large as the figure, every target with its type, the script named in `source`. A script that draws several figures and no `--figure`: lists their names, exit 1. `--print` prints the layout instead of writing it. | `<script dir>/panelist-layouts/<script name>.layout.json` (`<script name>.<figure>.layout.json`); exit 1 when that file exists (never overwrites) |
| `panelist validate LAYOUT` | Checks a layout document. Prints `LAYOUT: valid`, or every problem with its JSON path (`$.targets.a: ...`). | nothing; exit 2 when invalid |
| `panelist apply LAYOUT SCRIPT -o FILE [--figure NAME] [--dpi N]` | Draws the figure of a script or an adapter (of several the one the layout is for), applies the layout through the same generated code a script would import, and saves it. The suffix of `FILE` picks the format: `.pdf`, `.png`, `.svg`, `.tiff` (or `.tif`). Fonts are embedded as text. `--dpi` (default 300) is the resolution of raster formats and of images inside vector formats. | `FILE`, replaced without asking |
| `panelist compile LAYOUT [-o OUT.py] [--runtime MODULE]` | Writes the layout's plain-matplotlib module. By default `<layout name>_layout.py` (dots and dashes in the name become `_`), beside the figure script for a layout in `panelist-layouts/`, else next to the layout; `-o` names another file. Without `--runtime` the module holds its helpers itself (one file, nothing else needed). With `--runtime MODULE` the helpers are written once to `MODULE.py` beside the module and imported from there; when `panelist_runtime.py` already lies beside the output, that is done by default. A module name that is a Python keyword or not an identifier is refused. | the module (and the runtime); exit 1 when refused, 2 when the layout is invalid |
| `panelist compile FOLDER` | Compiles every `*.layout.json` in the folder, each to its own module, all sharing one `panelist_runtime.py`. `-o` is refused here. | the modules and `panelist_runtime.py` |
| `panelist styles` | Lists every style preset panelist sees (built-in, the project's, the user's): its id, name, where it comes from, the journal guide it follows and the date that guide was read, its page widths. Then the folders the user's own presets are read from. A preset file that is broken is named on stderr. | nothing; exit 1 when a preset file is broken |
| `panelist styles new ID [--from PRESET] [--dir DIR]` | Starts a preset file `ID.json` with `$schema` set (so JSON editors complete the keys). `--from` copies an existing preset (its source and dates emptied). `--dir` chooses the folder (default: the user's first styles folder); for a project use `--dir panelist-layouts/presets`. An id is letters, digits, `-` and `_`, and never a built-in's. | `DIR/ID.json`; exit 1 when it exists |
| `panelist styles check FILE...` | Checks preset files: every problem by its JSON path, fonts they name that are not installed here, and a journal preset without a source. | nothing; exit 1 when a file has a problem |
| `panelist edit LAYOUT_OR_SCRIPT [--figure NAME] [--python PY] [--pythonpath PATHS]` | Opens the standalone editor (see "The editor"). A `.layout.json` is opened as it is; a script opens its `panelist-layouts/<script name>.layout.json`, else the first layout in that folder that draws the script, else a new layout that stays unsaved until saved. `--python` is the Python that draws the figure (default: the one running panelist); `--pythonpath` adds folders to its `PYTHONPATH`. | the layout, on Save only |
| `panelist serve` | The editor's backend: one JSON request per line on stdin, one answer per line on stdout. The editor hosts start it; you rarely run it by hand. Its requests are listed at the top of `src/panelist/serve.py`. | what the editor saves or exports |

What `compile` will and will not write over (`publish.py`): a module is only ever written over an earlier generated module of its kind (a layout module, a runtime), never over a script, an adapter or any other file; two layouts that map to one module name are refused; every layout is compiled and every destination checked first, then all files are swapped in, or none.

Environment variables panelist reads:

| variable | meaning |
|---|---|
| `PANELIST_LOG` | a log level (`DEBUG`, `INFO`, `WARNING`) for a run without `-v`; a process panelist starts inherits it |
| `PANELIST_STYLES` | the folders of the user's own presets, separated like `PATH`; replaces the default folder |
| `XDG_CONFIG_HOME` | when `PANELIST_STYLES` is not set, the user's presets are in `$XDG_CONFIG_HOME/panelist/styles` (default `~/.config/panelist/styles`) |

## The editor

The editor is one canvas in two hosts. Both show the figure as the plotting code draws it, with the layout applied through the same generated code the published figure runs, and both change only the layout file.

What both hosts need: the canvas build (see Install), a layout that names its script or adapter in `source`, and a Python that can import the plotting code and matplotlib. That Python is started as `<python> -m panelist.cli serve` in the layout's folder with `PYTHONNOUSERSITE=1`, so packages installed with `pip install --user` are not seen. The standalone window needs panelist installed in that Python's environment. The VS Code extension carries the package itself and puts it first on that Python's import path, so nothing is installed with pip.

**The standalone window:** `panelist edit fig.py` or `panelist edit fig.layout.json` (PySide6 with QtWebEngine, and a display). Edits stay in the window until saved (Ctrl+S or the Save button); closing with unsaved layouts asks Save, Discard or Cancel. Undo and redo are the window's own, kept per layout.

**VS Code:** the extension is in `editor/` (`costantinoai.panelist-editor`). The release workflow publishes it to the VS Code Marketplace and to Open VSX once those jobs are switched on (see "Publishing a release"); every release carries its `.vsix`. Ways to get it:

- From the Extensions view, where it is listed: search for `panelist`.

- From a release: download `panelist-editor-<version>.vsix` from https://github.com/costantinoai/panelist/releases, then `code --install-extension panelist-editor-<version>.vsix`, or "Extensions: Install from VSIX…" in VS Code. `code --uninstall-extension costantinoai.panelist-editor` removes it.
- From a clone: `npm ci`, then `npm run package` in `editor/` builds the same file (the manifest, the icon, the built canvas and host, the Python package, and the license and README copied in). Do it again after pulling a new version.
- Without installing, from a clone: `npm ci && npm run build` in `editor/`, then `code --extensionDevelopmentPath=<clone>/editor <folder with the figure>`.

Files named `*.layout.json` then open on the canvas; "Reopen Editor With…" shows the JSON text instead. Save, undo and redo are VS Code's own. The extension's commands (Ctrl+Shift+P):

| command | what it does |
|---|---|
| panelist: New layout for this figure script | also in the Explorer's right-click menu on a `.py` file. Runs `panelist new` on the script and opens the layout; a script that draws several figures asks which one; a layout that is already there is opened as it is |
| panelist: Save and compile this layout | saves the open layout and writes its module, as `panelist compile LAYOUT` does (the canvas's own "Save and compile") |
| panelist: Install the panelist command (pip) | asks first, then runs `<python> -m pip install panelist==<the extension's version>` as a task in a terminal. Only for the command line: the editor does not need it |

Which Python draws the figure: the `panelist.python` setting when it is set; else the interpreter selected in the Python extension (`Python: Select Interpreter`), when that extension is installed; else `python3` (`python` on Windows). A message about a failed start names the Python that was used and where that choice came from. The settings (Settings, or `settings.json`):

| setting | default | meaning |
|---|---|---|
| `panelist.python` | empty | the Python that draws the figures: it must import the plotting code and matplotlib. Empty: the Python extension's selected interpreter, else `python3` |
| `panelist.importStrategy` | `useBundled` | `useBundled`: the panelist package the extension carries (always this editor's version). `fromEnvironment`: the panelist installed in that Python's environment |
| `panelist.pythonPath` | empty | extra `PYTHONPATH` for that Python, for example the folder of modules the figure script imports |

**Editor gestures:**

- Drag to move; arrow keys nudge (0.1 mm, Shift 1 mm); Shift-drag for straight moves; Alt to override snapping.
- Handles resize an Axes; with no edge to meet, a plot snaps to the width or height of any other plot in the figure (a guide says "= 70.0 mm wide"; Alt overrides).
- A readout at the bottom shows the pointer in page mm, and over a plot its data coordinates (log, symlog, logit and flipped axes too, through matplotlib's transforms with the parameters the render sends; `crop.ts` `transformOf`, `dataAt`, `readout`). A plot on another scale (function, asinh) has no readout and no crop.
- Double-click goes one level down: panel, then plot, then single elements; Esc or the Up button in Layers goes one level up. The breadcrumb above the layers tree (Figure › panel › plot) shows where you are; each part is clickable.
- Shift-click or drag a box to select several; right-click for arrange tools.
- With nothing selected the inspector shows the Page (width and height in mm, one-click journal widths) and Text styles.
- Alt+3 (or the T button) opens Text styles: a preset, all text a step larger or smaller, one font, and size, bold and italic per role.
- The inspector's Look section sets the figure's look with nothing selected, and a panel's or plot's override when one is selected: palette (picker), line, spine and tick widths, tick length and direction, spines and Despine, bar edges, and Script / Show / Hide for titles, axis labels, tick labels, legends, grid lines and colorbars.
- L, A, R, O, T draw a line, arrow, box, ellipse or text box (Shift: 45° steps, squares); a new one follows the panel under it. Drag a line's ends; Delete removes a shape or text. "Add a, b, c…" (the Page section's Letters row; "Add panel letters" in the palette) letters the panels a, b, c… in reading order and replaces old letters.
- C crops the selected plot (or a panel's only plot): drag its crop marks; Esc ends. The inspector's Reset crop undoes it. "Trim to content" (Page section: All, Width or Height) puts the page around everything plus 1 mm; drag the preview outline's handles to crop elsewhere. W moves / H moves (Page section) choose which page edge a typed width or height moves.
- Shift+R (or the ruler button) shows rulers along the top and left, in mm from the page's top-left corner. Drag a guide out of a ruler; drag it back onto its ruler, or right-click it, to remove it. Items snap to guides like to panel edges. Guides are editor aids: kept for the session, never stored in the layout.
- Shift+G (or the grid button) draws a grey mm grid over the figure (every 10 mm stronger; 5 or 10 mm when zoomed out).
- A selected layout grid shows all its properties in the inspector: rows and columns, gaps, each track's size in mm (the others share the rest), its position (page rect, anchor side and size, or the cell it splits) and each panel's cell and place in it. Drawing a grid opens it there.
- The inspector shows one folding section per topic (Page, Text styles, Look, Frame, …), divided by hairlines; inside a section every row is `prop(label, ...controls)` (`widgets.ts`): the label in one column, the controls beside it, so all controls start on one line; parts of a section (an axis, a line, a journal) get a `subhead`. Number fields have up/down buttons (shown on hover and focus) and take the wheel while focused (Shift: ×10). Menus show a command's short name (`splitTitle`: the title up to ": " or " ("), the full title as the tooltip; the palette shows the rest muted.
- Delete (or right-click › Delete) removes the selected shapes and texts, the selected grid, or a guide. What the script draws (plots, texts, legends; a panel: everything in it) is hidden through the layout (`hidden`), never taken out of the script: Layers keeps it, struck through, and its eye shows it again. A hidden item gives its room back: its panel's box is what is still drawn, a deleted panel keeps its grid cell but takes no room there (fitting and room checks skip it, `itemNamed` in `gridtool.ts`), the eye puts it back at its place in that cell (`showEdit`), its letter and other followers are deleted with it, and page plans, trimming and letters skip it.
- Text: selecting a text or a plot shows its Text (or Title, X label, Y label) box in the inspector; double-click a text or a plot on the canvas to type into it (Enter keeps it, Shift+Enter: new line). What the script draws is rewritten through the layout (`content`), never the script; an empty box or Reset gives the script's own text back. With nothing selected, the Page's Figure texts section lists the texts no target names (a suptitle, subfigure titles, `fig.text`); double-click one on the canvas to type into it.
- Edits stay in the editor until saved (Ctrl+S or the Save button). Closing the standalone window with unsaved layouts asks: Save, Discard or Cancel. VS Code asks itself.
- Ticks (inspector, a selected plot or a panel's only plot): X and Y (and Z for a 3D plot): the scale (linear, log, symmetric log, logit), Script / At most / Every / Values, the number format and decimals, labels per side, minor ticks; Reset gives the script's ticks back.
- Ctrl+E (or the export button, or the Page's Export section) saves the figure beside the script as PDF, PNG, SVG or TIFF at a chosen dpi (`export.py`): a fresh run of the script, in a process of its own (`_draw_apart`: plotting code can change what outlives its figure), through the same generated module, fonts kept as text (PDF/PS TrueType, SVG text). A file already there is replaced only after Replace it, and a file that appears while the figure is built is never replaced (rendered to a staged file, published in one step); only an image suffix is ever written.
- "Save and compile" (the Export section's Module part, or the palette) saves the layout and writes its module beside the script: `publish.compile_layout`, the plan and all-or-none write of `panelist compile LAYOUT` (one module; a shared `panelist_runtime.py` beside it is kept in use). The hosts only save and relay; a refusal (a file there that panelist did not generate) is shown as the error.
- "Connect inset" (palette, right-click) with two plots selected (a panel stands for its only plot) makes an inset shape: the smaller plot is the inset. It is never moved, scaled or made to follow a panel; its Stroke section sets colour, width and dash.
- Bring to front (Ctrl+Shift+]), Bring forward (Ctrl+]), Send backward (Ctrl+[), Send to back (Ctrl+Shift+[) and the right-click menu move the selection's z-order (`zorder.ts`): forward and backward pass the nearest overlapping item, front and back pass everything; a panel moves its plots and what follows it, keeping their order.
- A plot's Crop section also takes typed limits (X and Y from/to): the plot keeps its frame (`views` with `typed`); empty both ends or Reset limits gives the script's own back.
- The Page's Check section checks the shown figure against a preset with page widths or rules (`preflight.py`): the page width against the journal's widths, its height against the page depth, every drawn text against the rules (panel letters by their own cap), fonts asked for but not installed, content off the page; each issue on a target or owned text has Select. It reports and never changes the layout.
- Text colour and rotation: a selected Text's own (an override), a plot's colours per role (Text colours: title, axis labels, tick labels, notes), tick label rotation per axis in Ticks, and the layout's own texts' alignment, colour and rotation in their Text section (`set_override`, `set_text`).
- A plot's Series section (a selected plot, or a panel's only plot) sets each line's colour, style, width, marker and marker size (`set_series`); the drawn value shows until one is set.
- A selected legend's Legend section sets columns, frame (Script/On/Off), title and corner; Reset legend gives the script's back. Its title's size is the `legend_title` text role.
- Input made while an edit is being rendered (a press on the canvas, arrow keys, a command that changes the layout) is not dropped: it waits for the render and is then run on the new picture (the one queue in `later.ts`, used by `commands.ts` and `interact.ts`; `main.ts` runs it after each render). A command that changes no layout (a view, a tool, a panel) is marked `anytime` and runs at once.
- Ctrl+K opens the command palette; `?` lists every shortcut.

## When something goes wrong

Start with the same Python the editor or the script uses: `<python> -m panelist.cli validate fig.layout.json` and `<python> -m panelist.cli inspect adapter.py` separate a bad layout, a figure that does not build and a missing install. `panelist -v edit fig.py` (or `-vv`) shows on stderr what the window and its backend do, with timings and the backend's tracebacks.

| what you see | cause | what to do |
|---|---|---|
| `panelist: command not found` | panelist is not installed in the active environment | `pip install panelist` there (from a clone: `pip install -e <clone>`), or run `<python> -m panelist.cli ...` |
| `No module named 'panelist'` | the Python that draws the figure cannot import panelist | the window: install panelist into that environment, or `--python` and `--pythonpath`; a `pip install --user` copy is not seen. VS Code: only with `panelist.importStrategy` set to `fromEnvironment`; set it back to `useBundled`, or install panelist there |
| in VS Code: `panelist serve exited (1). ... No module named 'matplotlib'` on the canvas | the Python used is not the environment of the plotting code (the message names it) | pick the environment with `Python: Select Interpreter`, or give its path in `panelist.python` |
| in VS Code: `panelist could not start Python: ...` | no such interpreter (the message names it) | select an interpreter, or correct `panelist.python` |
| `No module named 'PySide6'` from `panelist edit` | the standalone window needs PySide6 with QtWebEngine | install `pyside6 qt6-webengine` (conda-forge), or use VS Code |
| `the editor's canvas is not built (...)` from `panelist edit` | a clone in which the canvas was never built | `cd editor && npm ci && npm run build` |
| a segmentation fault when the window starts | two Qt installations in one environment (PySide6 from pip in a conda environment that has Qt) | keep one: conda's `pyside6 qt6-webengine`, or pip's PySide6 in an environment without conda's Qt |
| `No module named '...'` for a module that lies beside the adapter | an adapter is loaded by its path; its folder is not put on the import path (a plain script's is) | add that folder: `--pythonpath DIR` for the window, `panelist.pythonPath` in VS Code, `PYTHONPATH=DIR` for the command line |
| `*.layout.json` opens as text in VS Code | the extension is not loaded | start VS Code in development mode or install the folder (see "The editor"); then "Reopen Editor With…" |
| `an adapter must define build() -> (fig, targets)` | the layout names a file as its adapter that has no `build()` | a plain script goes under `source.script` |
| `... draws several; choose one with --figure:` | the script draws more than one figure | one of the names listed; in a layout, `"source": {"script": "../fig.py", "figure": "fig2"}` |
| `... draws no figure` | the script saves, shows and leaves open none (a figure made without pyplot counts once it is saved) | check that it draws one when run with no arguments |
| `target 'x' is a ...: only Axes, Text and Legend can be bound` | `build()` returned something else in `targets` | return the Axes, the figure text or the legend itself |
| an import error or a traceback from the plotting code | the adapter runs the user's code: it failed, or its packages are not in this Python | run the adapter with the project's Python; fix it there |
| `the layout has no 'source'` | the editor and Export draw the figure through the file the layout names | add `"source": {"script": "../fig.py"}` (relative to the layout file; `adapter` for a file with `build()`) |
| `invalid layout document:` followed by `$.` paths (exit 2) | the layout breaks the schema | fix each path listed; "Layout document (schema 1)" has the rules |
| `LayoutBindingError` from `apply_layout` | the names or types passed in `targets=` are not the layout's; the message names each one and the figure was left untouched | pass exactly the layout's `targets` |
| `$.preset: no preset '...' (looked in ...)` | the layout follows a preset that is not installed here | put the preset file in one of the folders named, or remove `preset` |
| a refused compile (exit 1) | the destination holds a file panelist did not generate, or two layouts map to one module name | choose another output (`-o`), or rename a layout |
| matplotlib's `findfont` warnings | a text style names fonts that are not installed | `panelist styles check FILE` lists them; end every `family` list with `DejaVu Sans` |
| a figure that looks different from the editor | the script did not run the current module | compile again, and check the script imports that module and calls `apply_layout` before saving |

In VS Code the backend's stderr is not shown while it runs: when the backend stops, its last lines appear in the message on the canvas. To follow one live, open the same layout with `panelist -v edit`.

## Layout document (schema 1)

**Coordinates:** page millimetres, with the origin at the top-left corner, x to the right and y down.

| key | required | meaning |
|---|---|---|
| `panelist` | yes | schema version, `1` |
| `page` | yes | `{"width_mm", "height_mm"}`, each 1 to 5000 mm; the figure is resized to exactly this |
| `targets` | yes | `{name: {"type": "Axes" \| "Text" \| "Legend", "role"?}}`: the objects the script passes in `targets=`. Names use letters, digits, `_`, `-`, `.` |
| `source` | no | what draws the figure, relative to the layout file: `{"script": "../fig.py", "figure"?: name}` for a plain script (its targets named by the runtime's `_named`, which the compiled module offers as `targets(fig)`; `figure` when it draws several), or `{"adapter": "../adapter.py"}` for a file with `build()` |
| `layout_engine` | no | `"none"` (default: tight or constrained layout lays the figure out once, as its first draw would (`_lay_out`), and is then switched off so placements stay put) or `"keep"` (the script's engine stays on and lays out, at every draw, every plot the layout does not move; a moved one starts from where that engine shows it on this page and leaves its hands (`_past_engine`), and goes back to it without the move; a figure legend `outside` the plots keeps the room constrained layout reserves for it, moved or not. What the engine would move back is not moved, with a warning: any subplot of a tight layout, and a colorbar that constrained layout puts beside its plot) |
| `place` | no | `[{"target", "rect_mm": [x, y, w, h]}]`: absolute position of an Axes |
| `offsets` | no | `{target: [dx, dy]}` mm: a target's own move, added to its groups' translations |
| `groups` | no | `{name: {"members": [targets or groups], "translate_mm"?: [dx, dy], "plots"?: false}}`: members move together; `plots: false` marks a panel whose plot level is switched off; see the rules below |
| `grids` | no | `{name: {"rows": [weights], "cols": [weights], "gap_mm"?, "cells"?: {item: [row, col, rowspan, colspan]}, "place"?: {item: [fx, fy]}, ...}}` plus exactly one way to position the grid; see the rules below |
| `styles` | no | `{"roles": {role: style}, "apply_to"?: [targets], "all_text"?: bool}`; see the rules below |
| `overrides` | no | `[{"target", "role"?, style...}]`: per-object style, applied after the roles |
| `texts` | no | `[{"id", "text", "role"?, "anchor" \| "at_mm", "ha"?, "va"?, "box"?, "follow"?, "color"?, "rotation"?}]`: texts the layout owns (panel letters, labels, text boxes) |
| `views` | no | `{axes: {"xlim"?: [a, b], "ylim"?: [c, d], "typed"?: true}}`: a plot's limits (a crop); the script's own come back when removed. `typed`: limits typed in the inspector, the frame kept (a crop clears it; Reset then only clears the view) |
| `ticks` | no | `{axes: {"x"?, "y"?, "z"?: spec}}`, spec `{"at"? \| "step"? \| "max_n"?, "format"?: "percent" \| "fraction_percent" \| "sci" \| "thousands", "decimals"?: 0-6, "labels"?: {side: bool}, "minor"?: bool, "rotation"?: degrees, "scale"?: "linear" \| "log" \| "symlog" \| "logit"}`: a plot axis's ticks. Where: these values, every step, or at most N (one of them); format: `percent` for data already in percent (25 → 25%), `fraction_percent` for fractions (0.25 → 25%), scientific, a thousands separator, or decimals alone; labels per side (x: bottom, top; y: left, right; z, a 3D plot's, has none); minor ticks on or off. Applied after the look, so a side the layout names wins over the look's show/hide. The compiled module remembers the plotting code's locators, formatter and label settings the first time and restores them on every apply. `scale` is applied before the views (a crop's limits are data units in it); the script's scale, limits, locators and formatter are remembered before the first change and restored (`_scale`, `_restore_scales`, sharing `_remember_tickers` with `_ticks`) |
| `zorder` | no | `{name: number}`: what is drawn in front (higher is in front), a name being a target or a shape or text the layout owns (a name that is both is refused). Targets through `_put`, so removing one gives the script's order back; owned items are set once drawn |
| `preset` | no | a preset id the layout follows by reference: its text styles and look are resolved at compile (`styles.effective`) under the layout's own (role by role, key by key; every text reached; look under `look.figure`), so the published module still needs only matplotlib and records the preset file and hash in its header. Changing the preset changes every layout that names it on its next compile. A missing preset is an error naming where it looked |
| `legends` | no | `{Legend target: {"ncols"?: 1-10, "frame"?: bool, "title"?: text, "loc"?: corner}}`: a legend's columns, frame, title and corner; the plotting code's come back when removed. matplotlib's `set_ncols` only stores the number, so the legend's own entries (each key with all it draws, and its label) are dealt over new columns (`_legend_ncols`): the same picture as a script's `ncols`. A matplotlib without `Legend._legend_handle_box` keeps the script's columns, with a warning; an unchanged layout deals nothing. Applied before placement |
| `series` | no | `{Axes: {key: {"color"?, "linestyle"?: "solid" \| "dashed" \| "dotted" \| "dashdot", "linewidth_pt"?, "marker"?: "none" \| "o" \| "s" \| "^" \| "v" \| "D" \| "x" \| "+" \| ".", "markersize_pt"?}}}`: a plot's lines one by one; a line's key is its label when it has one (unique in the plot, not starting with `_` or `#`), else `#<n>` (its place among the plot's lines; `#` keys are reserved for this, so no two lines share a key). Applied after the look, so a line's own colour beats the palette; the legend keys of the same label follow (the plot's legend and figure legends); a custom dash pattern is remembered whole; through `_put`, so a dropped setting gives the script's back. Lines only: bars and scatter stay with the palette. A key the plot does not have warns |
| `look` | no | `{"figure"?: spec, "panels"?: {group or Axes: spec}}`, spec `{"palette"?: {"name", "colors"}, "colormap"?: {"name", "colors"}, "line_width_pt"?, "spine_width_pt"?, "tick_length_pt"?, "tick_width_pt"?, "tick_direction"?: "in" \| "out" \| "inout", "spines"?: {side: bool}, "bar_edge_color"?, "bar_edge_width_pt"?, "show"?: {"title" \| "axis_labels" \| "tick_labels" \| "legend" \| "grid" \| "colorbar": bool}}`: how plots look; see the rules below |
| `frame` | no | `{"offset_mm"?: [dx, dy], "scale"?: [sx, sy]}`: where the script's own figure sits on the page; what no target names (an unnamed suptitle, colorbars) is drawn relative to it |
| `content` | no | `{Text target: "text", Axes: {"title"?, "xlabel"?, "ylabel"?}, "fig:<kind>": "text"}`: text the layout writes over the script's; removing it gives the script's own back. Figure texts no target names go by kind (runtime `_figure_texts`): `fig:suptitle`, `fig:supxlabel`, `fig:supylabel`, `fig:sub<i>:<one of those>` (top-level subfigures), `fig:text<i>` (other figure texts in drawing order; this index shifts if the script adds one before). A figure without that text warns and is left as it is |
| `hidden` | no | `[targets]`: targets the layout hides (the editor's Delete); the script's visibility comes back when one is removed |
| `shapes` | no | `[{"id", "kind": "line" \| "arrow" \| "rect" \| "ellipse" \| "inset", "points_mm" (line, arrow) \| "rect_mm" (rect, ellipse) \| "inset", "parent", "region"? (inset), "style"?, "follow"?}]`: shapes the layout owns; an `inset` is a box on the `parent` plot around `region` (data [x0, y0, x1, y1]; default: the inset plot's limits) joined to the `inset` plot by two lines between the corners that face each other, drawn in the plots' own coordinates so it follows both; see the rules below |
| `comment` | no | free text (allowed on most objects) |

**Groups:**

- Groups nest. An item belongs to at most one group, and there are no cycles.
- A target's total offset is its own plus every enclosing group's translation.
- Only top-level items occupy grid cells.
- **Several layouts of one figure** (`layouts.py`): each is its own file in the same folder (the script's `panelist-layouts/`) naming the same script (and figure) or adapter in `source` (`fig.layout.json`, `fig.compact.layout.json`), compiled to its own module (`module_path`: dots become `_`). The editor's switcher (the pill next to "panelist") lists them, makes a new one from the open text (`<figure>.<name>.layout.json`, one word, never overwrites) and flips between the last two (Ctrl+Shift+L). The standalone window keeps each layout's text, saved state and undo history and re-renders the same figure (no rebuild); VS Code opens the other file in its own tab.
- **Plot level** (`plots.py`): a panel is entered one level at a time, panel > plot > element. A plot is a nested group: one plot Axes with what belongs to it. The render proposes the plots of a panel of targets (`plot_units`); the editor makes them, as one batch of `group` edits (one undo step), the first time the panel is entered (double-click, Enter), and they are saved, so they never drift when something moves. Opening a layout changes nothing.
  - Certain: a colorbar drawn for one plot goes with it (unless it reaches past that plot: shared by a row); an inset (its frame inside another plot's frame) and a twin (the same frame) go with their host; texts and legends an Axes draws go with it.
  - Companions: plots stacked within 3 mm with nothing between them are one plot when they have the same width or share their x axis (a heatmap and the bars under it), or sit side by side sharing their y axis.
  - Geometry, for figure-level texts and legends: the one plot whose frame holds the text's centre; else the one plot within 2 mm, level with its frame; else a title of one plot: above it within 6 mm, centred on it, no wider, nothing in between. Texts further below a plot are left alone (they usually head the next row).
  - Otherwise it stays at the panel level (titles over several plots, row labels, shared colorbars and legends, panel letters): never a guess between two plots.
  - Changing it: drag an element in the layers tree onto another plot or its panel, or pick its "In" group in the inspector (`move_to`); the panel's Plots section groups again automatically or switches the level off (`plot_level`: the plots dissolve, nothing moves, the panel is marked `plots: false` and not grouped again until switched back).

**Grids:**

- Each grid is positioned in exactly one of three ways:
  - `"rect_mm": [x, y, w, h]`: on the page.
  - `"anchor": {"to", "side", "size_mm", "gap_mm"?}`: on an edge of another grid, following that grid.
  - `"in": {"grid", "cell"}`: splitting one cell of another grid.
- Grids are editor data. The editor fits each item into its cell and stores the result as `place` and `offsets`, so the compiled module contains no grid code.
- Panels are rigid: a grid never resizes a panel, and a change that would not fit is refused with a message.
- A panel's box (what grids centre, fit and check against the page) includes the texts the layout anchors to it, such as its letter (`render._owned_boxes`).
- **A new page size** (`set_page`) is planned in the canvas first (`pagePlan`): page grids keep their position and size in proportion to the page, panels outside grids move in proportion, and what would not fit is listed with the plot scale that fits (`scaledBox`: the panel's own artists shrink by their plots only, shapes and texts that follow it move about the same corner and the shapes scale). A page change first places every plot at its current frame (`pinPlots`), so plots the script positioned keep their size in mm; trimming does the same. When panels no longer fit, the grid is rearranged first (`reflowPlan`): the page grid's panels go into as many columns as fit the page's width (less 1 mm each side) at their own size, in reading order, rows and columns hugging the panels, the grid centred across the page; only the grid's width decides (a panel outside the grid that does not fit never costs a column), and plots are never scaled up. The page grows to hold the grid, the grids anchored to it and the panels below them. A panel outside the grid moves in proportion across the page but stays on it where it fits; one wider than the page starts at the left margin, and the popover names it and offers to scale only its plots until it fits (`offPage`; the plain rearrangement stays the default). Only when even one column is too wide are the plots scaled down; Keeping the grid and scaling stays offered as the alternative. Rearranging needs one page grid of single cells with no nested grids; otherwise only scaling is offered. Hidden (deleted) panels keep a cell: the ones after the visible panels in reading order, filling the last row's free cells first, so they take no room there (only more hidden panels than free cells add an empty-track row, 4 mm plus a gap), and the eye puts them back in the grid; when the panel no longer fits that cell, the eye grows the page grid's tracks (never shrinks them) and the page below by as much (`growToHold`). The editor explains this in a popover with a preview and sends nothing until a choice is made; it says when a page would be taller than the journal allows (`depthOf`: the journal whose width was picked, else the preset the layout follows). "Scale plots to fit" scales every plot frame about its panel's top-left plot (text and label margins keep their size); because text does not shrink, measured passes after the render (`refitEdit`, at most two, 0.8 mm slack) scale what still overflows, and the panels are then centred again; all of it is one undo step in the standalone window.
- **A panel's place in its cell** is `place: {item: [fx, fy]}`, fractions of the cell's free room (0 left/top, 0.5 centred, 1 right/bottom); missing means centred. So the panels of a row share a vertical centre and those of a column a horizontal one (centred on the whole panel box).
  - Every grid change puts panels at their stored place (`placeInCell` in `gridtool.ts`, the one rule for previews and edits).
  - A drop keeps the panel where it is let go; any move inside its cell (drag, nudge, typed offset, align) is turned by the canvas's one commit into a new `place` (`placedByEdit`).
  - After an edit, a panel whose size changed (text styles, a resized plot) is put back at its place by one follow-up edit (`settleEdit`), sent with `merge: true`: the standalone window joins it to the same undo step; VS Code keeps it as one more step. Panels whose size did not change are never moved, so opening a layout changes nothing.
- **Snapping** (Alt overrides): the moving box snaps its edges and centre to other panels and the page, its plot frames to other plot frames (never a frame to a box or a cell), and, when moving inside a cell or dropping into one, to that cell's edges and centre first. Equal gaps apply only on an axis that did not snap to a line.

**Style and roles:**

- A style is `{"size": pt, "weight": "normal"|"bold", "style": "normal"|"italic", "family": [names], "color"?: "#rrggbb", "rotation"?: degrees}`. Colour reaches tick labels too (`labelcolor`); rotation does not (a plot axis's `ticks.<axis>.rotation` turns its tick labels, the other axis left alone). A tick label's colour and rotation are remembered and restored by its axis's tick settings, never per label (else an earlier apply would undo the axis's rotation on the editor's live figure).
- Roles:
  - The roles are `panel_letter`, `title`, `axis_label`, `tick_label`, `legend`, `legend_title` and `annotation`.
  - On an Axes target, a role styles that Axes' own texts: titles, axis labels, tick labels, the offset text, its legend, its notes (`ax.text`, `ax.annotate`: `annotation`) and the colorbars of its images and collections (label: `axis_label`, ticks: `tick_label`).
  - `all_text: true` reaches every text in the figure: every Axes as above (named or not), and in the figure and its subfigures `suptitle` (`title`), `supxlabel` and `supylabel` (`axis_label`), figure legends (`legend`) and other figure texts (`annotation`). Named targets in `apply_to` and `overrides` are applied after it; named Text targets and texts the layout owns keep their own role. The editor's presets and "Apply to all text" set it.
  - Tick labels are styled through `tick_params`, so ticks created later keep the style.
- Styling never changes text content.

**Anchor:**

- `{"target": <Axes>, "point": [fx, fy], "offset_mm"?: [dx, dy]}`.
- `point` is a fraction of the Axes frame, and `[0, 1]` is its top-left corner.
- The text follows the Axes wherever it moves.

**Style presets** (not part of a layout; the editor applies one with `set_styles` and, when it has a look, `set_look` on the figure in the same batch, and a page width with `set_page`):

- One JSON file per preset: `{"$schema"?, "name", "roles"?: {role: style}, "look"?: look spec, "page"?: {"widths_mm": {label: mm}, "max_height_mm"?, "source"?, "checked"?}, "rules"?: {"min_text_pt"?, "max_text_pt"?, "letter_max_pt"?, "source"?, "checked"?}, "description"?, "source"?, "checked"?, "comment"?}`, with at least one of roles, look, page and rules. `rules` are what preflight checks, from the journal's guide (Nature 5–7 pt, letters 8; Elsevier at least 6 pt; PLOS ONE 8–12 pt). Roles are checked exactly like `styles.roles`, the look exactly like `look.figure` (`look_spec_errors`). The file name is the preset's id.
- `src/panelist/schema/preset.schema.json` is the JSON Schema editors use; it is generated by `styles.preset_schema()` from document.py's constants and a test keeps the file equal to it (regenerate after changing a rule). panelist itself never reads it: `styles._read` is the check.
- `panelist styles new <id> [--from <preset>] [--dir]` writes a starter with `$schema` (never overwrites, never a built-in id; `--from` empties source and checked); `panelist styles check <file>...` reports problems by path, fonts not installed here and empty journal sources.
- Built-in presets are in `src/panelist/presets/`. A journal preset names the guide it follows in `source` and the date it was read in `checked`; its values come from that page, not from memory.
- A project's presets live in `presets/` beside its layouts (for a figure, `panelist-layouts/presets/`), versioned with the figures and shared with coauthors (`panelist styles new lab --dir panelist-layouts/presets`). They are read after the built-ins and before the user's own: a project id wins over a user one, a built-in is never shadowed. Picking a preset in the editor sets `preset` (the reference), clears the layout's own roles and the look keys the preset sets.
- The user's presets are read from the folders in `$PANELIST_STYLES` (os.pathsep-separated), else `$XDG_CONFIG_HOME/panelist/styles` (default `~/.config/panelist/styles`). A bad file, or one named like a built-in, is skipped and reported with its path.
- A family is a list: the first installed font is used. List only fonts that may be missing plus a font matplotlib ships (`DejaVu Sans`), because matplotlib warns once per text for every missing family.

**Axes that place themselves:** a library can give an Axes a locator, which matplotlib asks at every draw where the Axes goes, whatever position is set on it (`_own_locators` tells the kinds apart by nudging the Axes, once, before the first move).

- A locator that follows nothing (every plot of an `ImageGrid`, nilearn's slices) is switched off after it was asked once: the Axes stays where the script shows it and is placed like any other. With `layout_engine: "keep"` it stays on until the layout moves its Axes.
- An Axes kept beside or inside another one (the colorbar of `make_axes_locatable`, an inset) keeps its locator: it moves and scales with that plot. It has no place of its own: a `place` or an offset that differs from its plot's is not applied, with a warning; the editor refuses such a move and stores no place for it when it places many plots (`_keep_followers`).
- Axes that no target names and whose frame lies inside a named plot's frame (what nilearn draws in the Axes it is given) move with that plot, at its scale (`_held`, `_carry`). A named one goes only where the layout puts it; in a plain script such parts get no name (`_library_parts`).
- Twin axes share one frame: when the layout moves one of them, the other goes along (`_goes_along`).
- `rect_mm` in the render and in `panelist inspect` is the rect the Axes is given by its locator or its position (`_allocated`).

**Shapes and owned texts:**

- `style`: `{"color", "fill" (boxes and ellipses), "width_pt", "dash": "solid" | "dashed" | "dotted", "heads": "end" | "start" | "both" (arrows)}`; colours are `#rrggbb`, `#rrggbbaa` or `none`. A text's `box` is `{"fill", "edge", "pad_mm"}`.
- `follow` names a group (a panel): the item moves with it (`document.follow_translation`, shared by the compiler and the render), so a shape drawn on a panel stays on it through moves, grids, scaling and page changes. When the group goes away (ungroup, or emptied), its followers follow its parent group or the page, without moving. An anchored text already follows its plot.
- Shape and text ids share one namespace. Owned items are drawn with the gid `panelist:<id>` and redrawn on every apply; a panel's box includes what follows it.

**The page and what the script drew:** a new page size only cuts or extends the page. The compiled module keeps the bases of targets' offsets at the same mm from the page's top-left corner, and draws everything no target names (an unnamed suptitle, colorbars, figure legends) relative to the script's own figure placed on the page by `frame` (`_page`, `_kept`). Page changes move the frame with the content (`move_frame`): a trim or a moved edge shifts it like the panels, a scaled page or journal width scales it in proportion. With no frame and the script's own size this is the identity. Top-level subfigures keep their mm the same way, so what they draw (plots, titles, legends) stays put. With `layout_engine: "keep"` and an active constrained or tight layout, unnamed plots and subfigures are left to that engine (a set position would take a plot out of its layout). The render reports those unnamed items' boxes (`unbound`), so a trim keeps them on the page.

**Crops and trimming:**

- A crop is a true crop: the plot's frame shrinks to the kept part at the same mm per data unit, and `views` holds the new limits; log axes crop in log space; inverted axes (images) keep their direction (`editor/canvas/crop.ts`). The render reports each plot's limits, scales and its own limits (from before any crop), which Reset crop grows back to.
- The compiled module remembers each plot's own limits and autoscale the first time it sets a view, and restores them on every apply before setting the current ones.
- Trim page (`trimPlan`): the page goes around all content plus a margin, on both axes or only the width or the height (Page section: All, Width, Height); page grids shift (each panel keeps exactly where it sits in its cell), free panels and free annotations move. The preview's outline has handles: dragging them (edges snap; Alt: no snapping) crops the page there instead (`cropPagePlan`). Trimming, cropping and moving one page edge share `shiftPlan`.
- A typed page width or height moves the edge chosen in the Page section (`state.pageFrom`, `edgePlan`): left, right or both (the content stays centred) for W; top, bottom or both for H; nothing is scaled, and content pushed off the page is reported. "Scale" (the default) keeps the proportional plan above; journal widths always use it.

**Figure look:**

- `look.figure` reaches every plot in the figure (colorbars left out); a panel's spec (a group's, then a plot's own) overrides it key by key, spines and show side by side (`document.merge_look`, `effective_look`: one rule for edits, the compiler and the editor). A dissolved group hands its look to its members.
- The compiled module sets each property through `_put` and `_tick`, which remember the plotting code's value the first time; `_restore_look` gives them all back on every apply, so a removed setting is the script's again.
- A palette is stored as its colours (`palettes.resolve`: a categorical palette whole, a gradient sampled for the scope's number of colour groups as seaborn samples it), so the published figure needs neither seaborn nor a given matplotlib version. The picker's catalogue (`palettes.catalogue`) groups matplotlib's colormaps as matplotlib's own colormap reference does, plus seaborn's palettes and colormaps when seaborn is installed.
- A colour map (`colormap`: the map's stops, low to high, 64 of them from `palettes.colormap_stops`; rebuilt with `LinearSegmentedColormap.from_list`) is set on what a plot draws through a colour map (`_mapped`: images, value-coloured collections) through `_put`, so removing it gives the script's map back; colorbars follow their mappable. A palette never touches these, a colour map never touches series. The Look section shows the Colour map row only where the scope draws colour-mapped plots (the render's `look.mapped`), and the Colours row only where it has series (or a palette is set).
- Recolouring (`_recolor`): each distinct series colour of a scope, in drawing order, becomes the palette's next colour, alpha kept; a series colour is its hue and lightness, so seaborn's desaturated bars stay with their lines, and light/dark pairs stay apart. Error bands, error bars, legend keys and points of the same colour follow; greys, black, white and colormapped artists are left alone. A panel's palette is its own scope; the figure's covers the rest and the figure's legends. More colour groups than colours: they repeat, the compiled module warns, and the Look section offers to sample a gradient again for the current count.

**Not in schema 1:** a colour per named condition, anchors to arbitrary artists and automatic reflow. Placements are fixed millimetres.

## Changing panelist itself

Everything from here on is for work on this repository.

Developer tools: `pytest`, `ruff`, `black`; for the TypeScript checks and Prettier, the editor's `npm` dev dependencies. `environment.yml` has the Python ones.

**The self-test:** both hosts run the canvas's own test of the real editor (select, move, resize, align, group, with timings) when `PANELIST_SELFTEST_OUT` names a file for the result: `xvfb-run -a -s "-screen 0 1600x1000x24" env PANELIST_SELFTEST_OUT=out.json panelist edit <layout>`; `error` in that file is `null` when it passed. Its grid checks need a figure with free panels b to e, d and e too wide to sit side by side; on the example figures they are skipped and the result says why (`grids.skipped`). VS Code also needs `PANELIST_SELFTEST_FILE` (the layout to open). `PANELIST_SELFTEST_SAVE` saves the edited layout over its file at the end (run it on a copy), and `PANELIST_SELFTEST_SHOT` (the window only) names a file for a picture of the window. `PANELIST_SELFTEST_COMPILE` ends the run with a save and a compile and reports the files written (`compiled`) or the refusal (`compile_error`): on a copy too. VS Code only: the result names the Python that drew the figure (`python`, `python_from`), and `PANELIST_SELFTEST_NEW` (a figure script) runs "New layout for this figure script" on it at start. `scripts/editor_selftest.py window` (or `vscode --vscode <the VS Code program>`) does a whole run on a copy of the testbed: it starts the host, ends with a save and a compile, and exits 0 only when the self-test passed and the module was written.

**The test workflow** (`.github/workflows/tests.yml`) runs on every push to `main` and every pull request, on Linux, Windows and macOS: the Python tests (Python 3.10 with matplotlib 3.10, Python 3.13 with matplotlib 3.11), ruff and black, the canvas tests with the type and format checks, and `scripts/editor_selftest.py` in both hosts (VS Code with a Python that has no panelist). A push to a branch named `ci/...` runs the same, to try a change on the three systems before it goes to `main`. `.gitattributes` keeps `\n` line ends in every checkout, and panelist writes its files with `\n` on every system.

**Building what is released:** the wheel carries the canvas, and the extension the Python package, only when the editor was built first. In order: `npm ci && npm run build` in `editor/`; then the Python package from the repository root (`python -m build`: an sdist and a wheel in `dist/`), and check that the wheel lists `panelist/canvas_dist/canvas.js` and `index.html`; then `npm run package` in `editor/` for the `.vsix`, which must list `extension/bundled/libs/panelist/`. The Marketplace page is the repository's `README.md`, copied into the `.vsix` (so its pictures and links are full URLs); the extension's icon `editor/icon.png` is drawn by `scripts/extension_icon.py`.

**Publishing a release** is done by `.github/workflows/publish.yml` when a version tag is pushed: set the same `version` in `pyproject.toml` and `editor/package.json` (and with them `__version__` in `src/panelist/__init__.py`, the two version lines at the top of `editor/package-lock.json`, and `version` and `date-released` in `CITATION.cff`), commit, then `git tag -a v<version> -m "v<version>"` and `git push origin v<version>`. The workflow first runs the test workflow on the tagged commit, on the three systems, and builds nothing when a test fails. It then refuses a tag that is not both versions, builds the canvas, the package and the `.vsix` in the order above, checks the wheel for the canvas and the `.vsix` for the Python package, publishes to PyPI through its Trusted Publisher (no token is stored) and creates a GitHub Release with the `.vsix` attached. Two more jobs publish the same `.vsix`, each only when its repository variable is `true`: `PUBLISH_MARKETPLACE` to the VS Code Marketplace (trusted publishing again: a policy on the publisher's page naming this repository and `publish.yml`, no token), and `PUBLISH_OPENVSX` to Open VSX (its access token as the repository secret `OVSX_PAT`). A version on PyPI or in a registry can never be replaced: a fix is the next version.

**The testbed** (`examples/testbed/`) is the figure every change is tested on. `testbed_figure.py` draws every kind of plot panelist lays out (labelled and unlabelled lines, bands and error bars, own and outside and figure legends, log, symlog and logit axes, a colorbar per plot and one per row, desaturated bars, a heatmap with bars sharing its x axis, twin axes, an inset, a 3D plot, a subfigure, texts in plot coordinates, suptitle, supylabel, a footnote, panel letters; constrained layout). Its layouts: `testbed.layout.json` (the starter), `testbed.full.layout.json` (panels a–h in one layout grid made in the editor, aligned top-left in their cells, panel i kept with its subfigure's title; every layout key and shape kind at least once; `tests/test_testbed.py` fails when a new key is missing from it) and `testbed.keep.layout.json` (the script's layout engine kept). Open it with `panelist edit examples/testbed/panelist-layouts/testbed.full.layout.json`.

## Code map

**Python (`src/panelist/`):**

| module | role |
|---|---|
| `document.py` | load and validate a layout; every problem reported by path |
| `compiler.py` | layout → self-contained plain-matplotlib module: emits `apply_layout` (`_Emitter`: one method per part of the layout, in the order the generated code runs) and copies the runtime in |
| `layout_runtime.py` | the runtime helpers as real Python (linted, importable in tests); read as text by the compiler, never imported by a figure; matplotlib and `warnings` only |
| `apply.py` | run that same generated code on a live figure (preview = published figure) |
| `edits.py` | every layout edit, once: pure functions document → new document; each registers itself with `@edit_op`, naming the keys of its wire format (`EDITS`) |
| `diff.py` | which targets a change affects: the one place that decides no redraw (`same_module`: the compiled module is the one already applied, as after grouping), partial or full redraw (`redraw`; with what each Axes carries on the live figure, `carries`; the owned texts and shapes that moved are named by gid, and `carried_owned` says which ones a selection takes along in a partial redraw) |
| `publish.py` | `panelist compile`'s plan and writes, and the editor's Compile (`compile_layout`): only over earlier generated modules, all or nothing |
| `render.py` | render the live figure for the canvas; partial redraws and image patches; no image when nothing drawn changed; renders are numbered (`picture`) and a host says which one its canvas shows (`have`), so a canvas that missed one gets the whole page, and a canvas in step gets only the rectangle of pixels a full draw changed (`sent`) |
| `serve.py` | `panelist serve`: the editor backend, one JSON object per line on stdin/stdout |
| `editor_window.py` | `panelist edit`: the standalone Qt host (`Window`: the text, undo and save; `Engine`: the backend process; `Bridge`: the channel to the canvas; one handler method per canvas message) |
| `sources.py` | where a layout's figure comes from (a plain script and which of its figures, or an adapter) and the one place that builds it, for the editor, the command line and the export |
| `scripts.py` | run a plain script as Python would and name the figures it draws |
| `adapters.py`, `inventory.py` | load adapters, hold saves while plotting code runs; list the objects a figure can bind |
| `styles.py`, `presets/`, `schema/` | style presets: the loader, `styles new` and `check`, the schema builder; the built-in preset files; the generated preset JSON Schema |
| `palettes.py` | the palette catalogue (matplotlib, seaborn) and resolving a palette to stored colours |
| `plots.py` | the plots a panel splits into (its plot level): the rules, once |
| `layouts.py` | the layouts of one figure: which files, a new one, each one's module name |
| `preflight.py` | check the shown figure against a journal preset (page, text sizes, fonts, off-page) |
| `export.py` | save a layout's figure (editor Export, `panelist apply`): fresh run, same generated module, fonts embedded |
| `units.py`, `paths.py`, `files.py` | units and page mm ↔ figure fraction rectangles, every path, atomic file writes |
| `log.py` | logging for the tools (command line, backend, window): one logger `panelist` on stderr, level from `-v` or `PANELIST_LOG` |
| `cli.py` | the `panelist` command: one function per subcommand, registered with `@command` beside its help and arguments |

**Editor (`editor/`):**

- `canvas/` is one TypeScript canvas shared by both hosts:
  - `geometry.ts` and `grids.ts` hold the pure geometry;
  - `gridtool.ts` fits items into cells and checks for room;
  - `commands.ts` is the command registry (toolbar, keys, palette);
  - `textstyles.ts` holds the Text panel's edits (presets, roles, size steps, font);
  - `owned.ts` holds the shapes' and owned texts' items and edits (move, resize, ends, style, follow, create);
  - `crop.ts` holds true crops and their reset;
  - `ticks.ts` holds the Ticks section's edits (where, format, labels per side, minor);
  - `zorder.ts` holds the z-order moves (front, forward, backward, back); `preflight.ts` the Check section's rows; `legend.ts` the Legend section's edits; `series.ts` the Series section's;
  - `pagechange.ts` plans a new page size and trimming in the editor (explained and previewed, one edit on a choice);
  - `levels.ts` holds the plot level's edits (make, again, off, move to) and the breadcrumb path;
  - `switcher.ts` is the layout switcher (pill, menu, flip); `layoutlist.ts` its pure rules;
  - `later.ts` holds the input made while an edit is being rendered, until its render is shown;
  - `rulers.ts` holds the rulers' ticks, ruler guides (hit test, snap) and the mm grid's spacing;
  - `look.ts` holds the Look section's edits and the palette grouping; `lookpanel.ts` the Look section and the palette picker; `widgets.ts` small inspector widgets;
  - `interact.ts` handles gestures; `panels.ts` assembles the inspector (`inspector.ts`: its actions and fields; `layerspanel.ts`: the Layers card; `pagesections.ts`, `plotsections.ts`, `gridsection.ts`: its sections by topic); `paint.ts` drawing; `state.ts` state.
- `vscode/extension.ts` is the VS Code host: the custom editor (one session and one `panelist serve` per tab), which Python draws a figure (`interpreterFor`), the import path with the bundled package (`pythonEnv`), and the three commands.

## Rules for changes

- **Hosts stay thin.** The layout text is the only source of truth, and every edit is computed in `edits.py`. The hosts (VS Code, Qt) only move text and messages; never put edit logic in a host.
- **One implementation per decision.**
  - Grid geometry lives only in `editor/canvas/grids.ts`; Python validates and stores grids.
  - No redraw, partial or full redraw is decided only in `diff.py`.
  - Search before writing new logic, and reuse what exists.
- **The compiled module stays portable.**
  - It imports matplotlib only (and the standard library's `warnings`).
  - Test with panelist blocked from import, so the published figure route is proven.
  - Generated output must stay deterministic.
- **Keep the guarantees above.**
  - A layout change never resizes or restyles anything it does not name; `all_text: true` is the layout naming every text in the figure.
  - A refused edit stores nothing.
  - The editor applies every new layout to the same live figure, so it must look like a fresh run of the script. The generated code remembers what it changes the first time (positions, text styles) and starts from that on every apply; a style or offset the layout no longer sets returns to the script's own.
- **Tests come with every fix.** Add a known-answer test that fails without the fix:
  - Python tests go in `tests/`;
  - TypeScript tests in `editor/canvas/*.test.ts` (add new test files to `build.mjs`).
- **Comments say what the code does and why,** not which task or review produced it. Every function, method and class has a docstring (TypeScript: a doc comment), and inside a body every step (a branch, a loop, an early return, a few related lines) has a comment in plain prose a new reader understands: what it is for, not what the syntax does.
- **Format:** Python with `black` (line length 100, `pyproject.toml`), TypeScript with Prettier (width 120, `editor/.prettierrc.json`).
- **Logging:** the tools log through `logging.getLogger(__name__)` (`log.py`), on stderr; what a command reports as its result is printed. stdout of `panelist serve` is the protocol only. The compiled module and `layout_runtime.py` never log: they report through `warnings`.
- **What goes into git:**
  - code, tests, examples, `assets/` (README pictures), `.github/workflows/`, `README.md` and this file;
  - nothing else: no other Markdown files, no notes or logs of the work, no personal paths.

## Checks before a commit

```bash
pytest -q                                    # Python tests
ruff check .                                 # lint
black --check src tests scripts examples     # format
cd editor && npm test && npm run typecheck && npm run format:check   # canvas unit tests, types, format
```

**Editor changes:**

- Also run the editor on the testbed: `panelist edit examples/testbed/panelist-layouts/testbed.full.layout.json` (and the demo for the README pictures).
- Run GUI tests on a virtual display (`xvfb-run`), not a user's desktop.
- `scripts/readme_screenshots.py` drives the standalone editor on the demo and refreshes the pictures in `assets/`; `scripts/readme_walkthrough.py` records `assets/walkthrough.gif` and `scripts/readme_videos.py` the feature videos `assets/video_journal` and `assets/video_look`, each as a `.gif` (shown at the top of the README) and an `.mp4` (all three on `scripts/recorder.py`; needs ffmpeg; the GIFs are committed, the MP4s are not). Rerun them after a visible editor change:

```bash
xvfb-run -a -s "-screen 0 1600x1000x24" python scripts/readme_screenshots.py
xvfb-run -a -s "-screen 0 1600x1000x24" python scripts/readme_walkthrough.py
xvfb-run -a -s "-screen 0 1600x1000x24" python scripts/readme_videos.py
```
