import { useEffect, useState } from "react";

/**
 * Records how a student works on one task (`task:<position>`) or on live coding (`coding`),
 * for the teacher's analysis. Never started for a student who turned sharing off.
 *
 * Mouse and caret are sampled once per second as *dwell* on whatever is under them
 * (an element marked `data-region`, plus a code line where there is one), not as
 * pixel coordinates, so the data compares across screen sizes. Typing is recorded
 * as per-line insert/delete counts, merged while the student keeps typing in the
 * same direction on the same line.
 */

const TICK_MS = 1000;
const FLUSH_MS = 3000;
const IDLE_AFTER_MS = 30_000;
const MERGE_EDIT_MS = 1500;

type Event = { t: number; type: string; [key: string]: unknown };

export type LineResolver = (x: number, y: number) => number | null;

export class Tracker {
  private events: Event[] = [];
  private visitId = crypto.randomUUID();
  private time = { active: 0, idle: 0, away: 0 };
  private dwell = new Map<string, { r: string; line?: number; ms: number }>();
  private caretDwell = new Map<number, number>();
  private lastInput = Date.now();
  private idleSince: number | null = null;
  private pointer: { x: number; y: number; inside: boolean } = { x: 0, y: 0, inside: false };
  private caretLine: number | null = null;
  private lineResolver: LineResolver | null = null;
  private lastEdit: (Event & { line: number; ins: number; del: number }) | null = null;
  private draft: string | null = null;
  private sentDraft: string | null = null;
  private timers: number[] = [];
  private stopped = false;

  constructor(private context: string) {}

  start() {
    this.stopped = false;
    this.push("visit_start", { w: window.innerWidth, h: window.innerHeight });
    this.timers.push(window.setInterval(() => this.tick(), TICK_MS));
    this.timers.push(window.setInterval(() => this.flush(), FLUSH_MS));
    document.addEventListener("visibilitychange", this.onVisibility);
    window.addEventListener("pagehide", this.onPageHide);
    for (const type of ["keydown", "pointerdown", "wheel"] as const) window.addEventListener(type, this.onInput, { passive: true });
    window.addEventListener("pointermove", this.onPointerMove, { passive: true });
    document.documentElement.addEventListener("pointerleave", this.onPointerLeave);
  }

  stop() {
    if (this.stopped) return;
    this.stopped = true;
    this.push("visit_end", {});
    this.flush(true);
    this.timers.forEach((id) => window.clearInterval(id));
    document.removeEventListener("visibilitychange", this.onVisibility);
    window.removeEventListener("pagehide", this.onPageHide);
    for (const type of ["keydown", "pointerdown", "wheel"] as const) window.removeEventListener(type, this.onInput);
    window.removeEventListener("pointermove", this.onPointerMove);
    document.documentElement.removeEventListener("pointerleave", this.onPointerLeave);
  }

  setLineResolver(fn: LineResolver | null) {
    this.lineResolver = fn;
  }

  setDraft(draft: string) {
    this.draft = draft;
  }

  setCaretLine(line: number | null) {
    this.caretLine = line;
    this.markInput();
  }

  edit(line: number, ins: number, del: number) {
    this.markInput();
    const now = Date.now();
    const sameDirection = this.lastEdit && (ins > 0 && del === 0) === (this.lastEdit.ins > 0 && this.lastEdit.del === 0);
    if (this.lastEdit && this.lastEdit.line === line && sameDirection && now - this.lastEdit.t < MERGE_EDIT_MS) {
      this.lastEdit.ins += ins;
      this.lastEdit.del += del;
      this.lastEdit.t = now;
      return;
    }
    this.lastEdit = { t: now, type: "edit", line, ins, del };
    this.events.push(this.lastEdit);
  }

  paste(line: number, chars: number) {
    this.push("paste", { line, chars });
  }

  choose(option: string) {
    this.push("choose", { option });
  }

  move(from: number, to: number) {
    this.push("move", { from, to });
  }

  // ---- internals -----------------------------------------------------------

  private push(type: string, data: Record<string, unknown>) {
    this.events.push({ t: Date.now(), type, ...data });
  }

