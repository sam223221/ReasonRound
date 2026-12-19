import { closeBrackets, closeBracketsKeymap } from "@codemirror/autocomplete";
import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { bracketMatching, syntaxHighlighting } from "@codemirror/language";
import { Annotation, EditorSelection, EditorState, Prec, RangeSetBuilder, StateEffect, StateField, Transaction } from "@codemirror/state";
import { Decoration, drawSelection, EditorView, keymap, lineNumbers } from "@codemirror/view";
import { classHighlighter } from "@lezer/highlight";
import { useEffect, useRef, type MutableRefObject } from "react";
import { csharpLanguage } from "../lib/csharp";
import { ANSWER_LINES } from "../lib/livecoding";
import type { Tracker } from "../lib/tracker";
import { attachLines } from "./CodeEditor";

/** The most lines a student's answer can grow to unless told otherwise (the server allows the same). */
export const GAP_MAX_LINES = ANSWER_LINES;

type Range = { from: number; to: number };

const setRange = StateEffect.define<Range>();
/** Marks the editor's own updates of the surrounding code, which may touch outside the gap. */
const external = Annotation.define<boolean>();

const rangeField = StateField.define<Range>({
  create: () => ({ from: 0, to: 0 }),
  update(value, tr) {
    for (const e of tr.effects) if (e.is(setRange)) return e.value;
    if (!tr.docChanged) return value;
    // Text typed at either edge belongs to the gap.
    return { from: tr.changes.mapPos(value.from, -1), to: tr.changes.mapPos(value.to, 1) };
  },
});

/** How many lines the gap can grow to. Live coding changes it while the student types. */
const setMaxLines = StateEffect.define<number>();
const maxLinesField = StateField.define<number>({
  create: () => GAP_MAX_LINES,
  update(value, tr) {
    for (const e of tr.effects) if (e.is(setMaxLines)) return e.value;
    return value;
  },
});

const linesOf = (text: string) => text.split("\n").length;
/** An edit may not take the gap past the limit. One that shortens a gap already over it (the limit went
 * down) is let through, so the student can always cut back. */
const tooLong = (state: EditorState, before: string, after: string) => {
  const n = linesOf(after);
  return n > state.field(maxLinesField) && n > linesOf(before);
};

/**
 * Only the gap is editable, and it can't grow past its line limit. An edit whose selection reaches
 * past the gap's edge (Shift+Home over the indentation, a drag from the line above) is cut down to
 * the part inside the gap rather than dropped, so typing never silently does nothing there.
 */
const onlyTheGap = EditorState.transactionFilter.of((tr) => {
  if (!tr.docChanged || tr.annotation(external)) return tr;
  const { from, to } = tr.startState.field(rangeField);
  const changes: { fromA: number; toA: number; text: string }[] = [];
  tr.changes.iterChanges((fromA, toA, _fromB, _toB, inserted) => changes.push({ fromA, toA, text: inserted.toString() }));
  const gap = tr.startState.doc.sliceString(from, to);
  if (changes.every((c) => c.fromA >= from && c.toA <= to)) {
    return tooLong(tr.startState, gap, tr.newDoc.sliceString(tr.changes.mapPos(from, -1), tr.changes.mapPos(to, 1))) ? [] : tr;
  }
  const c = changes.length === 1 ? changes[0] : null;
  if (!c || c.fromA > to || c.toA < from) return [];
  const cutFrom = Math.max(c.fromA, from);
  const cutTo = Math.min(c.toA, to);
  const doc = tr.startState.doc;
  if (tooLong(tr.startState, gap, doc.sliceString(from, cutFrom) + c.text + doc.sliceString(cutTo, to))) return [];
  return {
    changes: { from: cutFrom, to: cutTo, insert: c.text },
    selection: EditorSelection.cursor(cutFrom + c.text.length),
    userEvent: tr.annotation(Transaction.userEvent),
    scrollIntoView: true,
  };
});

const band = Decoration.line({ class: "cm-gap" });
const gapBand = EditorView.decorations.compute([rangeField, "doc"], (state) => {
  const { from, to } = state.field(rangeField);
  const builder = new RangeSetBuilder<Decoration>();
  for (let n = state.doc.lineAt(from).number; n <= state.doc.lineAt(to).number; n++) {
    const line = state.doc.line(n);
    builder.add(line.from, line.from, band);
  }
  return builder.finish();
});

/** The gap's lines as the student means them: later lines lose the indentation the editor shows. */
function lineOf(state: EditorState, indent: string): string {
  const { from, to } = state.field(rangeField);
  return state
    .sliceDoc(from, to)
    .split("\n")
    .map((l, i) => (i > 0 && indent && l.startsWith(indent) ? l.slice(indent.length) : l))
    .join("\n");
}

function shown(line: string, indent: string): string {
  return line
    .split("\n")
    .map((l, i) => (i > 0 ? indent + l : l))
    .join("\n");
}

/**
 * Code on the board with one editable gap: `before + indent + line + after`. Everything outside the
 * gap can be read and selected (for explain) but not changed. Used by code tasks (the gap is the
 * task's `// ___` line) and live coding (a line inserted after the teacher's chosen line).
 * When `before`/`after` change (the teacher edits during an ask), the student's line is kept.
 */
