import { closeBrackets, closeBracketsKeymap } from "@codemirror/autocomplete";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { bracketMatching, indentOnInput, indentUnit, syntaxHighlighting } from "@codemirror/language";
import { EditorState, RangeSet, StateEffect, StateField } from "@codemirror/state";
import {
  Decoration,
  drawSelection,
  EditorView,
  GutterMarker,
  gutterLineClass,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
  WidgetType,
} from "@codemirror/view";
import { classHighlighter } from "@lezer/highlight";
import { csharpLanguage } from "../lib/csharp";
import { answerIndent } from "../lib/livecoding";
import { useEffect, useRef, type MutableRefObject } from "react";
import type { Tracker } from "../lib/tracker";

/* One marked line (the teacher's "answers go after this line"), by line number, like the backend. */
const setMark = StateEffect.define<number | null>();
const markField = StateField.define<number | null>({
  create: () => null,
  update(value, tr) {
    for (const e of tr.effects) if (e.is(setMark)) value = e.value;
    return value;
  },
});
class MarkedGutter extends GutterMarker {
  elementClass = "cm-marked-gutter";
}
const markedGutter = new MarkedGutter();
const marked = (state: EditorState) => {
  const n = state.field(markField);
  return n && n >= 1 && n <= state.doc.lines ? state.doc.line(n).from : null;
};
/*
 * A line that follows the text through edits (the asked line while the teacher keeps coding): kept as
 * the position of the line's start, mapped through every change. Inserting at that very spot (Enter at
 * the start of the line) keeps it with its text.
 */
const setAnchor = StateEffect.define<number | null>();
const anchorField = StateField.define<number | null>({
  create: () => null,
  update(value, tr) {
    let pos = value === null ? null : tr.changes.mapPos(value, 1);
    for (const e of tr.effects)
      if (e.is(setAnchor)) pos = e.value === null ? null : tr.state.doc.line(Math.min(Math.max(e.value, 1), tr.state.doc.lines)).from;
    return pos;
  },
});
const anchorLineOf = (state: EditorState) => {
  const pos = state.field(anchorField);
  return pos === null ? null : state.doc.lineAt(pos).number;
};

/*
 * The gap: the line the class writes, shown after the followed line as the projector shows it ("// ___",
 * indented the way the answer will be). Not part of the text; it is one more row, as on the projector.
 */
const setGap = StateEffect.define<boolean>();
const gapField = StateField.define<boolean>({
  create: () => false,
  update(value, tr) {
    for (const e of tr.effects) if (e.is(setGap)) value = e.value;
    return value;
  },
});
class GapRow extends WidgetType {
  constructor(readonly indent: string) {
    super();
  }
  eq(other: GapRow) {
    return other.indent === this.indent;
  }
  toDOM() {
    const row = document.createElement("div");
    row.className = "cm-gap-row";
    row.setAttribute("aria-hidden", "true");
    const text = document.createElement("span");
    text.textContent = "// ___";
    text.style.marginLeft = `${this.indent.length}ch`;
    row.append(text);
    return row;
  }
  ignoreEvent() {
    return true;
  }
}

/*
 * Washed lines: what the class asked to have explained, each line as strong as its share of the most-asked
 * (0–1). Drawn as a class and a custom property (a rule at the left edge, see room.css).
 */
const setWash = StateEffect.define<Map<number, number>>();
const washField = StateField.define<Map<number, number>>({
  create: () => new Map(),
  update(value, tr) {
    for (const e of tr.effects) if (e.is(setWash)) value = e.value;
    return value;
  },
});

const markExtensions = [
  washField,
  EditorView.decorations.compute([washField, "doc"], (state) => {
    const lines = [...state.field(washField)].filter(([n]) => n >= 1 && n <= state.doc.lines).sort((a, b) => a[0] - b[0]);
    return Decoration.set(
      lines.map(([n, weight]) =>
        Decoration.line({ class: "cm-asked-line", attributes: { style: `--asked: ${(0.35 + 0.65 * weight).toFixed(3)}` } }).range(state.doc.line(n).from),
      ),
    );
  }),
  anchorField,
  markField,
  gapField,
  EditorView.decorations.compute([gapField, anchorField, "doc"], (state) => {
    const pos = state.field(gapField) ? state.field(anchorField) : null;
    if (pos === null) return Decoration.none;
    const line = state.doc.lineAt(pos);
    return Decoration.set([Decoration.widget({ widget: new GapRow(answerIndent(line.text)), block: true, side: 1 }).range(line.to)]);
  }),
  EditorView.decorations.compute([markField, "doc"], (state) => {
    const at = marked(state);
    return at === null ? Decoration.none : Decoration.set([Decoration.line({ class: "cm-marked-line" }).range(at)]);
  }),
  gutterLineClass.compute([markField, "doc"], (state) => {
    const at = marked(state);
    return at === null ? RangeSet.empty : RangeSet.of([markedGutter.range(at)]);
  }),
];

