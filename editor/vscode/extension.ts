// VS Code host for the panelist canvas: a custom text editor for *.layout.json.
// Thin by design: the JSON text document is the only source of truth, layout edits are computed by
// `panelist serve` (panelist.edits, the single implementation), and this file only moves text and
// messages. VS Code's own save, undo/redo and dirty state therefore apply to every canvas edit.
import * as cp from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import * as vscode from "vscode";

/** Register the panelist editor for *.layout.json files and the extension's commands; in a self-test, open the named
 *  layout with the editor at once, or start a layout for the named script. */
export function activate(context: vscode.ExtensionContext): void {
  const editor = new LayoutEditor(context);
  context.subscriptions.push(
    vscode.window.registerCustomEditorProvider("panelist.layout", editor, {
      webviewOptions: { retainContextWhenHidden: false },
    }),
    // a figure script's first layout, made by `panelist new` and opened on the canvas
    vscode.commands.registerCommand("panelist.newLayout", (uri?: vscode.Uri) => newLayout(context, uri)),
    // the open layout's module, as the canvas's own Compile
    vscode.commands.registerCommand("panelist.compile", () => editor.compileActive()),
    // the command line, for those who want it: pip in a terminal the user sees
    vscode.commands.registerCommand("panelist.installPackage", () => installPackage(context)),
  );
  const selftestFile = process.env.PANELIST_SELFTEST_FILE; // self-test: open this layout with the canvas
  if (selftestFile)
    void vscode.commands.executeCommand("vscode.openWith", vscode.Uri.file(selftestFile), "panelist.layout");
  const selftestNew = process.env.PANELIST_SELFTEST_NEW; // self-test: start this script's layout, as the command does
  if (selftestNew) void vscode.commands.executeCommand("panelist.newLayout", vscode.Uri.file(selftestNew));
}

export function deactivate(): void {}

/** The Python that draws a figure, and where that choice came from (named in messages when it fails). */
interface Interpreter {
  python: string;
  from: string;
}

/** The part of the Python extension's API this host uses (ms-python.python, when it is installed). */
interface PythonApi {
  environments: {
    getActiveEnvironmentPath(resource?: vscode.Uri): { id: string; path: string };
    resolveEnvironment(env: {
      id: string;
      path: string;
    }): Promise<{ executable: { uri: vscode.Uri | undefined } } | undefined>;
  };
}

/** The Python for the layout or script at `resource`: the `panelist.python` setting when it is set; else the
 *  interpreter selected in the Python extension, when that is installed; else `python3` (`python` on Windows). */
async function interpreterFor(resource?: vscode.Uri): Promise<Interpreter> {
  // a path the user typed wins
  const set = vscode.workspace.getConfiguration("panelist", resource).get<string>("python", "").trim();
  if (set) return { python: set, from: "the panelist.python setting" };
  // else what "Python: Select Interpreter" chose for this folder: the environment that runs the plotting code
  const extension = vscode.extensions.getExtension<PythonApi>("ms-python.python");
  if (extension) {
    try {
      const api = extension.isActive ? extension.exports : await extension.activate();
      const env = await api.environments.resolveEnvironment(api.environments.getActiveEnvironmentPath(resource));
      const executable = env?.executable.uri?.fsPath;
      if (executable) return { python: executable, from: "the interpreter selected in the Python extension" };
    } catch {
      /* the Python extension did not answer: the default below */
    }
  }
  // no setting and no selected interpreter: whatever is on PATH
  const python = process.platform === "win32" ? "python" : "python3";
  return { python, from: "the default, as no interpreter is set or selected" };
}

/** The environment a Python started by this host runs in: the panelist package the extension carries first on its
 *  import path (unless `panelist.importStrategy` says to use the environment's own), then `panelist.pythonPath`. */
