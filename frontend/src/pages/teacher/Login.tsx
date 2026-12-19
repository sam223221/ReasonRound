import { useRef, useState, type FormEvent } from "react";
import { Button, Mark, SduLogo } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { EntryBoard } from "../student/Join";

export function Login({ onLogin }: { onLogin: () => void }) {
  const [password, setPassword] = useState("");
  // Hidden by default: the lectern laptop is often mirrored on the projector.
  const [shown, setShown] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!password) {
      setError("Type the password.");
      field.current?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api("/api/teacher/login", { body: { password } });
      onLogin();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That didn't work. Try again.");
      setBusy(false);
      field.current?.focus();
    }
  };

  return (
    <div className="entry">
      <div className="entry-side">
        <header className="entry-head">
          <span className="wordmark">
            <Mark />
            AITA
          </span>
          <SduLogo />
        </header>
        <main className="entry-main">
          <h1 className="entry-title">Teacher</h1>
          <form className="entry-form entry-form-narrow" onSubmit={submit} noValidate>
            <div className="field">
              <label className="field-label" htmlFor="teacher-password">
                Password
              </label>
              <div className="entry-secret">
                <input
                  ref={field}
                  id="teacher-password"
                  className="input"
                  type={shown ? "text" : "password"}
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    setError(null);
                  }}
                  autoComplete="current-password"
                  autoCapitalize="off"
                  autoCorrect="off"
                  spellCheck={false}
                  enterKeyHint="go"
                  autoFocus
                  aria-invalid={error ? true : undefined}
                  aria-describedby={error ? "login-error" : undefined}
                />
                {/* Named by its text alone: an aria-label containing "password" would give the page two "Password" fields. */}
                <Button type="button" className="entry-reveal" aria-controls="teacher-password" onClick={() => setShown((s) => !s)}>
                  {shown ? "Hide" : "Show"}
                </Button>
              </div>
            </div>
            {error && (
              <p className="form-error" id="login-error" role="alert">
                {error}
              </p>
            )}
            <Button variant="primary" type="submit" busy={busy} className="entry-submit">
              Log in
            </Button>
          </form>
        </main>
      </div>
      <EntryBoard />
    </div>
  );
}
