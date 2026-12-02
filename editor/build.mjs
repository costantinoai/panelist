// Bundle the shared canvas and the VS Code extension into dist/.
import { build } from "esbuild";
import { copyFileSync, cpSync, mkdirSync, rmSync } from "node:fs";
import { basename } from "node:path";
mkdirSync("dist", { recursive: true });
await build({
  entryPoints: ["canvas/main.ts"],
  bundle: true,
  outfile: "dist/canvas.js",
  format: "iife",
  target: "es2020",
  minify: false,
});
await build({
  entryPoints: ["vscode/extension.ts"],
  bundle: true,
  outfile: "dist/extension.js",
  platform: "node",
  format: "cjs",
  target: "node18",
  external: ["vscode"],
});
copyFileSync("canvas/index.html", "dist/index.html");
// the standalone window (panelist edit) reads the canvas from inside the Python package, so a pip-installed panelist
// has it too: the same two files go there
const inPackage = "../src/panelist/canvas_dist";
mkdirSync(inPackage, { recursive: true });
for (const f of ["canvas.js", "index.html"]) copyFileSync(`dist/${f}`, `${inPackage}/${f}`);
// the extension carries the Python package itself, so the editor needs no pip install: a fresh copy of the source,
// without Python's caches, without the canvas (the extension has its own in dist/) and without hidden files or folders
// (tools leave some in a working copy; none belongs to the package)
const bundled = "bundled/libs/panelist";
rmSync(bundled, { recursive: true, force: true });
cpSync("../src/panelist", bundled, {
  recursive: true,
  filter: (src) =>
    !["__pycache__", "canvas_dist"].includes(basename(src)) && !basename(src).startsWith(".") && !src.endsWith(".pyc"),
});
// unit tests of the pure modules: bundled for node --test (npm test)
await build({
  entryPoints: [
    "canvas/geometry.test.ts",
    "canvas/commands.test.ts",
    "canvas/grids.test.ts",
    "canvas/gridtool.test.ts",
    "canvas/invariants.test.ts",
    "canvas/textstyles.test.ts",
    "canvas/owned.test.ts",
    "canvas/crop.test.ts",
    "canvas/look.test.ts",
    "canvas/levels.test.ts",
    "canvas/switcher.test.ts",
    "canvas/rulers.test.ts",
    "canvas/ticks.test.ts",
    "canvas/zorder.test.ts",
    "canvas/preflight.test.ts",
    "canvas/legend.test.ts",
    "canvas/series.test.ts",
  ],
  bundle: true,
  outdir: "dist-test",
  outExtension: { ".js": ".mjs" },
  platform: "node",
  format: "esm",
  target: "node18",
});
console.log(
  "built dist/canvas.js dist/extension.js dist/index.html dist-test/ bundled/libs/panelist/ and ../src/panelist/canvas_dist/",
);
