import { useEffect, useState } from "react";
import { api, ApiError } from "../lib/api";
import type { Me } from "../lib/types";

/** "Share my activity": saves the moment it's flipped, and flips back if the save fails. */
export function ShareSwitch({ sharing, onChange }: { sharing: boolean; onChange: (me: Me) => void }) {
  const [on, setOn] = useState(sharing);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => setOn(sharing), [sharing]);

  const toggle = async () => {
    if (busy) return;
    const next = !on;
    setOn(next);
    setBusy(true);
    setError(null);
    try {
      onChange(await api<Me>("/api/me/sharing", { method: "PUT", body: { sharing: next } }));
    } catch (e) {
      setOn(!next);
      setError(e instanceof ApiError ? e.message : "That didn't save. Try again.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <button type="button" role="switch" aria-checked={on} className="switch" onClick={toggle} aria-busy={busy || undefined}>
        <span className="switch-track" aria-hidden>
          <span className="switch-knob" />
        </span>
        Share my activity
      </button>
      {error && (
        <span className="form-error" role="alert">
          {error}
        </span>
      )}
    </>
  );
}
