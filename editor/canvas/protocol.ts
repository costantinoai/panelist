// Messages between the canvas and its host, and the render the Python server sends.
// The host (VS Code extension or standalone window) only relays these; it implements no layout logic.

import type { Grids, LayoutGrid } from "./grids";

/** A rectangle in page millimetres, origin at the page's top-left corner, y down. */
/** What inverting a symlog scale needs (render._scale_params). */
export interface ScaleParams {
  linthresh?: number;
  linscale?: number;
  base?: number;
}

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Pixel box [x, y, w, h] in the rendered image (origin top-left), as sent by `panelist serve`. */
export type PxBox = [number, number, number, number];

interface ServerTarget {
  kind: "Axes" | "Text" | "Legend";
  group: string | null;
  box: PxBox | null; // drawn extent (Axes: with labels and ticks)
  frame?: PxBox; // Axes only: allocated rect, what resizing changes
  rect_mm?: [number, number, number, number];
  drawn_mm?: [number, number, number, number]; // Axes only: drawn frame (smaller when the aspect is fixed)
  fixed_aspect?: boolean; // images, RDMs, set_aspect: resized proportionally
  xlim?: [number, number];
  ylim?: [number, number]; // Axes: the limits shown (a crop's), data units
  own_xlim?: [number, number];
  own_ylim?: [number, number]; // Axes: the plotting code's own limits, before any crop
  typed_view?: boolean; // Axes: limits typed in the inspector (frame kept)
  xscale?: string;
  yscale?: string; // Axes: "linear", "log", "symlog", "logit", ...
  xscale_params?: ScaleParams;
  yscale_params?: ScaleParams; // Axes: symlog's linthresh, linscale and base
  hidden?: boolean; // hidden by the layout (Delete): measured as if drawn
  text?: string;
  own_text?: string; // Text: its string now, and the script's own
  zorder?: number; // drawing order (higher is in front)
  series?: DrawnLine[]; // Axes: its lines as drawn, by key (label or #n)
  three_d?: boolean; // a 3D plot (its z axis has ticks)
  labels?: AxesLabels;
  own_labels?: AxesLabels; // Axes: title and axis labels now, and the script's own
}

interface ServerGroup {
  name: string;
  members: string[]; // direct members: targets or groups (groups nest)
  group?: string | null; // the group holding this one, if any
  targets?: string[]; // every target inside, at any depth
  box: PxBox;
  translate_mm: [number, number];
  plots?: string[][] | false; // the plot level made when it is first entered (plots.py); false: switched off
}

/** Text styles by role (layout `styles.roles`); see AGENTS.md. */
export type Role = "panel_letter" | "title" | "axis_label" | "tick_label" | "legend" | "legend_title" | "annotation";
export interface Style {
  size?: number;
  weight?: "normal" | "bold";
  style?: "normal" | "italic";
  family?: string[];
}
export type RoleStyles = Partial<Record<Role, Style>>;
/** The layout's role styles, which named objects they reach now and could reach, and whether they reach every
 *  text in the figure (all_text: unnamed Axes, colorbars, figure titles and texts too). */
export interface TextStyles {
  roles: RoleStyles;
  apply_to: string[];
  reachable: string[];
  all_text?: boolean;
  preset?: string | null;
} // preset: the one the layout follows
/** A style preset file (built-in or the user's own; `panelist styles` lists them). */
/** A journal's page sizes in a preset: named widths (single, 1.5, double column...) and the page depth. */
interface PageSizes {
  widths_mm: Record<string, number>;
  max_height_mm?: number;
  source?: string;
  checked?: string;
}
export interface Preset {
  id: string;
  name: string;
  project?: boolean;
  roles?: RoleStyles;
  look?: LookSpec;
  page?: PageSizes;
  rules?: Record<string, unknown>;
  builtin: boolean;
  description?: string;
  source?: string;
  checked?: string;
}

