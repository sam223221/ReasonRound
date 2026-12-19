import type { EditorView } from "@codemirror/view";
import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import { CodeBlock } from "../../components/CodeBlock";
import { CodeEditor } from "../../components/lazy";
import { Button, ConfirmDialog, Empty, LiveDot, Pill, RichText, Spinner, Stepper } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { plural } from "../../lib/format";
import { ANSWER_LINES, ANSWER_LINES_LIMIT, indentAnswer, sameAnswer } from "../../lib/livecoding";
import type { Explained, TeacherCodingView } from "../../lib/types";
import { LiveDrawing, useDrawKey } from "./LiveDrawing";
import { ProjectorBoard } from "./ProjectorBoard";
import type { DrawableProps } from "./Session";

type Save = "saved" | "saving" | "unsaved" | "failed";
type AiGroup = NonNullable<TeacherCodingView["ai_groups"]>[number];

const SAVE_MS = 600;
const LINES_MS = 300; // a few quick clicks on + go out as one change
const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

/**
 * Live coding. The teacher's code is the board on the left (it stays in view while the answers scroll);
 * the class is on the right: the question, then what the class wrote, each answer with its count.
 * The answers go after the line the teacher's cursor is on; the question is optional. Under the code,
 * what the class highlighted to have explained, live, with those lines washed in the code.
 * Primary per region: Run (code); Ask (signal, it goes live), then Stop answers while asking, then
 * Group once answers are closed. Per answer: Use, Show on projector. Tertiary: the save state.
 *
 * With several prepared examples, a picker above the code puts another one on everyone's screen. Each
 * example keeps its own code and output in the lecture; the board is rebuilt for the example on screen.
 * When another tab puts a different example on screen before this tab's edits were saved, those edits
 * are kept here to copy, never sent: the server would refuse them, and they belong to the old example.
 * Live drawing (D) draws over the projector's view of the code.
 *
 * The code is a small copy of the projector (ProjectorBoard): what the teacher sees is what is on the wall,
 * and the projector scrolls and sizes its code as the teacher does here.
 */
