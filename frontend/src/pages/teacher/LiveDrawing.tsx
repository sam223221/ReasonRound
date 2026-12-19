import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { InkIcon } from "../../components/InkIcons";
import { InkLayer } from "../../components/InkLayer";
import { SlideView } from "../../components/SlideView";
import { Button, LiveDot, Spinner } from "../../components/ui";
import {
  COLORS,
  hitTest,
  isShapeTool,
  MAX_ITEMS,
  newId,
  penPoints,
  point,
  slideSurface,
  strokeWidth,
  TOOLS,
  type InkItem,
  type InkTool,
  type Point,
  type Surface,
} from "../../lib/ink";
import { typing } from "../../lib/keys";
import { MIRROR_READY, MIRROR_VIEW, useLiveState, type Live, type LiveStatus, type ProjectorView } from "../../lib/live";
import type { Drawings } from "../../lib/types";

/** What the teacher draws on: a slide (`index` counts from 0), or live coding as the projector shows it. */
export type DrawTarget = { kind: "slide"; deck: string; index: number; count: number } | { kind: "coding" };

const TOOL_KEY = "aita.draw.tool";
const COLOR_KEY = "aita.draw.color";
/** At most one pointer update per frame, and a shape being drawn 20 times a second. */
const POINTER_MS = 16;
const DRAFT_MS = 50;
/** A pointer held still goes again this often: every screen drops one that has been silent for 2 s. */
const HOLD_MS = 1000;
/** A drag shorter than this is a click, not a shape (the pen keeps a click as a dot). */
const MIN_DRAG_PX = 3;
/** The pen takes a new point once the hand has moved this far. */
const PEN_STEP_PX = 2;

/** Opens the projector as its own window, to drag onto the lecture hall's screen. */
export function openProjectorWindow() {
  window.open("/projector", "aita-projector", "popup,width=1280,height=800")?.focus();
}

/** Opens the live drawing with D, unless the teacher is typing or a dialog is open. */
export function useDrawKey(open: () => void) {
  const latest = useRef(open);
  latest.current = open;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.repeat || e.altKey || e.ctrlKey || e.metaKey || e.key.toLowerCase() !== "d") return;
      const el = e.target instanceof Element ? e.target : document.body;
      if (typing(el) || document.querySelector("dialog[open]")) return;
      e.preventDefault();
      latest.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}

/**
 * Live drawing: the whole screen, over what the projector shows. The tools sit in one bar at the top, each
 * with its number key; what the teacher draws goes to the projector (and, on a slide, to the students) as it is
 * drawn. A native dialog, so it traps the focus and Escape closes it; `data-slide-keys` lets the presenter's
 * PageUp/PageDown/arrows keep moving the slides underneath, and the drawing follows them.
 */
export function LiveDrawing({
  open,
  onClose,
  live,
  polled,
  target,
}: {
  open: boolean;
  onClose: () => void;
  live: Live;
  polled: Drawings | null;
  target: DrawTarget;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      // The dialog itself has the focus: the number keys pick the tool, and no button looks chosen by a focus ring.
      dialog.focus();
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      className="draw"
      tabIndex={-1}
      aria-labelledby={`${id}-title`}
      data-slide-keys
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
    >
      {open && <Drawing titleId={`${id}-title`} live={live} polled={polled} target={target} onClose={onClose} />}
    </dialog>
  );
}

/** Calls `fn` at most once per `ms`; a call that comes too soon waits, and only the latest of those runs. */
class Throttle {
  private last = -Infinity;
  private timer: number | undefined;
  private pending: (() => void) | null = null;
  constructor(private ms: number) {}
  run(fn: () => void) {
    const wait = this.last + this.ms - performance.now();
    if (wait <= 0 && this.timer === undefined) {
      this.last = performance.now();
      fn();
      return;
    }
    this.pending = fn;
    this.timer ??= window.setTimeout(
      () => {
        this.timer = undefined;
        const next = this.pending;
        this.pending = null;
        this.last = performance.now();
        next?.();
      },
      Math.max(0, wait),
    );
  }
  cancel() {
    window.clearTimeout(this.timer);
    this.timer = undefined;
    this.pending = null;
  }
}

