/* The size of live coding's code on the projector. The teacher picks it on the laptop; the projector sets its
   code at it and reports back the size that came out (Fit is measured there, on the real board). The limits
   are the backend's too (backend/live.py MIN_CODE_PX, MAX_CODE_PX). */

export const MIN_PX = 8;
export const MAX_PX = 48;
export const STEP_PX = 2;
/** The projector's own size: its CSS sets 24 px, a step larger on a screen 1600 px wide or more. */
export const DEFAULT_PX = 24;

/** The projector's own size (`default`), a size the teacher picked (`px`), or the largest size, up to the default, that shows every line (`fit`). */
export type CodeSize = { mode: "default" } | { mode: "fit" } | { mode: "px"; px: number };
/** A code size as it goes over the live connection. */
export type WireSize = "default" | "fit" | number;

/** Kept in this browser, so a reload (or the drawing modal's copy of the projector) knows the teacher's choice. */
export const SIZE_KEY = "aita.projector.codeSize";

const clamp = (px: number) => Math.min(MAX_PX, Math.max(MIN_PX, px));

/** Smaller code gets tighter lines, from the board's 1.65 at 24 px down to 1.3 at the floor. */
export function leading(px: number) {
  const t = Math.min(1, Math.max(0, (px - MIN_PX) / (24 - MIN_PX)));
  return 1.3 + 0.35 * t;
}

/** The CSS custom properties that set code at `px`: its size and its line height. */
export function codeVars(px: number) {
  return { "--proj-code": `${px}px`, "--proj-code-leading": leading(px).toFixed(3) };
}

export function readSize(): CodeSize {
  try {
    const saved = JSON.parse(localStorage.getItem(SIZE_KEY) ?? "null");
    if (saved?.mode === "fit") return { mode: "fit" };
    if (saved?.mode === "px" && Number.isFinite(saved.px)) return { mode: "px", px: clamp(saved.px) };
  } catch {
    // A broken or blocked store is the default size.
  }
  return { mode: "default" };
}

export function saveSize(size: CodeSize) {
  try {
    if (size.mode === "default") localStorage.removeItem(SIZE_KEY);
    else localStorage.setItem(SIZE_KEY, JSON.stringify(size));
  } catch {
    // Not kept past this page, but still applied.
  }
}

export const toWire = (size: CodeSize): WireSize => (size.mode === "px" ? size.px : size.mode);

export function fromWire(size: WireSize): CodeSize {
  if (size === "default" || size === "fit") return { mode: size };
  return { mode: "px", px: clamp(size) };
}

/** One step down from the size on screen, `px`, to the even size below it. */
export const smaller = (px: number): CodeSize => ({ mode: "px", px: Math.max(MIN_PX, Math.ceil(px / STEP_PX) * STEP_PX - STEP_PX) });
/** One step up from the size on screen, `px`, to the even size above it. */
export const larger = (px: number): CodeSize => ({ mode: "px", px: Math.min(MAX_PX, Math.floor(px / STEP_PX) * STEP_PX + STEP_PX) });
