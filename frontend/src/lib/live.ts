/* The live drawing's connection: one WebSocket per page (/api/live, see backend/live.py for the messages).
   It reconnects by itself within 3 s of a drop (or of a handshake that hangs for 4 s), notices a dead
   connection with a ping every few seconds, and keeps the shapes of each surface it has seen. While it is
   down, the screens show the `drawings` their polls carry, but nothing new is drawn: the teacher draws only
   over the socket. Components read it through `useInk` and `useLiveState`, so a moving pointer redraws only the
   drawing, not the page around it. */

import { useEffect, useState, useSyncExternalStore } from "react";
import type { WireSize } from "./codeSize";
import type { InkItem, Surface } from "./ink";
import type { Drawings } from "./types";

export type Role = "teacher" | "projector" | "student";
/** off: no session to follow; open: the shapes are live; ended: the session closed under it (no retry). */
export type LiveStatus = "off" | "connecting" | "open" | "reconnecting" | "ended";
/**
 * What the projector shows of live coding: its screen's size, how far the code is scrolled and its font size,
 * and the size of its code area (`cw`, `ch`), which the teacher's copy of it takes the shape of.
 */
export type ProjectorView = { w: number; h: number; scroll: number; size: number; cw?: number; ch?: number };
/**
 * Where the teacher has the projector's code: `row` lines down from the top (a fraction partway through one),
 * `left` em in from the left, at code size `size`. The projector follows it.
 */
export type Lead = { row: number; left: number; size: WireSize };
export type InkPointer = { x: number; y: number };

export type LiveMessage =
  | { t: "add"; surface: Surface; item: InkItem }
  | { t: "remove"; surface: Surface; id: string }
  | { t: "clear"; surface: Surface }
  | { t: "draft"; surface: Surface; item: InkItem | null }
  | { t: "pointer"; surface: Surface; x: number; y: number }
  | { t: "pointer"; surface: null }
  | ({ t: "view" } & ProjectorView)
  | ({ t: "lead" } & Lead);

type ShapeChange = Extract<LiveMessage, { t: "add" | "remove" | "clear" }>;
type Incoming =
  | ShapeChange
  | Extract<LiveMessage, { t: "draft" | "pointer" | "view" | "lead" }>
  | { t: "items"; surface: Surface | null; items: InkItem[] }
  | { t: "pong" };

/** The waits before each try to reconnect: never more than 3 s. */
const RETRY_MS = [250, 500, 1000, 2000, 3000];
const PING_MS = 4000;
/** No answer to a ping in this long: the connection is dead (a laptop that slept), start a new one. */
const SILENT_MS = 3000;
/** Still not open after this long: the handshake was lost (a Wi-Fi blip), start a new one rather than wait it out. */
const CONNECT_MS = 4000;
/** A pointer that hasn't moved in this long has gone. */
const POINTER_MS = 2000;
/** This socket's own shape changes, put back over a later snapshot of the surface that may predate them. */
const OWN_MS = 3000;
/** The server's close codes (backend/live.py). */
const UNAUTHORIZED = 4401;
const TOO_SLOW = 4408;
const ENDED = 4410;

/** The live coding mirror and the drawing modal talk through these (`postMessage`, same origin only). */
export const MIRROR_READY = "aita:mirror-ready";
export const MIRROR_VIEW = "aita:mirror-view";

const NONE: InkItem[] = [];

function apply(list: InkItem[], change: ShapeChange): InkItem[] {
  if (change.t === "add") return list.some((i) => i.id === change.item.id) ? list : [...list, change.item];
  if (change.t === "remove") return list.filter((i) => i.id !== change.id);
  return NONE;
}

export class Live {
  status: LiveStatus = "off";
  /** The projector's last live-coding view (teachers only). */
  view: ProjectorView | null = null;
  /** The teacher's last lead (projectors only). */
  lead: Lead | null = null;
  /** What the polls last said, for a surface this socket hasn't loaded. */
  polled: Drawings | null = null;

  private shapes = new Map<Surface, InkItem[]>();
  private drafts = new Map<Surface, InkItem>();
  private pointerAt: (InkPointer & { surface: Surface }) | null = null;
  private own: { at: number; change: ShapeChange }[] = [];
  /** What this page last said about where it is (the projector's view, the teacher's lead): sent again after every reconnect. */
  private sticky = new Map<"view" | "lead", string>();
  private listeners = new Set<() => void>();
  private version = 0;

