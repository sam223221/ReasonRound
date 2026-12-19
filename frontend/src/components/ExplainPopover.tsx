import type { EditorView } from "@codemirror/view";
import { useCallback, useEffect, useRef, useState, type MutableRefObject, type ReactNode } from "react";
import { api, ApiError } from "../lib/api";
import { ExplainHowTo } from "./ExplainHowTo";
import { Button, Segmented, Spinner } from "./ui";

type Level = "simple" | "medium" | "technical";
const LEVELS: { value: Level; label: string }[] = [
  { value: "simple", label: "Simple" },
  { value: "medium", label: "Medium" },
  { value: "technical", label: "Technical" },
];
const PANEL_WIDTH = 380;

type Picked = { text: string; top: number; left: number };
type Answer = { text: string } | { error: string };

/** The selected code inside `host`, without CodeBlock's line numbers, and where it ends. */
function readSelection(host: HTMLElement, editor: EditorView | null): Picked | null {
  const box = host.getBoundingClientRect();
  const place = (rect: { left: number; bottom: number }, text: string): Picked | null => {
    text = text.trim();
    if (!text) return null;
    const left = Math.max(0, Math.min(rect.left - box.left, box.width - Math.min(PANEL_WIDTH, box.width)));
    return { text, top: rect.bottom - box.top + 6, left };
  };

  if (editor && editor.hasFocus) {
    const sel = editor.state.selection.main;
    if (sel.empty) return null;
    const at = editor.coordsAtPos(sel.to) ?? editor.coordsAtPos(sel.from);
    return at ? place(at, editor.state.sliceDoc(sel.from, sel.to)) : null;
  }

  const dom = window.getSelection();
  if (!dom || dom.isCollapsed || !dom.rangeCount) return null;
  const range = dom.getRangeAt(0);
  if (!host.contains(range.commonAncestorContainer)) return null;
  if (editor && editor.dom.contains(range.commonAncestorContainer)) return null; // the editor answers above
  const copy = range.cloneContents();
  copy.querySelectorAll(".code-gutter, .code-trail").forEach((el) => el.remove());
  const lines = copy.querySelectorAll(".code-line");
  const text = lines.length ? Array.from(lines, (l) => l.textContent ?? "").join("\n") : (copy.textContent ?? "");
  const rects = range.getClientRects();
  return place(rects.length ? rects[rects.length - 1] : range.getBoundingClientRect(), text);
}

const SELECT_FIRST = "Select some code first.";

/**
 * Highlight-to-explain around a code view: select code, press "Explain", pick a level.
 * `editor` is set when the code is a CodeMirror view (its selection lives in editor state).
 * "Explain" shows twice: in the bar over the code, where students find it, and next to a selection.
 * With `howTo`, an eye beside the bar's button shows what Explain does.
 */
export function ExplainPopover({
  context,
  enabled = true,
  editor,
  howTo = false,
  children,
}: {
  context: string;
  enabled?: boolean;
  editor?: MutableRefObject<EditorView | null>;
  howTo?: boolean;
  children: ReactNode;
}) {
  const host = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const [picked, setPicked] = useState<Picked | null>(null);
  const [open, setOpen] = useState(false);
  const [level, setLevel] = useState<Level>("simple");
  const [answers, setAnswers] = useState<Partial<Record<Level, Answer>>>({});
  const [hint, setHint] = useState<string | null>(null);
  const [showing, setShowing] = useState(false);
  const hideHowTo = useCallback(() => setShowing(false), []);
  const openRef = useRef(open);
  openRef.current = open;
  const pickedRef = useRef(picked);
  pickedRef.current = picked;

  const close = () => {
    setOpen(false);
    setPicked(null);
  };

  useEffect(() => {
    if (!enabled) return;
    let frame = 0;
    const check = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (!host.current) return;
        const found = readSelection(host.current, editor?.current ?? null);
        if (found) {
          setHint(null);
          const prev = pickedRef.current;
          if (prev && prev.text === found.text && openRef.current) return;
          if (!prev || prev.text !== found.text) {
            setAnswers({});
            setLevel("simple");
          }
          setPicked(found);
          setOpen(false);
        } else if (!openRef.current) setPicked(null);
      });
    };
    const outside = (e: MouseEvent) => {
      if (!openRef.current) return;
      const target = e.target as Node;
      if (panel.current?.contains(target) || host.current?.contains(target)) return;
      close();
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape" && openRef.current) close();
    };
    document.addEventListener("selectionchange", check);
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("selectionchange", check);
      document.removeEventListener("mousedown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [enabled, editor]);

  // Fetch the chosen level once per selection.
  useEffect(() => {
    if (!open || !picked || answers[level]) return;
    let live = true;
    api<{ text: string; source: string }>("/api/explain", { body: { context, selection: picked.text, level } })
      .then((r) => live && setAnswers((a) => ({ ...a, [level]: { text: r.text } })))
      .catch((e) => live && setAnswers((a) => ({ ...a, [level]: { error: e instanceof ApiError ? e.message : "That didn't work. Try again." } })));
    return () => {
      live = false;
    };
  }, [open, picked, level, answers, context]);

  const answer = answers[level];

  /** The bar's button: explains the current selection, or says to select something. */
  const explainSelection = () => {
    const found = host.current ? (readSelection(host.current, editor?.current ?? null) ?? pickedRef.current) : null;
    if (!found) {
      setOpen(false);
      setHint(SELECT_FIRST);
      return;
    }
    if (pickedRef.current?.text !== found.text) {
      setAnswers({});
      setLevel("simple");
    }
    setHint(null);
    setShowing(false);
    setPicked(found);
    setOpen(true);
  };

  return (
    <div className="explain-host" ref={host}>
      {enabled && (
        <div className="explain-bar">
          {hint && (
            <p className="explain-hint" role="status">
              {hint}
            </p>
          )}
          <Button
            className="explain-bar-btn"
            // Keep the selection: a mousedown here would otherwise clear it (or take the editor's focus).
            onMouseDown={(e) => e.preventDefault()}
            onClick={explainSelection}
          >
            Explain
          </Button>
          {howTo && (
            <ExplainHowTo
              open={showing}
              onToggle={() => {
                if (!showing) setOpen(false);
                setHint(null);
                setShowing(!showing);
              }}
              onClose={hideHowTo}
            />
          )}
        </div>
      )}
      {children}
      {enabled && picked && !open && (
        <Button
          className="explain-btn"
          style={{ top: picked.top, left: picked.left }}
          // Keep the selection: a mousedown here would otherwise clear it.
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            setShowing(false);
            setOpen(true);
          }}
        >
          Explain
        </Button>
      )}
      {enabled && picked && open && (
        <div className="explain-panel" ref={panel} role="dialog" aria-label="Explanation" style={{ top: picked.top, left: picked.left }}>
          <div className="explain-panel-head">
            <Segmented label="Level" value={level} options={LEVELS} onChange={setLevel} />
            <Button variant="ghost" onClick={close}>
              Close
            </Button>
          </div>
          {!answer ? (
            <p className="explain-wait" role="status">
              <Spinner /> Explaining…
            </p>
          ) : "text" in answer ? (
            <p className="explain-text" aria-live="polite">
              {answer.text}
            </p>
          ) : (
            <p className="form-error" role="alert">
              {answer.error}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
