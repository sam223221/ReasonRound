import { useEffect, useState, type AnchorHTMLAttributes, type MouseEvent } from "react";

const EVENT = "league:navigate";

/** Asked before the address changes. It gets `go`, which makes the change, and decides whether and when to call it. */
type Blocker = (go: () => void) => void;
let blocker: Blocker | null = null;
let lastHref = location.href;

/** Lets a screen with unsaved work hold back in-app navigation (links, `navigate`, browser back) until the user decides. Pass null to release. */
export function setNavigationBlocker(fn: Blocker | null) {
  blocker = fn;
}

function commit(to: string, replace: boolean) {
  if (replace) history.replaceState(null, "", to);
  else history.pushState(null, "", to);
  lastHref = location.href;
  window.dispatchEvent(new Event(EVENT));
  window.scrollTo(0, 0);
}

/** `force` skips the blocker, for the screen's own moves after it saved or deleted its work. */
export function navigate(to: string, replace = false, force = false) {
  if (blocker && !force) return blocker(() => commit(to, replace));
  commit(to, replace);
}

// Browser back/forward has already changed the address when this runs: put the old one back, then ask.
// This listener is registered before any component's, so the components see the restored address.
window.addEventListener("popstate", () => {
  if (!blocker) {
    lastHref = location.href;
    return;
  }
  const target = location.href;
  history.pushState(null, "", lastHref);
  blocker(() => commit(target, false));
});

export function useLocation() {
  const read = () => ({ path: location.pathname, query: new URLSearchParams(location.search) });
  const [loc, setLoc] = useState(read);
  useEffect(() => {
    const update = () => setLoc(read());
    window.addEventListener("popstate", update);
    window.addEventListener(EVENT, update);
    return () => {
      window.removeEventListener("popstate", update);
      window.removeEventListener(EVENT, update);
    };
  }, []);
  return loc;
}

/** Matches "/teach/exercises/:id" style patterns. */
export function match(pattern: string, path: string): Record<string, string> | null {
  const p = pattern.split("/").filter(Boolean);
  const s = path.split("/").filter(Boolean);
  if (p.length !== s.length) return null;
  const params: Record<string, string> = {};
  for (let i = 0; i < p.length; i++) {
    if (p[i].startsWith(":")) params[p[i].slice(1)] = decodeURIComponent(s[i]);
    else if (p[i] !== s[i]) return null;
  }
  return params;
}

export function Link({ to, onClick, ...rest }: AnchorHTMLAttributes<HTMLAnchorElement> & { to: string }) {
  const handle = (e: MouseEvent<HTMLAnchorElement>) => {
    onClick?.(e);
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || rest.target) return;
    e.preventDefault();
    navigate(to);
  };
  return <a href={to} onClick={handle} {...rest} />;
}