export function CodeEditor({
  initial,
  onChange,
  tracker,
  label,
  compact,
  readOnly,
  viewRef,
  onLineNumber,
  markLine,
  anchorLine,
  onAnchorMove,
  gap,
  onCursorLine,
  wash,
}: {
  initial: string;
  onChange: (code: string) => void;
  tracker: Tracker | null;
  label: string;
  compact?: boolean;
  /** Selectable (for explain) but not editable. */
  readOnly?: boolean;
  /** Set to the editor once it exists, for callers that insert text at the cursor. */
  viewRef?: MutableRefObject<EditorView | null>;
  /** Called with the line's number when a line number in the gutter is clicked. */
  onLineNumber?: (line: number) => void;
  /** A line to mark (1-based), or null. */
  markLine?: number | null;
  /** A line (1-based) to follow through edits; `onAnchorMove` hears its new number when edits move it. */
  anchorLine?: number | null;
  onAnchorMove?: (line: number) => void;
  /** Show the class's gap after the followed line (`anchorLine`), as the projector does. */
  gap?: boolean;
  /** Hears the cursor's line (1-based) whenever the cursor moves or the text under it changes. */
  onCursorLine?: (line: number) => void;
  /** Lines to wash (1-based line → 0–1 strength), or none. */
  wash?: Map<number, number>;
}) {
  const host = useRef<HTMLDivElement>(null);
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  const trackerRef = useRef(tracker);
  trackerRef.current = tracker;
  const viewOwn = useRef<EditorView | null>(null);
  const onLineNumberRef = useRef(onLineNumber);
  onLineNumberRef.current = onLineNumber;
  const onAnchorMoveRef = useRef(onAnchorMove);
  onAnchorMoveRef.current = onAnchorMove;
  const onCursorLineRef = useRef(onCursorLine);
  onCursorLineRef.current = onCursorLine;

  useEffect(() => {
    const view = new EditorView({
      parent: host.current!,
      state: EditorState.create({
        doc: initial,
        extensions: [
          lineNumbers({
            domEventHandlers: {
              mousedown(view, block, event) {
                const pick = onLineNumberRef.current;
                if (!pick || (event as MouseEvent).button !== 0) return false;
                pick(view.state.doc.lineAt(block.from).number);
                return true;
              },
            },
          }),
          markExtensions,
          highlightActiveLineGutter(),
          highlightActiveLine(),
          history(),
          drawSelection(),
          indentOnInput(),
          indentUnit.of("    "),
          bracketMatching(),
          closeBrackets(),
          csharpLanguage,
          syntaxHighlighting(classHighlighter),
          keymap.of([...closeBracketsKeymap, ...defaultKeymap, ...historyKeymap, indentWithTab]),
          EditorView.contentAttributes.of({ "aria-label": label }),
          EditorState.readOnly.of(!!readOnly),
          EditorView.updateListener.of((update) => {
            const t = trackerRef.current;
            if (update.docChanged) {
              const was = anchorLineOf(update.startState);
              const now = anchorLineOf(update.state);
              if (now !== null && now !== was) onAnchorMoveRef.current?.(now);
              const doc = update.state.doc.toString();
              onChangeRef.current(doc);
              t?.setDraft(doc);
              update.transactions.forEach((tr) => {
                const pasted = tr.isUserEvent("input.paste");
                tr.changes.iterChanges((fromA, toA, fromB, _toB, inserted) => {
                  const line = update.state.doc.lineAt(fromB).number;
                  if (pasted && inserted.length > 0) t?.paste(line, inserted.length);
                  t?.edit(line, inserted.length, toA - fromA);
                });
              });
            }
            if (update.selectionSet || update.docChanged) {
              onCursorLineRef.current?.(update.state.doc.lineAt(update.state.selection.main.head).number);
            }
            if (update.selectionSet || update.focusChanged) {
              t?.setCaretLine(update.view.hasFocus ? update.state.doc.lineAt(update.state.selection.main.head).number : null);
            }
          }),
        ],
      }),
    });
    if (viewRef) viewRef.current = view;
    viewOwn.current = view;
    return () => {
      if (viewRef) viewRef.current = null;
      viewOwn.current = null;
      view.destroy();
    };
    // The editor owns its document after mount; `initial` only seeds it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    viewOwn.current?.dispatch({ effects: setMark.of(markLine ?? null) });
  }, [markLine]);

  useEffect(() => {
    const view = viewOwn.current;
    if (view && anchorLineOf(view.state) !== (anchorLine ?? null)) view.dispatch({ effects: setAnchor.of(anchorLine ?? null) });
  }, [anchorLine]);

  useEffect(() => {
    viewOwn.current?.dispatch({ effects: setGap.of(!!gap) });
  }, [gap]);

  useEffect(() => {
    viewOwn.current?.dispatch({ effects: setWash.of(wash ?? new Map()) });
  }, [wash]);

  // The tracker can start after the editor (sharing switched on), so attach the line lookup whenever it changes.
  useEffect(() => attachLines(tracker, viewOwn), [tracker]);

  return <div className={`editor ${compact ? "compact" : ""} ${onLineNumber ? "pick-lines" : ""}`} ref={host} data-region={tracker ? "editor" : undefined} />;
}

/** Lets `tracker` map a pointer position to an editor line while it runs. Returns the cleanup. */
export function attachLines(tracker: Tracker | null, view: MutableRefObject<EditorView | null>) {
  if (!tracker) return;
  tracker.setLineResolver((x, y) => {
    const v = view.current;
    const pos = v ? v.posAtCoords({ x, y }) : null;
    return pos === null || !v ? null : v.state.doc.lineAt(pos).number;
  });
  return () => tracker.setLineResolver(null);
}
