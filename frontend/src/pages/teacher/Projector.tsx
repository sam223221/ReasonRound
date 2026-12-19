import { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type CSSProperties, type RefObject } from "react";
import { CodeBlock } from "../../components/CodeBlock";
import { LiveInk } from "../../components/InkLayer";
import { SlideView, usePreloadSlide } from "../../components/SlideView";
import { LiveDot, RichText, Spinner } from "../../components/ui";
import { codeVars, fromWire, MIN_PX, readSize, SIZE_KEY, type CodeSize } from "../../lib/codeSize";
import { slideSurface } from "../../lib/ink";
import { MIRROR_READY, MIRROR_VIEW, useLive, type Lead, type Live } from "../../lib/live";
import { splitAfter } from "../../lib/livecoding";
import { hostOf, useQr } from "../../lib/qr";
import { useLocation } from "../../lib/router";
import type { ClassPresentation, Drawings, ProjectorView } from "../../lib/types";
import { useApi } from "../../lib/useApi";

type Open = Extract<ProjectorView, { joined: number }>;
/** What the drawing modal tells its mirror: the projector's scroll and code size. */
type Mirrored = { scroll: number; size: number };

/**
 * The lecture-hall screen: all board, read from the back of the room. Polls every 1.5 s and
 * shows only counts and code, never a name. A failed poll keeps the last picture up. The teacher's live
 * drawing lies over the slide, and over the whole screen in live coding. In live coding it follows the
 * teacher's laptop: the code is scrolled and sized where the teacher has it, so nobody turns round to check.
 *
 * `?mirror=1` is the copy of it inside the teacher's drawing modal: no drawing (the modal draws its own), no
 * connection of its own, and it scrolls and sizes the code only as the modal says.
 */
export function Projector() {
  const { data, error } = useApi<ProjectorView>("/api/projector", 1500);
  const mirror = useLocation().query.get("mirror") === "1";
  const mirrored = useMirrored(mirror);
  // A new session has a new join code: the connection follows it there.
  const live = useLive("projector", mirror ? null : data?.session ? data.session.join_code : null);

  if (!data) {
    return (
      <main className="board-screen proj proj-quiet">
        {error ? (
          <p className="proj-note">{error.message}</p>
        ) : (
          <p className="proj-note" role="status">
            <Spinner /> Loading…
          </p>
        )}
        {!mirror && <FullScreen />}
      </main>
    );
  }
  if (!data.session) {
    return (
      <main className="board-screen proj proj-quiet">
        <p className="proj-note">No session is open.</p>
        {!mirror && <FullScreen />}
      </main>
    );
  }
  const view = data as Open;
  if (view.session.part === "presentation" && view.presentation) {
    return (
      <main className="board-screen proj proj-slide">
        <Slide presentation={view.presentation} live={mirror ? null : live} drawings={view.drawings} />
        <JoinStrip view={view} />
        {!mirror && <FullScreen />}
      </main>
    );
  }
  return (
    <main className={`board-screen proj ${mirror ? "proj-mirror" : ""}`} aria-live="polite">
      {view.session.part === "lobby" && <Lobby view={view} />}
      {view.session.part === "coding" && <Coding view={view} live={mirror ? null : live} mirrored={mirror ? mirrored : undefined} />}
      {view.session.part === "coding" && !mirror && (
        <div className="proj-ink">
          <LiveInk live={live} surface="coding" polled={view.drawings} />
        </div>
      )}
      {view.session.part === "tasks" && <Count title={view.session.title} n={view.tasks.done_all} of={view.tasks.joined} what="done" />}
      {view.session.part === "survey" && <Count title="Survey" n={view.survey.submitted} of={view.survey.joined} what="sent" />}
      {view.session.part !== "lobby" && <JoinStrip view={view} />}
      {!mirror && <FullScreen />}
    </main>
  );
}

/**
 * Top right: puts the projector window full screen, or takes it out (F does the same; so does Esc, the
 * browser's own way out). It shows while the mouse moves and fades after a moment, so the class sees only
 * the board. Not drawn where the browser can't go full screen.
 */
