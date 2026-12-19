import type { EditorView } from "@codemirror/view";
import { useMemo, useRef, useState, type ReactNode } from "react";
import { CodeBlock } from "../../components/CodeBlock";
import { ExplainPopover } from "../../components/ExplainPopover";
import { GapEditor } from "../../components/lazy";
import { Button, LiveDot, Pill, RichText } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { sameAnswer as same, splitAfter } from "../../lib/livecoding";
import { useTracker } from "../../lib/tracker";
import type { CodingStudentView } from "../../lib/types";

/** Live coding: the teacher's code read-only; while the teacher asks, one line of it is the student's. */
/** The heading of an ask the teacher sent without a question. */
const NO_QUESTION = "Write the next line";

export function LiveCoding({
  coding,
  sharing,
  onCoding,
}: {
  coding: CodingStudentView | null;
  sharing: boolean;
  onCoding: (c: CodingStudentView) => void;
}) {
  const tracker = useTracker("coding", sharing);
  if (!coding) {
    return (
      <section className="lobby">
        <h1>Live coding</h1>
      </section>
    );
  }
  const ask = coding.ask;
  const output = <Output output={coding.output} />;
  // The same two panes as a task: the question, Send and the output on the left, the teacher's code on the right.
  return (
    <div className="st-coding st-split">
      {ask?.open ? (
        <Ask key={ask.no} coding={coding} tracker={tracker} onCoding={onCoding} output={output} />
      ) : (
        <>
          <header className="st-head">
            <div className="st-title-row">
              <h1 className="st-title">{ask?.prompt ? <RichText text={ask.prompt} /> : "Live coding"}</h1>
              {ask && <Pill>Closed</Pill>}
            </div>
          </header>
          <div className="st-board">
            <ExplainPopover context="coding" howTo>
              <CodeBlock code={coding.code} region="code" />
            </ExplainPopover>
          </div>
          <div className="st-work">
            {ask && <FromTheClass coding={coding} />}
            {output}
          </div>
        </>
      )}
    </div>
  );
}

function Ask({
  coding,
  tracker,
  onCoding,
  output,
}: {
  coding: CodingStudentView;
  tracker: ReturnType<typeof useTracker>;
  onCoding: (c: CodingStudentView) => void;
  output: ReactNode;
}) {
  const ask = coding.ask!;
  const { before, indent, after } = useMemo(() => splitAfter(coding.code, ask.after_line), [coding.code, ask.after_line]);
  const line = useRef(coding.mine ?? "");
  const [current, setCurrent] = useState(coding.mine ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const editor = useRef<EditorView | null>(null);

  const send = async () => {
    if (busy) return;
    if (!line.current.trim()) {
      setError("Write your line first.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onCoding(await api<CodingStudentView>("/api/coding/answer", { body: { code: line.current, ask_no: ask.no } }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "That didn't send. Try again.");
    } finally {
      setBusy(false);
    }
  };

  // Per ask (this component is keyed by the ask number): what the server holds for this ask, against what is typed now.
  const sent = coding.mine !== null && same(coding.mine, current);
  const changed = coding.mine !== null && !sent;
  const lines = current.trim() ? current.split("\n").length : 0;

  return (
    <>
      <header className="st-head">
        <div className="st-title-row">
          {/* The question is optional: without one, the gap in the code is the question. */}
          <h1 className="st-title">{ask.prompt ? <RichText text={ask.prompt} /> : NO_QUESTION}</h1>
          <Pill tone="live">
            <LiveDot /> Live
          </Pill>
        </div>
      </header>
      <div className="st-board">
        <ExplainPopover context="coding" editor={editor} howTo>
          <GapEditor
            before={before}
            indent={indent}
            after={after}
            initial={coding.mine ?? ""}
            onChange={(l) => {
              line.current = l;
              setCurrent(l);
              setError(null);
            }}
            onSubmit={send}
            tracker={tracker}
            label="The teacher's code with your line"
            autoFocus
            viewRef={editor}
            maxLines={ask.max_lines}
          />
        </ExplainPopover>
      </div>
      <div className="st-work">
        <div className="actions">
          <Button variant="primary" onClick={send} busy={busy}>
            Send
          </Button>
          {sent && !busy && (
            <span className="st-status" role="status">
              Sent
            </span>
          )}
          {changed && !busy && (
            <span className="st-quiet" role="status">
              Changed, not sent
            </span>
          )}
          {/* The teacher can give more lines while asking: the count shows the limit as it is now. */}
          <span className={`st-lines num${lines > ask.max_lines ? " st-lines-over" : ""}`}>
            {lines} of {ask.max_lines} lines
          </span>
        </div>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        {output}
      </div>
    </>
  );
}

/** After the ask: what the teacher put on the projector or into the code. */
function FromTheClass({ coding }: { coding: CodingStudentView }) {
  const { spotlight, used, mine } = coding;
  if (!spotlight && !used && !mine) return null;
  return (
    <div className="st-answers">
      {mine && (
        <section className="st-answer-line">
          <h2 className="run-title">Your line</h2>
          <CodeBlock code={mine} className="st-line" />
        </section>
      )}
      {spotlight && (
        <section className="st-answer-line">
          <h2 className="run-title">On the projector</h2>
          <CodeBlock code={spotlight} className="st-line" />
        </section>
      )}
      {used && !same(used, spotlight) && (
        <section className="st-answer-line">
          <h2 className="run-title">In the code</h2>
          <CodeBlock code={used} className="st-line" />
        </section>
      )}
    </div>
  );
}

function Output({ output }: { output: CodingStudentView["output"] }) {
  if (!output || (!output.stdout?.trim() && !output.compile_error)) return null;
  return (
    <section className="st-output" aria-label="Output">
      <h2 className="run-title">Output</h2>
      {output.compile_error ? (
        <pre className="board run-error st-run-pre">{output.compile_error}</pre>
      ) : (
        <pre className="board run-output st-run-pre">{output.stdout}</pre>
      )}
    </section>
  );
}
