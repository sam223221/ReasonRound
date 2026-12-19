import type { EditorView } from "@codemirror/view";
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type CSSProperties, type ReactNode, type RefObject } from "react";
import { Button } from "../../components/ui";
import {
  codeVars,
  DEFAULT_PX,
  larger,
  leading,
  MAX_PX,
  MIN_PX,
  readSize,
  saveSize,
  smaller,
  toWire,
  type CodeSize,
} from "../../lib/codeSize";
import type { Live } from "../../lib/live";

/** Until a projector says how large its code area is: a 1920 x 1080 screen's, roughly 16:9. */
const ASSUMED = { cw: 1792, ch: 1000 };

/**
 * The teacher's code as a small copy of the projector: the board takes the shape of the projector's code
 * area and sets the code at the projector's size, then the whole of it is scaled down to fit the laptop, so
 * the same lines show, broken off at the same place on the right. Scrolling here scrolls the projector, and
 * the code size is picked here; the projector measures it (Fit is the projector's own) and says what came out.
 *
 * `focus`: a line to bring into view, a third of the way down, whenever `focusKey` changes (a new question).
 */
export function ProjectorBoard({
  live,
  editor,
  head,
  end,
  focus,
  focusKey,
  children,
}: {
  live: Live;
  editor: RefObject<EditorView | null>;
  /** On the toolbar above the board, before the code size (the prepared example's picker, Run). */
  head: ReactNode;
  /** On the toolbar's far end, after the code size (Live drawing). */
  end?: ReactNode;
  focus: number | null;
  focusKey: number | null;
  children: ReactNode;
}) {
  const view = useSyncExternalStore(live.subscribe, () => live.view);
  const [size, setSize] = useState<CodeSize>(readSize);
  const choose = (next: CodeSize) => {
    setSize(next);
    saveSize(next);
  };

  // The projector's code area and code size, as it last said; until it has, a 1920 projector's.
  const cw = view?.cw ?? ASSUMED.cw;
  const ch = view?.ch ?? ASSUMED.ch;
  const px = view?.size ?? (size.mode === "px" ? size.px : DEFAULT_PX);

  // The laptop's room for the board: its width decides the scale.
  const frame = useRef<HTMLDivElement>(null);
  const [room, setRoom] = useState(0);
  useLayoutEffect(() => {
    const el = frame.current;
    if (!el) return;
    const measure = () => setRoom(el.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  const scale = room / cw;

  // Where the board is, in rows and em, so it stays on the same line when the code size changes.
  const at = useRef({ row: 0, left: 0 });
  const board = useRef<HTMLDivElement>(null);
  const scroller = () => board.current?.querySelector<HTMLElement>(".cm-scroller") ?? null;
  const rowHeight = px * leading(px);
  const lead = useRef(() => {});
  lead.current = () => live.sendLead({ row: round(at.current.row), left: round(at.current.left), size: toWire(size) });

  // Every scroll of the board (it happens inside the editor, so caught on the way down) moves the projector.
  useEffect(() => {
    const el = board.current;
    if (!el) return;
    let frameId = 0;
    const onScroll = (e: Event) => {
      const target = e.target as HTMLElement;
      if (!target.classList?.contains("cm-scroller")) return;
      at.current = { row: target.scrollTop / rowHeight, left: target.scrollLeft / px };
      cancelAnimationFrame(frameId);
      frameId = requestAnimationFrame(() => lead.current());
    };
    el.addEventListener("scroll", onScroll, { capture: true, passive: true });
    return () => {
      el.removeEventListener("scroll", onScroll, { capture: true });
      cancelAnimationFrame(frameId);
    };
  }, [rowHeight, px]);

  // Another code size: keep the same first line, and tell the projector the size. The editor's box keeps its size,
  // so it doesn't notice its lines grew or shrank: it is told to measure them again, then put back on that line
  // once it has (before that, a line further down than the old height allowed could not be scrolled to).
  useLayoutEffect(() => {
    const place = () => {
      const s = scroller();
      if (!s) return;
      s.scrollTop = at.current.row * rowHeight;
      s.scrollLeft = at.current.left * px;
    };
    editor.current?.requestMeasure();
    place();
    lead.current();
    const frameId = requestAnimationFrame(() => requestAnimationFrame(place));
    return () => cancelAnimationFrame(frameId);
  }, [rowHeight, px, size, editor]);

  // A new question: its line in view, a third of the way down, as the projector used to place it itself.
  useEffect(() => {
    if (focus === null || focusKey === null) return;
    let tries = 0;
    let frameId = 0;
    const place = () => {
      const v = editor.current;
      const s = scroller();
      if (!v || !s) {
        // The editor loads on demand: wait for it, up to about two seconds.
        if (tries++ < 120) frameId = requestAnimationFrame(place);
        return;
      }
      // Every row is one line high (nothing wraps), so the gap, the row after line `focus`, starts at focus rows down.
      // Not the editor's own idea of where a line is: for lines it hasn't drawn yet that is an estimate.
      const line = Math.min(Math.max(focus, 1), v.state.doc.lines);
      s.scrollTop = Math.max(0, line * rowHeight - s.clientHeight / 3);
    };
    place();
    return () => cancelAnimationFrame(frameId);
    // Only when the question changes: the teacher scrolls freely after that.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusKey]);

  const style = { ...codeVars(px), "--board-scale": scale || 1, width: cw, height: ch, transform: `scale(${scale})` } as CSSProperties;
  return (
    <div className="room-board-frame">
      <div className="room-board-head">
        {head}
        <CodeSizeBar size={size} px={view ? px : null} choose={choose} />
        {end}
      </div>
      <div className="room-board" ref={frame} style={{ height: scale ? ch * scale : undefined }}>
        <div className="room-board-inner" ref={board} style={style}>
          {children}
        </div>
      </div>
    </div>
  );
}

const round = (n: number) => Math.round(n * 1000) / 1000;

/** Code size, for the projector: smaller, the size on the projector now, larger, fit every line, back to its own. */
function CodeSizeBar({ size, px, choose }: { size: CodeSize; px: number | null; choose: (s: CodeSize) => void }) {
  // Before a projector has measured it, the size picked (or the projector's usual one).
  const shown = px ?? (size.mode === "px" ? size.px : DEFAULT_PX);
  // A step goes from the size picked, not the one last measured: a second click comes before the projector answers.
  const from = size.mode === "px" ? size.px : shown;
  return (
    <div className="room-zoom" role="toolbar" aria-label="Code size">
      <Button variant="ghost" className="room-zoom-step" aria-label="Zoom out" disabled={from <= MIN_PX} onClick={() => choose(smaller(from))}>
        <span aria-hidden>−</span>
      </Button>
      {/* Only a projector can say what size came out; before one is open, there is no size to show. */}
      <output className={`room-zoom-size ${px === null ? "room-zoom-none" : ""}`}>
        {px === null ? "No projector" : `${size.mode === "fit" ? "Fit · " : ""}${Math.round(px)} px`}
      </output>
      <Button variant="ghost" className="room-zoom-step" aria-label="Zoom in" disabled={from >= MAX_PX} onClick={() => choose(larger(from))}>
        <span aria-hidden>+</span>
      </Button>
      <Button variant="ghost" aria-pressed={size.mode === "fit"} onClick={() => choose(size.mode === "fit" ? { mode: "default" } : { mode: "fit" })}>
        Fit code
      </Button>
      <Button variant="ghost" aria-label="Reset code size" disabled={size.mode === "default"} onClick={() => choose({ mode: "default" })}>
        Reset
      </Button>
    </div>
  );
}