function useStored<T extends string>(key: string, allowed: readonly T[], fallback: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      const saved = localStorage.getItem(key) as T | null;
      return saved && allowed.includes(saved) ? saved : fallback;
    } catch {
      return fallback;
    }
  });
  const set = useCallback(
    (next: T) => {
      setValue(next);
      try {
        localStorage.setItem(key, next);
      } catch {
        // Not kept past this page, but still applied.
      }
    },
    [key],
  );
  return [value, set] as const;
}

/** What Undo takes back on a surface: a shape drawn here, one erased, or a Clear. */
type Op = { t: "add"; id: string } | { t: "erase"; item: InkItem } | { t: "clear"; items: InkItem[] };
type Stroke = { item: InkItem; surface: Surface; drafted: boolean };

const TOOL_NAMES = TOOLS.map((t) => t.tool);
const COLOR_VALUES = COLORS.map((c) => c.value);

function Drawing({
  titleId,
  live,
  polled,
  target,
  onClose,
}: {
  titleId: string;
  live: Live;
  polled: Drawings | null;
  target: DrawTarget;
  onClose: () => void;
}) {
  useLiveState(live, polled);
  const surface = target.kind === "slide" ? slideSurface(target.index) : "coding";
  const items = live.items(surface, polled);
  const ready = live.connected;
  const full = items.length >= MAX_ITEMS;
  const view = live.view;

  const [tool, setTool] = useStored<InkTool>(TOOL_KEY, TOOL_NAMES, "pointer");
  const [color, setColor] = useStored<string>(COLOR_KEY, COLOR_VALUES, COLORS[0].value);
  const [draft, setDraft] = useState<InkItem | null>(null);
  /** Where the mouse is over the surface, and how far the eraser reaches from it (in pixels). */
  const [cursor, setCursor] = useState<{ x: number; y: number; reach: number } | null>(null);
  const [hover, setHover] = useState<string | null>(null);
  const [, setUndone] = useState(0);
  const undo = useRef(new Map<Surface, Op[]>());
  const capture = useRef<HTMLDivElement>(null);
  const stroke = useRef<Stroke | null>(null);
  const erasing = useRef(false);
  const pointed = useRef(false);
  /** The pointer as last sent, and when: sent again while it rests on the surface. */
  const held = useRef<{ surface: Surface; x: number; y: number; at: number } | null>(null);
  const [pointerThrottle] = useState(() => new Throttle(POINTER_MS));
  const [draftThrottle] = useState(() => new Throttle(DRAFT_MS));

  const now = () => live.items(surface, polled);
  const box = () => capture.current!.getBoundingClientRect();
  const at = (e: { clientX: number; clientY: number }): Point => {
    const r = box();
    return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height];
  };
  const record = (on: Surface, op: Op) => {
    const stack = undo.current.get(on) ?? [];
    stack.push(op);
    undo.current.set(on, stack);
    setUndone((n) => n + 1);
  };

  const hidePointer = useCallback(() => {
    pointerThrottle.cancel();
    held.current = null;
    if (pointed.current) live.send({ t: "pointer", surface: null });
    pointed.current = false;
  }, [live, pointerThrottle]);
  const showPointer = (p: Point) => {
    const [x, y] = point(p[0], p[1]);
    pointerThrottle.run(() => {
      if (live.send({ t: "pointer", surface, x, y })) {
        pointed.current = true;
        held.current = { surface, x, y, at: performance.now() };
      }
    });
  };
  // Pointing at a line and talking: the hand rests, so no move sends the pointer, but every screen drops a pointer
  // that has been silent for 2 s (that is how a dead connection's pointer goes). While it rests, it goes again.
  useEffect(() => {
    if (tool !== "pointer") return;
    const timer = window.setInterval(() => {
      const h = held.current;
      if (!h || document.hidden || performance.now() - h.at < HOLD_MS) return;
      if (live.send({ t: "pointer", surface: h.surface, x: h.x, y: h.y })) h.at = performance.now();
    }, HOLD_MS / 4);
    return () => window.clearInterval(timer);
  }, [tool, live]);
  /** Ends the shape being drawn without keeping it: every screen drops the half-drawn shape. */
  const abandon = useCallback(() => {
    const s = stroke.current;
    stroke.current = null;
    draftThrottle.cancel();
    if (s?.drafted) live.send({ t: "draft", surface: s.surface, item: null });
  }, [live, draftThrottle]);

  // Another slide (or part) under the drawing, or the modal closing: nothing half-drawn or pointed stays behind.
  useEffect(
    () => () => {
      abandon();
      hidePointer();
    },
    [surface, abandon, hidePointer],
  );
  useEffect(() => {
    setDraft(null);
    setHover(null);
  }, [surface]);
  useEffect(() => {
    if (tool !== "pointer") hidePointer();
    setHover(null);
  }, [tool, hidePointer]);

  const reach = () => {
    const r = box();
    return Math.max(10, strokeWidth(r.width) * 2.5);
  };
  const hitAt = (p: Point) => {
    const r = box();
    return hitTest(now(), p[0], p[1], reach() / r.width, r.width / r.height);
  };
  const erase = (p: Point) => {
    const id = hitAt(p);
    const item = id ? now().find((i) => i.id === id) : undefined;
    if (item && live.send({ t: "remove", surface, id: item.id })) record(surface, { t: "erase", item });
  };
  /** A pen stroke as the server takes it (at least 2 points, at most 2000); other shapes as they are. */
  const shipped = (item: InkItem): InkItem => (item.tool === "pen" ? { ...item, points: penPoints(item.points) } : item);

  const onDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!ready || e.button !== 0) return;
    const p = at(e);
    e.currentTarget.setPointerCapture(e.pointerId);
    if (tool === "pointer") return showPointer(p);
    if (tool === "eraser") {
      erasing.current = true;
      return erase(p);
    }
    if (!isShapeTool(tool) || now().length >= MAX_ITEMS) return;
    const start = point(p[0], p[1]);
    const item: InkItem = { id: newId(), tool, color, points: tool === "pen" ? [start] : [start, start] };
    stroke.current = { item, surface, drafted: false };
    setDraft(item);
  };

  const onMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const p = at(e);
    setCursor({ x: p[0], y: p[1], reach: reach() });
    if (!ready) return;
    if (tool === "pointer") return showPointer(p);
    if (tool === "eraser") {
      if (erasing.current) erase(p);
      else setHover(hitAt(p));
      return;
    }
    const s = stroke.current;
    if (!s) return;
    const end = point(p[0], p[1]);
    const pts = s.item.points;
    if (s.item.tool === "pen") {
      const last = pts[pts.length - 1];
      const r = box();
      if (Math.hypot((end[0] - last[0]) * r.width, (end[1] - last[1]) * r.height) < PEN_STEP_PX) return;
      s.item = { ...s.item, points: [...pts, end] };
    } else s.item = { ...s.item, points: [pts[0], end] };
    setDraft(s.item);
    draftThrottle.run(() => {
      const current = stroke.current;
      if (current && live.send({ t: "draft", surface: current.surface, item: shipped(current.item) })) current.drafted = true;
    });
  };

  const onUp = () => {
    erasing.current = false;
    const s = stroke.current;
    if (!s) return;
    stroke.current = null;
    draftThrottle.cancel();
    setDraft(null);
    const item = shipped(s.item);
    const [[x0, y0]] = item.points;
    const [x1, y1] = item.points[item.points.length - 1];
    const r = box();
    const drawn = item.tool === "pen" || Math.hypot((x1 - x0) * r.width, (y1 - y0) * r.height) >= MIN_DRAG_PX;
    // The shape first, then the end of its draft: no screen is left a moment with neither.
    if (drawn && live.send({ t: "add", surface: s.surface, item })) record(s.surface, { t: "add", id: item.id });
    if (s.drafted) live.send({ t: "draft", surface: s.surface, item: null });
  };

  const onLeave = () => {
    setCursor(null);
    setHover(null);
    if (tool === "pointer") hidePointer();
  };

  const undoLast = () => {
    if (!ready) return;
    const stack = undo.current.get(surface);
    while (stack?.length) {
      const op = stack.pop()!;
      const shown = now();
      if (op.t === "add") {
        if (shown.some((i) => i.id === op.id)) {
          live.send({ t: "remove", surface, id: op.id });
          break;
        }
      } else if (op.t === "erase") {
        if (!shown.some((i) => i.id === op.item.id) && shown.length < MAX_ITEMS) {
          live.send({ t: "add", surface, item: op.item });
          break;
        }
      } else {
        const back = op.items.filter((i) => !shown.some((s) => s.id === i.id)).slice(0, MAX_ITEMS - shown.length);
        back.forEach((item) => live.send({ t: "add", surface, item }));
        if (back.length) break;
      }
    }
    setUndone((n) => n + 1);
  };

  const clear = () => {
    const shown = now();
    if (shown.length && live.send({ t: "clear", surface })) record(surface, { t: "clear", items: shown });
  };

  // 1–8 choose a tool and Ctrl/Cmd+Z undoes, wherever the focus is in the dialog. The slide keys are the presenter's.
  const keys = useRef({ choose: setTool, undo: undoLast });
  keys.current = { choose: setTool, undo: undoLast };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.altKey) return;
      const el = e.target instanceof Element ? e.target : document.body;
      if (typing(el)) return;
      if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z") {
        e.preventDefault();
        keys.current.undo();
        return;
      }
      if (e.ctrlKey || e.metaKey) return;
      const choice = TOOLS.find((t) => t.key === e.key);
      if (choice) {
        e.preventDefault();
        keys.current.choose(choice.tool);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const canUndo = (undo.current.get(surface)?.length ?? 0) > 0;
  const where = target.kind === "slide" ? `Slide ${target.index + 1} of ${target.count}` : "Live coding";
  const localDot = tool === "pointer" && cursor && ready ? { x: cursor.x, y: cursor.y } : null;
  const eraserRing = tool === "eraser" && cursor && ready ? { x: cursor.x, y: cursor.y, r: cursor.reach } : null;

  const drawing = (
    <>
      <InkLayer items={items} drafts={[draft]} pointer={localDot} faded={tool === "eraser" ? hover : null} eraser={eraserRing} />
      <div
        ref={capture}
        className="ink-capture"
        data-tool={tool}
        aria-disabled={!ready || undefined}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={() => {
          erasing.current = false;
          setDraft(null);
          abandon();
        }}
        onPointerLeave={onLeave}
      />
    </>
  );

  return (
    <div className="draw-shell">
      <header className="draw-bar">
        <div className="draw-id">
          <h2 id={titleId} className="draw-title">
            Live drawing
          </h2>
          <p className="draw-where">
            <span>{where}</span>
            <Status status={live.status} />
          </p>
        </div>

        <div className="draw-pick">
          <div className="draw-tools" role="group" aria-label="Tools">
            {TOOLS.map((t) => (
              <button
                key={t.tool}
                type="button"
                className="draw-tool"
                aria-pressed={tool === t.tool}
                aria-keyshortcuts={t.key}
                title={`${t.label} (${t.key})`}
                onClick={() => setTool(t.tool)}
              >
                <InkIcon tool={t.tool} />
                <span className="visually-hidden">{t.label}</span>
                <span className="draw-key num" aria-hidden>
                  {t.key}
                </span>
              </button>
            ))}
          </div>

          <div className="draw-colors" role="radiogroup" aria-label="Colour">
            {COLORS.map((c) => (
              <button
                key={c.value}
                type="button"
                role="radio"
                className="draw-color"
                aria-checked={color === c.value}
                aria-label={c.label}
                title={c.label}
                onClick={() => setColor(c.value)}
              >
                <span className="draw-swatch" style={{ background: c.value }} aria-hidden />
              </button>
            ))}
          </div>
        </div>

        <div className="draw-actions">
          <Button variant="ghost" onClick={undoLast} disabled={!ready || !canUndo} aria-keyshortcuts="Control+Z Meta+Z">
            Undo
          </Button>
          <Button variant="ghost" onClick={clear} disabled={!ready || items.length === 0}>
            Clear
          </Button>
          <Button onClick={onClose} aria-keyshortcuts="Escape">
            Close
          </Button>
        </div>
      </header>

      <div className="draw-stage">
        {target.kind === "slide" ? (
          <SlideView deck={target.deck} n={target.index + 1} className="draw-slide">
            {drawing}
          </SlideView>
        ) : view ? (
          <Mirror view={view}>{drawing}</Mirror>
        ) : (
          <div className="draw-empty">
            <p>Open the projector to draw on live coding.</p>
            <Button onClick={openProjectorWindow}>Open projector</Button>
          </div>
        )}
        {(!ready || full) && (target.kind === "slide" || view) && (
          <p className="draw-chip" role="status">
            {live.status === "connecting" || live.status === "reconnecting" ? (
              <>
                <Spinner />
                {live.status === "connecting" ? "Connecting…" : "Reconnecting. Drawing is paused."}
              </>
            ) : !ready ? (
              live.status === "ended" ? "This session has ended." : "Not connected. Drawing is paused."
            ) : (
              `${target.kind === "slide" ? "This slide" : "Live coding"} has ${MAX_ITEMS} shapes, the most it holds. Erase some or clear it.`
            )}
          </p>
        )}
      </div>
    </div>
  );
}

