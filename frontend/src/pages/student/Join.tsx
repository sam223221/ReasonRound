import { useRef, useState, type FormEvent } from "react";
import { CodeBlock } from "../../components/CodeBlock";
import { Button, Mark, SduLogo } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import type { Me } from "../../lib/types";

const LENGTH = 6;

/** The built-in lesson's Square, as the class meets it in live coding. Line 20 is the one they write. */
const SQUARE = `interface IShape
{
    string Name { get; }
    double Area();
}

class Square : IShape
{
    private double side;

    public Square(double side)
    {
        this.side = side;
    }

    public string Name => "Square";

    public double Area()
    {
        return side * side;
    }
}`;

/**
 * The other half of an entry screen: a picture of the product, not decoration. The board the projector
 * shows, with the line the class writes in marked in chalk yellow. Hidden from screen readers; on a
 * phone it gives way to the form.
 */
export function EntryBoard() {
  return (
    <aside className="entry-board" aria-hidden>
      <CodeBlock code={SQUARE} className="entry-board-code" />
    </aside>
  );
}

/** Upper-cased letters and digits only, so " ab c-d2 3" becomes "ABCD23". */
function clean(text: string) {
  return text
    .toUpperCase()
    .replace(/[^A-Z0-9]/g, "")
    .slice(0, LENGTH);
}

/**
 * The student's way in: the code from the projector (or the QR code's ?code=), one button,
 * and the consent line, which is the only explanatory sentence a student ever reads.
 * The code is written on a strip of board, like the code on the projector; the slot the next
 * character goes in is marked in chalk yellow, the colour of the line the class writes in.
 */
export function Join({ initialCode, notice, onJoined }: { initialCode: string; notice: string | null; onJoined: (me: Me) => void }) {
  const [code, setCode] = useState(() => clean(initialCode));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (code.length < LENGTH) {
      setError("The code has 6 characters.");
      input.current?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onJoined(await api<Me>("/api/join", { body: { code } }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "That didn't work. Try again.");
      setBusy(false);
      input.current?.focus();
    }
  };

  return (
    <div className="entry entry-student">
      <div className="entry-side">
        <header className="entry-head">
          <span className="wordmark">
            <Mark />
            AITA
          </span>
          <SduLogo />
        </header>
        <main className="entry-main">
          {notice && (
            <p className="entry-notice" role="status">
              {notice}
            </p>
          )}
          <h1 className="entry-title">Join the lecture</h1>
          <form className="entry-form" onSubmit={submit} noValidate>
            <div className="field">
              <label className="field-label" htmlFor="join-code">
                Code
              </label>
              <div className="entry-slots" data-invalid={error ? true : undefined}>
                {Array.from({ length: LENGTH }, (_, i) => (
                  <span key={i} className={i === code.length ? "entry-slot entry-slot-next" : "entry-slot"} aria-hidden>
                    {code[i] ?? ""}
                  </span>
                ))}
                <input
                  ref={input}
                  id="join-code"
                  value={code}
                  onChange={(e) => {
                    setCode(clean(e.target.value));
                    setError(null);
                  }}
                  autoFocus={!initialCode}
                  autoComplete="off"
                  autoCapitalize="characters"
                  autoCorrect="off"
                  spellCheck={false}
                  enterKeyHint="go"
                  aria-invalid={error ? true : undefined}
                  aria-describedby={error ? "join-error" : undefined}
                />
              </div>
            </div>
            {error && (
              <p className="form-error" id="join-error" role="alert">
                {error}
              </p>
            )}
            <Button variant="primary" type="submit" busy={busy} autoFocus={!!initialCode} className="entry-submit">
              Join
            </Button>
          </form>
          <p className="entry-consent">
            AITA records how you work on the tasks (not who you are) so the teacher can see where the class gets stuck. You can turn this off at the top of
            the screen at any time.
          </p>
        </main>
      </div>
      <EntryBoard />
    </div>
  );
}
