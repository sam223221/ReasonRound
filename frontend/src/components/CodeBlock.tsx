import { useMemo, type ReactNode } from "react";
import { highlightLines } from "../lib/highlight";

/**
 * Read-only C# with one element per line. `data-line` lets the tracker attribute
 * pointer dwell to a line; `heat` (0–1 per line) shades lines for the teacher.
 */
export function CodeBlock({
  code,
  region,
  heat,
  gutter,
  trail,
  className = "",
}: {
  code: string;
  region?: string;
  heat?: number[];
  gutter?: (line: number) => ReactNode;
  trail?: (line: number) => ReactNode;
  className?: string;
}) {
  const lines = useMemo(() => highlightLines(code), [code]);
  return (
    <pre className={`code-block ${className}`} data-region={region}>
      {lines.map((parts, i) => (
        <div
          key={i}
          className="code-line"
          data-line={i + 1}
          style={heat ? { background: `rgb(var(--heat) / ${(heat[i] ?? 0) * 0.55})` } : undefined}
        >
          <span className="code-gutter" aria-hidden>
            {gutter ? gutter(i + 1) : i + 1}
          </span>
          <code>{parts.length ? parts : " "}</code>
          {trail && <span className="code-trail">{trail(i + 1)}</span>}
        </div>
      ))}
    </pre>
  );
}
