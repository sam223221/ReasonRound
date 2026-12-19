import { LiveInk } from "../../components/InkLayer";
import { SlideView, usePreloadSlide } from "../../components/SlideView";
import { slideSurface } from "../../lib/ink";
import type { Live } from "../../lib/live";
import type { ClassPresentation, Drawings } from "../../lib/types";

/**
 * The slide the teacher is on, as large as the screen allows, with what the teacher draws on it and their
 * pointer. Students follow; there is nothing to press and no notes.
 */
export function Presentation({ presentation, live, drawings }: { presentation: ClassPresentation | null; live: Live; drawings: Drawings | null }) {
  usePreloadSlide(presentation?.deck, (presentation?.slide ?? 0) + 2, presentation?.count ?? 0);
  if (!presentation) {
    return (
      <section className="lobby">
        <h1>Presentation</h1>
      </section>
    );
  }
  const n = presentation.slide + 1;
  return (
    <section className="st-slide">
      <h1 className="visually-hidden">Presentation</h1>
      <SlideView deck={presentation.deck} n={n}>
        <LiveInk live={live} surface={slideSurface(presentation.slide)} polled={drawings} />
      </SlideView>
      <p className="st-slide-count">
        Slide <span className="num">{n}</span> of <span className="num">{presentation.count}</span>
      </p>
    </section>
  );
}
