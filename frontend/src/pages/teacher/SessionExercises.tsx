import { useCallback, useEffect, useRef, useState } from "react";
import { CodeBlock } from "../../components/CodeBlock";
import { Tiles } from "../../components/Tiles";
import { Button, ConfirmDialog, Empty, Pill } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { ago, plural, typeLabel } from "../../lib/format";
import type { SessionView } from "../../lib/types";
import { ExerciseQuestions } from "./ExerciseQuestions";
import { ParticipantPanel } from "./ParticipantPanel";
import type { SessionProps } from "./Session";

/** A confirmation line that goes away after a few seconds. */
function useFlash(ms = 5000) {
  const [text, setText] = useState<string | null>(null);
  useEffect(() => {
    if (!text) return;
    const id = window.setTimeout(() => setText(null), ms);
    return () => window.clearTimeout(id);
  }, [text, ms]);
  return [text, setText] as const;
}

const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

type Help = SessionView["help"][number];
type Question = SessionView["feedback"][number];
type Group = Question["groups"][number];

/** Rows a queue shows before "Show all", so every queue's first rows fit the first screen. */
const HELP_ROWS = 5;
const FEEDBACK_QUESTIONS = 3;

/**
 * The live room during the exercises: who needs me right now?
 * The queues come first, side by side: help (the oldest request open, the rest one line each),
 * feedback to approve, the terms students asked to have explained. The students' tiles are the band
 * under them, sorted by the server with needs-you and stuck first; a tile opens the student beside them.
 * Last, the questions: where the class is stuck, and a code task's heat map (ExerciseQuestions).
 */
export function SessionExercises({ view, set, reload }: SessionProps) {
  const { room, tiles, questions, help, feedback, explained, hidden } = view;
  const [selected, setSelected] = useState<number | null>(null);
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  // Closing a student hands the focus back to their tile.
  const close = useCallback(() => {
    const id = selectedRef.current;
    setSelected(null);
    if (id !== null) requestAnimationFrame(() => document.querySelector<HTMLElement>(`[data-tile="${id}"]`)?.focus());
  }, []);
  // A student who stops sharing loses their tile: close their panel too.
  useEffect(() => {
    if (selected !== null && !tiles.some((t) => t.id === selected)) setSelected(null);
  }, [tiles, selected]);

  return (
    <div className="ex-room">
      <h1 className="visually-hidden">Exercises</h1>
      <div className="ex-queues">
        <HelpQueue help={help} reload={reload} />
        <FeedbackQueue sessionId={view.session.id} questions={feedback} hidden={hidden} set={set} reload={reload} />
      </div>

      <div className="ex-band">
        <section className="ex-students" aria-labelledby="students-title">
          <div className="ex-band-head">
            <h2 id="students-title">Students</h2>
            <RoomFigures room={room} sharing={tiles.length} />
          </div>
          {tiles.length ? (
            <Tiles tiles={tiles} selected={selected} onSelect={(id) => setSelected((s) => (s === id ? null : id))} />
          ) : (
            <Empty>{room.joined ? `${plural(room.joined, "student")} in, none sharing.` : "Nobody has joined yet."}</Empty>
          )}
        </section>
        {/* The rail beside the tiles: the open student, otherwise the terms the class asked about. */}
        {selected !== null ? <ParticipantPanel key={selected} id={selected} onClose={close} /> : <Terms terms={explained} />}
      </div>

      <ExerciseQuestions questions={questions} />
    </div>
  );
}

/** The room in numbers, beside the Students heading. Only the done share is drawn, in the data hue. */
function RoomFigures({ room, sharing }: { room: SessionView["room"]; sharing: number }) {
  return (
    <div className="ex-figs">
      <span className="ex-fig">
        <span>
          <span className="num ex-fig-n">{room.done}</span> of <span className="num">{sharing}</span> done all tasks
        </span>
        <span
          className="meter ex-done-meter"
          role="meter"
          aria-label="Done all tasks"
          aria-valuemin={0}
          aria-valuemax={sharing}
          aria-valuenow={room.done}
        >
          <span style={{ width: `${sharing ? (room.done / sharing) * 100 : 0}%` }} />
        </span>
      </span>
      <span className="ex-fig">
        <span className="num ex-fig-n">{room.stuck}</span> stuck
      </span>
      <span className="ex-fig">
        <span className="num ex-fig-n">{room.joined}</span> joined
      </span>
      <span className="ex-fig">
        <span className="num ex-fig-n">{room.not_sharing}</span> not sharing
      </span>
    </div>
  );
}

/** A queue's count in its heading: signal only for help, which is people waiting. */
function Count({ n, signal }: { n: number; signal?: boolean }) {
  return (
    <Pill tone={signal ? "live" : "neutral"}>
      <span className="num">{n}</span>
      <span className="visually-hidden"> waiting</span>
    </Pill>
  );
}