function Status({ status }: { status: LiveStatus }) {
  return (
    <span className={`draw-status draw-status-${status}`} role="status">
      {status === "open" ? (
        <>
          <LiveDot />
          Live
        </>
      ) : status === "connecting" || status === "reconnecting" ? (
        <>
          <Spinner />
          {status === "connecting" ? "Connecting…" : "Reconnecting…"}
        </>
      ) : (
        "Not connected"
      )}
    </span>
  );
}

/**
 * Live coding as the projector shows it: the projector's own page (`?mirror=1`, without its controls) in a
 * frame at the projector's size, scaled to fit, scrolled and sized the way the projector last reported. A
 * shape drawn over it lands on the same line on the projector.
 */
function Mirror({ view, children }: { view: ProjectorView; children: ReactNode }) {
  const room = useRef<HTMLDivElement>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const [space, setSpace] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const el = room.current;
    if (!el) return;
    const measure = (w: number, h: number) => setSpace((s) => (s.w === w && s.h === h ? s : { w, h }));
    measure(el.clientWidth, el.clientHeight);
    const observer = new ResizeObserver(([entry]) => measure(entry.contentRect.width, entry.contentRect.height));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const latest = useRef(view);
  latest.current = view;
  const post = useCallback(() => {
    const { scroll, size } = latest.current;
    frame.current?.contentWindow?.postMessage({ type: MIRROR_VIEW, scroll, size }, location.origin);
  }, []);
  useEffect(post, [post, view.scroll, view.size]);
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (e.origin === location.origin && e.source === frame.current?.contentWindow && e.data?.type === MIRROR_READY) post();
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [post]);

  const scale = space.w && space.h ? Math.min(space.w / view.w, space.h / view.h) : 0;
  return (
    <div className="draw-mirror-room" ref={room}>
      {scale > 0 && (
        <div className="draw-mirror" style={{ width: view.w * scale, height: view.h * scale }}>
          <iframe
            ref={frame}
            className="draw-mirror-frame"
            src="/projector?mirror=1"
            title="Projector"
            tabIndex={-1}
            aria-hidden
            style={{ width: view.w, height: view.h, transform: `scale(${scale})` }}
            onLoad={post}
          />
          <div className="draw-over">{children}</div>
        </div>
      )}
    </div>
  );
}
