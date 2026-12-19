import type { EditorView } from "@codemirror/view";
import { useEffect, useRef, useState, type MutableRefObject, type ReactNode } from "react";
import { CodeBlock } from "../../components/CodeBlock";
import { ExplainPopover } from "../../components/ExplainPopover";
import { GapEditor } from "../../components/lazy";
import { Messages, Note } from "../../components/Messages";
import { RunResult } from "../../components/RunResult";
import { Button, ErrorState, Loading, Pill, RichText } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { useTracker, type Tracker } from "../../lib/tracker";
import type { Feedback, RunResult as Result, TaskView } from "../../lib/types";
import { useApi } from "../../lib/useApi";

const MAX_ANSWER = 600;
const WAITING = "Waiting for the teacher's feedback";

const messageOf = (e: unknown) => (e instanceof ApiError ? e.message : "That didn't work. Try again.");

/** One task of the exercise block, under its condition. */
export function Task({
  position,
  sharing,
  unread,
  onChanged,
  trackerRef,
}: {
  position: number;
  sharing: boolean;
  /** Ids of unread messages for this task; a change means something new arrived. */
  unread: string;
  onChanged: () => void;
  trackerRef: MutableRefObject<Tracker | null>;
}) {
  const { data: view, error, reload } = useApi<TaskView>(`/api/tasks/${position}`);
  const tracker = useTracker(`task:${position}`, sharing);
  useEffect(() => {
    trackerRef.current = tracker;
  }, [tracker, trackerRef]);

  // Feedback or a reply arrived for this task while it is open.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    if (unread) reload();
  }, [unread, reload]);

  // Messages on screen are read.
  const marked = useRef(new Set<number>());
  useEffect(() => {
    const ids = (view?.messages ?? []).filter((m) => !m.read && !marked.current.has(m.id)).map((m) => m.id);
    if (!ids.length) return;
    ids.forEach((id) => marked.current.add(id));
    api("/api/messages/read", { body: { ids } }).then(onChanged, () => undefined);
  }, [view, onChanged]);

  if (!view) return error ? <ErrorState message={error.message} onRetry={reload} /> : <Loading />;

  const changed = () => {
    reload();
    onChanged();
  };
  const feedbackMessages = view.messages.some((m) => m.kind === "feedback");
  // Choice and open tasks show their snippet on the board; a code task's board is its editor (in Code).
  const board =
    view.type !== "code" && view.code ? (
      <div className="st-board">
        <ExplainPopover context={`task:${position}`} enabled={view.allows.explain}>
          <CodeBlock code={view.code} region="code" />
        </ExplainPopover>
      </div>
    ) : null;
  const messages = <Messages messages={view.messages} />;

  // Two panes on a wide screen: what to do, the answer and the result on the left, the board on the right.
  return (
    <article className={`st-task ${board || view.type === "code" ? "st-split" : ""}`} data-region="task">
      <header className="st-head">
        <div className="st-title-row">
          <h1 className="st-title">{view.title}</h1>
          {view.state.done &&
            (view.type !== "code" ? (
              <Pill tone="success">Done</Pill>
            ) : view.state.passed ? (
              <Pill tone="success">Passed</Pill>
            ) : (
              <Pill>Submitted</Pill>
            ))}
        </div>
        <p className="st-prompt" data-region="prompt">
          <RichText text={view.prompt} />
        </p>
      </header>
      {view.type === "choice" && (
        <Choice view={view} tracker={tracker} onChanged={changed} showFeedback={!feedbackMessages} board={board} messages={messages} />
      )}
      {view.type === "open" && (
        <Open view={view} tracker={tracker} onChanged={changed} showFeedback={!feedbackMessages} board={board} messages={messages} />
      )}
      {view.type === "code" && <Code view={view} tracker={tracker} onChanged={changed} messages={messages} />}
    </article>
  );
}

/** `verdict={false}` when the screen already shows one ("Correct" / "Not quite"): one verdict, then the feedback. */
function FeedbackNote({ feedback, verdict = true }: { feedback: Feedback; verdict?: boolean }) {
  return <Note text={feedback.feedback} source={feedback.source} verdict={verdict ? feedback.verdict : undefined} />;
}