function pythonEnv(extensionPath: string, resource?: vscode.Uri): NodeJS.ProcessEnv {
  const cfg = vscode.workspace.getConfiguration("panelist", resource);
  // the package built into the extension: the same version as this canvas, so nothing needs a pip install
  const bundled = path.join(extensionPath, "bundled", "libs");
  const useBundled =
    cfg.get<string>("importStrategy", "useBundled") === "useBundled" && fs.existsSync(path.join(bundled, "panelist"));
  // PYTHONNOUSERSITE: the environment's own packages, never ~/.local ones (what the tests ran with)
  return {
    ...process.env,
    PYTHONDONTWRITEBYTECODE: "1",
    PYTHONNOUSERSITE: "1",
    PYTHONPATH: [useBundled ? bundled : "", cfg.get<string>("pythonPath", ""), process.env.PYTHONPATH]
      .filter(Boolean)
      .join(path.delimiter),
  };
}

/** What to do about a Python that could not import what the editor needs, for the message that reports it. */
function importHint(stderr: string): string {
  // the figure's own environment was not the one used
  if (stderr.includes("No module named 'matplotlib'"))
    return " This Python has no matplotlib: choose the environment that runs your plotting code (Python: Select Interpreter, or the panelist.python setting).";
  // only possible when the bundled package is switched off
  if (stderr.includes("No module named 'panelist'"))
    return " This Python cannot import panelist: set panelist.importStrategy to useBundled, or install panelist into it.";
  return "";
}

/** Run `python -m panelist.cli <args>` to its end and give back its exit code and what it printed. */
function runCli(
  who: Interpreter,
  env: NodeJS.ProcessEnv,
  args: string[],
  cwd: string,
): Promise<{ code: number | null; out: string; err: string }> {
  return new Promise((resolve) => {
    const proc = cp.spawn(who.python, ["-m", "panelist.cli", ...args], { cwd, env });
    // collect both streams whole: the result is read from them
    let out = "",
      err = "";
    proc.stdout.on("data", (d) => (out += d.toString()));
    proc.stderr.on("data", (d) => (err += d.toString()));
    // a Python that cannot be started ends here, with the reason as its error output
    proc.on("error", (e) => resolve({ code: null, out, err: `${err}${e.message}` }));
    proc.on("close", (code) => resolve({ code, out, err }));
  });
}

/** "New layout for this figure script": run `panelist new` on the script (the explorer's selection, or the open
 *  editor's file) and open its layout on the canvas. A layout that is already there is opened as it is. */
async function newLayout(context: vscode.ExtensionContext, uri?: vscode.Uri): Promise<void> {
  // the script: where the command was invoked, else the file being edited
  const script = uri ?? vscode.window.activeTextEditor?.document.uri;
  if (!script || !script.fsPath.endsWith(".py")) {
    void vscode.window.showInformationMessage("Open or select the Python script that draws the figure first.");
    return;
  }
  // `panelist new` draws the figure once, which can take a while: say so meanwhile
  const who = await interpreterFor(script);
  const name = path.basename(script.fsPath);
  const draw = (chosen: string[]) =>
    vscode.window.withProgress(
      { location: vscode.ProgressLocation.Notification, title: `panelist: drawing ${name} to start its layout…` },
      () =>
        runCli(
          who,
          pythonEnv(context.extensionPath, script),
          ["new", script.fsPath, ...chosen],
          path.dirname(script.fsPath),
        ),
    );
  let r = await draw([]);
  // a script that draws several figures names them, indented under this line: ask which one
  const figures = r.err.match(/; choose one with --figure:\r?\n((?: {2}\S+\r?\n?)+)/)?.[1];
  if (r.code === 1 && figures) {
    const figure = await vscode.window.showQuickPick(figures.trim().split(/\s+/), {
      title: `${name} draws several figures: which one gets a layout?`,
    });
    if (!figure) return;
    r = await draw(["--figure", figure]);
  }
  // the command names the layout it wrote, or the one that was already there (never written over)
  const wrote = r.out.match(/^wrote (.+)$/m)?.[1];
  const existing = r.err.match(/^(.+) already exists$/m)?.[1];
  const layout = r.code === 0 ? wrote : existing;
  if (!layout) {
    // it failed: the last lines of its error output say why (no figure drawn, an import error, ...)
    const why = r.err.trim().split("\n").slice(-3).join(" ");
    void vscode.window.showErrorMessage(
      `panelist could not start a layout for ${name}: ${why} (Python: ${who.python}, from ${who.from}.)${importHint(r.err)}`,
    );
    return;
  }
  await vscode.commands.executeCommand("vscode.openWith", vscode.Uri.file(layout), "panelist.layout");
}

