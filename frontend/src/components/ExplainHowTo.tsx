import { useEffect, useId, useRef } from "react";

/** An eye, drawn in the button's own colour. */
function EyeIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden focusable="false">
      <path
        d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinejoin="round"
      />
      <circle cx="12" cy="12" r="3" fill="currentColor" />
    </svg>
  );
}

/**
 * The eye beside "Explain": opens a small card that plays what Explain does (select code, press Explain,
 * read the answer) three times, then rests on the answer. Nothing opens by itself; the student asks for it.
 */
export function ExplainHowTo({ open, onToggle, onClose }: { open: boolean; onToggle: () => void; onClose: () => void }) {
  const wrap = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const id = useId();

  useEffect(() => {
    if (!open) return;
    const outside = (e: PointerEvent) => {
      if (!wrap.current?.contains(e.target as Node)) onClose();
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      onClose();
      button.current?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [open, onClose]);

  return (
    <div className="explain-howto" ref={wrap}>
      <button
        ref={button}
        type="button"
        className="explain-eye"
        aria-label="What Explain does"
        title="What Explain does"
        aria-expanded={open}
        aria-controls={id}
        // Keep the student's selection and the editor's focus: a mousedown here would otherwise clear them.
        onMouseDown={(e) => e.preventDefault()}
        onClick={onToggle}
      >
        <EyeIcon />
      </button>
      {open && (
        <div className="explain-howto-card" id={id}>
          <div className="explain-demo" aria-hidden>
            <pre className="explain-demo-code">
              <span>
                <b className="k">string</b> input = Console.ReadLine();
              </span>
              <span>
                <b className="k">int</b> age ={" "}
                <span className="explain-demo-sel">
                  int.Parse(input)
                  <span className="explain-demo-chip">Explain</span>
                  <svg className="explain-demo-cursor" width="14" height="20" viewBox="0 0 14 20">
                    <path d="M1 1v15l4-4 3 7 3-1.4-3-6.6h5.5Z" />
                  </svg>
                </span>
                ;
              </span>
              <span>
                <b className="k">if</b> (age &gt;= <i className="n">18</i>)
              </span>
              <span>{"    "}Console.WriteLine(<i className="s">"Adult"</i>);</span>
              <span>
                <b className="k">else</b>
              </span>
              <span>{"    "}Console.WriteLine(<i className="s">"Not yet"</i>);</span>
            </pre>
            <div className="explain-demo-answer">
              <span className="explain-demo-levels">
                <span className="on">Simple</span>
                <span>Medium</span>
                <span>Technical</span>
              </span>
              <span>
                <code>int.Parse</code> turns text like "18" into a whole number you can calculate with.
              </span>
            </div>
          </div>
          <p className="explain-howto-lead">Highlight code you don't understand and press Explain. Pick how simple the answer is.</p>
          <p className="explain-howto-note">Your teacher sees which code the class asks about, not who asked.</p>
        </div>
      )}
    </div>
  );
}