// ---- help ---------------------------------------------------------------------------------

function HelpQueue({ help, reload }: { help: Help[]; reload: () => void }) {
  // Answered requests leave the list at once; the next poll confirms it.
  const [answered, setAnswered] = useState<Set<number>>(new Set());
  const [status, setStatus] = useFlash();
  // Which request is open: null = the oldest; "none" = the teacher closed it.
  const [chosen, setChosen] = useState<number | "none" | null>(null);
  const [all, setAll] = useState(false);
  const open = help.filter((h) => !answered.has(h.id));
  const current = chosen === "none" ? null : chosen !== null && open.some((h) => h.id === chosen) ? chosen : (open[0]?.id ?? null);
  const shown = all ? open : open.slice(0, HELP_ROWS);
  const done = (h: Help, text: string) => {
    setAnswered((s) => new Set(s).add(h.id));
    setStatus(text);
    reload();
  };
  return (
    <section className="panel ex-queue ex-help" aria-labelledby="help-title">
      <div className="panel-head">
        <h2 id="help-title" className="ex-queue-title">
          Help
          {open.length > 0 && <Count n={open.length} signal />}
        </h2>
        <p className="ex-flash" role="status">
          {status}
        </p>
      </div>
      {open.length ? (
        <ol className="ex-list">
          {shown.map((h) => (
            <HelpItem
              key={h.id}
              h={h}
              open={current === h.id}
              onToggle={() => setChosen(current === h.id ? "none" : h.id)}
              onDone={(text) => done(h, text)}
            />
          ))}
        </ol>
      ) : (
        <div className="ex-queue-empty">
          <Empty>No one is waiting.</Empty>
        </div>
      )}
      {open.length > HELP_ROWS && (
        <div className="ex-queue-foot">
          <Button variant="ghost" onClick={() => setAll((a) => !a)}>
            {all ? "Show fewer" : `Show all ${open.length}`}
          </Button>
        </div>
      )}
    </section>
  );
}

function HelpItem({ h, open, onToggle, onDone }: { h: Help; open: boolean; onToggle: () => void; onDone: (status: string) => void }) {
  const [text, setText] = useState("");
  // The last draft that came back: replacing it needs no question, replacing the teacher's own words does.
  const [drafted, setDrafted] = useState<string | null>(null);
  const [replacing, setReplacing] = useState(false);
  const [busy, setBusy] = useState<"draft" | "send" | "coming" | null>(null);
  const [error, setError] = useState<{ field: boolean; text: string } | null>(null);

  const act = async (key: "draft" | "send" | "coming") => {
    if (key === "send" && !text.trim()) return setError({ field: true, text: "Write a reply first, or draft one." });
    setBusy(key);
    setError(null);
    try {
      if (key === "draft") {
        const r = await api<{ text: string }>(`/api/teacher/help/${h.id}/draft`, { method: "POST" });
        setText(r.text);
        setDrafted(r.text);
      } else if (key === "send") {
        await api(`/api/teacher/help/${h.id}/reply`, { body: { text: text.trim() } });
        onDone(`Reply sent to ${h.name}.`);
      } else {
        await api(`/api/teacher/help/${h.id}/coming`, { method: "POST" });
        onDone(`${h.name} knows you're coming.`);
      }
    } catch (e) {
      setError({ field: false, text: message(e, "That didn't go through. Try again.") });
    } finally {
      setBusy(null);
    }
  };
  const draft = () => (text.trim() && text !== drafted ? setReplacing(true) : act("draft"));

  const fieldId = `help-${h.id}`;
  const bodyId = `help-${h.id}-body`;
  return (
    <li className={`ex-item ${open ? "is-open" : ""}`}>
      <h3 className="ex-item-heading">
        <button
          type="button"
          className="ex-row"
          aria-expanded={open}
          aria-controls={open ? bodyId : undefined}
          onClick={() => {
            onToggle();
            if (!open) requestAnimationFrame(() => document.getElementById(fieldId)?.focus());
          }}
        >
          <span className="ex-row-top">
            <span className="ex-row-name">{h.name}</span>
            {!open && text.trim() ? (
              <span className="ex-row-meta ex-unsent">Reply not sent</span>
            ) : (
              <span className="ex-row-meta">{ago(h.created_at)}</span>
            )}
          </span>
          <span className="ex-row-sub">
            Task {h.position + 1}: {h.title}
          </span>
        </button>
      </h3>
      {/* With code, the student's words and code sit beside the reply; a message alone sits above it. */}
      {open && (
        <div id={bodyId} className={`ex-item-body ${h.code ? "ex-help-split" : ""}`}>
          {(h.message || h.code) && (
            <div className="ex-help-words">
              {h.message && <blockquote className="ex-words">{h.message}</blockquote>}
              {h.code && <CodeBlock code={h.code} className="inline ex-code" />}
            </div>
          )}
          <div className="ex-help-reply">
            <div className="field">
              <label className="field-label" htmlFor={fieldId}>
                Reply
              </label>
              <textarea
                id={fieldId}
                className="textarea"
                rows={3}
                maxLength={2000}
                value={text}
                aria-invalid={error?.field || undefined}
                onChange={(e) => setText(e.target.value)}
              />
            </div>
            <div className="actions">
              <Button variant="signal" onClick={() => act("send")} busy={busy === "send"} disabled={!!busy}>
                Send
              </Button>
              <Button onClick={() => act("coming")} busy={busy === "coming"} disabled={!!busy}>
                On my way
              </Button>
              <Button variant="ghost" onClick={draft} busy={busy === "draft"} disabled={!!busy}>
                {text ? "Draft again" : "Draft reply"}
              </Button>
            </div>
            {error && (
              <p className="form-error" role="alert">
                {error.text}
              </p>
            )}
          </div>
        </div>
      )}
      <ConfirmDialog
        open={replacing}
        title="Replace your reply?"
        confirm="Replace"
        cancel="Keep mine"
        onConfirm={() => {
          setReplacing(false);
          act("draft");
        }}
        onCancel={() => setReplacing(false)}
      >
        The draft takes the place of what you wrote.
      </ConfirmDialog>
    </li>
  );
}