function FullScreen() {
  const [on, setOn] = useState(() => document.fullscreenElement !== null);
  const [awake, setAwake] = useState(true);
  useEffect(() => {
    const onChange = () => setOn(document.fullscreenElement !== null);
    let timer = window.setTimeout(() => setAwake(false), 2500);
    const wake = () => {
      setAwake(true);
      window.clearTimeout(timer);
      timer = window.setTimeout(() => setAwake(false), 2500);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() !== "f" || e.metaKey || e.ctrlKey || e.altKey || e.repeat) return;
      if ((e.target as HTMLElement | null)?.closest("input, textarea, [contenteditable]")) return;
      toggle();
    };
    document.addEventListener("fullscreenchange", onChange);
    window.addEventListener("pointermove", wake, { passive: true });
    window.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("fullscreenchange", onChange);
      window.removeEventListener("pointermove", wake);
      window.removeEventListener("keydown", onKey);
    };
  }, []);
  if (!document.fullscreenEnabled) return null;
  const label = on ? "Exit full screen" : "Full screen";
  return (
    <button type="button" className={`proj-fullscreen ${awake ? "is-awake" : ""}`} onClick={toggle} aria-label={label} title={`${label} (F)`}>
      <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden focusable="false">
        <path d={on ? "M7.5 3.5v4h-4M16.5 7.5h-4v-4M12.5 16.5v-4h4M3.5 12.5h4v4" : "M3.5 7.5v-4h4M12.5 3.5h4v4M16.5 12.5v4h-4M7.5 16.5h-4v-4"} />
      </svg>
    </button>
  );
}

function toggle() {
  if (document.fullscreenElement) void document.exitFullscreen();
  else void document.documentElement.requestFullscreen().catch(() => {});
}

/** The slide the teacher is on, the whole screen, letterboxed on the board, with its drawing. The next one is fetched ahead. */
function Slide({ presentation, live, drawings }: { presentation: ClassPresentation; live: Live | null; drawings: Drawings | null }) {
  const n = presentation.slide + 1;
  usePreloadSlide(presentation.deck, n + 1, presentation.count);
  return (
    <SlideView deck={presentation.deck} n={n} quiet>
      {live && <LiveInk live={live} surface={slideSurface(presentation.slide)} polled={drawings} />}
    </SlideView>
  );
}

/** In the mirror: the scroll and code size the drawing modal passes on from the projector (null until it has). */
function useMirrored(mirror: boolean) {
  const [mirrored, setMirrored] = useState<Mirrored | null>(null);
  useEffect(() => {
    if (!mirror) return;
    const onMessage = (e: MessageEvent) => {
      if (e.origin !== location.origin || e.source !== window.parent || e.data?.type !== MIRROR_VIEW) return;
      const { scroll, size } = e.data as Mirrored;
      if (Number.isFinite(scroll) && Number.isFinite(size) && size > 0) setMirrored({ scroll, size });
    };
    window.addEventListener("message", onMessage);
    window.parent.postMessage({ type: MIRROR_READY }, location.origin);
    return () => window.removeEventListener("message", onMessage);
  }, [mirror]);
  return mirrored;
}

/**
 * Tells the teacher's screen what live coding looks like here: the screen's size, how far the code is
 * scrolled, its size, and the size of the code area (the teacher's copy takes its shape). Sent once a scroll
 * has settled; a new scroll or size takes the drawing off (the lines moved under it).
 */
function useReportView(live: Live | null, area: RefObject<HTMLDivElement | null>, px: number) {
  useEffect(() => {
    const el = area.current;
    if (!live || !el || !px) return;
    let timer = 0;
    const report = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        const size = Math.round(px * 100) / 100;
        const [w, h] = [Math.round(window.innerWidth), Math.round(window.innerHeight)];
        live.report({ w, h, scroll: Math.round(el.scrollTop), size, cw: el.clientWidth, ch: el.clientHeight });
      }, 150);
    };
    report();
    // The area changes size with the window, and with a question, an answer or output above or below it.
    const observer = new ResizeObserver(report);
    observer.observe(el);
    el.addEventListener("scroll", report, { passive: true });
    return () => {
      window.clearTimeout(timer);
      observer.disconnect();
      el.removeEventListener("scroll", report);
    };
  }, [live, area, px]);
}

const noChange = () => () => {};
const noLead = () => null;

/** The teacher's lead, when there is a connection to hear it on. Re-renders only when the lead changes. */
function useLead(live: Live | null): Lead | null {
  return useSyncExternalStore(live ? live.subscribe : noChange, live ? () => live.lead : noLead);
}

/**
 * SDU's logo large at the top (light on the board), then the way in, as the student's join screen draws it:
 * the address, then the code in six slots of board; the QR code beside.
 */
