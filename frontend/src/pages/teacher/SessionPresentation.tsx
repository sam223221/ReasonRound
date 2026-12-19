import { useEffect, useRef, useState, type CSSProperties } from "react";
import { LiveInk } from "../../components/InkLayer";
import { slideAspect, SlideView, usePreloadSlide } from "../../components/SlideView";
import { Button, Empty } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { slideSurface } from "../../lib/ink";
import { pressable, typing } from "../../lib/keys";
import type { Live } from "../../lib/live";
import type { Drawings, TeacherPresentation } from "../../lib/types";
import { LiveDrawing, useDrawKey } from "./LiveDrawing";
import type { DrawableProps, SessionProps } from "./Session";

const NOTES_KEY = "aita.presenter.notes";
const NEXT_KEYS = new Set(["ArrowRight", "ArrowDown", "PageDown", " "]);
const BACK_KEYS = new Set(["ArrowLeft", "ArrowUp", "PageUp"]);

/**
 * The presenter's screen on the teacher's laptop: the slide the room sees, large, with its drawing, Back / Next
 * and "Slide 12 of 30" under it; beside it, what comes next and the slide's speaker notes (only the teacher sees
 * them). Primary: Next. Secondary: Back, Live drawing (D). Tertiary: Hide notes (for a lectern laptop mirrored
 * to the projector).
 */
export function SessionPresentation({ view, update, live }: DrawableProps) {
  if (!view.presentation) return <Empty>This lesson has no slides.</Empty>;
  return <Presenter id={view.session.id} presentation={view.presentation} update={update} live={live} drawings={view.drawings} />;
}

function Presenter({
  id,
  presentation,
  update,
  live,
  drawings,
}: {
  id: number;
  presentation: TeacherPresentation;
  update: SessionProps["update"];
  live: Live;
  drawings: Drawings | null;
}) {
  const { deck, count, notes } = presentation;
  const { shown, step, error } = useSlide(id, presentation.slide, count, update);
  const [notesHidden, setNotesHidden] = useNotesHidden();
  const [drawing, setDrawing] = useState(false);
  usePresenterKeys(step);
  useDrawKey(() => setDrawing(true));
  // The Next preview already loads the next slide; the one after it is fetched early, so the preview moves on at once.
  usePreloadSlide(deck, shown + 3, count);

  const next = shown + 1 < count ? shown + 1 : null;
  const note = (notes[shown] ?? "").trim();
  const deckHasNotes = notes.some((n) => n.trim());

  return (
    // The deck's shape, for the end-of-slides box in the preview's place.
    <div className="pres" style={{ "--slide-aspect": slideAspect(deck) } as CSSProperties}>
      <h1 className="visually-hidden">Presentation</h1>
      <section className="pres-stage" aria-label="On the projector">
        <SlideView deck={deck} n={shown + 1} className="pres-current">
          <LiveInk live={live} surface={slideSurface(shown)} polled={drawings} />
        </SlideView>
        <div className="pres-bar">
          <p className="pres-count" aria-live="polite">
            Slide <span className="num">{shown + 1}</span> of <span className="num">{count}</span>
          </p>
          {deckHasNotes && (
            <button type="button" role="switch" aria-checked={notesHidden} className="switch" onClick={() => setNotesHidden(!notesHidden)}>
              <span className="switch-track" aria-hidden>
                <span className="switch-knob" />
              </span>
              Hide notes
            </button>
          )}
          <Button className="pres-draw" onClick={() => setDrawing(true)} aria-keyshortcuts="D" aria-haspopup="dialog">
            Live drawing
          </Button>
          <div className="pres-nav">
            <Button onClick={() => step(-1)} disabled={shown === 0} aria-keyshortcuts="ArrowLeft PageUp">
              Back
            </Button>
            <Button variant="primary" onClick={() => step(1)} disabled={next === null} aria-keyshortcuts="ArrowRight PageDown Space">
              Next
            </Button>
          </div>
        </div>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
      </section>

      <aside className="pres-side" aria-label="Coming up">
        <section className="pres-next" aria-labelledby="pres-next-title">
          <h2 id="pres-next-title" className="pres-label">
            Next
          </h2>
          {next !== null ? (
            <SlideView deck={deck} n={next + 1} className="pres-preview" />
          ) : (
            <div className="pres-end">
              <p>End of the slides</p>
            </div>
          )}
        </section>
        {note && !notesHidden && (
          <section className="pres-notes" aria-labelledby="pres-notes-title">
            <h2 id="pres-notes-title" className="pres-label">
              Notes
            </h2>
            <p className="pres-notes-text">{note}</p>
          </section>
        )}
      </aside>

      <LiveDrawing
        open={drawing}
        onClose={() => setDrawing(false)}
        live={live}
        polled={drawings}
        target={{ kind: "slide", deck, index: shown, count }}
      />
    </div>
  );
}

