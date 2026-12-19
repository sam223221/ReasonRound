import { useLayoutEffect, type RefObject } from "react";

/**
 * Keeps the CSS variable `name` on `on` (default: the root) equal to the element's height in px,
 * so things stuck below it (`position: sticky`) sit right under it even when it wraps.
 */
export function useHeightVar(ref: RefObject<HTMLElement | null>, name: string, on?: RefObject<HTMLElement | null>) {
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const target = () => on?.current ?? document.documentElement;
    const set = () => target().style.setProperty(name, `${el.getBoundingClientRect().height}px`);
    set();
    const observer = new ResizeObserver(set);
    observer.observe(el);
    return () => {
      observer.disconnect();
      target().style.removeProperty(name);
    };
  }, [ref, name, on]);
}
