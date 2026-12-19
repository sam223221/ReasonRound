/* The live drawing's shapes: what each tool draws, how it is drawn at any size, and what the eraser touches.
   Points are fractions of the surface (the slide picture, or the projector's screen for live coding), so a
   shape lands in the same place on every screen. The limits are the server's (backend/live.py): it drops,
   without a word, a shape that breaks one of them. */

import type { InkItem } from "./types";

export type { InkItem };
/** What a finished shape is: a tool that leaves something on the surface. */
export type ShapeTool = InkItem["tool"];
/** Every tool in the modal: the shapes, plus the pointer (a red dot, never kept) and the eraser. */
export type InkTool = "pointer" | ShapeTool | "eraser";
/** "slide:N" (N counts from 0) or "coding". */
export type Surface = string;
export type Point = [number, number];

/** In key order: 1 Pointer … 8 Eraser. */
export const TOOLS: { tool: InkTool; key: string; label: string }[] = [
  { tool: "pointer", key: "1", label: "Pointer" },
  { tool: "rect", key: "2", label: "Rectangle" },
  { tool: "ellipse", key: "3", label: "Circle" },
  { tool: "arrow", key: "4", label: "Arrow" },
  { tool: "line", key: "5", label: "Line" },
  { tool: "dashed", key: "6", label: "Dashed line" },
  { tool: "pen", key: "7", label: "Pen" },
  { tool: "eraser", key: "8", label: "Eraser" },
];

export const COLORS: { value: string; label: string }[] = [
  { value: "#c4242a", label: "Red" },
  { value: "#1d5fbf", label: "Blue" },
  { value: "#2e7d32", label: "Green" },
  { value: "#0e1310", label: "Black" },
];
/** The pointer is always the red dot. */
export const POINTER_COLOR = COLORS[0].value;

export const MAX_ITEMS = 500;
export const MAX_POINTS = 2000;
const LOW = -0.1;
const HIGH = 1.1;

export const slideSurface = (index: number): Surface => `slide:${index}`;
export const isSlide = (surface: Surface | null | undefined) => !!surface?.startsWith("slide:");
export const isShapeTool = (tool: InkTool): tool is ShapeTool => tool !== "pointer" && tool !== "eraser";

/** A coordinate as the server keeps it: a little past the edge at most, to 4 decimals. */
export const coord = (v: number) => Math.round(Math.min(HIGH, Math.max(LOW, v)) * 10_000) / 10_000;
export const point = (x: number, y: number): Point => [coord(x), coord(y)];

/** A fresh id, well under the server's 40 characters. */
export function newId(): string {
  const random =
    typeof crypto !== "undefined" && "randomUUID" in crypto
      ? crypto.randomUUID()
      : `${Math.random().toString(36).slice(2)}${Math.random().toString(36).slice(2)}`;
  return random.slice(0, 36);
}

/** The line width on a surface `w` pixels wide: fixed relative to the surface, so it looks the same everywhere. */
export const strokeWidth = (w: number) => Math.max(1.5, w * 0.0032);
/** The pointer's dot. */
export const dotRadius = (w: number) => Math.max(5, w * 0.007);

/** The dashes of the dashed line, in the stroke's own proportions. */
export function dashArray(tool: ShapeTool, stroke: number): string | undefined {
  return tool === "dashed" ? `${(stroke * 2.6).toFixed(1)} ${(stroke * 2.4).toFixed(1)}` : undefined;
}

/** The SVG path of a shape on a surface `w`×`h` pixels: arrows get their head, the pen a smooth curve. */
export function itemPath(item: InkItem, w: number, h: number): string {
  const pts = item.points.map(([x, y]) => [x * w, y * h] as Point);
  if (pts.length === 0) return "";
  const f = (n: number) => n.toFixed(1);
  const [x0, y0] = pts[0];
  const [x1, y1] = pts[pts.length - 1];
  switch (item.tool) {
    case "rect":
      return `M${f(x0)} ${f(y0)}H${f(x1)}V${f(y1)}H${f(x0)}Z`;
    case "ellipse": {
      const cx = (x0 + x1) / 2;
      const cy = (y0 + y1) / 2;
      const rx = Math.abs(x1 - x0) / 2;
      const ry = Math.abs(y1 - y0) / 2;
      return `M${f(cx - rx)} ${f(cy)}A${f(rx)} ${f(ry)} 0 1 0 ${f(cx + rx)} ${f(cy)}A${f(rx)} ${f(ry)} 0 1 0 ${f(cx - rx)} ${f(cy)}Z`;
    }
    case "arrow": {
      const len = Math.hypot(x1 - x0, y1 - y0);
      if (len === 0) return `M${f(x0)} ${f(y0)}L${f(x1)} ${f(y1)}`;
      const head = Math.min(len * 0.45, Math.max(strokeWidth(w) * 4, w * 0.016));
      const angle = Math.atan2(y1 - y0, x1 - x0);
      const spread = Math.PI / 6.5;
      const ax = x1 - head * Math.cos(angle - spread);
      const ay = y1 - head * Math.sin(angle - spread);
      const bx = x1 - head * Math.cos(angle + spread);
      const by = y1 - head * Math.sin(angle + spread);
      return `M${f(x0)} ${f(y0)}L${f(x1)} ${f(y1)}M${f(ax)} ${f(ay)}L${f(x1)} ${f(y1)}L${f(bx)} ${f(by)}`;
    }
    case "pen": {
      if (pts.length < 3) return `M${f(x0)} ${f(y0)}L${f(x1)} ${f(y1)}`;
      // Through the midpoints, with each point as the control: a smooth line with no corners at the samples.
      let d = `M${f(x0)} ${f(y0)}`;
      for (let i = 1; i < pts.length - 1; i++) {
        const [px, py] = pts[i];
        const [nx, ny] = pts[i + 1];
        d += `Q${f(px)} ${f(py)} ${f((px + nx) / 2)} ${f((py + ny) / 2)}`;
      }
      return d + `L${f(x1)} ${f(y1)}`;
    }
    default: // line, dashed
      return `M${f(x0)} ${f(y0)}L${f(x1)} ${f(y1)}`;
  }
}

