// Inline stroke icons (24 x 24 grid, 1.75 px strokes), built as DOM nodes: no icon font, no CDN,
// no innerHTML. Each icon is a list of SVG path strings drawn with currentColor.
const PATHS = {
  select: ["M5 3l13 8-6 1.5L9.5 19z"],
  pan: [
    "M8 12V6.5a1.5 1.5 0 0 1 3 0V11",
    "M11 10.5V5a1.5 1.5 0 0 1 3 0v6",
    "M14 10.5V6.5a1.5 1.5 0 0 1 3 0V14a6 6 0 0 1-6 6h-.6a6 6 0 0 1-4.6-2.2L3.6 14.3a1.6 1.6 0 0 1 2.4-2.1L8 14",
  ],
  zoomIn: ["M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13z", "M20 20l-4.8-4.8", "M10.5 8v5M8 10.5h5"],
  zoomOut: ["M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13z", "M20 20l-4.8-4.8", "M8 10.5h5"],
  fit: ["M4 9V5a1 1 0 0 1 1-1h4", "M15 4h4a1 1 0 0 1 1 1v4", "M20 15v4a1 1 0 0 1-1 1h-4", "M9 20H5a1 1 0 0 1-1-1v-4"],
  eyeOff: ["M2 12s3.6-7 10-7c2 0 3.7.7 5.1 1.6M22 12s-3.6 7-10 7c-2 0-3.7-.7-5.1-1.6", "M4 20L20 4"],
  save: ["M5 4h11l3 3v13H5z", "M8 4v5h7V4", "M8 20v-6h8v6"],
  export: ["M12 3v12", "M7 8l5-5 5 5", "M5 15v5h14v-5"],
  toFront: ["M8 8h11v11H8z", "M5 16V5h11"],
  forward: ["M9 9h10v10H9z", "M5 15V5h10", "M14 6l2-2 2 2"],
  backward: ["M5 5h10v10H5z", "M9 19h10V9", "M14 18l2 2 2-2"],
  toBack: ["M5 5h11v11H5z", "M8 19h11V8"],
  ruler: ["M3 8h18v8H3z", "M7 8v3M11 8v4M15 8v3M19 8v4"],
  mmGrid: ["M4 4h16v16H4z", "M8 4v16M12 4v16M16 4v16M4 8h16M4 12h16M4 16h16"],
  snap: ["M6 4v7a6 6 0 0 0 12 0V4", "M6 8h4M14 8h4", "M10 4v7a2 2 0 0 0 4 0V4"],
  undo: ["M9 14L4 9l5-5", "M4 9h10.5a5.5 5.5 0 0 1 0 11H11"],
  redo: ["M15 14l5-5-5-5", "M20 9H9.5a5.5 5.5 0 0 0 0 11H13"],
  layers: ["M12 3l9 5-9 5-9-5z", "M3 13l9 5 9-5"],
  sliders: ["M4 7h10M18 7h2M4 17h2M10 17h10", "M16 5v4M8 15v4"],
  command: ["M9 6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3z"],
  help: ["M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z", "M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6", "M12 17h.01"],
  enter: ["M9 10l-5 5 5 5", "M20 4v7a4 4 0 0 1-4 4H4"],
  up: ["M14 15l-5-5 5-5", "M20 20v-7a4 4 0 0 0-4-4H4"],
  chevron: ["M6 9l6 6 6-6"],
  close: ["M6 6l12 12M18 6L6 18"],
  group: ["M4 4h7v7H4zM13 13h7v7h-7z", "M13 4h7v7h-7z"],
  axes: ["M4 4v16h16", "M7 15l4-5 3 3 5-6"],
  text: ["M5 6V4h14v2M12 4v16M9 20h6"],
  crop: ["M7 3v14h14", "M3 7h14v14"],
  line: ["M5 19L19 5"],
  arrow: ["M5 19L19 5", "M10 5h9v9"],
  rect: ["M4 6h16v12H4z"],
  ellipse: ["M12 6c4.4 0 8 2.7 8 6s-3.6 6-8 6-8-2.7-8-6 3.6-6 8-6z"],
  textBox: ["M3 5h18v14H3z", "M8 9h8M12 9v7"],
  letters: ["M5 18l3-9 3 9M6 15h4", "M14 9v9h3a2.2 2.2 0 000-4.5h-3m0 0h2.5a2.2 2.2 0 000-4.5H14"],
  legend: ["M4 6h3M4 12h3M4 18h3", "M10 6h10M10 12h10M10 18h10"],
  alignLeft: ["M4 3v18", "M8 7h10v4H8zM8 14h6v4H8z"],
  alignHCenter: ["M12 3v18", "M6 7h12v4H6zM8.5 14h7v4h-7z"],
  alignRight: ["M20 3v18", "M6 7h10v4H6zM10 14h6v4h-6z"],
  alignTop: ["M3 4h18", "M7 8h4v10H7zM14 8h4v6h-4z"],
  alignVCenter: ["M3 12h18", "M7 6h4v12H7zM14 8.5h4v7h-4z"],
  alignBottom: ["M3 20h18", "M7 6h4v10H7zM14 10h4v6h-4z"],
  distributeX: ["M4 4v16M20 4v16", "M9.5 8h5v8h-5z"],
  distributeY: ["M4 4h16M4 20h16", "M8 9.5h8v5H8z"],
  matchW: ["M4 8h16M4 16h16", "M7 5l-3 3 3 3M17 5l3 3-3 3"],
  matchH: ["M8 4v16M16 4v16", "M5 7l3-3 3 3M13 17l3 3 3-3"],
  grid: ["M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z"],
  ungroup: ["M4 4h6v6H4zM14 14h6v6h-6z", "M14 4h6v6h-6z", "M4 14h6v6H4z"],
  selectAll: ["M4 4h16v16H4z", "M8 8h8v8H8z"],
  layoutGrid: ["M4 4h16v16H4z", "M4 10h16M10 10v10"],
  plus: ["M12 6v12M6 12h12"],
  minus: ["M6 12h12"],
  stackBelow: ["M5 4h14v8H5z", "M5 15h14v5H5z", "M12 13v1"],
  stackRight: ["M4 5h8v14H4z", "M15 5h5v14h-5z", "M13 12h1"],
  fitGrid: ["M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z", "M2 2l3 3M22 2l-3 3M2 22l3-3M22 22l-3-3"],
  equalize: ["M4 4h16v16H4z", "M9.3 4v16M14.7 4v16"],
  trash: ["M5 7h14", "M10 7V5h4v2", "M7 7l1 13h8l1-13"],
  spanRight: ["M4 6h7v12H4zM13 6h7v12h-7z", "M8 12h8M14 10l2 2-2 2"],
  spanDown: ["M6 4h12v7H6zM6 13h12v7H6z", "M12 8v8M10 14l2 2 2-2"],
} as const;

export type IconName = keyof typeof PATHS;

const SVG = "http://www.w3.org/2000/svg";

/** One of the editor's line icons as an inline SVG of the given size, drawn in the current text colour and hidden
 *  from screen readers (the button around it carries the label). */
export function icon(name: IconName, size = 18): SVGSVGElement {
  // a 24-unit square drawn with round, unfilled strokes
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  // drawn at the given size
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("fill", "none");
  // strokes in the text colour, rounded, and hidden from screen readers
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.75");
  // round ends and joins
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  // the icon's paths
  for (const d of PATHS[name]) {
    // one path per stroke
    const p = document.createElementNS(SVG, "path");
    // the stroke path, added to the icon
    p.setAttribute("d", d);
    svg.appendChild(p);
  }
  return svg;
}