/** "Install the panelist command": after the user agreed, run pip for this extension's version in a terminal task, so
 *  the command line (inspect, validate, apply, compile) is there too. The editor itself does not need it. */
async function installPackage(context: vscode.ExtensionContext): Promise<void> {
  // the environment of the file being worked on, else of the workspace
  const resource = vscode.window.activeTextEditor?.document.uri ?? vscode.workspace.workspaceFolders?.[0]?.uri;
  const who = await interpreterFor(resource);
  const version: string = context.extension.packageJSON.version;
  // installing changes the user's environment: only on an explicit yes, naming the Python
  const answer = await vscode.window.showInformationMessage(
    `Install panelist ${version} with pip into ${who.python}?`,
    {
      modal: true,
      detail:
        "The editor works without it. This adds the panelist command line (inspect, validate, apply, compile) to " +
        `that environment (${who.from}).`,
    },
    "Install",
  );
  if (answer !== "Install") return;
  // pip runs as a task: its output stays on screen in a terminal, and no shell quoting is involved
  const run = new vscode.ProcessExecution(who.python, ["-m", "pip", "install", `panelist==${version}`]);
  await vscode.tasks.executeTask(
    new vscode.Task({ type: "process" }, vscode.TaskScope.Global, "Install panelist", "panelist", run),
  );
}

/** `panelist serve` as a child process: one JSON request per line, answers matched by id. */
class Engine {
  private proc: cp.ChildProcessWithoutNullStreams;
  private nextId = 1;
  private waiting = new Map<number, (r: { result?: any; error?: string }) => void>();
  private disposed = false; // stopped on purpose: its end is no failure to report
  private buf = "";

  /** Start `panelist serve` with the given Python and environment, and route its output: progress lines, answers by
   *  id, and its exit (or a failed start) with the last lines of its error output and the Python that was used. */
  constructor(
    cwd: string,
    who: Interpreter,
    env: NodeJS.ProcessEnv,
    onExit: (msg: string) => void,
    onProgress: (text: string) => void,
  ) {
    this.proc = cp.spawn(who.python, ["-m", "panelist.cli", "serve"], { cwd, env });
    // answers arrive in chunks: collect them and handle each complete line as one JSON message
    this.proc.stdout.setEncoding("utf8");
    this.proc.stdout.on("data", (chunk: string) => {
      // each chunk is added to what is left of the last one
      this.buf += chunk;
      for (let i = this.buf.indexOf("\n"); i >= 0; i = this.buf.indexOf("\n")) {
        // one complete line, taken off the buffer
        const line = this.buf.slice(0, i);
        this.buf = this.buf.slice(i + 1);
        // blank lines carry nothing
        if (!line.trim()) continue;
        // a progress note while a layout opens; else an answer
        const msg = JSON.parse(line);
        if ("progress" in msg) {
          onProgress(msg.progress);
          continue;
        } // while a layout opens
        // an answer goes to the request with its id, which then stops waiting
        this.waiting.get(msg.id)?.(msg);
        this.waiting.delete(msg.id);
      }
    });
    // keep the end of the engine's error output, so its exit message can say why it stopped
    let err = "";
    this.proc.stderr.on("data", (d) => {
      err = (err + d.toString()).slice(-4000);
    });
    // which Python it was belongs in every failure message: a wrong environment is the usual cause
    const used = `(Python: ${who.python}, from ${who.from}.)`;
    // a Python that does not exist never starts: without this handler Node would throw
    this.proc.on("error", (e) => onExit(`panelist could not start Python: ${e.message} ${used}`));
    this.proc.on("exit", (code) => {
      if (this.disposed) return;
      onExit(`panelist serve exited (${code}). ${err.split("\n").slice(-6).join(" ")} ${used}${importHint(err)}`);
    });
  }

