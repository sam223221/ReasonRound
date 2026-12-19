import { useEffect, useRef, useState } from "react";
import { Button, ConfirmDialog, Empty, ErrorState, LiveDot, Loading, Pill } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { dayTime, TYPE_LABEL } from "../../lib/format";
import { Link } from "../../lib/router";
import type { LessonListItem, PastSession, SessionView, TaskType } from "../../lib/types";
import { useApi } from "../../lib/useApi";

/** What was just archived, for the Undo line. */
type Archived = { kind: "lesson" | "session"; id: string; title: string; sessions: number };

const duration = (s: PastSession) => (s.closed_at ? `${Math.max(1, Math.round((s.closed_at - s.created_at) / 60))} min` : null);

const TYPES: TaskType[] = ["choice", "open", "code"];

/**
 * The teacher's start page: the lessons to start a session from, then the sessions so far.
 * Primary: "Start session" on a lesson (the one filled button per row; when a session is already open,
 * "Go to the session" is the primary and Start session steps down). Secondary: New lesson. Tertiary: View / Edit, Duplicate.
 * Past sessions link to their summary.
 * Archive (tertiary, on the teacher's own lessons and on closed sessions) takes test runs off this page:
 * a lesson goes with all its sessions. Nothing is deleted; Undo right away, or Restore under Archived.
 */
