import { useRef, type ReactNode } from "react";
import { useHeightVar } from "../lib/useHeightVar";

/**
 * The one bar at the top of every app screen: the student's lesson, name and sharing switch,
 * or the teacher's wordmark, navigation and log out. No sidebar anywhere. Its contents line up
 * with the page column below (`--page-width`).
 */
export function TopBar({ children, end }: { children: ReactNode; end?: ReactNode }) {
  const ref = useRef<HTMLElement>(null);
  useHeightVar(ref, "--topbar-offset");
  return (
    <header className="topbar" ref={ref}>
      <div className="topbar-inner">
        <div className="topbar-start">{children}</div>
        {end && <div className="topbar-end">{end}</div>}
      </div>
    </header>
  );
}
