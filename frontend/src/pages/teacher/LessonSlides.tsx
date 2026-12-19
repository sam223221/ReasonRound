import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Button, Spinner } from "../../components/ui";
import { ApiError } from "../../lib/api";
import { MAX_SLIDE_BYTES, slideUrl, TOO_LARGE, uploadSlides, type UploadJob } from "../../lib/slides";
import type { Deck } from "../../lib/types";

/* The lesson editor's Presentation tab: the lesson's slides as pictures, and the upload that makes them. */

type Stage = { stage: "uploading"; percent: number } | { stage: "converting"; since: number };
/** What went wrong, in the server's words. `file` is kept when sending it again may work (no connection, a server error). */
type Failure = { text: string; file: File | null };

/**
 * One upload at a time, owned by the editor so it carries on while the teacher looks at another tab.
 * `onDone` gets the new deck; leaving the editor cancels an upload that hasn't finished.
 */
export function useSlideUpload(onDone: (deck: Deck) => void) {
  const [stage, setStage] = useState<Stage | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);
  const job = useRef<UploadJob | null>(null);
  const latest = useRef(onDone);
  useEffect(() => {
    latest.current = onDone;
  });
  useEffect(() => () => job.current?.abort(), []);

  const start = useCallback((file: File) => {
    setFailure(null);
    if (file.size > MAX_SLIDE_BYTES) {
      setFailure({ text: TOO_LARGE, file: null });
      return;
    }
    setStage({ stage: "uploading", percent: 0 });
    const mine = uploadSlides(file, {
      onProgress: (percent) => setStage((s) => (s?.stage === "uploading" && s.percent !== percent ? { stage: "uploading", percent } : s)),
      onSent: () => setStage((s) => (s ? { stage: "converting", since: Date.now() } : s)),
    });
    job.current = mine;
    mine.done.then(
      (deck) => {
        if (job.current !== mine) return;
        job.current = null;
        setStage(null);
        latest.current({ deck: deck.deck, name: deck.name, count: deck.count });
      },
      (e: unknown) => {
        if (job.current !== mine || (e instanceof DOMException && e.name === "AbortError")) return;
        job.current = null;
        setStage(null);
        const api = e instanceof ApiError ? e : null;
        const transient = !api || api.status === 0 || api.status >= 500;
        setFailure({ text: api?.message ?? "We couldn't upload the slides. Try again.", file: transient ? file : null });
      },
    );
  }, []);

  const cancel = useCallback(() => {
    const running = job.current;
    job.current = null;
    running?.abort();
    setStage(null);
  }, []);

  /** Forgets the last failure: the teacher has moved on (removed the slides, or put them back). */
  const dismiss = useCallback(() => setFailure(null), []);

  return { stage, failure, start, cancel, dismiss };
}

export type SlideUpload = ReturnType<typeof useSlideUpload>;

/** Seconds since `since`, counting up while it is on screen. */
function Elapsed({ since }: { since: number }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return <span className="num">{Math.max(0, Math.floor((now - since) / 1000))}</span>;
}

/** A slide's picture at thumbnail size, letterboxed in a 16:9 frame; its number under it. */
function Thumb({ deck, n }: { deck: string; n: number }) {
  const [failed, setFailed] = useState(false);
  return (
    <li className="ls-thumb">
      <span className="ls-thumb-frame">
        {failed ? (
          <span className="ls-thumb-missing">
            Didn't load<span className="visually-hidden"> (slide {n})</span>
          </span>
        ) : (
          <img src={slideUrl(deck, n)} alt={`Slide ${n}`} loading="lazy" decoding="async" onError={() => setFailed(true)} />
        )}
      </span>
      <span className="ls-thumb-n num" aria-hidden>
        {n}
      </span>
    </li>
  );
}