/** Shapes and texts the layout owns (its `shapes` and `texts`); see AGENTS.md. */
export type ShapeKind = "line" | "arrow" | "rect" | "ellipse" | "inset";
interface ShapeStyle {
  color?: string;
  fill?: string;
  width_pt?: number;
  dash?: "solid" | "dashed" | "dotted";
  heads?: "end" | "start" | "both";
}
export interface ShapeSpec {
  id: string;
  kind: ShapeKind;
  points_mm?: [[number, number], [number, number]];
  rect_mm?: [number, number, number, number];
  style?: ShapeStyle;
  follow?: string;
  inset?: string;
  parent?: string;
  region?: [number, number, number, number];
}
export interface TextSpec {
  id: string;
  text: string;
  role?: Role;
  at_mm?: [number, number];
  ha?: string;
  va?: string;
  follow?: string;
  color?: string;
  rotation?: number;
  anchor?: { target: string; point: [number, number]; offset_mm?: [number, number] };
  box?: { fill?: string; edge?: string; pad_mm?: number };
}
/** One owned shape or text as drawn: its layout entry, what it follows and how far that moves it. */
export interface ServerOwned {
  id: string;
  kind: ShapeKind | "text";
  box: PxBox | null;
  zorder?: number;
  follows: string | null;
  spec: ShapeSpec | TextSpec;
  shift_mm: [number, number];
}

/** The figure's look (layout `look`); see AGENTS.md. A palette is stored as its resolved colours. */
export type Side = "top" | "right" | "left" | "bottom";
export type Showable = "title" | "axis_labels" | "tick_labels" | "legend" | "grid" | "colorbar";
export interface LookSpec {
  palette?: { name: string; colors: string[] };
  colormap?: { name: string; colors: string[] }; // colour-mapped plots (images, heatmaps): the map's stops
  line_width_pt?: number;
  spine_width_pt?: number;
  tick_length_pt?: number;
  tick_width_pt?: number;
  bar_edge_width_pt?: number;
  spines?: Partial<Record<Side, boolean>>;
  tick_direction?: "in" | "out" | "inout";
  bar_edge_color?: string;
  show?: Partial<Record<Showable, boolean>>;
}
export interface Look {
  figure?: LookSpec;
  panels?: Record<string, LookSpec>;
}
/** One change to a look: a key set, or removed (null); spines and show change side by side. A palette is sent as a
 *  name and the number of series to sample a gradient for (the backend resolves it), or as your own colours. */
export type LookChange = {
  [K in keyof LookSpec]?:
    | (K extends "palette"
        ? { name: string; n: number } | { name: string; colors: string[] }
        : K extends "colormap"
          ? { name: string }
          : K extends "spines"
            ? Partial<Record<Side, boolean | null>>
            : K extends "show"
              ? Partial<Record<Showable, boolean | null>>
              : LookSpec[K])
    | null;
};
/** What the render says about the look: the layout's, each scope's series count, colour-mapped artists and effective spec ("figure", plots, groups). */
export interface ServerLook {
  look: Look;
  series: Record<string, number>;
  mapped?: Record<string, number>;
  effective: Record<string, LookSpec>;
}
/** A palette the picker offers (on open): matplotlib's or seaborn's, grouped by kind. */
export interface PaletteEntry {
  name: string;
  group: string;
  source: string;
  discrete: boolean;
  colors: string[];
}

/** A figure text no target names (a suptitle, a subfigure title, fig.text), by its kind key: what `content` can rewrite. */
interface FigureText {
  key: string;
  text: string;
  own: string;
  box: PxBox | null;
}

/** One plot axis's ticks as the layout sets them (see AGENTS.md, `ticks`). */
export interface TickSpec {
  at?: number[];
  step?: number;
  max_n?: number;
  rotation?: number;
  scale?: "linear" | "log" | "symlog" | "logit";
  format?: "percent" | "fraction_percent" | "sci" | "thousands";
  decimals?: number;
  labels?: Record<string, boolean>;
  minor?: boolean;
}

