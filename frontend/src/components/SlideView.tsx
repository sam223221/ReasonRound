import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { slideUrl } from "../lib/slides";
import { Button, Spinner } from "./ui";

/** Each deck's width over height, once a picture of it has loaded: the next view of it starts at the right shape. */
const aspects = new Map<string, number>();
const RETRY_MS = 5000;
/** A picture that takes longer than this to replace the last one gets a small spinner in its corner. */
const SLOW_MS = 600;

/**
 * Slide `n` of a deck (the first is 1), letterboxed in whatever box it is given: the largest picture of the
 * slide's own shape that fits, centred, never stretched. `children` are laid over the picture's exact box
 * (the drawings' slot), so a fraction of it is the same place on every screen.
 *
 * The box fills its parent by default; give `.slide-view` a width and an `aspect-ratio: var(--slide-aspect)`
 * (with a max-height) to size it from the slide instead. Going to another slide keeps the last picture up
 * until the next has loaded. A picture that fails says so and tries again by itself every 5 s; `quiet`
 * leaves out the Try again button (the projector has no controls).
 */
export function SlideView({
  deck,
  n,
  aspect,
  alt = `Slide ${n}`,
  quiet,
  className = "",
  children,
}: {
  deck: string;
  n: number;
  aspect?: number;
  alt?: string;
  quiet?: boolean;
  className?: string;
  children?: ReactNode;
}) {
  // Retries count per slide: another slide starts again from its plain address.
  const key = `${deck}/${n}`;
  const [retry, setRetry] = useState({ key, attempt: 0 });
  const attempt = retry.key === key ? retry.attempt : 0;
  const again = () => setRetry({ key, attempt: attempt + 1 });
  const src = slideUrl(deck, n) + (attempt ? `?try=${attempt}` : "");
  const [loaded, setLoaded] = useState<string | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  const [known, setKnown] = useState(() => aspect ?? aspects.get(deck) ?? null);
  const ratio = known ?? 16 / 9;

  const status = failed === src ? "failed" : loaded === src ? "loaded" : "loading";
  // The first picture of this view, or one after a failure: nothing to keep up meanwhile.
  const blank = status === "failed" || (status === "loading" && (loaded === null || failed !== null));

  useEffect(() => {
    if (status !== "loading" || blank) return setSlow(false);
    const timer = window.setTimeout(() => setSlow(true), SLOW_MS);
    return () => window.clearTimeout(timer);
  }, [status, blank, src]);

  useEffect(() => {
    if (status !== "failed") return;
    const timer = window.setTimeout(again, RETRY_MS);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `again` is new each render; `src` names the attempt it retries
  }, [status, src]);

  return (
    <div className={`slide-view ${className}`} style={{ "--slide-aspect": ratio } as CSSProperties} data-status={status}>
      <div className={`slide-frame ${blank ? "is-blank" : ""}`}>
        <img
          className="slide-img"
          src={src}
          alt={alt}
          draggable={false}
          onLoad={(e) => {
            const img = e.currentTarget;
            if (img.naturalWidth && img.naturalHeight) {
              const shape = img.naturalWidth / img.naturalHeight;
              aspects.set(deck, shape);
              setKnown(shape);
            }
            setLoaded(src);
            setFailed(null);
          }}
          onError={() => setFailed(src)}
        />
        {status === "loading" && blank && (
          <div className="slide-state" role="status">
            <Spinner /> Loading slide {n}…
          </div>
        )}
        {status === "loading" && slow && (
          <span className="slide-slow" role="status">
            <Spinner />
            <span className="visually-hidden">Loading slide {n}</span>
          </span>
        )}
        {status === "failed" && (
          <div className="slide-state slide-failed" role="alert">
            <p>Slide {n} didn't load.</p>
            {!quiet && <Button onClick={again}>Try again</Button>}
          </div>
        )}
        {children && known !== null && status !== "failed" && <div className="slide-over">{children}</div>}
      </div>
    </div>
  );
}

/** A deck's width over height once one of its pictures has loaded here, else the usual 16:9. */
export const slideAspect = (deck: string) => aspects.get(deck) ?? 16 / 9;

/** Fetches slide `n` ahead of time, so moving to it shows it at once. Nothing past the last slide. */
export function usePreloadSlide(deck: string | undefined, n: number, count: number) {
  const held = useRef<HTMLImageElement | null>(null);
  useEffect(() => {
    if (!deck || n < 1 || n > count) return;
    const img = new Image();
    img.src = slideUrl(deck, n);
    held.current = img;
  }, [deck, n, count]);
}