  private ws: WebSocket | null = null;
  private session: string | null = null;
  private loaded = false;
  private attempt = 0;
  private heard = 0;
  private timers: { retry?: number; connect?: number; ping?: number; silent?: number; pointer?: number } = {};

  constructor(readonly role: Role) {}

  subscribe = (fn: () => void) => {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  };
  getVersion = () => this.version;

  private changed() {
    this.version++;
    this.listeners.forEach((fn) => fn());
  }

  /** Follows `session` (any key that changes when another session opens). */
  start(session: string) {
    if (this.session === session) return;
    this.stop();
    this.session = session;
    this.status = "connecting";
    window.addEventListener("online", this.wake);
    document.addEventListener("visibilitychange", this.wake);
    this.connect();
    this.changed();
  }

  stop() {
    window.removeEventListener("online", this.wake);
    document.removeEventListener("visibilitychange", this.wake);
    this.drop();
    // What was known belongs to that session; another one starts from its own first message.
    this.shapes.clear();
    this.own = [];
    this.view = null;
    this.lead = null;
    this.session = null;
    this.status = "off";
    this.changed();
  }

  /** Back on the network or back in view: reconnect now rather than at the next try, or check the line is alive. */
  private wake = () => {
    if (document.hidden || !this.session) return;
    if (this.status === "reconnecting" || this.status === "connecting") {
      if (!this.ws) this.connect();
    } else if (this.status === "open") this.ping();
  };

  private connect() {
    window.clearTimeout(this.timers.retry);
    const scheme = location.protocol === "https:" ? "wss:" : "ws:";
    let ws: WebSocket;
    try {
      ws = new WebSocket(`${scheme}//${location.host}/api/live?role=${this.role}`);
    } catch {
      return this.lost(0);
    }
    this.ws = ws;
    this.loaded = false;
    window.clearTimeout(this.timers.connect);
    this.timers.connect = window.setTimeout(() => {
      if (this.ws === ws && ws.readyState === WebSocket.CONNECTING) this.lost(0);
    }, CONNECT_MS);
    ws.onopen = () => {
      if (this.ws !== ws) return;
      window.clearTimeout(this.timers.connect);
      this.heard = Date.now();
      this.sticky.forEach((text) => ws.send(text));
      window.clearInterval(this.timers.ping);
      this.timers.ping = window.setInterval(() => this.ping(), PING_MS);
    };
    ws.onmessage = (e) => {
      if (this.ws !== ws) return;
      this.heard = Date.now();
      try {
        this.receive(JSON.parse(e.data) as Incoming);
      } catch {
        // Not ours to understand: ignored, as the server ignores ours.
      }
    };
    ws.onclose = (e) => {
      if (this.ws === ws) this.lost(e.code);
    };
  }

  /** Lets go of the socket without hearing from it again. */
  private drop() {
    const ws = this.ws;
    this.ws = null;
    window.clearTimeout(this.timers.retry);
    window.clearTimeout(this.timers.connect);
    window.clearInterval(this.timers.ping);
    window.clearTimeout(this.timers.silent);
    if (ws) {
      ws.onopen = ws.onmessage = ws.onclose = null;
      try {
        ws.close(1000);
      } catch {
        // Closing a socket that never opened can throw; it is gone either way.
      }
    }
    this.drafts.clear();
    this.setPointer(null);
  }

  private lost(code: number) {
    this.drop();
    if (!this.session) return;
    if (code === ENDED || code === UNAUTHORIZED) {
      // The session closed or another started (a new session key starts again), or this browser isn't in it.
      this.status = "ended";
      this.changed();
      return;
    }
    this.status = "reconnecting";
    const wait = code === TOO_SLOW ? 0 : RETRY_MS[Math.min(this.attempt, RETRY_MS.length - 1)];
    this.attempt++;
    this.timers.retry = window.setTimeout(() => this.connect(), wait);
    this.changed();
  }

  private ping() {
    if (this.ws?.readyState !== WebSocket.OPEN) return;
    const sent = Date.now();
    this.ws.send('{"t":"ping"}');
    window.clearTimeout(this.timers.silent);
    this.timers.silent = window.setTimeout(() => {
      if (this.heard < sent) this.lost(0);
    }, SILENT_MS);
  }

  private setPointer(p: (InkPointer & { surface: Surface }) | null) {
    window.clearTimeout(this.timers.pointer);
    this.pointerAt = p;
    if (p)
      this.timers.pointer = window.setTimeout(() => {
        this.pointerAt = null;
        this.changed();
      }, POINTER_MS);
  }