/**
 * The slide on screen, changed at once (optimistic) and saved behind it. Presses that come faster than the
 * server answers are folded into one: only the latest target is sent, one request at a time, so slides
 * can't arrive out of order. A failed save goes back to the server's slide and says why.
 */
function useSlide(id: number, confirmed: number, count: number, update: SessionProps["update"]) {
  const [target, setTarget] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const want = useRef<number | null>(null);
  const sending = useRef(false);
  const shown = Math.min(target ?? confirmed, count - 1);
  const shownRef = useRef(shown);
  shownRef.current = shown;

  const send = async () => {
    sending.current = true;
    try {
      for (;;) {
        const index = want.current!;
        const { slide } = await api<{ slide: number }>(`/api/teacher/sessions/${id}/slide`, { body: { index } });
        if (want.current === index) {
          want.current = null;
          update((v) => (v.presentation ? { ...v, presentation: { ...v.presentation, slide } } : v));
          setTarget(null);
          return;
        }
      }
    } catch (e) {
      want.current = null;
      setTarget(null);
      setError(e instanceof ApiError ? e.message : "The slide didn't change. Try again.");
    } finally {
      sending.current = false;
    }
  };

  /** One slide on (1) or back (-1). Nothing happens past either end: no wrap, no error. */
  const step = (delta: number) => {
    const from = want.current ?? shownRef.current;
    const to = Math.max(0, Math.min(count - 1, from + delta));
    if (to === from) return;
    want.current = to;
    setTarget(to);
    setError(null);
    if (!sending.current) void send();
  };

  return { shown, step, error };
}

/** "Hide notes", kept in this browser: a lectern laptop that mirrors the projector keeps it on. */
function useNotesHidden() {
  const [hidden, setHidden] = useState(() => {
    try {
      return localStorage.getItem(NOTES_KEY) === "hidden";
    } catch {
      return false;
    }
  });
  const set = (next: boolean) => {
    setHidden(next);
    try {
      localStorage.setItem(NOTES_KEY, next ? "hidden" : "shown");
    } catch {
      // Not kept past this page, but still applied.
    }
  };
  return [hidden, set] as const;
}

/**
 * A dialog has the keys ("Close the session?" must not move the slides behind it), unless it opts in with
 * `data-slide-keys`, as the live drawing does: it is drawn over the slides and follows them.
 */
const NOT_OURS = "dialog:not([data-slide-keys])";
const inDialog = (el: Element) => !!el.closest(NOT_OURS) || !!document.querySelector(`${NOT_OURS}[open]`);

/**
 * Clickers and the keyboard: → ↓ PageDown Space next; ← ↑ PageUp back. On the window, so they work wherever
 * the focus is; never while typing, and never in or behind a dialog that hasn't opted in (see `inDialog`).
 */
function usePresenterKeys(step: (delta: number) => void) {
  const latest = useRef(step);
  latest.current = step;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
      const delta = NEXT_KEYS.has(e.key) ? 1 : BACK_KEYS.has(e.key) ? -1 : 0;
      if (!delta) return;
      const el = e.target instanceof Element ? e.target : document.body;
      if (typing(el) || inDialog(el) || (e.key === " " && pressable(el))) return;
      e.preventDefault();
      latest.current(delta);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}
