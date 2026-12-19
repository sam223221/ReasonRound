import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";
import { TopBar } from "../../components/TopBar";
import { Button, ConfirmDialog, Empty, ErrorState, LiveDot, Loading, Mark, SduLogo } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { PART_LABEL } from "../../lib/format";
import { Link, match, navigate } from "../../lib/router";
import type { Part, SessionView } from "../../lib/types";
import { usePoll } from "../../lib/useApi";
import { LessonEditorPage } from "./LessonEditor";
import { openProjectorWindow } from "./LiveDrawing";
import { Lessons } from "./Lessons";
import { Session, type SessionProps } from "./Session";
import { Summary } from "./Summary";

type Current = SessionView | { session: null };

// The spec: the teacher's view and the projector follow the room every 1.5 s.
const POLL_MS = 1500;
const PARTS: Part[] = ["lobby", "presentation", "coding", "tasks", "survey"];
/** The parts this session can be in: Presentation only when its lesson came with slides. */
const partsOf = (view: SessionView) => PARTS.filter((p) => p !== "presentation" || view.presentation);

const message = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

/**
 * The open session (or none), polled: the next poll starts 1.5 s after the last one answered, so a
 * slow server is never asked twice at once. A change the teacher makes replaces the view at once;
 * a response is applied when its request started after the teacher's last change (so an older
 * picture never replaces the change) and after the last response applied (so answers can't go
 * back in time).
 */
function useCurrent() {
  const [data, setData] = useState<Current | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const changes = useRef(0);
  const started = useRef(0);
  const applied = useRef(0);

  const load = useCallback(async () => {
    const mine = ++started.current;
    const since = changes.current;
    const fresh = () => since === changes.current && mine > applied.current;
    try {
      const result = await api<Current>("/api/teacher/sessions/current");
      if (fresh()) {
        applied.current = mine;
        setData(result);
        setError(null);
      }
    } catch (e) {
      if (fresh()) setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
    }
  }, []);

  const set = useCallback((next: Current) => {
    changes.current++;
    setData(next);
    setError(null);
  }, []);

  /** Applies `fn` to the open session; ignored when none is open. */
  const update = useCallback((fn: (v: SessionView) => SessionView) => {
    changes.current++;
    setData((d) => (d && d.session ? fn(d as SessionView) : d));
  }, []);

  usePoll(load, POLL_MS, [load]);

  return { data, error, reload: load, set, update };
}

/** Opens the projector as its own window, to drag onto the lecture hall's screen. */
function openProjector(e: MouseEvent<HTMLAnchorElement>) {
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey) return;
  e.preventDefault();
  openProjectorWindow();
}