  /** Send one request to the engine; resolves with its answer (a result or an error). */
  request(method: string, params: unknown): Promise<{ result?: any; error?: string }> {
    // each request gets the next id; its answer resolves the promise
    const id = this.nextId++;
    return new Promise((resolve) => {
      this.waiting.set(id, resolve);
      // one JSON object per line on the engine's stdin
      this.proc.stdin.write(JSON.stringify({ id, method, params }) + "\n");
    });
  }

  /** Ask the engine to shut down, and stop it after two seconds if it has not. */
  dispose(): void {
    this.disposed = true;
    try {
      this.proc.stdin.write(JSON.stringify({ id: 0, method: "shutdown" }) + "\n");
    } catch {
      /* already gone */
    }
    setTimeout(() => this.proc.kill(), 2000);
  }
}

/** An engine's answer to one request: a result, or an error message. */
type Answer = { result?: any; error?: string };

/** One open layout in one editor tab: its text document, its webview, its own `panelist serve` and what the host
 *  remembers between messages. It only moves text and messages: every edit is computed by the engine. */
class EditorSession {
  engine: Engine;
  private picture: number | null = null; // number of the last render passed on to the canvas: the engine patches only that one
  private editSeq = 0; // the canvas's number of the last edit in the document, echoed on each render
  private width = 1400;
  private opened = false;
  private inFlight = false;
  private queued = false;
  private queuedExact = false;

  constructor(
    private readonly document: vscode.TextDocument,
    private readonly panel: vscode.WebviewPanel,
    private readonly who: Interpreter,
    private readonly env: NodeJS.ProcessEnv,
  ) {
    this.engine = this.startEngine();
  }

  /** A new engine, in the layout's folder; its failures and its progress while opening go to the canvas. */
  private startEngine(): Engine {
    return new Engine(
      path.dirname(this.document.uri.fsPath),
      this.who,
      this.env,
      (msg) => this.post({ type: "error", message: msg }),
      (text) => this.post({ type: "busy", text }),
    );
  }

  /** Send one message to the canvas. */
  post = (m: unknown) => this.panel.webview.postMessage(m);

  /** Pass an engine answer to the canvas: a render (remembering its number), or its error. */
  show = (r: Answer, seq = 0) => {
    // only a render that arrived changes which picture the canvas holds
    if (!r.error) this.picture = r.result.picture ?? null;
    return this.post(r.error ? { type: "error", message: r.error } : { type: "render", render: r.result, seq });
  };

  /** End a self-test: write its result, keep the layout when asked (as the standalone does), quit. */
  finishSelfTest = async (metrics: Record<string, unknown>) => {
    // PANELIST_SELFTEST_COMPILE: also save and compile, as the canvas's Compile does, and report what was written
    const compiled: Record<string, unknown> = {};
    if (process.env.PANELIST_SELFTEST_COMPILE) {
      const saved = await this.document.save();
      const r = saved
        ? await this.engine.request("compile", { path: this.document.uri.fsPath })
        : { error: "not saved" };
      compiled.compiled = r.result?.written ?? null;
      compiled.compile_error = r.error ?? null;
    }
    // the result names the Python that drew the figure, so a run proves which environment it used
    const host = { host: "vscode", vscode: vscode.version, python: this.who.python, python_from: this.who.from };
    fs.writeFileSync(process.env.PANELIST_SELFTEST_OUT!, JSON.stringify({ ...host, ...metrics, ...compiled }, null, 1));
    if (process.env.PANELIST_SELFTEST_SAVE) await this.document.save();
    // close the tab without asking about unsaved changes, then quit VS Code so the test run ends
    await vscode.commands.executeCommand("workbench.action.revertAndCloseActiveEditor");
    await vscode.commands.executeCommand("workbench.action.quit");
  };

