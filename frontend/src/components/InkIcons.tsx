import type { InkTool } from "../lib/ink";

/* One outline set for the drawing tools: 20 px, a 1.75 px stroke in currentColor, round ends and joins. */
const PATHS: Record<InkTool, React.ReactNode> = {
  // The laser dot the class sees, with the ring of the spot around it.
  pointer: (
    <>
      <circle cx="10" cy="10" r="2.25" fill="currentColor" stroke="none" />
      <circle cx="10" cy="10" r="6.5" />
    </>
  ),
  rect: <rect x="3.25" y="4.75" width="13.5" height="10.5" rx="1.5" />,
  ellipse: <circle cx="10" cy="10" r="6.75" />,
  arrow: <path d="M4.5 15.5 15.5 4.5M8.5 4.5h7v7" />,
  line: <path d="M4.5 15.5 15.5 4.5" />,
  dashed: <path d="M4.5 15.5l2-2M9 11l2-2M13.5 6.5l2-2" />,
  pen: <path d="M13.5 3.5l3 3L7 16H4v-3zM11.5 5.5l3 3" />,
  eraser: <path d="M8 16.5 3.5 12a1.4 1.4 0 0 1 0-2L10 3.5a1.4 1.4 0 0 1 2 0l4.5 4.5a1.4 1.4 0 0 1 0 2L10 16.5zM6.5 7l6.5 6.5M10 16.5h6.5" />,
};

export function InkIcon({ tool }: { tool: InkTool }) {
  return (
    <svg
      className="ink-icon"
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
      focusable="false"
    >
      {PATHS[tool]}
    </svg>
  );
}