/** A plot's line as drawn (render), and the layout's settings for one line (`series`). */
export interface DrawnLine {
  key: string;
  color: string;
  linestyle: string;
  linewidth: number;
  marker: string;
  markersize: number;
}
export interface SeriesStyle {
  color?: string;
  linestyle?: string;
  linewidth_pt?: number;
  marker?: string;
  markersize_pt?: number;
}

/** One object's text style over the roles (the layout's `overrides`). */
export interface Override {
  target: string;
  role?: string;
  size?: number;
  weight?: string;
  style?: string;
  family?: string[];
  color?: string;
  rotation?: number;
}

export interface ServerRender {
  unbound?: PxBox[]; // drawn by the script, named by no target (an unnamed suptitle)
  figure_texts?: FigureText[];
  ticks?: Record<string, { x?: TickSpec; y?: TickSpec; z?: TickSpec }>;
  legends?: Record<string, { ncols?: number; frame?: boolean; title?: string; loc?: string }>;
  overrides?: Override[]; // the layout's per-object text styles
  series?: Record<string, Record<string, SeriesStyle>>; // the layout's per-line settings   // the layout's legend settings   // the layout's ticks per plot (the Ticks section)                   // the figure's texts by kind key (fig:suptitle, ...)
  page_mm: [number, number];
  size_px: [number, number];
  top_px?: number; // the image's first row lies this far (< 1 px) below the page top
  px_per_mm: number;
  engine?: { version: string; source: string }; // on open: which panelist answered
  png?: string; // base64 PNG of the whole page (the first render, a new size, a big change)
  patch?: { x: number; y: number; w: number; h: number; png: string }; // only the region that changed: pasted on the picture shown
  // neither: the picture shown is still right (the layout changed nothing that is drawn: a group made, a grid drawn)
  picture?: number; // the render's number; the host says which one its canvas shows
  groups: ServerGroup[];
  targets: Record<string, ServerTarget>;
  grids?: Grids; // the layout's grids as stored (geometry: grids.ts)
  styles?: TextStyles; // the layout's text styles (the Text panel)
  presets?: { presets: Preset[]; errors: string[] }; // on open: style presets, and files that could not be read
  fonts?: string[]; // on open: installed font families
  owned?: ServerOwned[]; // shapes and texts the layout owns, as drawn
  look?: ServerLook; // the figure's look (the Look panel)
  palettes?: PaletteEntry[]; // on open: the palettes the picker offers
  timing_ms: Record<string, number>;
  partial: boolean; // only the selection was redrawn over a cached background
  exact: boolean; // false: a partial render overlapped other artists
}

/** A layout edit, applied by panelist.edits on the Python side (the only implementation). */
export type Edit =
  | { op: "translate_group"; group: string; dx_mm: number; dy_mm: number }
  | { op: "set_group_translate"; group: string; x_mm: number; y_mm: number }
  | { op: "place_axes"; target: string; rect_mm: [number, number, number, number] }
  | { op: "translate_target"; target: string; dx_mm: number; dy_mm: number }
  | { op: "group"; items: string[]; name?: string }
  | { op: "ungroup"; group: string }
  | { op: "move_to"; item: string; group: string | null } // into another group, keeping its place
  | { op: "plot_level"; group: string; on: boolean }
  | { op: "set_grid"; grid: string; spec: LayoutGrid }
  | { op: "delete_grid"; grid: string }
  | { op: "set_styles"; roles?: Partial<Record<Role, Style | null>>; apply_to?: "all" | string[]; replace?: boolean }
  | { op: "set_page"; width_mm?: number; height_mm?: number }
  | { op: "move_frame"; dx_mm?: number; dy_mm?: number; kx?: number; ky?: number } // the script's figure on the page
  | { op: "set_content"; target: string; key?: keyof AxesLabels; text: string | null } // write over a script's text
  | { op: "set_hidden"; names: string[]; hidden: boolean } // hide targets the script draws (Delete), or show them
  | {
      op: "set_view";
      target: string;
      xlim?: [number, number] | null;
      ylim?: [number, number] | null;
      typed?: boolean | null;
    }
  | { op: "set_zorder"; names: Record<string, number | null> } // what is drawn in front
  | { op: "set_preset"; id: string | null }
  | { op: "set_legend"; target: string; change: Record<string, unknown> | null }
  | { op: "set_series"; target: string; key: string; change: Record<string, unknown> | null } // one line of a plot
  | { op: "set_override"; target: string; role?: string; change: Record<string, unknown> | null } // one object's text style   // a legend's columns, frame, title, corner                       // the preset the layout follows (by reference)
  | { op: "set_ticks"; target: string; axis: "x" | "y" | "z"; change: Record<string, unknown> | null }
  | { op: "set_shape"; shape: ShapeSpec }
  | { op: "set_text"; text: TextSpec }
  | { op: "delete_owned"; id: string }
  | { op: "set_look"; scope: string; change: LookChange | null }
  | { op: "batch"; edits: Edit[] };

