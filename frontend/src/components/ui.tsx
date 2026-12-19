import { useEffect, useId, useRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import type { Tile } from "../lib/types";

type Variant = "primary" | "secondary" | "ghost" | "signal";

/** `busy` always disables the button (no double submits), whatever `disabled` the caller passes. */
export function Button({
  variant = "secondary",
  busy,
  disabled,
  children,
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean }) {
  return (
    <button {...rest} className={`btn btn-${variant} ${className}`} aria-busy={busy || undefined} disabled={busy || disabled}>
      {busy && <Spinner />}
      {children}
    </button>
  );
}

export function Spinner() {
  return <span className="spinner" aria-hidden />;
}

/** AITA's mark: a square of board with two lines of code and, under them, the one chalk line the class writes in. */
export function Mark({ size = 20 }: { size?: number }) {
  return (
    <svg className="mark" width={size} height={size} viewBox="0 0 20 20" aria-hidden focusable="false">
      <rect className="mark-board" width="20" height="20" rx="4" />
      <rect className="mark-code" x="4" y="4.5" width="10" height="2" rx="1" />
      <rect className="mark-code" x="4" y="8.5" width="6.5" height="2" rx="1" />
      <rect className="mark-gap" x="4" y="13" width="12" height="2.5" rx="1" />
    </svg>
  );
}

/** SDU's unmodified logo (public/brand), beside AITA: a bachelor project at the University of Southern Denmark. */
export function SduLogo() {
  return <img className="sdu-logo" src="/brand/sdu-logo.svg" alt="SDU" width={61} height={16} />;
}

export function LiveDot() {
  return <span className="live-dot" aria-hidden />;
}

const STATUS_LABEL: Record<Tile["status"], string> = {
  working: "Working",
  stuck: "Stuck",
  done: "Done",
  needs_you: "Needs you",
  idle: "Idle",
};

/** A tile's status. Only "Needs you" uses the signal colour. */
export function StatusPill({ status }: { status: Tile["status"] }) {
  return <span className={`pill pill-${status}`}>{STATUS_LABEL[status]}</span>;
}

export function Pill({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "live" | "success" | "failed" }) {
  return <span className={`pill pill-${tone}`}>{children}</span>;
}

export function Loading({ label = "Loading" }: { label?: string }) {
  return (
    <div className="state" role="status">
      <Spinner /> {label}…
    </div>
  );
}

export function ErrorState({ message, onRetry, retryLabel = "Try again" }: { message: string; onRetry?: () => void; retryLabel?: string }) {
  return (
    <div className="state state-error" role="alert">
      <p>{message}</p>
      {onRetry && (
        <Button variant="secondary" onClick={onRetry}>
          {retryLabel}
        </Button>
      )}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}

export function Segmented<T extends string | number>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: ReactNode }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div className="segmented" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <button
          key={String(o.value)}
          role="radio"
          aria-checked={o.value === value}
          className={o.value === value ? "on" : ""}
          onClick={() => onChange(o.value)}
          type="button"
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** A small whole number nudged with − and + (named by a visible label elsewhere, via `labelledBy`). */
export function Stepper({
  value,
  min,
  max,
  onChange,
  labelledBy,
  unit,
}: {
  value: number;
  min: number;
  max: number;
  onChange: (n: number) => void;
  labelledBy: string;
  /** For the buttons' names: "Fewer lines", "More lines". */
  unit: string;
}) {
  return (
    <div className="stepper" role="group" aria-labelledby={labelledBy}>
      <button type="button" onClick={() => onChange(value - 1)} disabled={value <= min} aria-label={`Fewer ${unit}`}>
        −
      </button>
      <output className="stepper-value num" aria-live="polite">
        {value}
      </output>
      <button type="button" onClick={() => onChange(value + 1)} disabled={value >= max} aria-label={`More ${unit}`}>
        +
      </button>
    </div>
  );
}

/** Text with `backtick` spans rendered as inline code. */
export function RichText({ text }: { text: string }) {
  return (
    <>
      {text.split(/(`[^`]+`)/).map((part, i) => (part.startsWith("`") && part.endsWith("`") ? <code key={i}>{part.slice(1, -1)}</code> : part))}
    </>
  );
}

export function Metric({ label, value, sub, tone }: { label: string; value: ReactNode; sub?: ReactNode; tone?: "signal" }) {
  return (
    <div className={`metric ${tone === "signal" ? "metric-signal" : ""}`}>
      <span className="metric-label">{label}</span>
      <span className="metric-value">{value}</span>
      {sub && <span className="metric-sub">{sub}</span>}
    </div>
  );
}

/**
 * A modal question before something that can't be undone. The native dialog traps focus and
 * closes on Escape; Cancel has the focus, so Enter alone never confirms.
 */
export function ConfirmDialog({
  open,
  title,
  children,
  confirm,
  cancel = "Cancel",
  busy,
  error,
  onConfirm,
  onCancel,
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  confirm: string;
  /** The label of the button that keeps things as they are. */
  cancel?: string;
  busy?: boolean;
  error?: string | null;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      // showModal() focuses the first button (the confirm); move it to Cancel so Enter alone never confirms.
      dialog.querySelector<HTMLButtonElement>("[data-cancel]")?.focus();
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return (
    <dialog
      ref={ref}
      className="dialog"
      aria-labelledby={`${id}-title`}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) onCancel();
      }}
    >
      {open && (
        <>
          <h2 id={`${id}-title`}>{title}</h2>
          <p className="dialog-body">{children}</p>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <div className="actions">
            <Button variant="primary" onClick={onConfirm} busy={busy}>
              {confirm}
            </Button>
            <Button onClick={onCancel} disabled={busy} data-cancel>
              {cancel}
            </Button>
          </div>
        </>
      )}
    </dialog>
  );
}