  private markInput = () => {
    this.lastInput = Date.now();
    if (this.idleSince !== null) {
      this.push("idle_end", { ms: Date.now() - this.idleSince });
      this.idleSince = null;
    }
  };

  private onInput = () => this.markInput();

  private onPointerMove = (e: PointerEvent) => {
    this.pointer = { x: e.clientX, y: e.clientY, inside: true };
    this.markInput();
  };

  private onPointerLeave = () => {
    this.pointer.inside = false;
  };

  private onVisibility = () => {
    if (document.hidden) {
      this.push("hidden", {});
      this.flush(true);
    } else {
      this.push("visible", {});
      this.markInput();
    }
  };

  private onPageHide = () => this.stop();

  private regionAtPointer(): { r: string; line?: number } | null {
    if (!this.pointer.inside) return null;
    const el = document.elementFromPoint(this.pointer.x, this.pointer.y);
    const host = el?.closest<HTMLElement>("[data-region]");
    if (!host) return null;
    const r = host.dataset.region!;
    const lineHost = el?.closest<HTMLElement>("[data-line]");
    if (lineHost) return { r, line: Number(lineHost.dataset.line) };
    if (r === "editor" && this.lineResolver) {
      const line = this.lineResolver(this.pointer.x, this.pointer.y);
      if (line) return { r, line };
    }
    return { r };
  }

  private tick() {
    const now = Date.now();
    if (document.hidden) {
      this.time.away += TICK_MS;
      return;
    }
    if (now - this.lastInput > IDLE_AFTER_MS) {
      if (this.idleSince === null) {
        this.idleSince = this.lastInput;
        this.events.push({ t: this.lastInput, type: "idle_start" });
      }
      this.time.idle += TICK_MS;
      return;
    }
    this.time.active += TICK_MS;
    const at = this.regionAtPointer();
    if (at) {
      const key = `${at.r}|${at.line ?? ""}`;
      const entry = this.dwell.get(key) ?? { ...at, ms: 0 };
      entry.ms += TICK_MS;
      this.dwell.set(key, entry);
    }
    if (this.caretLine !== null) this.caretDwell.set(this.caretLine, (this.caretDwell.get(this.caretLine) ?? 0) + TICK_MS);
  }

  private flush(final = false) {
    const t = Date.now();
    const batch = this.events;
    this.events = [];
    this.lastEdit = null;
    if (this.time.active || this.time.idle || this.time.away) batch.push({ t, type: "time", ...this.time });
    this.time = { active: 0, idle: 0, away: 0 };
    for (const d of this.dwell.values()) batch.push({ t, type: "dwell", ...d });
    this.dwell.clear();
    for (const [line, ms] of this.caretDwell) batch.push({ t, type: "caret", line, ms });
    this.caretDwell.clear();

    const draft = this.draft !== this.sentDraft ? this.draft : null;
    if (!batch.length && draft === null) return;
    this.sentDraft = this.draft;
    const body = JSON.stringify({
      context: this.context,
      visit_id: this.visitId,
      events: batch,
      ...(draft !== null ? { draft } : {}),
    });
    if (final && navigator.sendBeacon) {
      navigator.sendBeacon("/api/telemetry", new Blob([body], { type: "application/json" }));
      return;
    }
    fetch("/api/telemetry", { method: "POST", body, headers: { "Content-Type": "application/json" }, keepalive: final }).catch(() => {
      // Lost activity data is acceptable; the student's work is saved by run/check.
    });
  }
}

/**
 * A running Tracker for `context` while `sharing` is on; null otherwise. Switching sharing back on
 * starts a new visit; switching it off (or leaving the page) stops and flushes the current one.
 */
export function useTracker(context: string, sharing: boolean): Tracker | null {
  const [tracker, setTracker] = useState<Tracker | null>(null);
  useEffect(() => {
    if (!sharing) {
      setTracker(null);
      return;
    }
    const t = new Tracker(context);
    t.start();
    setTracker(t);
    return () => t.stop();
  }, [context, sharing]);
  return tracker;
}