function Waiting({ children = WAITING }: { children?: string }) {
  return (
    <p className="st-waiting" role="status">
      {children}
    </p>
  );
}

/** A task's main action keeps the primary style until the task is done; then Next has it. */
const mainVariant = (view: TaskView) => (view.state.done ? "secondary" : "primary");

type Parts = { view: TaskView; tracker: Tracker | null; onChanged: () => void; messages: ReactNode };

// ---- choice --------------------------------------------------------------------

type CheckResult = { correct: boolean; explanation?: string; feedback?: Feedback };

function Choice({ view, tracker, onChanged, showFeedback, board, messages }: Parts & { showFeedback: boolean; board: ReactNode }) {
  const { allows, state } = view;
  const [answer, setAnswer] = useState<string | null>(state.answer);
  const [reason, setReason] = useState(state.reason ?? "");
  const [result, setResult] = useState<CheckResult | null>(
    state.correct === null ? null : { correct: state.correct, feedback: state.feedback ?? undefined },
  );
  const [errors, setErrors] = useState<{ answer?: string; reason?: string; form?: string }>({});
  const [busy, setBusy] = useState(false);
  const reasonInput = useRef<HTMLInputElement>(null);

  const check = async () => {
    if (!answer) return setErrors({ answer: "Pick an answer." });
    if (allows.reason_required && !reason.trim()) {
      reasonInput.current?.focus();
      return setErrors({ reason: "Say why in one line." });
    }
    setBusy(true);
    setErrors({});
    try {
      setResult(await api<CheckResult>(`/api/tasks/${view.position}/check`, { body: { answer, reason: allows.reason ? reason : undefined } }));
      onChanged();
    } catch (e) {
      const msg = messageOf(e);
      // The reason is the only free text here, so a flagged or invalid reason belongs under it.
      if (e instanceof ApiError && e.status === 422 && allows.reason && !/option/i.test(msg)) setErrors({ reason: msg });
      else if (e instanceof ApiError && e.status === 422) setErrors({ answer: msg });
      else setErrors({ form: msg });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {board}
      <div className="st-work">
        <fieldset
          className="st-options"
          aria-invalid={errors.answer ? true : undefined}
          aria-describedby={errors.answer ? `answer-error-${view.position}` : undefined}
          data-region="options"
        >
          <legend className="visually-hidden">Answer</legend>
          {view.options!.map((o) => (
            <label key={o} className={`st-option ${answer === o ? "on" : ""}`}>
              <input
                type="radio"
                name={`task-${view.position}`}
                value={o}
                checked={answer === o}
                onChange={() => {
                  setAnswer(o);
                  setErrors({});
                  tracker?.choose(o);
                }}
              />
              <span className="st-option-text">
                <RichText text={o} />
              </span>
            </label>
          ))}
        </fieldset>
        {errors.answer && (
          <p className="form-error" id={`answer-error-${view.position}`} role="alert">
            {errors.answer}
          </p>
        )}
        {allows.reason && (
          <div className="field">
            <label className="field-label" htmlFor={`reason-${view.position}`}>
              Why?
            </label>
            <input
              ref={reasonInput}
              id={`reason-${view.position}`}
              className="input"
              value={reason}
              maxLength={300}
              onChange={(e) => {
                setReason(e.target.value);
                if (errors.reason) setErrors({});
              }}
              onKeyDown={(e) => e.key === "Enter" && check()}
              aria-invalid={errors.reason ? true : undefined}
              aria-describedby={errors.reason ? `reason-error-${view.position}` : undefined}
              autoComplete="off"
            />
            {errors.reason && (
              <p className="form-error" id={`reason-error-${view.position}`} role="alert">
                {errors.reason}
              </p>
            )}
          </div>
        )}
        <div className="actions">
          <Button variant={mainVariant(view)} onClick={check} busy={busy}>
            Check
          </Button>
        </div>
        {errors.form && (
          <p className="form-error" role="alert">
            {errors.form}
          </p>
        )}
        <div className="st-live" aria-live="polite">
          {result && !busy && (
            <div className={`st-result ${result.correct ? "st-right" : ""}`}>
              <p className="st-verdict">{result.correct ? "Correct" : "Not quite"}</p>
              {result.explanation && (
                <p className="st-explanation">
                  <RichText text={result.explanation} />
                </p>
              )}
              {showFeedback && result.feedback && <FeedbackNote feedback={result.feedback} verdict={false} />}
            </div>
          )}
        </div>
        {messages}
      </div>
    </>
  );
}

// ---- open ----------------------------------------------------------------------

function Open({ view, tracker, onChanged, showFeedback, board, messages }: Parts & { showFeedback: boolean; board: ReactNode }) {
  const { state, condition } = view;
  const [text, setText] = useState(state.answer ?? state.draft ?? "");
  const [sent, setSent] = useState<{ feedback?: Feedback; waiting: boolean } | null>(
    state.answer !== null ? { feedback: state.feedback ?? undefined, waiting: state.waiting } : null,
  );
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const id = `answer-${view.position}`;

  const send = async () => {
    if (!text.trim()) return setError("Write your answer first.");
    setBusy(true);
    setError(null);
    try {
      setSent(await api<{ feedback?: Feedback; waiting: boolean }>(`/api/tasks/${view.position}/answer`, { body: { text } }));
      onChanged();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {board}
      <div className="st-work">
        <div className="field">
          <div className="st-field-head">
            <label className="field-label" htmlFor={id}>
              Your answer
            </label>
            <span className="st-counter num" id={`${id}-count`}>
              {text.length}/{MAX_ANSWER}
            </span>
          </div>
          <textarea
            id={id}
            className="textarea st-answer"
            rows={5}
            value={text}
            maxLength={MAX_ANSWER}
            data-region="answer"
            onChange={(e) => {
              const next = e.target.value;
              tracker?.setDraft(next);
              tracker?.edit(1, Math.max(0, next.length - text.length), Math.max(0, text.length - next.length));
              setText(next);
              if (error) setError(null);
            }}
            onKeyDown={(e) => (e.metaKey || e.ctrlKey) && e.key === "Enter" && send()}
            aria-invalid={error ? true : undefined}
            aria-describedby={`${id}-count${error ? ` ${id}-error` : ""}`}
          />
          {error && (
            <p className="form-error" id={`${id}-error`} role="alert">
              {error}
            </p>
          )}
        </div>
        <div className="actions">
          <Button variant={mainVariant(view)} onClick={send} busy={busy}>
            Send
          </Button>
          {sent && !busy && condition === "teacher_only" && (
            <span className="st-status" role="status">
              Sent to the teacher
            </span>
          )}
        </div>
        {sent && !busy && condition === "teacher_ai" && !view.messages.some((m) => m.kind === "feedback") && <Waiting />}
        {sent && !busy && showFeedback && sent.feedback && <FeedbackNote feedback={sent.feedback} />}
        {messages}
      </div>
    </>
  );
}

// ---- code ----------------------------------------------------------------------

function Code({ view, tracker, onChanged, messages }: Parts) {
  const { gap, allows, state, condition, position } = view;
  const line = useRef(state.draft ?? "");
  const editor = useRef<EditorView | null>(null);
  const [result, setResult] = useState<Result | null>(state.last_run);
  const [busy, setBusy] = useState<"run" | "submit" | "hint" | "help" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState(false);
  const [hints, setHints] = useState(state.hints);
  const [noMoreHints, setNoMoreHints] = useState(false);
  const [askOpen, setAskOpen] = useState(false);
  const [helpText, setHelpText] = useState("");
  const [helpError, setHelpError] = useState<string | null>(null);
  // Asked, and the task view hasn't caught up yet.
  const [asked, setAsked] = useState(false);
  useEffect(() => setAsked(false), [state.help?.status]);

  const act = async <T,>(kind: "run" | "submit", path: string, then: (r: T) => void) => {
    if (busy) return;
    if (!line.current.trim()) return setError("Write your line first.");
    setBusy(kind);
    setError(null);
    try {
      then(await api<T>(`/api/tasks/${position}/${path}`, { body: { line: line.current } }));
      onChanged();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(null);
    }
  };
  const run = () => act<Result>("run", "run", setResult);
  const submit = () =>
    act<{ waiting: boolean; result: Result | null }>("submit", "submit", (r) => {
      if (r.result) setResult(r.result);
      setSubmitted(true);
    });

  const hint = async () => {
    setBusy("hint");
    setError(null);
    try {
      const r = await api<{ hints: { text: string; source: string }[]; hint_count: number }>(`/api/tasks/${position}/hint`, {
        body: { line: line.current },
      });
      setNoMoreHints(r.hints.length <= hints.length);
      setHints(r.hints);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(null);
    }
  };

  const askTeacher = async () => {
    setBusy("help");
    setHelpError(null);
    try {
      await api(`/api/tasks/${position}/help`, { body: { message: helpText, line: line.current } });
      setAsked(true);
      setAskOpen(false);
      setHelpText("");
      onChanged();
    } catch (e) {
      setHelpError(messageOf(e));
    } finally {
      setBusy(null);
    }
  };

  const waiting = condition === "teacher_ai" && (state.waiting || (submitted && !view.messages.some((m) => m.kind === "feedback")));
  const helpOpen = asked || state.help?.status === "open";

  return (
    <>
      <div className="st-board">
        <ExplainPopover context={`task:${position}`} enabled={allows.explain} editor={editor}>
          <GapEditor
            before={gap!.before}
            indent={gap!.indent}
            after={gap!.after}
            initial={state.draft ?? ""}
            onChange={(l) => {
              line.current = l;
              if (error) setError(null);
            }}
            onSubmit={run}
            tracker={tracker}
            label="Code with your line"
            viewRef={editor}
          />
        </ExplainPopover>
      </div>
      <div className="st-work">
        <div className="actions">
          <Button variant={mainVariant(view)} onClick={run} busy={busy === "run"} disabled={!!busy}>
            Run
          </Button>
          <Button onClick={submit} busy={busy === "submit"} disabled={!!busy}>
            Submit
          </Button>
          {allows.hints && (
            <Button onClick={hint} busy={busy === "hint"} disabled={!!busy}>
              Hint
            </Button>
          )}
          {allows.help && !helpOpen && !askOpen && (
            <Button onClick={() => setAskOpen(true)} disabled={!!busy}>
              Ask the teacher
            </Button>
          )}
          {submitted && !busy && !waiting && (
            <span className="st-status" role="status">
              Submitted
            </span>
          )}
        </div>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        {waiting && <Waiting />}
        <RunResult tests={view.tests ?? []} result={result} running={busy === "run" || busy === "submit"} />
        {hints.length > 0 && (
          <ol className="st-hints" aria-label="Hints">
            {hints.map((h, i) => (
              <li key={i} className="st-note">
                <p className="st-note-label">
                  {h.source === "ai" ? "AI hint" : "Hint"} {i + 1}
                </p>
                <p className="st-note-text">
                  <RichText text={h.text} />
                </p>
              </li>
            ))}
          </ol>
        )}
        {noMoreHints && (
          <p className="st-quiet" role="status">
            No more hints.
          </p>
        )}
        {askOpen && (
          <div className="st-ask">
            <div className="field">
              <label className="field-label" htmlFor={`help-${position}`}>
                Message (optional)
              </label>
              <textarea
                id={`help-${position}`}
                className="textarea"
                rows={2}
                maxLength={500}
                value={helpText}
                autoFocus
                onChange={(e) => {
                  setHelpText(e.target.value);
                  if (helpError) setHelpError(null);
                }}
                aria-invalid={helpError ? true : undefined}
                aria-describedby={helpError ? `help-error-${position}` : undefined}
              />
              {helpError && (
                <p className="form-error" id={`help-error-${position}`} role="alert">
                  {helpError}
                </p>
              )}
            </div>
            <div className="actions">
              <Button variant="primary" onClick={askTeacher} busy={busy === "help"}>
                Send
              </Button>
              <Button variant="ghost" onClick={() => setAskOpen(false)}>
                Cancel
              </Button>
            </div>
          </div>
        )}
        {helpOpen && <Waiting>The teacher has your question</Waiting>}
        {messages}
      </div>
    </>
  );
}