export function Lessons({ open, onStarted }: { open: SessionView | null; onStarted: (v: SessionView) => void }) {
  const lessons = useApi<LessonListItem[]>("/api/teacher/lessons");
  const history = useApi<PastSession[]>("/api/teacher/sessions");
  const [starting, setStarting] = useState<string | null>(null);
  const [error, setError] = useState<{ id: string; text: string } | null>(null);
  const [replace, setReplace] = useState<LessonListItem | null>(null);
  const archivedLessons = useApi<LessonListItem[]>("/api/teacher/lessons?archived=1");
  const archivedSessions = useApi<PastSession[]>("/api/teacher/sessions?archived=1");
  const [archiving, setArchiving] = useState<string | null>(null);
  const [archived, setArchived] = useState<Archived | null>(null);
  const [archiveError, setArchiveError] = useState<{ id: string; text: string } | null>(null);

  const reloadAll = () => Promise.all([lessons.reload(), history.reload(), archivedLessons.reload(), archivedSessions.reload()]);
  /** Archives or restores a lesson (with its sessions) or one session, then reloads every list. */
  const archive = async (what: Archived, restore = false) => {
    const key = `${what.kind}:${what.id}`;
    setArchiving(key);
    setArchiveError(null);
    try {
      const path = what.kind === "lesson" ? `/api/teacher/lessons/${encodeURIComponent(what.id)}` : `/api/teacher/sessions/${what.id}`;
      await api(`${path}/${restore ? "restore" : "archive"}`, { method: "POST" });
      setArchived((a) => (!restore ? what : a?.kind === what.kind && a.id === what.id ? null : a));
      await reloadAll();
    } catch (e) {
      setArchiveError({ id: key, text: e instanceof ApiError ? e.message : restore ? "It wasn't restored. Try again." : "It wasn't archived. Try again." });
    } finally {
      setArchiving(null);
    }
  };
  // The Undo line sits above the lessons: bring it into view when a row lower down was archived.
  const undoLine = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (archived) undoLine.current?.scrollIntoView({ block: "nearest" });
  }, [archived]);
  const busyArchive = (kind: Archived["kind"], id: string | number) => archiving === `${kind}:${id}`;
  const errorOf = (kind: Archived["kind"], id: string | number) =>
    archiveError?.id === `${kind}:${id}` ? (
      <span className="form-error" role="alert">
        {archiveError.text}
      </span>
    ) : null;

  const start = async (lesson: LessonListItem) => {
    setStarting(lesson.id);
    setError(null);
    try {
      onStarted(await api<SessionView>("/api/teacher/sessions", { body: { lesson_id: lesson.id } }));
    } catch (e) {
      setError({ id: lesson.id, text: e instanceof ApiError ? e.message : "The session didn't start. Try again." });
      setStarting(null);
      setReplace(null);
    }
  };

  return (
    <div className="ls-home">
      {open && (
        <section className="panel ls-open" aria-label="Open session">
          <Pill tone="live">
            <LiveDot /> Open
          </Pill>
          <span className="ls-open-title">{open.session.title}</span>
          <span className="muted">
            <span className="num">{open.room.joined}</span> joined
          </span>
          <Link to="/teach" className="btn btn-primary">
            Go to the session
          </Link>
        </section>
      )}

      {archived && (
        <p className="ls-undo" role="status" ref={undoLine}>
          <span>
            Archived {archived.title}
            {archived.kind === "lesson" && archived.sessions > 0 && ` and its ${archived.sessions === 1 ? "session" : `${archived.sessions} sessions`}`}.
          </span>
          <Button variant="ghost" busy={busyArchive(archived.kind, archived.id)} onClick={() => archive(archived, true)}>
            Undo
          </Button>
          {errorOf(archived.kind, archived.id)}
        </p>
      )}

      <div className="page-head">
        <h1>Lessons</h1>
        <Link to="/teach/lessons/new" className="btn btn-secondary">
          New lesson
        </Link>
      </div>

      <div className="panel ls-panel">
        {lessons.data ? (
          lessons.data.length === 0 ? (
            <div className="ls-panel-empty">
              <Empty>
                No lessons yet. <Link to="/teach/lessons/new">Write the first one</Link>
              </Empty>
            </div>
          ) : (
            <table className="table ls-table ls-lessons">
              <thead>
                <tr>
                  <th scope="col">Lesson</th>
                  {TYPES.map((t) => (
                    <th scope="col" className="num" key={t}>
                      {TYPE_LABEL[t]}
                    </th>
                  ))}
                  <th scope="col">
                    <span className="visually-hidden">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {lessons.data.map((l) => (
                  <tr key={l.id}>
                    <th scope="row">
                      <span className="ls-row-title">{l.title}</span>
                      {(l.builtin || l.topic) && <span className="row-sub">{l.builtin ? `${l.topic}, built in` : l.topic}</span>}
                      {error?.id === l.id && (
                        <span className="form-error" role="alert">
                          {error.text}
                        </span>
                      )}
                      {archived?.id !== l.id && errorOf("lesson", l.id)}
                    </th>
                    {TYPES.map((t) => (
                      <td className={`num ${l.counts[t] ? "" : "muted"}`} key={t}>
                        {l.counts[t]}
                        <span className="ls-unit"> {TYPE_LABEL[t].toLowerCase()}</span>
                      </td>
                    ))}
                    <td className="row-actions">
                      <Link to={`/teach/lessons/${encodeURIComponent(l.id)}`} className="btn btn-ghost">
                        {l.builtin ? "View" : "Edit"}
                      </Link>
                      <Link to={`/teach/lessons/new?from=${encodeURIComponent(l.id)}`} className="btn btn-ghost">
                        Duplicate
                      </Link>
                      {!l.builtin && (
                        <Button
                          variant="ghost"
                          busy={busyArchive("lesson", l.id)}
                          disabled={!!archiving}
                          onClick={() => archive({ kind: "lesson", id: l.id, title: l.title, sessions: l.sessions })}
                        >
                          Archive
                        </Button>
                      )}
                      <Button
                        className="ls-start"
                        variant={open ? "secondary" : "primary"}
                        busy={starting === l.id}
                        disabled={!!starting}
                        onClick={() => (open ? setReplace(l) : start(l))}
                      >
                        Start session
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )
        ) : lessons.error ? (
          <ErrorState message={lessons.error.message} onRetry={lessons.reload} />
        ) : (
          <Loading label="Loading the lessons" />
        )}
      </div>

      <section className="panel ls-panel ls-history" aria-labelledby="history-title">
        <div className="panel-head">
          <h2 id="history-title">Sessions</h2>
        </div>
        {history.data ? (
          history.data.length === 0 ? (
            <div className="ls-panel-empty">
              <Empty>No sessions yet.</Empty>
            </div>
          ) : (
            <table className="table ls-table ls-sessions">
              <thead>
                <tr>
                  <th scope="col">Session</th>
                  <th scope="col">Started</th>
                  <th scope="col" className="num">
                    Students
                  </th>
                  <th scope="col" className="num">
                    Length
                  </th>
                  <th scope="col">
                    <span className="visually-hidden">Summary</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {history.data.map((s) => {
                  const isOpen = open?.session.id === s.id;
                  return (
                    <tr key={s.id}>
                      <th scope="row">
                        <span className="ls-row-title">{s.title}</span>
                        {archived?.id !== String(s.id) && errorOf("session", s.id)}
                      </th>
                      <td className="nowrap">{dayTime(s.created_at)}</td>
                      <td className="num">
                        {s.participants}
                        <span className="ls-unit">{s.participants === 1 ? " student" : " students"}</span>
                      </td>
                      <td className="num">
                        {duration(s) ??
                          (isOpen ? (
                            <span className="ls-live">
                              <LiveDot /> Open
                            </span>
                          ) : (
                            "—"
                          ))}
                      </td>
                      <td className="row-actions">
                        {isOpen ? (
                          <Link to="/teach" className="btn btn-ghost">
                            Go to the session
                          </Link>
                        ) : (
                          <>
                            <Link to={`/teach/sessions/${s.id}`} className="btn btn-ghost">
                              Summary
                            </Link>
                            <Button
                              variant="ghost"
                              busy={busyArchive("session", s.id)}
                              disabled={!!archiving}
                              onClick={() => archive({ kind: "session", id: String(s.id), title: s.title, sessions: 0 })}
                            >
                              Archive
                            </Button>
                          </>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )
        ) : history.error ? (
          <ErrorState message={history.error.message} onRetry={history.reload} />
        ) : (
          <Loading label="Loading the sessions" />
        )}
      </section>

      <ArchivedLists
        lessons={archivedLessons.data ?? []}
        sessions={archivedSessions.data ?? []}
        busy={busyArchive}
        disabled={!!archiving}
        errorOf={errorOf}
        restore={(what) => archive(what, true)}
      />

      {open && replace && (
        <ConfirmDialog
          open
          title="Start a new session?"
          confirm="Start session"
          busy={starting === replace.id}
          onConfirm={() => start(replace)}
          onCancel={() => setReplace(null)}
        >
          {open.session.title} is still open. Starting {replace.title} closes it and logs everyone out of it.
        </ConfirmDialog>
      )}
    </div>
  );
}

/**
 * What was archived, folded away under the sessions: lessons (each with its sessions) and single sessions,
 * each with Restore. A session archived with its lesson comes back with the lesson, so it has none.
 */
function ArchivedLists({
  lessons,
  sessions,
  busy,
  disabled,
  errorOf,
  restore,
}: {
  lessons: LessonListItem[];
  sessions: PastSession[];
  busy: (kind: Archived["kind"], id: string | number) => boolean;
  disabled: boolean;
  errorOf: (kind: Archived["kind"], id: string | number) => React.ReactNode;
  restore: (what: Archived) => void;
}) {
  if (!lessons.length && !sessions.length) return null;
  return (
    <details className="ls-disclosure ls-archived">
      <summary>
        Archived
        <span className="muted num">
          {[lessons.length && `${lessons.length} ${lessons.length === 1 ? "lesson" : "lessons"}`, sessions.length && `${sessions.length} ${sessions.length === 1 ? "session" : "sessions"}`]
            .filter(Boolean)
            .join(", ")}
        </span>
      </summary>
      <div className="panel ls-panel">
        <table className="table ls-table ls-archived-table">
          <thead>
            <tr>
              <th scope="col">Title</th>
              <th scope="col">Started</th>
              <th scope="col" className="num">
                Students
              </th>
              <th scope="col">
                <span className="visually-hidden">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {lessons.map((l) => (
              <tr key={`l:${l.id}`}>
                <th scope="row">
                  <span className="ls-row-title">{l.title}</span>
                  <span className="row-sub">Lesson{l.sessions > 0 && `, with ${l.sessions === 1 ? "its session" : `its ${l.sessions} sessions`}`}</span>
                  {errorOf("lesson", l.id)}
                </th>
                <td />
                <td />
                <td className="row-actions">
                  <Button busy={busy("lesson", l.id)} disabled={disabled} onClick={() => restore({ kind: "lesson", id: l.id, title: l.title, sessions: l.sessions })}>
                    Restore
                  </Button>
                </td>
              </tr>
            ))}
            {sessions.map((s) => (
              <tr key={`s:${s.id}`}>
                <th scope="row">
                  <span className="ls-row-title">{s.title}</span>
                  <span className="row-sub">{s.with_lesson ? "Session, with its lesson" : "Session"}</span>
                  {errorOf("session", s.id)}
                </th>
                <td className="nowrap">{dayTime(s.created_at)}</td>
                <td className="num">{s.participants}</td>
                <td className="row-actions">
                  <Link to={`/teach/sessions/${s.id}`} className="btn btn-ghost">
                    Summary
                  </Link>
                  {!s.with_lesson && (
                    <Button busy={busy("session", s.id)} disabled={disabled} onClick={() => restore({ kind: "session", id: String(s.id), title: s.title, sessions: 0 })}>
                      Restore
                    </Button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
