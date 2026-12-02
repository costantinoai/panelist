// VS Code host for the panelist canvas: a custom text editor for *.layout.json.
// Thin by design: the JSON text document is the only source of truth, layout edits are computed by
// `panelist serve` (panelist.edits, the single implementation), and this file only moves text and
// messages. VS Code's own save, undo/redo and dirty state therefore apply to every canvas edit.
import * as cp from "node:child_process";
import * as fs from "node:fs";
import * as path from "node:path";
import * as vscode from "vscode";

/** Register the panelist editor for *.layout.json files; in a self-test, open the named layout with it at once. */
export function activate(context: vscode.ExtensionContext): void {
  context.subscriptions.push(
    vscode.window.registerCustomEditorProvider("panelist.layout", new LayoutEditor(context), {
      webviewOptions: { retainContextWhenHidden: false },
    }),
  );
  const selftestFile = process.env.PANELIST_SELFTEST_FILE; // self-test: open this layout with the canvas
  if (selftestFile)
    void vscode.commands.executeCommand("vscode.openWith", vscode.Uri.file(selftestFile), "panelist.layout");
}

export function deactivate(): void {}

/** `panelist serve` as a child process: one JSON request per line, answers matched by id. */
class Engine {
  private proc: cp.ChildProcessWithoutNullStreams;
  private nextId = 1;
  private waiting = new Map<number, (r: { result?: any; error?: string }) => void>();
  private buf = "";

  /** Start `panelist serve` with the configured Python and extra PYTHONPATH, and route its output: progress lines, answers by id, and its exit with the last lines of its error output. */
  constructor(cwd: string, onExit: (msg: string) => void, onProgress: (text: string) => void) {
    const cfg = vscode.workspace.getConfiguration("panelist");
    const extra = cfg.get<string>("pythonPath", "");
    // PYTHONNOUSERSITE: the environment's own packages, never ~/.local ones (what the tests ran with)
    const env = {
      ...process.env,
      PYTHONDONTWRITEBYTECODE: "1",
      PYTHONNOUSERSITE: "1",
      PYTHONPATH: [extra, process.env.PYTHONPATH].filter(Boolean).join(path.delimiter),
    };
    this.proc = cp.spawn(cfg.get<string>("python", "python3"), ["-m", "panelist.cli", "serve"], { cwd, env });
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
    this.proc.on("exit", (code) => onExit(`panelist serve exited (${code}). ${err.split("\n").slice(-6).join(" ")}`));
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
  readonly engine: Engine;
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
  ) {
    // the engine runs in the layout's folder; its failures and its progress while opening go to the canvas
    this.engine = new Engine(
      path.dirname(document.uri.fsPath),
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
    fs.writeFileSync(
      process.env.PANELIST_SELFTEST_OUT!,
      JSON.stringify({ host: "vscode", vscode: vscode.version, ...metrics }, null, 1),
    );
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
  constructor(private readonly context: vscode.ExtensionContext) {}

  /** Open one layout in a tab: load the canvas page, start a session, render again on every change of the text, pass
   *  the canvas's messages to the session, and stop the engine when the tab closes. */
  async resolveCustomTextEditor(document: vscode.TextDocument, panel: vscode.WebviewPanel): Promise<void> {
    // the built canvas, with scripts allowed only from dist
    const dist = vscode.Uri.joinPath(this.context.extensionUri, "dist");
    panel.webview.options = { enableScripts: true, localResourceRoots: [dist] };
    panel.webview.html = page(panel.webview, dist);
    // one session per tab
    const session = new EditorSession(document, panel);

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