export function GapEditor({
  before,
  indent,
  after,
  initial,
  onChange,
  onSubmit,
  tracker,
  label,
  autoFocus,
  viewRef,
  maxLines = GAP_MAX_LINES,
}: {
  before: string;
  indent: string;
  after: string;
  initial: string;
  onChange: (line: string) => void;
  /** Ctrl/Cmd+Enter. */
  onSubmit?: () => void;
  tracker: Tracker | null;
  label: string;
  autoFocus?: boolean;
  viewRef?: MutableRefObject<EditorView | null>;
  /** The most lines the gap can grow to; may change while the student types. */
  maxLines?: number;
}) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const shownIndent = useRef(indent);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const onSubmitRef = useRef(onSubmit);
  onSubmitRef.current = onSubmit;
  const trackerRef = useRef(tracker);
  trackerRef.current = tracker;

  useEffect(() => {
    const text = shown(initial, indent);
    const from = before.length + indent.length;
    const v = new EditorView({
      parent: host.current!,
      state: EditorState.create({
        doc: before + indent + text + after,
        selection: EditorSelection.cursor(from + text.length),
        extensions: [
          rangeField.init(() => ({ from, to: from + text.length })),
          maxLinesField.init(() => maxLines),
          onlyTheGap,
          gapBand,
          lineNumbers(),
          history(),
          drawSelection(),
          bracketMatching(),
          closeBrackets(),
          csharpLanguage,
          syntaxHighlighting(classHighlighter),
          Prec.highest(
            keymap.of([
              {
                key: "Mod-Enter",
                run: () => {
                  onSubmitRef.current?.();
                  return true;
                },
              },
              {
                // A new line in the gap starts at the gap's indentation.
                key: "Enter",
                run: (ed) => {
                  const { from: gFrom, to: gTo } = ed.state.field(rangeField);
                  const sel = ed.state.selection.main;
                  if (sel.from < gFrom || sel.to > gTo) return false;
                  ed.dispatch(ed.state.replaceSelection("\n" + shownIndent.current), { userEvent: "input", scrollIntoView: true });
                  return true;
                },
              },
            ]),
          ),
          keymap.of([...closeBracketsKeymap, ...defaultKeymap, ...historyKeymap]),
          EditorView.contentAttributes.of({ "aria-label": label }),
          EditorView.updateListener.of((update) => {
            const t = trackerRef.current;
            const own = update.transactions.some((tr) => tr.annotation(external));
            if (update.docChanged && !own) {
              const line = lineOf(update.state, shownIndent.current);
              onChangeRef.current(line);
              t?.setDraft(line);
              update.transactions.forEach((tr) => {
                const pasted = tr.isUserEvent("input.paste");
                tr.changes.iterChanges((fromA, toA, fromB, _toB, inserted) => {
                  const n = update.state.doc.lineAt(fromB).number;
                  if (pasted && inserted.length > 0) t?.paste(n, inserted.length);
                  t?.edit(n, inserted.length, toA - fromA);
                });
              });
            }
            if (update.selectionSet || update.focusChanged) {
              t?.setCaretLine(update.view.hasFocus ? update.state.doc.lineAt(update.state.selection.main.head).number : null);
            }
          }),
        ],
      }),
    });
    view.current = v;
    if (viewRef) viewRef.current = v;
    if (autoFocus) {
      // Focus without scrolling the page (the prompt above stays in view); only the editor scrolls, to the gap.
      v.contentDOM.focus({ preventScroll: true });
      requestAnimationFrame(() => {
        if (view.current !== v) return;
        const block = v.lineBlockAt(from);
        v.scrollDOM.scrollTop = Math.max(0, block.top - v.scrollDOM.clientHeight / 2);
      });
    }
    return () => {
      if (viewRef) viewRef.current = null;
      view.current = null;
      v.destroy();
    };
    // The editor owns its document after mount; the props only seed it (see the effect below for updates).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The surrounding code changed: replace it, keep the student's line and their cursor inside it.
  useEffect(() => {
    const v = view.current;
    if (!v) return;
    const line = lineOf(v.state, shownIndent.current);
    const text = shown(line, indent);
    const doc = before + indent + text + after;
    shownIndent.current = indent;
    if (doc === v.state.doc.toString()) return;
    const old = v.state.field(rangeField);
    const from = before.length + indent.length;
    const head = v.state.selection.main.head;
    const offset = head >= old.from && head <= old.to ? head - old.from : text.length;
    v.dispatch({
      changes: { from: 0, to: v.state.doc.length, insert: doc },
      selection: EditorSelection.cursor(from + Math.min(offset, text.length)),
      effects: setRange.of({ from, to: from + text.length }),
      annotations: [external.of(true), Transaction.addToHistory.of(false)],
    });
  }, [before, indent, after]);

  useEffect(() => {
    const v = view.current;
    if (v && v.state.field(maxLinesField) !== maxLines) v.dispatch({ effects: setMaxLines.of(maxLines) });
  }, [maxLines]);

  useEffect(() => attachLines(tracker, view), [tracker]);

  return <div className="editor compact gap-editor" ref={host} data-region={tracker ? "editor" : undefined} />;
}