/** An Axes' texts the layout can rewrite. */
export interface AxesLabels {
  title: string;
  xlabel: string;
  ylabel: string;
}

export type ToHost =
  | { type: "ready"; width_px: number }
  | { type: "view"; width_px: number } // the canvas wants a sharper or lighter render
  | { type: "edit"; edit: Edit; seq: number; merge?: boolean } // seq: numbers the edit, echoed on renders that include it;
  // merge: part of the previous undo step (a follow-up)
  | { type: "focus"; names: string[] } // the selection: the server prepares to redraw only these
  | { type: "refresh" } // after partial renders: one exact full draw
  | { type: "undo" }
  | { type: "redo" }
  | { type: "save" } // write the shown layout to its file (nothing is saved before)
  | { type: "metrics"; metrics: Record<string, unknown> }
  | { type: "switchLayout"; path: string } // show another layout of the same figure
  | { type: "newLayout"; name: string } // a copy of the shown layout, as it is now, as <figure>.<name>
  | { type: "export"; format: ExportFormat; dpi: number; overwrite?: boolean } // the shown layout's figure, saved
  | { type: "compile" } // save the shown layout, then write its module (what the script imports)
  | { type: "preflight"; preset: string }; // check the shown figure against a preset

/** A preflight report (preflight.py): what does not meet the preset, and what was checked. */
export interface Preflight {
  journal: string;
  issues: Array<{ level: "error" | "warning"; text: string; select?: string }>;
  checked: string[];
}

export type ExportFormat = "pdf" | "png" | "svg" | "tiff";
/** Export's formats and dpi range, as export.py's FORMATS and DPI_RANGE (a Python test keeps them equal). */
export const EXPORT_FORMATS: Array<[ExportFormat, string]> = [
  ["pdf", "PDF"],
  ["png", "PNG"],
  ["svg", "SVG"],
  ["tiff", "TIFF"],
];
export const EXPORT_DPI: [number, number] = [50, 2400];

/** The layouts of the figure shown (layouts.py): each its own file. `previous`: the one shown before (standalone). */
export interface LayoutsInfo {
  current: string;
  layouts: Array<{ path: string; name: string }>;
  unsaved: string[];
  previous: string | null;
}

export type FromHost =
  | { type: "render"; render: ServerRender; seq: number } // seq: the last edit already in the rendered text
  | { type: "busy"; text: string }
  | { type: "error"; message: string }
  | { type: "exported"; path: string; bytes?: number; exists?: boolean } // exists: not written, the file is there
  | { type: "compiled"; written: string[] } // the files a compile wrote: the module, and a shared runtime
  | { type: "preflight"; result: Preflight }
  | ({ type: "layouts" } & LayoutsInfo)
  | { type: "selftest"; group: string; dx_mm: number; dy_mm: number; show?: string; engine?: string }; // engine: the source it must be   // show: a command to run at the end (for screenshots)