export function SlidesPanel({
  deck,
  readOnly,
  upload,
  error,
  onRemove,
  onRestore,
}: {
  deck: Deck | null;
  readOnly: boolean;
  upload: SlideUpload;
  /** What Save or Check said about the slides ("Upload the slides again."). */
  error?: string;
  onRemove: () => void;
  /** Puts back the slides just removed; absent when there are none to put back. */
  onRestore?: () => void;
}) {
  const id = useId();
  const field = useRef<HTMLDivElement>(null);
  const busy = upload.stage !== null;
  const canPick = !readOnly && !busy;
  const errorIds = [error && `${id}-error`, upload.failure && `${id}-failure`].filter(Boolean).join(" ") || undefined;

  // Starting or ending an upload, Remove and Bring them back each take away the control that had the focus:
  // hand it to the one that took its place (Cancel, Replace, Bring them back or Upload).
  const shown = `${busy}:${deck?.deck ?? ""}`;
  const lastShown = useRef(shown);
  useEffect(() => {
    if (lastShown.current === shown) return;
    lastShown.current = shown;
    if (document.activeElement && document.activeElement !== document.body) return;
    field.current?.querySelector<HTMLElement>(".ls-upload button, .ls-slot-actions button, .ls-file")?.focus({ preventScroll: true });
  }, [shown]);

  /** The file input, hidden; its label is the button the teacher sees, and shows its focus. */
  const picker = (label: string): ReactNode => (
    <>
      <input
        id={`${id}-file`}
        className="ls-file visually-hidden"
        type="file"
        accept=".pdf,.pptx"
        aria-invalid={error || upload.failure ? true : undefined}
        aria-describedby={errorIds}
        onChange={(e) => {
          const file = e.target.files?.[0];
          // Cleared at once, so picking the same file again (after fixing it) is a change too.
          e.target.value = "";
          if (file) upload.start(file);
        }}
      />
      <label htmlFor={`${id}-file`} className="btn btn-secondary ls-file-button">
        {label}
      </label>
    </>
  );

  const progress = upload.stage && (
    <div className="ls-upload">
      <p>
        <Spinner />
        <span>{upload.stage.stage === "uploading" ? "Uploading…" : "Converting…"}</span>
        {upload.stage.stage === "uploading" ? (
          <span>
            <span className="num">{upload.stage.percent}</span>%
          </span>
        ) : (
          <span>
            <Elapsed since={upload.stage.since} /> s
          </span>
        )}
      </p>
      <Button variant="ghost" onClick={upload.cancel}>
        Cancel
      </Button>
    </div>
  );

  const failure = upload.failure && (
    <div className="ls-upload-failed">
      <p className="form-error" id={`${id}-failure`} role="alert">
        {upload.failure.text}
      </p>
      {upload.failure.file && !busy && (
        <Button variant="ghost" onClick={() => upload.failure?.file && upload.start(upload.failure.file)}>
          Try again
        </Button>
      )}
    </div>
  );

  const problems = (
    <>
      {error && (
        <p className="form-error" id={`${id}-error`}>
          {error}
        </p>
      )}
      {failure}
    </>
  );

  // One region that is always there, so each step is announced: a region mounted with its text often isn't.
  const announced = upload.stage ? (upload.stage.stage === "uploading" ? "Uploading…" : "Converting…") : deck ? `${deck.name}, ${deck.count === 1 ? "1 slide" : `${deck.count} slides`}` : "";

  return (
    <div className="field ls-slides" ref={field} data-invalid={error || upload.failure ? "true" : undefined}>
      <p className="visually-hidden" role="status">
        {announced}
      </p>
      {canPick ? (
        <label className="field-label" htmlFor={`${id}-file`}>
          Slides
        </label>
      ) : (
        <span className="field-label">Slides</span>
      )}
      {deck ? (
        <div className="ls-deck">
          <div className="ls-deck-head">
            <div className="ls-deck-id">
              <span className="ls-deck-name" id={`${id}-name`}>
                {deck.name}
              </span>
              <span className="muted">
                <span className="num">{deck.count}</span> {deck.count === 1 ? "slide" : "slides"}
              </span>
            </div>
            {!readOnly && (
              <div className="ls-deck-actions">
                {progress ?? (
                  <>
                    {picker("Replace")}
                    <Button variant="ghost" onClick={onRemove}>
                      Remove
                    </Button>
                  </>
                )}
              </div>
            )}
          </div>
          {problems}
          <ol className="ls-thumbs" aria-labelledby={`${id}-name`}>
            {Array.from({ length: deck.count }, (_, i) => (
              <Thumb key={`${deck.deck}-${i}`} deck={deck.deck} n={i + 1} />
            ))}
          </ol>
        </div>
      ) : (
        <>
          <div className="empty ls-slot">
            {progress ?? (
              <>
                <p>No slides.</p>
                {canPick && (
                  <div className="ls-slot-actions">
                    {onRestore && <Button onClick={onRestore}>Bring them back</Button>}
                    {picker("Upload PDF or PowerPoint")}
                  </div>
                )}
              </>
            )}
          </div>
          {problems}
        </>
      )}
    </div>
  );
}
