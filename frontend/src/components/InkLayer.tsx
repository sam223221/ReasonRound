import { useLayoutEffect, useRef, useState } from "react";
import { dashArray, dotRadius, itemPath, POINTER_COLOR, strokeWidth, type InkItem, type Surface } from "../lib/ink";
import { useInk, type InkPointer, type Live } from "../lib/live";
import type { Drawings } from "../lib/types";

/**
 * The drawing over a surface: its shapes, the one being drawn, and the pointer's red dot. It fills its parent
 * (a slide's picture box, or the projector's screen) and draws in that box's pixels, so a shape and its line
 * width are the same fraction of the surface on every screen. It never takes a click.
 */
export function InkLayer({
  items,
  drafts = [],
  pointer,
  faded,
  eraser,
  className = "",
}: {
  items: InkItem[];
  drafts?: (InkItem | null)[];
  pointer?: InkPointer | null;
  /** A shape the eraser is over: shown faint, as it will be gone. */
  faded?: string | null;
  /** Where the eraser is, as a ring of its reach (in pixels). */
  eraser?: (InkPointer & { r: number }) | null;
  className?: string;
}) {
  const ref = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const svg = ref.current;
    if (!svg) return;
    const measure = (w: number, h: number) => setSize((s) => (s.w === w && s.h === h ? s : { w, h }));
    const box = svg.getBoundingClientRect();
    measure(box.width, box.height);
    const observer = new ResizeObserver(([entry]) => measure(entry.contentRect.width, entry.contentRect.height));
    observer.observe(svg);
    return () => observer.disconnect();
  }, []);

  const { w, h } = size;
  const stroke = strokeWidth(w);
  const shape = (item: InkItem, className: string) => (
    <path
      key={`${className}:${item.id}`}
      className={className}
      d={itemPath(item, w, h)}
      stroke={item.color}
      strokeWidth={stroke}
      strokeDasharray={dashArray(item.tool, stroke)}
      opacity={faded === item.id ? 0.3 : undefined}
    />
  );
  return (
    <svg ref={ref} className={`ink ${className}`} viewBox={w && h ? `0 0 ${w} ${h}` : undefined} aria-hidden focusable="false">
      {w > 0 && (
        <>
          {items.map((item) => shape(item, "ink-item"))}
          {drafts.map((item) => item && shape(item, "ink-draft"))}
          {pointer && (
            <circle
              className="ink-pointer"
              r={dotRadius(w)}
              fill={POINTER_COLOR}
              style={{ transform: `translate(${(pointer.x * w).toFixed(1)}px, ${(pointer.y * h).toFixed(1)}px)` }}
            />
          )}
          {eraser && (
            <g className="ink-eraser" style={{ transform: `translate(${eraser.x * w}px, ${eraser.y * h}px)` }}>
              <circle r={eraser.r} />
              <circle r={eraser.r} />
            </g>
          )}
        </>
      )}
    </svg>
  );
}

/** The drawing on `surface` as this page's live connection has it (or the polls, while it is down). */
export function LiveInk({ live, surface, polled, className }: { live: Live; surface: Surface; polled: Drawings | null; className?: string }) {
  const { items, draft, pointer } = useInk(live, surface, polled);
  return <InkLayer items={items} drafts={[draft]} pointer={pointer} className={className} />;
}
