import { useEffect, useRef, type ReactNode } from "react";

type Item<T extends string> = { id: T; label: string; count?: number; problem?: boolean };

export const tabId = (prefix: string, id: string) => `${prefix}-tab-${id}`;
export const panelId = (prefix: string) => `${prefix}-panel`;

/**
 * A row of tabs over one panel (WAI-ARIA tabs, automatic activation): one tab stop, arrows, Home and
 * End move and select. The count and the "to fix" mark are visible; the tab's name is its label, and
 * the mark is announced as its description.
 */
export function Tabs<T extends string>({ prefix, label, items, value, onChange }: { prefix: string; label: string; items: Item<T>[]; value: T; onChange: (id: T) => void }) {
  const list = useRef<HTMLDivElement>(null);
  // On a narrow screen the row scrolls: keep the open tab in it (also when an error opens another tab).
  useEffect(() => {
    const row = list.current;
    const tab = row?.querySelector<HTMLElement>('[aria-selected="true"]');
    if (!row || !tab) return;
    if (tab.offsetLeft < row.scrollLeft) row.scrollLeft = tab.offsetLeft;
    else if (tab.offsetLeft + tab.offsetWidth > row.scrollLeft + row.clientWidth) row.scrollLeft = tab.offsetLeft + tab.offsetWidth - row.clientWidth;
  }, [value]);
  return (
    <div className="tabs" role="tablist" aria-label={label} ref={list}>
      {items.map((item, index) => (
        <button
          key={item.id}
          type="button"
          role="tab"
          id={tabId(prefix, item.id)}
          aria-label={item.label}
          aria-selected={value === item.id}
          aria-controls={value === item.id ? panelId(prefix) : undefined}
          aria-describedby={item.problem ? `${tabId(prefix, item.id)}-fix` : undefined}
          tabIndex={value === item.id ? 0 : -1}
          onClick={() => onChange(item.id)}
          onKeyDown={(event) => {
            const next =
              event.key === "Home" ? 0
              : event.key === "End" ? items.length - 1
              : event.key === "ArrowRight" ? (index + 1) % items.length
              : event.key === "ArrowLeft" ? (index + items.length - 1) % items.length
              : null;
            if (next === null) return;
            event.preventDefault();
            onChange(items[next].id);
            document.getElementById(tabId(prefix, items[next].id))?.focus();
          }}
        >
          {item.label}
          {item.count !== undefined && <span className="tab-count num">{item.count}</span>}
          {item.problem && (
            <span className="tab-fix" id={`${tabId(prefix, item.id)}-fix`}>
              <span aria-hidden>!</span>
              <span className="visually-hidden">Needs fixing</span>
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

export function TabPanel({ prefix, value, children, className = "" }: { prefix: string; value: string; children: ReactNode; className?: string }) {
  return (
    <div role="tabpanel" id={panelId(prefix)} aria-labelledby={tabId(prefix, value)} tabIndex={-1} className={className}>
      {children}
    </div>
  );
}