/** Everything under /teach once logged in: the top bar, the lessons and the open session. */
export function TeacherApp({ path, onLogout }: { path: string; onLogout: () => void }) {
  const current = useCurrent();
  const view = current.data?.session ? (current.data as SessionView) : null;
  const [partBusy, setPartBusy] = useState<Part | null>(null);
  const [partError, setPartError] = useState<string | null>(null);
  const [confirmClose, setConfirmClose] = useState(false);
  const [closing, setClosing] = useState(false);
  const [closeError, setCloseError] = useState<string | null>(null);
  const leaving = useRef<(() => Promise<boolean>) | null>(null);
  // The part the room was kept from moving to because the code didn't save: pressed again, it moves anyway.
  // Forgotten, with its message, once the code saves or the room moves, so a later failure is refused again.
  const unsaved = useRef<Part | null>(null);
  const forgetUnsaved = useCallback(() => {
    if (unsaved.current === null) return;
    unsaved.current = null;
    setPartError(null);
  }, []);
  const roomPart = view?.session.part;
  useEffect(forgetUnsaved, [roomPart, forgetUnsaved]);

  const setPart = async (part: Part) => {
    if (!view || part === view.session.part) return;
    setPartBusy(part);
    setPartError(null);
    try {
      // The part on screen saves first, so coming back finds what was typed. If that fails the room stays, with
      // the code still in the editor; pressing the same part again moves it anyway, so a teacher is never trapped.
      const saved = (await leaving.current?.()) ?? true;
      if (!saved && unsaved.current !== part) {
        unsaved.current = part;
        setPartError("Your code isn't saved, so the room didn't move. Press again to move without saving it.");
        return;
      }
      unsaved.current = null;
      current.set(await api<SessionView>(`/api/teacher/sessions/${view.session.id}/part`, { body: { part } }));
    } catch (e) {
      setPartError(message(e, "The room didn't move. Try again."));
    } finally {
      setPartBusy(null);
    }
  };

  const close = async () => {
    if (!view) return;
    const id = view.session.id;
    setClosing(true);
    setCloseError(null);
    try {
      await api(`/api/teacher/sessions/${id}/close`, { method: "POST" });
      current.set({ session: null });
      setConfirmClose(false);
      navigate(`/teach/sessions/${id}`);
    } catch (e) {
      setCloseError(message(e, "The session is still open. Try again."));
    } finally {
      setClosing(false);
    }
  };

  const onLessons = path === "/teach/lessons" || path.startsWith("/teach/lessons/");
  const atHome = path === "/teach" || path === "/teach/";
  const inSession = atHome && !!view;

  return (
    <div className={`app app-teacher ${inSession ? "app-wide" : ""}`}>
      <TopBar
        end={
          <>
            <a className="btn btn-ghost" href="/projector" target="aita-projector" onClick={openProjector}>
              Projector<span className="visually-hidden"> (opens a new window)</span>
            </a>
            {view ? (
              <Button variant="ghost" onClick={() => setConfirmClose(true)}>
                Close session
              </Button>
            ) : (
              <Button variant="ghost" onClick={onLogout}>
                Log out
              </Button>
            )}
          </>
        }
      >
        <Link to="/teach" className="wordmark">
          <Mark />
          AITA
        </Link>
        <SduLogo />
        <nav className="topbar-nav" aria-label="Teacher">
          <Link to="/teach/lessons" aria-current={onLessons || (atHome && !view && current.data) ? "page" : undefined}>
            Lessons
          </Link>
        </nav>
        {view && (
          <div className="session-id">
            <Link to="/teach" className="session-title" aria-current={inSession ? "page" : undefined}>
              <LiveDot />
              <span>{view.session.title}</span>
            </Link>
            <span className="join-chip" aria-label={`Join code ${view.session.join_code.split("").join(" ")}`}>
              {view.session.join_code}
            </span>
          </div>
        )}
        {inSession && view && (
          <div className="part-switch segmented" role="radiogroup" aria-label="Part of the session" aria-busy={partBusy ? true : undefined}>
            {partsOf(view).map((p) => (
              <button
                key={p}
                type="button"
                role="radio"
                aria-checked={view.session.part === p}
                className={view.session.part === p ? "on" : ""}
                disabled={!!partBusy}
                onClick={() => setPart(p)}
              >
                {partBusy === p && <span className="spinner" aria-hidden />}
                {PART_LABEL[p]}
              </button>
            ))}
          </div>
        )}
        {partError && (
          <p className="form-error" role="alert">
            {partError}
          </p>
        )}
        {current.error && current.data && (
          <p className="form-error" role="status">
            Not up to date: {current.error.message}
          </p>
        )}
      </TopBar>

      <main className="page">
        <Route path={path} current={current} view={view} setPart={setPart} partBusy={partBusy} leaving={leaving} codeSaved={forgetUnsaved} />
      </main>

      {view && (
        <ConfirmDialog
          open={confirmClose}
          title="Close the session?"
          confirm="Close session"
          busy={closing}
          error={closeError}
          onConfirm={close}
          onCancel={() => {
            setConfirmClose(false);
            setCloseError(null);
          }}
        >
          Everyone in {view.session.title} is logged out and the code {view.session.join_code} stops working. The answers stay for the
          summary.
        </ConfirmDialog>
      )}
    </div>
  );
}

function Route({
  path,
  current,
  view,
  setPart,
  partBusy,
  leaving,
  codeSaved,
}: {
  path: string;
  current: ReturnType<typeof useCurrent>;
  view: SessionView | null;
  setPart: (p: Part) => Promise<void>;
  partBusy: Part | null;
  leaving: SessionProps["leaving"];
  codeSaved: SessionProps["codeSaved"];
}) {
  const started = (v: SessionView) => {
    current.set(v);
    navigate("/teach");
  };

  if (path === "/teach" || path === "/teach/" || path === "/teach/lessons") {
    if (!current.data) return current.error ? <ErrorState message={current.error.message} onRetry={current.reload} /> : <Loading />;
    if (view && path !== "/teach/lessons")
      return (
        <Session
          view={view}
          set={current.set}
          update={current.update}
          reload={current.reload}
          setPart={setPart}
          partBusy={partBusy}
          leaving={leaving}
          codeSaved={codeSaved}
        />
      );
    return <Lessons open={view} onStarted={started} />;
  }
  const lesson = match("/teach/lessons/:id", path);
  if (lesson) return <LessonEditorPage id={lesson.id} />;
  const summary = match("/teach/sessions/:id", path);
  if (summary) return <Summary id={summary.id} />;
  return (
    <>
      <div className="page-head">
        <h1>Not found</h1>
      </div>
      <Empty>
        That page doesn't exist. <Link to="/teach">Go to the lessons</Link>
      </Empty>
    </>
  );
}