// ---- feedback -----------------------------------------------------------------------------

function FeedbackQueue({
  sessionId,
  questions,
  hidden,
  set,
  reload,
}: {
  sessionId: number;
  questions: Question[];
  hidden: number;
  set: (v: SessionView) => void;
  reload: () => void;
}) {
  const [finished, setFinished] = useState<Set<number>>(new Set());
  const [status, setStatus] = useFlash();
  const [all, setAll] = useState(false);
  const finish = (g: Group, text: string) => {
    setFinished((s) => new Set(s).add(g.id));
    setStatus(text);
    reload();
  };
  const shown = questions
    .map((q) => ({ ...q, groups: q.groups.filter((g) => g.status === "draft" && !finished.has(g.id)) }))
    .filter((q) => q.waiting > 0 || q.groups.length > 0);
  // Students waiting for feedback: answers not drafted yet, and everyone in a draft not yet sent or skipped.
  const total = shown.reduce((n, q) => n + q.waiting + q.groups.reduce((m, g) => m + g.count, 0), 0);
  const visible = all ? shown : shown.slice(0, FEEDBACK_QUESTIONS);

  return (
    <section className="panel ex-queue ex-feedback" aria-labelledby="feedback-title">
      <div className="panel-head">
        <h2 id="feedback-title" className="ex-queue-title">
          Feedback
          {total > 0 && <Count n={total} />}
        </h2>
        <p className="ex-flash" role="status">
          {status}
        </p>
      </div>
      {shown.length ? (
        <ol className="ex-list">
          {visible.map((q) => (
            <FeedbackQuestion key={`${q.type}:${q.variant}`} q={q} sessionId={sessionId} set={set} onFinish={finish} />
          ))}
        </ol>
      ) : (
        <div className="ex-queue-empty">
          <Empty>No answers waiting.</Empty>
        </div>
      )}
      {(shown.length > FEEDBACK_QUESTIONS || hidden > 0) && (
        <div className="ex-queue-foot">
          {shown.length > FEEDBACK_QUESTIONS && (
            <Button variant="ghost" onClick={() => setAll((a) => !a)}>
              {all ? "Show fewer" : `Show all ${shown.length} questions`}
            </Button>
          )}
          {hidden > 0 && <span className="ex-foot-note">{plural(hidden, "answer")} hidden</span>}
        </div>
      )}
    </section>
  );
}