  // At most one render in flight; while one runs, only the latest text is rendered next.
  update = async (exact = false): Promise<void> => {
    // nothing to render before the figure is open
    if (!this.opened) return;
    // a render is running: remember that another is needed (exact if any request asked for it) and stop here
    if (this.inFlight) {
      this.queued = true;
      this.queuedExact ||= exact;
      return;
    }
    // this render runs now, for the current text, width and edit
    this.inFlight = true;
    const version = this.document.version,
      requestedWidth = this.width,
      seq = this.editSeq;
    const r = await this.engine.request("update", {
      text: this.document.getText(),
      width_px: requestedWidth,
      exact,
      have: this.picture,
    });
    // a render for text or a width that has changed since is stale: the queued render replaces it
    // done; a render asked for meanwhile runs now
    if (this.document.version === version && this.width === requestedWidth) this.show(r, seq);
    this.inFlight = false;
    // render the latest text once, however many changes came in meanwhile
    if (this.queued) {
      const ex = this.queuedExact;
      this.queued = this.queuedExact = false;
      void this.update(ex);
    }
  };

  /** The layouts of this figure (layouts.py, through the engine), for the canvas's switcher. Each is its own file;
   *  switching opens the other file in the panelist editor (its own tab, so two can sit side by side). */
  sendLayouts = async (): Promise<void> => {
    const r = await this.engine.request("layouts", { path: this.document.uri.fsPath });
    // the switcher marks layouts with unsaved changes in any open tab
    const unsaved = vscode.workspace.textDocuments.filter((d) => d.isDirty).map((d) => d.uri.fsPath);
    if (r.result) this.post({ type: "layouts", ...r.result, unsaved, previous: null });
  };

  /** Open another layout file in the panelist editor. */
  openLayout = (p: string) => vscode.commands.executeCommand("vscode.openWith", vscode.Uri.file(p), "panelist.layout");

  /** The canvas is ready: build the figure from the document's text at the canvas's width and show it; then list the
   *  figure's layouts, and in a self-test start the scripted run (or end it at once when the figure did not open). */
  onReady = async (m: any): Promise<void> => {
    // a hidden tab that is shown again starts a new canvas, and the figure is drawn anew: in an engine of its own, since
    // the plotting code may have changed things in the old one that outlive its figure
    if (this.opened) {
      this.engine.dispose();
      this.engine = this.startEngine();
      this.picture = null;
      this.inFlight = this.queued = this.queuedExact = false; // the old engine's answers never come
    }
    // the width the canvas wants, and a note while the script builds the figure
    this.width = m.width_px;
    this.post({ type: "busy", text: "Building the figure with its own code (this can take a while)…" });
    // open the layout with its own script; a failure is shown in the canvas
    const r = await this.engine.request("open", {
      path: this.document.uri.fsPath,
      text: this.document.getText(),
      width_px: this.width,
    });
    this.opened = !r.error;
    this.show(r);
    // the layout switcher, and the self-test when one was asked for
    if (this.opened) void this.sendLayouts();
    if (this.opened && process.env.PANELIST_SELFTEST_OUT)
      this.post({
        type: "selftest",
        group: "panel_d",
        dx_mm: 0,
        dy_mm: 5,
        show: process.env.PANELIST_SELFTEST_SHOW,
        engine: process.env.PANELIST_SELFTEST_ENGINE,
      });
    else if (process.env.PANELIST_SELFTEST_OUT) await this.finishSelfTest({ error: `open: ${r.error}`, step: "open" }); // never wait forever
  };