export function SessionCoding(props: DrawableProps) {
  const { view, update, live } = props;
  const [drawing, setDrawing] = useState(false);
  useDrawKey(() => setDrawing(true));
  const coding = view.coding;
  const base = `/api/teacher/sessions/${view.session.id}/coding`;
  const examples = coding.examples ?? [];
  const flush = useRef<() => Promise<boolean>>(async () => true);
  // Before the room moves to another part: the last edit saved, so coming straight back finds it.
  const { leaving } = props;
  useEffect(() => {
    const save = () => flush.current();
    leaving.current = save;
    return () => {
      if (leaving.current === save) leaving.current = null;
    };
  }, [leaving]);
  const [confirm, setConfirm] = useState<string | null>(null);
  const [switching, setSwitching] = useState<string | null>(null);
  const [failed, setFailed] = useState<{ target: string; close: boolean; text: string } | null>(null);
  const [lost, setLost] = useState<{ from: string; to: string; code: string } | null>(null);
  const [copied, setCopied] = useState<boolean | null>(null);
  const titleOf = (id: string) => examples.find((e) => e.id === id)?.title ?? "the example";
  const shown = `${coding.active_example_id}:${coding.revision}`;
  // What's on screen now, read by a board as it goes: when it isn't that board's any more, its unsaved edits are lost.
  const onScreen = useRef(shown);
  onScreen.current = shown;
  const active = useRef(coding.active_example_id);
  active.current = coding.active_example_id;
  const onLost = (from: string, code: string) => {
    setLost({ from, to: active.current, code });
    setCopied(null);
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(lost?.code ?? "");
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  const go = async (target: string, close: boolean) => {
    setSwitching(target);
    setFailed(null);
    try {
      // The code on screen belongs to the example being left: save it there first, or don't switch.
      if (!(await flush.current())) throw new ApiError(0, "Your code isn't saved, so the example didn't change. Try again.");
      const next = await api<TeacherCodingView>(`${base}/example`, { body: { example_id: target, close_answers: close, revision: coding.revision } });
      update((v) => ({ ...v, coding: next }));
      setConfirm(null);
    } catch (e) {
      setFailed({ target, close, text: message(e, `${titleOf(target)} didn't open. Try again.`) });
    } finally {
      setSwitching(null);
    }
  };
  const choose = (target: string) => {
    if (target === coding.active_example_id || switching) return;
    setFailed(null);
    // Students are answering: switching closes their answers, so ask first.
    if (coding.ask?.open) setConfirm(target);
    else go(target, false);
  };

  const picker = examples.length > 1 && (
    <div className="room-example">
      <div className="room-example-row">
        <label className="field-label" htmlFor="room-example">
          Prepared example
        </label>
        <select
          id="room-example"
          className="input room-example-select"
          value={switching ?? coding.active_example_id}
          disabled={switching !== null}
          aria-describedby={failed && confirm === null ? "room-example-error" : undefined}
          onChange={(e) => choose(e.target.value)}
        >
          {examples.map((e, i) => (
            <option key={e.id} value={e.id}>
              {i + 1}. {e.title}
            </option>
          ))}
        </select>
        {switching && confirm === null && (
          <span className="muted room-example-status" role="status">
            <Spinner /> Opening {titleOf(switching)}…
          </span>
        )}
      </div>
      {failed && confirm === null && (
        <p className="form-error room-example-error" role="alert" id="room-example-error">
          {failed.text}
          <Button variant="ghost" onClick={() => go(failed.target, failed.close)}>
            Try again
          </Button>
        </p>
      )}
    </div>
  );

  const notice = lost && (
    <div className="room-example" role="alert">
      <p className="form-error">
        Another tab put {titleOf(lost.to)} on screen. Your changes to {titleOf(lost.from)} weren't saved:
      </p>
      <CodeBlock code={lost.code} />
      <div className="room-example-row">
        <Button onClick={copy}>Copy my code</Button>
        <Button variant="ghost" onClick={() => setLost(null)}>
          Dismiss
        </Button>
        {copied !== null && (
          <span className="muted" role="status">
            {copied ? "Copied" : "Couldn't copy. Select the code above."}
          </span>
        )}
      </div>
    </div>
  );

  return (
    <>
      <CodingRoom
        key={shown}
        {...props}
        flush={flush}
        picker={
          <>
            {picker}
            {notice}
          </>
        }
        locked={switching !== null}
        onScreen={onScreen}
        onLost={onLost}
        draw={
          <Button className="room-draw" onClick={() => setDrawing(true)} aria-keyshortcuts="D" aria-haspopup="dialog">
            Live drawing
          </Button>
        }
      />
      <LiveDrawing open={drawing} onClose={() => setDrawing(false)} live={live} polled={view.drawings} target={{ kind: "coding" }} />
      <ConfirmDialog
        open={confirm !== null}
        title="Close answers and switch?"
        confirm="Close answers and switch"
        busy={switching !== null}
        error={confirm !== null ? (failed?.text ?? null) : null}
        onConfirm={() => confirm && go(confirm, true)}
        onCancel={() => {
          setConfirm(null);
          setFailed(null);
        }}
      >
        Students are still answering. {confirm ? titleOf(confirm) : "The example"} goes on screen and their answers so far stay in the lecture's history.
      </ConfirmDialog>
    </>
  );
}

/** The board and the class for the example on screen. Rebuilt (keyed) when another example goes on screen. */
function CodingRoom({
  view,
  update,
  codeSaved,
  live,
  flush,
  picker,
  locked,
  onScreen,
  onLost,
  draw,
}: DrawableProps & {
  flush: React.MutableRefObject<() => Promise<boolean>>;
  picker: ReactNode;
  /** The Live drawing button, at the end of the Run row. */
  draw: ReactNode;
  locked: boolean;
  onScreen: React.MutableRefObject<string>;
  onLost: (exampleId: string, code: string) => void;
}) {
  const id = view.session.id;
  const coding = view.coding;
  const base = `/api/teacher/sessions/${id}/coding`;
  // Every save and run says which example and switch it was written for; the server refuses one from before a switch.
  const target = { example_id: coding.active_example_id, revision: coding.revision };

  const code = useRef(coding.code);
  const editor = useRef<EditorView | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const edits = useRef(0);
  const savedAt = useRef(0);
  const inflight = useRef<Promise<boolean> | null>(null);
  const [save, setSave] = useState<Save>("saved");
  const [running, setRunning] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  // The line the cursor is on: where the next ask's answers go. Clicking a line number puts the cursor there.
  const [line, setLine] = useState<number | null>(null);
  const pickLine = (n: number) => {
    const v = editor.current;
    if (!v) return;
    v.dispatch({ selection: { anchor: v.state.doc.line(n).to } });
    v.focus();
  };

  // Where the current ask's answers go. The editor follows that line through the teacher's edits and
  // every save sends its new number, so the students' gap, the compile checks and Use stay with it.
  const askNo = coding.ask?.no ?? null;
  const anchor = useRef<number | null>(coding.ask?.after_line ?? null);
  const [anchorLine, setAnchorLine] = useState<number | null>(anchor.current);
  const anchorFor = useRef(askNo);
  if (anchorFor.current !== askNo) {
    // A new ask (or the first one): start from the line it was asked at.
    anchorFor.current = askNo;
    anchor.current = coding.ask?.after_line ?? null;
  }
  useEffect(() => setAnchorLine(anchor.current), [askNo]);
  const onAnchorMove = (n: number) => {
    anchor.current = n;
    setAnchorLine(n);
  };
  const saved = () => ({ code: code.current, ...target, ...(anchorFor.current !== null && anchor.current !== null ? { after_line: anchor.current } : {}) });

  const setCoding = (c: TeacherCodingView) => update((v) => ({ ...v, coding: c }));

  const persist = () => {
    window.clearTimeout(timer.current);
    timer.current = undefined;
    setSave("saving");
    const at = edits.current;
    const request = api(`${base}/code`, { method: "PUT", body: saved() }).then(
      () => {
        savedAt.current = Math.max(savedAt.current, at);
        setSave((s) => (s === "saving" ? "saved" : s));
        codeSaved();
        return true;
      },
      () => {
        setSave("failed");
        return false;
      },
    );
    inflight.current = request;
    return request;
  };
  const persistRef = useRef(persist);
  persistRef.current = persist;
  // Before another example goes on screen: the last edit saved, or false.
  flush.current = async () => {
    if (inflight.current) await inflight.current;
    return edits.current <= savedAt.current || persistRef.current();
  };

  const onChange = (next: string) => {
    code.current = next;
    edits.current += 1;
    setSave("unsaved");
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(persist, SAVE_MS);
  };

  // Leaving live coding (another part) with an edit still waiting: save it now. Rebuilt because another tab
  // put a different example on screen: the save would be refused, so hand the unsaved code over to copy.
  const mine = `${target.example_id}:${target.revision}`;
  useEffect(
    () => () => {
      if (onScreen.current !== mine) {
        window.clearTimeout(timer.current);
        if (edits.current > savedAt.current) onLost(target.example_id, code.current);
      } else if (timer.current !== undefined) persistRef.current();
    },
    [],
  );

  const run = async () => {
    window.clearTimeout(timer.current);
    timer.current = undefined;
    setRunning(true);
    setRunError(null);
    const at = edits.current;
    try {
      setCoding(await api<TeacherCodingView>(`${base}/run`, { body: saved() }));
      savedAt.current = Math.max(savedAt.current, at);
      setSave("saved");
      codeSaved();
    } catch (e) {
      setRunError(message(e, "The code didn't run. Try again."));
    } finally {
      setRunning(false);
    }
  };

  /**
   * Puts an answer into the code after the ask's line (where it is now), indented the way the students
   * saw it, and saves. Resolves to whether the save worked, or null when nothing was inserted.
   */
  const use = async (example: string): Promise<boolean | null> => {
    const v = editor.current;
    if (!v || !coding.ask || anchor.current === null) return null;
    const at = v.state.doc.line(Math.min(Math.max(anchor.current, 1), v.state.doc.lines));
    v.dispatch({ changes: { from: at.to, insert: "\n" + indentAnswer(at.text, example) }, scrollIntoView: true });
    return persist();
  };

  const ask = coding.ask;
  const marked = ask?.open ? anchorLine : line;
  const explained = coding.explained ?? [];
  const wash = useMemo(() => washOf(explained), [JSON.stringify(explained)]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="room-coding">
      <h1 className="visually-hidden">Live coding</h1>
      <section className="room-code" aria-label="Your code" inert={locked}>
        <ProjectorBoard
          live={live}
          editor={editor}
          head={
            <>
              {picker}
              <div className="room-run">
                <Button variant="primary" onClick={run} busy={running}>
                  Run
                </Button>
                <span className={`room-save ${save === "failed" ? "room-save-failed" : ""}`} aria-live="polite">
                  {save === "failed" ? (
                    <>
                      Not saved.
                      <Button variant="ghost" onClick={() => persist()}>
                        Try again
                      </Button>
                    </>
                  ) : save === "saved" ? (
                    "Saved"
                  ) : (
                    "Saving…"
                  )}
                </span>
              </div>
            </>
          }
          end={draw}
          focus={ask?.open ? ask.after_line : null}
          focusKey={ask?.open ? ask.no : null}
        >
          <CodeEditor
            initial={coding.code}
            onChange={onChange}
            tracker={null}
            label="Live code"
            viewRef={editor}
            onLineNumber={ask?.open ? undefined : pickLine}
            onCursorLine={setLine}
            wash={wash}
            markLine={marked}
            anchorLine={anchorLine}
            onAnchorMove={onAnchorMove}
            gap={!!ask?.open}
          />
        </ProjectorBoard>
        {runError && (
          <p className="form-error" role="alert">
            {runError}
          </p>
        )}
        <Output output={coding.output} />
        <AskedToExplain items={explained} notSharing={view.room.not_sharing} />
      </section>

      <aside className="room-class" aria-label="The class" inert={locked}>
        {ask?.open ? (
          <AskLive coding={coding} joined={view.room.joined} anchor={anchorLine} base={base} setCoding={setCoding} />
        ) : (
          <AskForm base={base} line={line} flush={persist} setCoding={setCoding} />
        )}
        {ask && <Answers key={ask.no} coding={coding} base={base} ai={view.ai} setCoding={setCoding} use={use} />}
      </aside>
    </div>
  );
}

function Output({ output }: { output: TeacherCodingView["output"] }) {
  if (!output) return null;
  return (
    <section className="coding-output room-output" aria-label="Output">
      <h2 className="run-title">Output</h2>
      {output.compile_error ? (
        <pre className="board run-error">{output.compile_error}</pre>
      ) : (
        <pre className="board run-output">{output.stdout?.trim() ? output.stdout : "Nothing printed."}</pre>
      )}
    </section>
  );
}

/** Each asked line's wash: its share of the most-asked selection. */
function washOf(items: Explained[]): Map<number, number> {
  const top = Math.max(0, ...items.map((e) => e.count));
  const out = new Map<number, number>();
  for (const e of items)
    for (let n = e.line; n < e.line + e.lines; n++) out.set(n, Math.max(out.get(n) ?? 0, top ? e.count / top : 0));
  return out;
}

/**
 * What the class highlighted in this code to have explained, most asked first, live. Each row is the
 * selection on the board, where it is, and how many asked. Students who turned sharing off aren't
 * counted, so their number is said in the head.
 */
function AskedToExplain({ items, notSharing }: { items: Explained[]; notSharing: number }) {
  return (
    <section className="room-asked" aria-labelledby="asked-title">
      <div className="room-asked-head">
        <h2 id="asked-title" className="run-title">
          Asked to explain
        </h2>
        {notSharing > 0 && <span className="muted">{notSharing} not sharing</span>}
      </div>
      {items.length ? (
        <ul className="room-asked-list">
          {items.map((e) => (
            <li key={`${e.line}:${e.selection}`} className="room-asked-item">
              <span className="room-answer-count num">
                {e.count}
                <span className="visually-hidden"> asked</span>
              </span>
              <div className="answer-board">
                <CodeBlock code={e.selection} className="inline" />
              </div>
              <span className="muted nowrap">{e.lines > 1 ? `Lines ${e.line}–${e.line + e.lines - 1}` : `Line ${e.line}`}</span>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>Nobody has asked yet.</Empty>
      )}
    </section>
  );
}

/** A share of the class at its true ratio: a thin bar in the data hue, no track (DESIGN.md, Meter). */
function Share({ n, of }: { n: number; of: number }) {
  return (
    <span className="room-share" aria-hidden>
      <span style={{ width: `${of ? Math.min(1, n / of) * 100 : 0}%` }} />
    </span>
  );
}

/**
 * Asking the class: an optional question, how many lines each student can write (5 unless changed), and
 * the answers go after the line the teacher's cursor is on (shown beside Ask, and marked in the code).
 * Nothing to type for the line: point at it in the code.
 */
function AskForm({
  base,
  line,
  flush,
  setCoding,
}: {
  base: string;
  line: number | null;
  flush: () => Promise<boolean>;
  setCoding: (c: TeacherCodingView) => void;
}) {
  const [prompt, setPrompt] = useState("");
  const [lines, setLines] = useState(ANSWER_LINES);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!line) return setError("Click in the code where the answers go.");
    setBusy(true);
    setError(null);
    try {
      // The server checks the line against the saved code, so save the latest edit first.
      if (!(await flush())) throw new ApiError(0, "Your code isn't saved, so the class can't see it. Try again.");
      setCoding(await api<TeacherCodingView>(`${base}/ask`, { body: { prompt: prompt.trim(), after_line: line, max_lines: lines } }));
      setPrompt("");
    } catch (e) {
      setError(message(e, "The question didn't go out. Try again."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="panel room-ask" onSubmit={submit} noValidate aria-labelledby="ask-title">
      <div className="panel-head">
        <h2 id="ask-title">Ask the class</h2>
      </div>
      <div className="panel-body room-ask-body">
        <div className="field">
          <label className="field-label" htmlFor="ask-prompt">
            Question (optional)
          </label>
          <textarea
            id="ask-prompt"
            className="textarea"
            rows={2}
            maxLength={300}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) submit(e);
            }}
          />
        </div>
        <div className="room-lines">
          <span className="field-label" id="ask-lines">
            Lines students can write
          </span>
          <Stepper value={lines} min={1} max={ANSWER_LINES_LIMIT} onChange={setLines} labelledBy="ask-lines" unit="lines" />
        </div>
        <div className="room-ask-row">
          <p className="room-ask-line" aria-live="polite">
            {line ? (
              <>
                Answers go after line <span className="num room-ask-line-n">{line}</span>
              </>
            ) : (
              <span className="muted">
                Answers go after line <span className="num">—</span>
              </span>
            )}
          </p>
          <Button variant="signal" type="submit" busy={busy} aria-describedby={error ? "ask-error" : undefined}>
            Ask
          </Button>
        </div>
        {error && (
          <p className="form-error" role="alert" id="ask-error">
            {error}
          </p>
        )}
      </div>
    </form>
  );
}

/** While the class answers: the question, how many of the room answered, and the way to stop. */
function AskLive({
  coding,
  joined,
  anchor,
  base,
  setCoding,
}: {
  coding: TeacherCodingView;
  joined: number;
  anchor: number | null;
  base: string;
  setCoding: (c: TeacherCodingView) => void;
}) {
  const ask = coding.ask!;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // More lines while the class answers ("I need more for my function"): no need to stop and ask again.
  const [lines, setLines] = useState(ask.max_lines);
  const [linesError, setLinesError] = useState<string | null>(null);
  const liveLines = useRef(ask.max_lines);
  useEffect(() => {
    if (lines === liveLines.current) return;
    const t = setTimeout(async () => {
      try {
        setCoding(await api<TeacherCodingView>(`${base}/lines`, { body: { max_lines: lines } }));
        liveLines.current = lines;
        setLinesError(null);
      } catch (e) {
        setLinesError(message(e, "The class still has the old number of lines. Try again."));
        setLines(liveLines.current);
      }
    }, LINES_MS);
    return () => clearTimeout(t);
  }, [lines, base, setCoding]);
  const stop = async () => {
    setBusy(true);
    setError(null);
    try {
      setCoding(await api<TeacherCodingView>(`${base}/close`, { method: "POST" }));
    } catch (e) {
      setError(message(e, "Answers are still open. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="panel room-live" aria-labelledby="ask-live-title">
      <div className="panel-head room-live-head">
        <Pill tone="live">
          <LiveDot /> Asking
        </Pill>
        <span className="muted">After line {anchor ?? ask.after_line}</span>
      </div>
      <div className="panel-body room-live-body">
        <h2 id="ask-live-title" className="room-prompt">
          {ask.prompt ? <RichText text={ask.prompt} /> : <span className="muted">Write the next line</span>}
        </h2>
        <div className="room-live-count">
          <p className="room-count-line" aria-live="polite">
            <span className="room-figure room-figure-data num">{coding.answers}</span>
            <span className="room-count-of">{coding.answers === 1 ? "answer" : "answers"}</span>
            {coding.hidden > 0 && <span className="muted">{coding.hidden} hidden</span>}
            {joined > 0 && <span className="room-count-end muted">of {plural(joined, "student")}</span>}
          </p>
          {joined > 0 && (
            <div className="meter" role="meter" aria-label="Students who answered" aria-valuemin={0} aria-valuemax={joined} aria-valuenow={Math.min(coding.answers, joined)}>
              <span style={{ width: `${Math.min(1, coding.answers / joined) * 100}%` }} />
            </div>
          )}
        </div>
        <div className="room-lines">
          <span className="field-label" id="live-lines">
            Lines students can write
          </span>
          <Stepper value={lines} min={1} max={ANSWER_LINES_LIMIT} onChange={setLines} labelledBy="live-lines" unit="lines" />
        </div>
        {linesError && (
          <p className="form-error" role="alert">
            {linesError}
          </p>
        )}
        <Button variant="primary" className="room-stop" onClick={stop} busy={busy}>
          Stop answers
        </Button>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
      </div>
    </section>
  );
}

/** This ask's answers: the AI's (or the offline) groups to talk about first, then every distinct answer. */
function Answers({
  coding,
  base,
  ai,
  setCoding,
  use,
}: {
  coding: TeacherCodingView;
  base: string;
  ai: boolean;
  setCoding: (c: TeacherCodingView) => void;
  use: (code: string) => Promise<boolean | null>;
}) {
  const ask = coding.ask!;
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const post = async (key: string, path: string, body: unknown = {}) => {
    setBusy(key);
    setError(null);
    try {
      setCoding(await api<TeacherCodingView>(`${base}/${path}`, { body }));
    } catch (e) {
      setError(message(e, "That didn't work. Try again."));
    } finally {
      setBusy(null);
    }
  };

  const spotlightOf = (c: string) => coding.groups.some((g) => g.spotlight && sameAnswer(g.code, c));
  // Answers put into the code during this ask (this component is keyed by the ask). Once in, never twice.
  const [inserted, setInserted] = useState<string[]>([]);
  const inserting = useRef(false);
  const usedOf = (c: string) => inserted.some((x) => sameAnswer(x, c)) || coding.groups.some((g) => g.used && sameAnswer(g.code, c));

  const show = (c: string) => post(`spot:${c}`, "spotlight", { code: spotlightOf(c) ? null : c });
  const useIt = async (c: string) => {
    if (inserting.current || usedOf(c)) return; // a second click, or a double click before the re-render
    inserting.current = true;
    setBusy(`use:${c}`);
    setError(null);
    try {
      const saved = await use(c);
      if (saved === null) throw new ApiError(0, "The code isn't ready yet. Try again.");
      setInserted((xs) => [...xs, c]);
      if (!saved) throw new ApiError(0, "It's in your code but not saved yet. Use Try again under the code.");
      setCoding(await api<TeacherCodingView>(`${base}/use`, { body: { code: c } }));
    } catch (e) {
      setError(message(e, "That didn't work. Try again."));
    } finally {
      inserting.current = false;
      setBusy(null);
    }
  };

  /** Use and Show on projector for one answer; `status` (the group's verdict) sits at the row's far end. */
  const actions = (c: string, status?: ReactNode) => (
    <div className="room-answer-actions">
      {usedOf(c) ? (
        <Pill>In the code</Pill>
      ) : (
        <Button onClick={() => useIt(c)} busy={busy === `use:${c}`} disabled={!!busy}>
          Use
        </Button>
      )}
      <Button variant="ghost" onClick={() => show(c)} busy={busy === `spot:${c}`} disabled={!!busy} aria-pressed={spotlightOf(c)}>
        {spotlightOf(c) ? "Take off projector" : "Show on projector"}
      </Button>
      {status && <span className="room-answer-status">{status}</span>}
    </div>
  );

  // Once answers are closed and not yet grouped, grouping is this panel's next job.
  const groupNext = !ask.open && !coding.ai_groups;

  return (
    <section className="panel room-answers" aria-labelledby="answers-title">
      <div className="panel-head">
        <h2 id="answers-title">
          {ask.open ? "Answers" : plural(coding.answers, "answer")}
          {coding.hidden > 0 && !ask.open && <span className="muted room-hidden"> {coding.hidden} hidden</span>}
        </h2>
        {coding.groups.length > 0 && (
          <Button variant={groupNext ? "primary" : "secondary"} onClick={() => post("group", "group")} busy={busy === "group"} disabled={!!busy}>
            {coding.ai_groups ? (ai ? "Group again" : "Check again") : ai ? "Group with AI" : "Group answers"}
          </Button>
        )}
      </div>
      <div className="panel-body room-answers-body">
        {!ask.open && (
          <div className="room-answers-ask">
            <Pill>Closed</Pill>
            {ask.prompt && (
              <p className="room-answers-prompt">
                <RichText text={ask.prompt} />
              </p>
            )}
          </div>
        )}
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}

        {coding.ai_groups && coding.ai_groups.length > 0 && (
          <div className="room-answer-block">
            <h3 className="run-title" id="groups-title">
              Groups to talk about
            </h3>
            <ol className="room-answer-list" aria-labelledby="groups-title">
              {coding.ai_groups.map((g) => (
                <AiGroupCard key={`${g.rank}:${g.example}`} group={g} total={coding.answers} spotlight={spotlightOf(g.example)} actions={actions} />
              ))}
            </ol>
          </div>
        )}

        {coding.groups.length === 0 ? (
          <Empty>{ask.open ? "No answers yet." : "Nobody answered."}</Empty>
        ) : (
          <details className="room-every" open={!coding.ai_groups}>
            <summary>
              Every answer <span className="muted num">{coding.groups.length} different</span>
            </summary>
            <ul className="room-answer-list">
              {coding.groups.map((g) => (
                <li key={g.code} className="room-answer">
                  <span className="room-answer-count num">
                    {g.count}
                    <span className="visually-hidden"> wrote</span>
                  </span>
                  <div className="room-answer-main">
                    <div className={`answer-board ${g.spotlight ? "is-spotlight" : ""}`}>
                      <CodeBlock code={g.code} className="inline" />
                    </div>
                    <Share n={g.count} of={coding.answers} />
                    {actions(g.code)}
                  </div>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </section>
  );
}

type Verdict = { label: string; tone: "success" | "failed" | "neutral" };
/** What the pill may claim depends on what checked the answer: the AI judged it, or it was only compiled. */
const VERDICT: Record<AiGroup["checked"], Partial<Record<AiGroup["works"], Verdict>>> = {
  ai: {
    yes: { label: "Works", tone: "success" },
    no: { label: "Doesn't work", tone: "failed" },
    maybe: { label: "Maybe", tone: "neutral" },
  },
  compiled: {
    yes: { label: "Compiles", tone: "neutral" },
    no: { label: "Doesn't compile", tone: "failed" },
  },
  none: {},
};

const COUNT_ONLY = /^\d+ students? wrote th(is|ese)\.$/;

function AiGroupCard({
  group,
  total,
  spotlight,
  actions,
}: {
  group: AiGroup;
  total: number;
  spotlight: boolean;
  actions: (code: string, status?: ReactNode) => ReactNode;
}) {
  const verdict = VERDICT[group.checked]?.[group.works];
  // Offline groups are named by their code, which is right below: don't say it twice.
  const label = !sameAnswer(group.label, group.example);
  // The offline reason only counts students, which the figure beside the group already says.
  const reason = group.rank_reason && !COUNT_ONLY.test(group.rank_reason);
  // A compile check's "why" only repeats its pill ("Compiles after line 43."); the AI's says something.
  const why = group.why && group.checked !== "compiled";
  return (
    <li className="room-answer">
      <span className="room-answer-count num">
        {group.students}
        <span className="visually-hidden"> {group.students === 1 ? "student" : "students"}</span>
      </span>
      <div className="room-answer-main">
        {(label || reason) && (
          <div className="room-group-head">
            {label && (
              <h4>
                <RichText text={group.label} />
              </h4>
            )}
            {reason && <span className="muted">{group.rank_reason}</span>}
          </div>
        )}
        <div className={`answer-board ${spotlight ? "is-spotlight" : ""}`}>
          <CodeBlock code={group.example} className="inline" />
        </div>
        <Share n={group.students} of={total} />
        {why && <p className="room-group-why muted">{group.why}</p>}
        {group.bug && (
          <p className="room-group-bug">
            <RichText text={group.bug} />
          </p>
        )}
        {actions(group.example, verdict && <Pill tone={verdict.tone}>{verdict.label}</Pill>)}
      </div>
    </li>
  );
}