function FeedbackQuestion({
  q,
  sessionId,
  set,
  onFinish,
}: {
  q: Question;
  sessionId: number;
  set: (v: SessionView) => void;
  onFinish: (g: Group, status: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const draft = async () => {
    setBusy(true);
    setError(null);
    try {
      set(await api<SessionView>(`/api/teacher/sessions/${sessionId}/feedback/draft`, { body: { type: q.type, variant: q.variant } }));
    } catch (e) {
      setError(message(e, "No drafts came back. Try again."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="ex-question">
      <div className="ex-question-head">
        <div className="ex-question-name">
          <h3 className="ex-question-title">{q.title}</h3>
          <span className="ex-question-type">{typeLabel(q.type)}</span>
        </div>
        {q.waiting > 0 && (
          <div className="ex-question-act">
            <span>
              <span className="num ex-fig-n">{q.waiting}</span> waiting
            </span>
            <Button onClick={draft} busy={busy}>
              Draft feedback
            </Button>
          </div>
        )}
      </div>
      {error && (
        <p className="form-error ex-question-error" role="alert">
          {error}
        </p>
      )}
      {q.groups.length > 0 && (
        <ul className="ex-groups">
          {q.groups.map((g) => (
            <FeedbackGroup key={g.id} g={g} code={q.type === "code"} onFinish={onFinish} />
          ))}
        </ul>
      )}
    </li>
  );
}

function FeedbackGroup({ g, code, onFinish }: { g: Group; code: boolean; onFinish: (g: Group, status: string) => void }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(g.draft);
  const [busy, setBusy] = useState<"send" | "skip" | null>(null);
  const [error, setError] = useState<{ field: boolean; text: string } | null>(null);
  const [skipping, setSkipping] = useState(false);

  const act = async (key: "send" | "skip") => {
    if (key === "send" && !text.trim()) return setError({ field: true, text: "Write the feedback first." });
    setBusy(key);
    setError(null);
    try {
      if (key === "send") {
        await api(`/api/teacher/feedback/${g.id}/send`, { body: { text: text.trim() } });
        onFinish(g, `Feedback sent to ${plural(g.count, "student")}.`);
      } else {
        await api(`/api/teacher/feedback/${g.id}/skip`, { method: "POST" });
        onFinish(g, "Skipped.");
      }
    } catch (e) {
      setError({ field: false, text: message(e, "That didn't go through. Try again.") });
      setBusy(null);
      setSkipping(false);
    }
  };

  const fieldId = `feedback-${g.id}`;
  const bodyId = `feedback-${g.id}-body`;
  const examples = g.examples.slice(0, 3);
  return (
    <li className={`ex-item ex-group ${open ? "is-open" : ""}`}>
      <h4 className="ex-item-heading">
        <button type="button" className="ex-row" aria-expanded={open} aria-controls={open ? bodyId : undefined} onClick={() => setOpen((o) => !o)}>
          <span className="ex-row-top">
            <span className="ex-row-label">{g.label}</span>
            <span className="ex-row-meta num">{plural(g.count, "student")}</span>
          </span>
          {!open && <span className="ex-row-sub">{text}</span>}
        </button>
      </h4>
      {open && (
        <div id={bodyId} className="ex-item-body">
          {g.reason && <p className="ex-reason">{g.reason}</p>}
          {examples.length > 0 &&
            (code ? (
              <ul className="ex-code-list" aria-label="What they wrote">
                {examples.map((ex, i) => (
                  <li key={i}>
                    <CodeBlock code={ex} className="inline" />
                  </li>
                ))}
              </ul>
            ) : (
              <ul className="ex-examples" aria-label="What they wrote">
                {examples.map((ex, i) => (
                  <li key={i}>{ex}</li>
                ))}
              </ul>
            ))}
          <div className="field">
            <label className="field-label" htmlFor={fieldId}>
              Feedback
            </label>
            <textarea
              id={fieldId}
              className="textarea"
              rows={3}
              maxLength={2000}
              value={text}
              aria-invalid={error?.field || undefined}
              onChange={(e) => setText(e.target.value)}
            />
          </div>
          <div className="actions">
            <Button variant="primary" onClick={() => act("send")} busy={busy === "send"} disabled={!!busy}>
              Send to {g.count}
            </Button>
            <Button variant="ghost" onClick={() => setSkipping(true)} disabled={!!busy}>
              Skip
            </Button>
          </div>
          {error && (
            <p className="form-error" role="alert">
              {error.text}
            </p>
          )}
        </div>
      )}
      <ConfirmDialog
        open={skipping}
        title={`Skip feedback for ${plural(g.count, "student")}?`}
        confirm="Skip"
        cancel="Keep the draft"
        busy={busy === "skip"}
        onConfirm={() => act("skip")}
        onCancel={() => setSkipping(false)}
      >
        They get no feedback on this answer, and it can't be undone.
      </ConfirmDialog>
    </li>
  );
}

// ---- terms --------------------------------------------------------------------------------

/** The terms students asked to have explained, most asked first (the server sends the top eight). */
function Terms({ terms }: { terms: SessionView["explained"] }) {
  return (
    <section className="ex-terms" aria-labelledby="explained-title">
      <div className="ex-terms-head">
        <h2 id="explained-title">Asked to explain</h2>
        {terms.length > 0 && (
          <span className="ex-terms-unit" aria-hidden>
            Times asked
          </span>
        )}
      </div>
      {terms.length ? (
        <ul className="ex-term-list">
          {terms.map((t) => (
            <li key={t.term}>
              <code>{t.term}</code>
              <span className="num">
                {t.count}
                <span className="visually-hidden"> times</span>
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <Empty>No one has asked yet.</Empty>
      )}
    </section>
  );
}