  /** An edit from the canvas: the engine computes the new text, which replaces the whole document as one VS Code
   *  edit (so VS Code's undo, redo and dirty state cover it). Refused when the text changed meanwhile. */
  onEdit = async (m: any): Promise<void> => {
    const version = this.document.version;
    const r = await this.engine.request("edit", { text: this.document.getText(), edit: m.edit });
    // the text changed while the engine worked: the edit was computed on old text, so it is dropped
    if (this.document.version !== version) {
      this.post({ type: "error", message: "Edit cancelled because the layout changed." });
      return;
    }
    // the engine refused the edit: the canvas shows why
    if (r.error) {
      this.post({ type: "error", message: r.error });
      return;
    }
    // the whole document is replaced by the engine's text, as one edit
    const all = new vscode.Range(this.document.positionAt(0), this.document.positionAt(this.document.getText().length));
    const edit = new vscode.WorkspaceEdit();
    edit.replace(this.document.uri, all, r.result.text);
    // the render of this text belongs to this edit
    this.editSeq = m.seq ?? 0;
    // m.merge (a follow-up edit) cannot join the previous step: VS Code keeps one undo step per applyEdit
    await vscode.workspace.applyEdit(edit); // -> onDidChangeTextDocument -> update()
  };

  /** "New layout" in the switcher: the engine writes a new layout file from this text, which then opens. */
  onNewLayout = async (m: any): Promise<void> => {
    const r = await this.engine.request("new_layout", {
      path: this.document.uri.fsPath,
      name: m.name,
      text: this.document.getText(),
    });
    if (r.error) this.post({ type: "error", message: r.error });
    else await this.openLayout(r.result.path);
  };

  /** Ask the engine and pass its answer to the canvas under `type`, or its error: for requests the host only
   *  relays (a preflight check, an export). */
  relay = async (method: string, params: unknown, reply: (result: any) => unknown): Promise<void> => {
    // an error is shown in the canvas; else the answer as the canvas expects it
    const r = await this.engine.request(method, params);
    if (r.error) this.post({ type: "error", message: r.error });
    else this.post(reply(r.result));
  };

  /** The canvas's Compile: save the document (VS Code's own save), then let the engine write the module of that
   *  file, as `panelist compile` does. The canvas is told what was written, or why nothing was. */
  onCompile = async (): Promise<void> => {
    // the module is compiled from the file, so the file must hold the shown text first
    if (!(await this.document.save())) {
      this.post({ type: "error", message: "The layout could not be saved, so nothing was compiled." });
      return;
    }
    await this.relay("compile", { path: this.document.uri.fsPath }, (result) => ({ type: "compiled", ...result }));
  };

  /** One message from the canvas, by type. */
  onMessage = async (m: any): Promise<void> => {
    switch (m.type) {
      // the canvas is ready: open the layout
      case "ready": {
        await this.onReady(m);
        break;
      }
      case "view":
        // the canvas changed size: render again at the new width
        this.width = m.width_px;
        void this.update();
        break;
      case "focus": // the selection: the server prepares a partial redraw
        void this.engine.request("prepare", { names: m.names });
        break;
      // an exact render after a partial redraw
      case "refresh":
        void this.update(true);
        break;
      case "save": // the canvas's Save: VS Code's own save of the text document
        await this.document.save();
        break;
      case "undo": // toolbar buttons: VS Code's own undo of the text document
      case "redo":
        await vscode.commands.executeCommand(m.type);
        break;
      // a layout edit
      case "edit": {
        await this.onEdit(m);
        break;
      }
      // another layout of this figure, in its own tab
      case "switchLayout":
        await this.openLayout(m.path);
        break;
      // a new layout from this text
      case "newLayout": {
        await this.onNewLayout(m);
        break;
      }
      case "preflight": {
        // check the shown figure (preflight.py); the host only relays
        await this.relay("preflight", { preset: m.preset }, (result) => ({ type: "preflight", result }));
        break;
      }
      case "export": {
        // the shown text, saved by export.py; the host only relays
        await this.relay(
          "export",
          {
            path: this.document.uri.fsPath,
            text: this.document.getText(),
            format: m.format,
            dpi: m.dpi,
            overwrite: !!m.overwrite,
          },
          (result) => ({ type: "exported", ...result }),
        );
        break;
      }
      case "compile": {
        // the saved layout's module, written by publish.py; the host only saves and relays
        await this.onCompile();
        break;
      }
      // the self-test's results
      case "metrics": {
        // the self-test's results arrived from the canvas: write them and end the run
        if (process.env.PANELIST_SELFTEST_OUT) await this.finishSelfTest(m.metrics);
      }
    }
  };
}