function Lobby({ view }: { view: Open }) {
  const qr = useQr(view.session.join_url, "--board", "--chalk");
  const code = view.session.join_code.split("");
  return (
    <div className="proj-lobby">
      <img className="proj-sdu" src="/brand/sdu-logo.svg" alt="SDU" width={91} height={24} />
      <div className="proj-lobby-main">
        <div className="proj-join">
          <p className="proj-title">{view.session.title}</p>
          <p className="proj-host">{hostOf(view.session.join_url)}</p>
          <p className="proj-code">
            <span className="visually-hidden">Join code {code.join(" ")}</span>
            <span className="proj-slots" aria-hidden>
              {code.map((c, i) => (
                <span key={i} className="proj-slot">
                  {c}
                </span>
              ))}
            </span>
          </p>
          <p className="proj-joined">
            <span className="num">{view.joined}</span> joined
          </p>
        </div>
        {qr && <img className="proj-qr" src={qr} alt={`QR code for ${view.session.join_url}`} />}
      </div>
    </div>
  );
}

/**
 * Outside the lobby, along the foot of every screen: SDU's logo, and the way in for anyone who comes late,
 * the address and the join code.
 */
function JoinStrip({ view }: { view: Open }) {
  const code = view.session.join_code;
  return (
    <footer className="proj-strip">
      <img className="proj-strip-sdu" src="/brand/sdu-logo.svg" alt="SDU" width={91} height={24} />
      <p className="proj-strip-join">
        <span className="proj-strip-host">{hostOf(view.session.join_url)}</span>
        <span className="visually-hidden">Join code {code.split("").join(" ")}</span>
        <span className="proj-strip-code" aria-hidden>
          {code}
        </span>
      </p>
    </footer>
  );
}

/** The teacher's code, large. While asking, the gap (the line the class writes) is marked in chalk yellow. */
function Coding({ view, live, mirrored }: { view: Open; live: Live | null; mirrored?: Mirrored | null }) {
  const mirror = mirrored !== undefined;
  const { code, ask, spotlight, answers, output } = view.coding;
  const shown = useMemo(() => {
    if (!ask?.open) return { code, heat: undefined, gap: null };
    const { before, indent, after } = splitAfter(code, ask.after_line);
    const lines = (before + indent + "// ___" + after).split("\n");
    return { code: lines.join("\n"), heat: lines.map((_, i) => (i === ask.after_line ? 0.45 : 0)), gap: ask.after_line + 1 };
  }, [code, ask]);

  // The teacher's laptop leads: once it has, the code goes where the teacher has it, at the size picked there.
  const lead = useLead(live);
  const following = !mirror && lead !== null;
  const wireSize = lead?.size ?? null;
  const leadSize = useMemo(() => (wireSize === null ? null : fromWire(wireSize)), [wireSize]);

  // Before the teacher's laptop has led: keep the line the class is answering in view, otherwise the top.
  const area = useRef<HTMLDivElement>(null);
  const focusLine = ask?.open ? ask.after_line + 1 : null;
  useEffect(() => {
    const el = area.current;
    if (!el || mirror || following) return;
    const line = focusLine ? el.querySelector<HTMLElement>(`[data-line="${focusLine}"]`) : null;
    if (line) el.scrollTop = Math.max(0, line.offsetTop - el.clientHeight / 3);
    else if (!focusLine) el.scrollTop = 0;
  }, [focusLine, shown.code, mirror, following]);

  const zoom = useCodeSize(area, shown.code, mirror ? { px: mirrored?.size ?? null } : undefined, leadSize);
  useReportView(live, area, zoom.px);
  // The mirror stands still where the projector is.
  useLayoutEffect(() => {
    if (mirrored && area.current) area.current.scrollTop = mirrored.scroll;
  }, [mirrored, zoom.px, shown.code]);
  // Following: `row` lines down and `left` em across, measured on this board's own lines.
  useLayoutEffect(() => {
    const el = area.current;
    const pre = el?.querySelector("pre");
    const line = el?.querySelector<HTMLElement>(".code-line");
    if (!following || !lead || !el || !pre || !line || !zoom.px) return;
    el.scrollTop = lead.row * line.getBoundingClientRect().height;
    pre.scrollLeft = lead.left * zoom.px;
  }, [following, lead, zoom.px, shown.code]);

  return (
    <div className={`proj-coding ${zoom.zoomed ? "proj-zoomed" : ""} ${following ? "proj-following" : ""}`}>
      {ask && (
        <header className="proj-ask">
          <p className="proj-prompt">
            {ask.open && <LiveDot />}
            <span>{ask.prompt ? <RichText text={ask.prompt} /> : "Write the next line"}</span>
          </p>
          <p className="proj-answers">
            {!ask.open && <span className="proj-closed">Closed</span>}
            <span className="num">{answers}</span>
            {answers === 1 ? "answer" : "answers"}
          </p>
        </header>
      )}
      {spotlight && (
        <section className="proj-spot" aria-label="From the class">
          <p className="proj-spot-label">From the class</p>
          <CodeBlock code={spotlight} className="inline proj-codeblock" />
        </section>
      )}
      <div className="proj-code-area" ref={area} style={zoom.style}>
        <CodeBlock
          code={shown.code}
          heat={shown.heat}
          gutter={shown.gap ? (n) => (n === shown.gap ? <span className="proj-gap-no">{n}</span> : n) : undefined}
          className="proj-codeblock"
        />
      </div>
      {output && (output.compile_error || output.stdout?.trim()) && (
        <pre className={`proj-output ${output.compile_error ? "proj-output-error" : ""}`}>{output.compile_error ?? output.stdout}</pre>
      )}
    </div>
  );
}

