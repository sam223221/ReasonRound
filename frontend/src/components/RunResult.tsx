import type { RunResult as Result } from "../lib/types";
import { Pill, Spinner } from "./ui";

const STATUS: Record<Result["status"], string> = {
  passed: "Passed",
  failed: "Failed",
  compile_error: "Didn't compile",
  timeout: "Took too long",
};

/**
 * The tests of a code task, with the last run's result when there is one. Used on the student's task
 * and in the teacher's lesson editor, so it carries no surface of its own: the student's screen frames it.
 * `running`: a run is on its way; the last result stays on screen, marked as about to be replaced.
 */
export function RunResult({ tests, result, running = false }: { tests: string[]; result: Result | null; running?: boolean }) {
  const byName = new Map(result?.tests.map((t) => [t.name, t]) ?? []);
  const ran = result && result.status !== "compile_error" && result.status !== "timeout";
  return (
    <section className="st-run" aria-label="Tests" aria-live="polite" aria-busy={running || undefined}>
      <div className="run-head st-run-head">
        <h2 className="run-title">Tests</h2>
        {running ? (
          <span className="st-running">
            <Spinner /> Running
          </span>
        ) : (
          result && <Pill tone={result.status === "passed" ? "success" : "failed"}>{STATUS[result.status]}</Pill>
        )}
      </div>
      {result?.compile_error && <pre className="board run-error st-run-pre">{result.compile_error}</pre>}
      {result?.status === "timeout" && !result.compile_error && <p className="form-error">The program took too long and was stopped.</p>}
      <ul className="st-tests">
        {tests.map((name) => {
          const t = ran ? byName.get(name) : undefined;
          return (
            <li key={name} className="st-test">
              <span className={`st-test-mark ${t ? (t.passed ? "pass" : "fail") : ""}`}>{t ? (t.passed ? "Passed" : "Failed") : "—"}</span>
              <span className="st-test-name">{name}</span>
              {t && !t.passed && t.message && <span className="st-test-message">{t.message}</span>}
            </li>
          );
        })}
      </ul>
      {result?.output && result.output.trim() && (
        <div className="st-run-output">
          <h3 className="run-sub">Output</h3>
          <pre className="board run-output st-run-pre">{result.output}</pre>
        </div>
      )}
    </section>
  );
}