/** The custom editor for *.layout.json: each opened document gets its own session and engine. */
class LayoutEditor implements vscode.CustomTextEditorProvider {
  private sessions = new Map<string, EditorSession>(); // the open layouts, by document URI

  constructor(private readonly context: vscode.ExtensionContext) {}

  /** The "Save and compile this layout" command: compile the layout in the active tab, as its canvas would. */
  async compileActive(): Promise<void> {
    // the active tab's document, when that tab is a panelist editor
    const input = vscode.window.tabGroups.activeTabGroup.activeTab?.input;
    const session = input instanceof vscode.TabInputCustom ? this.sessions.get(input.uri.toString()) : undefined;
    if (session) await session.onCompile();
    else void vscode.window.showInformationMessage("Open a layout (*.layout.json) in the panelist editor first.");
  }

  /** Open one layout in a tab: load the canvas page, start a session, render again on every change of the text, pass
   *  the canvas's messages to the session, and stop the engine when the tab closes. */
  async resolveCustomTextEditor(document: vscode.TextDocument, panel: vscode.WebviewPanel): Promise<void> {
    // the Python that draws this figure, found before the canvas loads so the session is there for its first message
    const who = await interpreterFor(document.uri);
    // one session per tab, with its own engine
    const session = new EditorSession(document, panel, who, pythonEnv(this.context.extensionPath, document.uri));
    this.sessions.set(document.uri.toString(), session);
    // the built canvas, with scripts allowed only from dist
    const dist = vscode.Uri.joinPath(this.context.extensionUri, "dist");
    panel.webview.options = { enableScripts: true, localResourceRoots: [dist] };
    panel.webview.html = page(panel.webview, dist);

    // any change of this document's text (an edit, undo, redo, typing in a text editor) is rendered again
    const changes = vscode.workspace.onDidChangeTextDocument((e) => {
      if (e.document.uri.toString() === document.uri.toString() && e.contentChanges.length) void session.update();
    });

    // messages from the canvas go to the session
    panel.webview.onDidReceiveMessage(session.onMessage);

    // closing the tab stops listening and stops the engine
    panel.onDidDispose(() => {
      changes.dispose();
      session.engine.dispose();
      // only this tab's own entry: the same layout may have been opened again in another tab
      if (this.sessions.get(document.uri.toString()) === session) this.sessions.delete(document.uri.toString());
    });
  }
}

/** The canvas page with VS Code's content-security policy, a nonce and webview URIs filled in. */
function page(webview: vscode.Webview, dist: vscode.Uri): string {
  // a fresh nonce per page, so only the page's own scripts run
  const nonce = Array.from({ length: 24 }, () => Math.floor(Math.random() * 36).toString(36)).join("");
  // the built page with its placeholders filled in: the CSP source, the nonce, the canvas script; no Qt bridge here
  return fs
    .readFileSync(path.join(dist.fsPath, "index.html"), "utf8")
    .replaceAll("{{cspSource}}", webview.cspSource)
    .replaceAll("{{nonce}}", nonce)
    .replace("{{script}}", webview.asWebviewUri(vscode.Uri.joinPath(dist, "canvas.js")).toString())
    .replace("{{bridge}}", "");
}