/* ---- code size: picked on the teacher's laptop, measured here --------------------------------- */

/**
 * The code area's font size. Only the main code scales (its line heights and gutter follow, being in em);
 * the question and the class's answer keep the projector's size, and the output a fixed smaller one. Fit measures the real board:
 * it tries sizes on the area itself and keeps the largest with no overflow either way, and measures again
 * when the area resizes (window, question, output) or the code changes. At 8 px a program that still
 * doesn't fit scrolls.
 *
 * The size is the teacher's lead's (`led`); before the teacher has led, the choice kept in this browser.
 * The mirror is given the projector's measured size (`mirror.px`) and only reads whether it is zoomed.
 */
function useCodeSize(area: RefObject<HTMLDivElement | null>, code: string, mirror: { px: number | null } | undefined, led: CodeSize | null) {
  const [saved, setSaved] = useState<CodeSize>(readSize);
  // The teacher's choice, as the teacher's page keeps it in this browser (the mirror lives there too).
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === SIZE_KEY || e.key === null) setSaved(readSize());
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);
  const chosen = led ?? saved;
  const fixedPx = mirror?.px ?? null;
  const size = useMemo<CodeSize>(() => (fixedPx ? { mode: "px", px: fixedPx } : chosen), [fixedPx, chosen]);
  const [fitPx, setFitPx] = useState<number | null>(null);
  const [shownPx, setShownPx] = useState<number | null>(null);
  const [resized, setResized] = useState(0);

  useEffect(() => {
    const el = area.current;
    if (!el) return;
    let frame = 0;
    const bump = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => setResized((n) => n + 1));
    };
    const observer = new ResizeObserver(bump);
    observer.observe(el);
    document.fonts?.ready.then(bump); // the code font's widths decide the fit
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
    };
  }, [area]);

  useLayoutEffect(() => {
    const el = area.current;
    const pre = el?.querySelector("pre");
    if (!el || !pre) return;
    if (size.mode === "fit") {
      const apply = (px: number) => Object.entries(codeVars(px)).forEach(([k, v]) => el.style.setProperty(k, v));
      const fits = (px: number) => {
        apply(px);
        return el.scrollHeight <= el.clientHeight && pre.scrollWidth <= pre.clientWidth;
      };
      Object.keys(codeVars(MIN_PX)).forEach((k) => el.style.removeProperty(k));
      const largest = parseFloat(getComputedStyle(pre).fontSize);
      let px = largest;
      if (!fits(largest)) {
        // Halving search to half a pixel; at the floor it scrolls.
        let lo = MIN_PX;
        let hi = largest;
        while (hi - lo > 0.5) {
          const mid = (lo + hi) / 2;
          if (fits(mid)) lo = mid;
          else hi = mid;
        }
        px = Math.floor(lo * 2) / 2;
      }
      apply(px);
      setFitPx(px);
    }
    setShownPx(parseFloat(getComputedStyle(pre).fontSize));
  }, [area, size, code, resized]);

  const vars = size.mode === "px" ? codeVars(size.px) : size.mode === "fit" && fitPx ? codeVars(fitPx) : undefined;
  return { zoomed: chosen.mode !== "default", px: shownPx ?? 0, style: vars as CSSProperties | undefined };
}

function Count({ title, n, of, what }: { title: string; n: number; of: number; what: string }) {
  return (
    <div className="proj-count">
      <p className="proj-title">{title}</p>
      <p className="proj-big">
        <span className="num">{n}</span>
        <span className="proj-of"> of {of}</span> <span className="proj-what">{what}</span>
      </p>
      <div className="proj-meter" aria-hidden>
        <span style={{ width: `${of ? Math.min(1, n / of) * 100 : 0}%` }} />
      </div>
    </div>
  );
}