/* ---- the eraser ------------------------------------------------------------------------------- */

function segmentDistance(p: Point, a: Point, b: Point): number {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const len2 = dx * dx + dy * dy;
  const t = len2 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2)) : 0;
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
}

function polylineDistance(p: Point, pts: Point[]): number {
  if (pts.length === 1) return Math.hypot(p[0] - pts[0][0], p[1] - pts[0][1]);
  let best = Infinity;
  for (let i = 1; i < pts.length; i++) best = Math.min(best, segmentDistance(p, pts[i - 1], pts[i]));
  return best;
}

/** The outline a shape draws, as lines, in units of the surface's width (`aspect` is its width over height). */
function outline(item: InkItem, aspect: number): Point[][] {
  const pts = item.points.map(([x, y]) => [x, y / aspect] as Point);
  const [x0, y0] = pts[0];
  const [x1, y1] = pts[pts.length - 1];
  switch (item.tool) {
    case "rect":
      return [
        [
          [x0, y0],
          [x1, y0],
          [x1, y1],
          [x0, y1],
          [x0, y0],
        ],
      ];
    case "ellipse": {
      const cx = (x0 + x1) / 2;
      const cy = (y0 + y1) / 2;
      const rx = Math.abs(x1 - x0) / 2;
      const ry = Math.abs(y1 - y0) / 2;
      const ring: Point[] = [];
      for (let i = 0; i <= 48; i++) ring.push([cx + rx * Math.cos((i / 48) * 2 * Math.PI), cy + ry * Math.sin((i / 48) * 2 * Math.PI)]);
      return [ring];
    }
    case "pen":
      return [pts];
    default:
      return [[pts[0], pts[pts.length - 1]]];
  }
}

/**
 * The shape the eraser touches at (x, y), the one drawn last first, or null. `x`, `y` are fractions of the
 * surface and `tolerance` a fraction of its width; `aspect` (width over height) keeps a circle round.
 */
export function hitTest(items: InkItem[], x: number, y: number, tolerance: number, aspect = 1): string | null {
  const p: Point = [x, y / aspect];
  for (let i = items.length - 1; i >= 0; i--) {
    const item = items[i];
    if (!item.points.length) continue;
    if (outline(item, aspect).some((line) => polylineDistance(p, line) <= tolerance)) return item.id;
  }
  return null;
}

/* ---- the pen's points ------------------------------------------------------------------------------ */

function simplify(pts: Point[], epsilon: number): Point[] {
  if (pts.length < 3) return pts;
  const keep = new Uint8Array(pts.length);
  keep[0] = keep[pts.length - 1] = 1;
  const stack: [number, number][] = [[0, pts.length - 1]];
  while (stack.length) {
    const [a, b] = stack.pop()!;
    let worst = 0;
    let at = -1;
    for (let i = a + 1; i < b; i++) {
      const d = segmentDistance(pts[i], pts[a], pts[b]);
      if (d > worst) {
        worst = d;
        at = i;
      }
    }
    if (at >= 0 && worst > epsilon) {
      keep[at] = 1;
      stack.push([a, at], [at, b]);
    }
  }
  return pts.filter((_, i) => keep[i]);
}

/**
 * A pen stroke the server will take: at least 2 points (a click is its point twice) and at most 2000, the
 * extra ones taken out where they change the line least.
 */
export function penPoints(pts: Point[]): Point[] {
  if (pts.length === 0) return pts;
  if (pts.length === 1) return [pts[0], pts[0]];
  let out = pts;
  for (let epsilon = 0.0005; out.length > MAX_POINTS && epsilon < 1; epsilon *= 2) out = simplify(pts, epsilon);
  if (out.length > MAX_POINTS) {
    const step = out.length / MAX_POINTS;
    out = Array.from({ length: MAX_POINTS }, (_, i) => out[Math.min(out.length - 1, Math.round(i * step))]);
    out[out.length - 1] = pts[pts.length - 1];
  }
  return out;
}