  private receive(m: Incoming) {
    switch (m.t) {
      case "items": {
        if (!this.loaded) {
          // The first message on a socket: everything known before it may be out of date.
          this.loaded = true;
          this.shapes.clear();
          this.drafts.clear();
          this.own = [];
          this.status = "open";
          this.attempt = 0;
        }
        if (m.surface) {
          // A snapshot taken just before one of this socket's own changes reached the server misses it.
          const recent = this.own.filter((o) => o.change.surface === m.surface && Date.now() - o.at < OWN_MS);
          this.shapes.set(
            m.surface,
            recent.reduce((list, o) => apply(list, o.change), m.items),
          );
        }
        break;
      }
      case "add":
      case "remove": {
        const list = this.shapes.get(m.surface);
        if (list) this.shapes.set(m.surface, apply(list, m));
        if (m.t === "add" && this.drafts.get(m.surface)?.id === m.item.id) this.drafts.delete(m.surface);
        break;
      }
      case "clear":
        this.shapes.set(m.surface, NONE);
        break;
      case "draft":
        if (m.item) this.drafts.set(m.surface, m.item);
        else this.drafts.delete(m.surface);
        break;
      case "pointer":
        this.setPointer(m.surface === null ? null : { surface: m.surface, x: m.x, y: m.y });
        break;
      case "view":
        this.view = { w: m.w, h: m.h, scroll: m.scroll, size: m.size, ...(m.cw && m.ch ? { cw: m.cw, ch: m.ch } : {}) };
        break;
      case "lead":
        this.lead = { row: m.row, left: m.left, size: m.size };
        break;
      default:
        return;
    }
    this.changed();
  }

  get connected() {
    return this.status === "open" && this.ws?.readyState === WebSocket.OPEN;
  }

  /** Sends a message; false when the socket is down. A shape change shows here at once (the server doesn't echo it). */
  send(message: LiveMessage): boolean {
    if (!this.connected) return false;
    this.ws!.send(JSON.stringify(message));
    if (message.t === "add" || message.t === "remove" || message.t === "clear") {
      const now = Date.now();
      this.own = this.own.filter((o) => now - o.at < OWN_MS);
      this.own.push({ at: now, change: message });
      this.shapes.set(message.surface, apply(this.items(message.surface), message));
      this.changed();
    }
    return true;
  }

  /** The projector's view of live coding: sent now if it changed, and again after every reconnect. */
  report(view: ProjectorView) {
    this.keep({ t: "view", ...view });
  }

  /** The teacher's lead: sent now if it changed, and again after every reconnect. */
  sendLead(lead: Lead) {
    this.keep({ t: "lead", ...lead });
  }

  private keep(message: Extract<LiveMessage, { t: "view" | "lead" }>) {
    const text = JSON.stringify(message);
    if (this.sticky.get(message.t) === text) return;
    this.sticky.set(message.t, text);
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(text);
  }

  /** The shapes on a surface: this socket's while it is live, otherwise the polls' (when they are for it). */
  items(surface: Surface, polled: Drawings | null = this.polled): InkItem[] {
    const known = this.shapes.get(surface);
    if (this.status === "open" && known) return known;
    if (polled?.surface === surface) return polled.items;
    return known ?? NONE;
  }

  draft(surface: Surface): InkItem | null {
    return this.drafts.get(surface) ?? null;
  }

  pointer(surface: Surface): InkPointer | null {
    const p = this.pointerAt;
    return p && p.surface === surface ? { x: p.x, y: p.y } : null;
  }
}

/** The page's live connection, following `session` (null: none open). One per page. */
export function useLive(role: Role, session: string | number | null | undefined): Live {
  const [live] = useState(() => new Live(role));
  useEffect(() => {
    if (session === null || session === undefined) return;
    live.start(String(session));
    return () => live.stop();
  }, [live, session]);
  return live;
}

/**
 * Re-renders on every change to the connection (status, shapes, pointer, view). `polled` (the page's poll's
 * `drawings`) is what the connection falls back on while it is down, and starts a surface it hasn't loaded from.
 */
export function useLiveState(live: Live, polled?: Drawings | null) {
  useSyncExternalStore(live.subscribe, live.getVersion);
  useEffect(() => {
    if (polled !== undefined) live.polled = polled;
  }, [live, polled]);
  return live;
}

/** What to draw on `surface`: its shapes, the shape being drawn and the pointer. `polled` is the fallback. */
export function useInk(live: Live, surface: Surface, polled: Drawings | null) {
  useLiveState(live, polled);
  return { items: live.items(surface, polled), draft: live.draft(surface), pointer: live.pointer(surface) };
}
