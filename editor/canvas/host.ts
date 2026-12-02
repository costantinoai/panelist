// Connect the canvas to whichever host loaded it: a VS Code webview or the standalone Qt window.
// Both expose the same two operations, so the rest of the canvas never knows which one it runs in.
import type { FromHost, ToHost } from "./protocol";

export interface Host {
  kind: "vscode" | "qt"; // VS Code binds undo/redo keys itself; the Qt window relies on the canvas
  post(msg: ToHost): void;
  onMessage(cb: (msg: FromHost) => void): void;
}

declare const acquireVsCodeApi: undefined | (() => { postMessage(m: unknown): void });
declare const QWebChannel: any;
declare const qt: any;

/** Call `ready` once a host is connected; return false when the page was opened without one. */
export function connectHost(ready: (h: Host) => void): boolean {
  // inside VS Code: its webview messaging
  if (typeof acquireVsCodeApi === "function") {
    const api = acquireVsCodeApi();
    ready({
      kind: "vscode",
      post: (m) => api.postMessage(m),
      onMessage: (cb) => window.addEventListener("message", (e) => cb(e.data as FromHost)),
    });
    return true;
  }
  // inside the Qt window: its web channel to the Python bridge
  if (typeof QWebChannel !== "undefined" && typeof qt !== "undefined") {
    new QWebChannel(qt.webChannelTransport, (ch: any) => {
      const bridge = ch.objects.bridge; // PySide6 object: post(str) slot, message(str) signal
      // messages go out and come in as JSON strings
      ready({
        kind: "qt",
        post: (m) => bridge.post(JSON.stringify(m)),
        onMessage: (cb) => bridge.message.connect((s: string) => cb(JSON.parse(s) as FromHost)),
      });
    });
    return true;
  }
  // no host (a plain browser)
  return false;
}
