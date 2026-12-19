import { useEffect, useState } from "react";
import { CodeBlock } from "../../components/CodeBlock";
import { Empty, RichText, Segmented } from "../../components/ui";
import { minutes, TYPE_LABEL } from "../../lib/format";
import type { QuestionLive } from "../../lib/types";

type Mode = "ms" | "edits" | "rewrites";
const MODES: { value: Mode; label: string }[] = [
  { value: "ms", label: "Time" },
  { value: "edits", label: "Edits" },
  { value: "rewrites", label: "Rewrites" },
];
/** What a line's figure says in each mode: time there, characters typed and deleted, delete-and-retype cycles. */
const FIGURE: Record<Mode, (n: number) => string> = {
  ms: (n) => minutes(n),
  edits: (n) => String(n),
  rewrites: (n) => `${n}×`,
};

const keyOf = (q: QuestionLive) => `${q.type}:${q.variant}`;

/**
 * Where the class is struggling, per question: how many are on it now, how many of those are stuck,
 * how many are done; and for a code task, its code shaded line by line by what the class did there.
 * The heat map is the band's main element (8 columns); the questions are the list beside it (4), and a
 * code question's title picks it. Until the teacher picks one, the first code question with trouble or
 * activity (most stuck first) is shown and then kept, so the map doesn't jump between polls.
 */
export function ExerciseQuestions({ questions }: { questions: QuestionLive[] }) {
  const [picked, setPicked] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("ms");
  const coded = questions.filter((q) => q.code !== null);
  const busiest = [...coded].sort((a, b) => b.stuck - a.stuck || b.on_it - a.on_it || b.heat.length - a.heat.length)[0];
  const shown = coded.find((q) => keyOf(q) === picked) ?? busiest;
  const settled = busiest && (busiest.stuck > 0 || busiest.heat.length > 0) ? keyOf(busiest) : null;
  useEffect(() => {
    if (picked === null && settled) setPicked(settled);
  }, [picked, settled]);
  if (!questions.length) return null;

  return (
    <div className="ex-band ex-questions">
      {shown && <Heat question={shown} mode={mode} setMode={setMode} />}
      <section className={`ex-q-list ${shown ? "" : "ex-q-solo"}`} aria-labelledby="questions-title">
        <div className="ex-band-head">
          <h2 id="questions-title">Questions</h2>
        </div>
        <table className="table ex-q-table">
          <thead>
            <tr>
              <th scope="col">Question</th>
              <th scope="col" className="num">
                On it
              </th>
              <th scope="col" className="num">
                Stuck
              </th>
              <th scope="col" className="num">
                Done
              </th>
            </tr>
          </thead>
          <tbody>
            {questions.map((q) => {
              const on = shown && keyOf(q) === keyOf(shown);
              return (
                <tr key={keyOf(q)} className={on ? "is-on" : ""}>
                  <th scope="row">
                    {q.code !== null ? (
                      <button type="button" className="ex-q-pick" aria-pressed={!!on} onClick={() => setPicked(keyOf(q))}>
                        <RichText text={q.title} />
                      </button>
                    ) : (
                      <span className="ex-q-title">
                        <RichText text={q.title} />
                      </span>
                    )}
                    <span className="row-sub">{TYPE_LABEL[q.type]}</span>
                  </th>
                  <td className="num">{q.on_it}</td>
                  <td className={`num ${q.stuck ? "ex-q-stuck" : "muted"}`}>{q.stuck}</td>
                  <td className="num">{q.done}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>
    </div>
  );
}

/** One code question's code, each line washed by its share of the busiest line, its figure at the end. */
function Heat({ question, mode, setMode }: { question: QuestionLive; mode: Mode; setMode: (m: Mode) => void }) {
  const code = question.code ?? "";
  const lines = code.split("\n").length;
  const by = new Map(question.heat.filter((h) => h.line <= lines).map((h) => [h.line, h[mode]]));
  const top = Math.max(0, ...by.values());
  const heat = top ? Array.from({ length: lines }, (_, i) => (by.get(i + 1) ?? 0) / top) : undefined;
  return (
    <section className="ex-heat" aria-labelledby="heat-title">
      <div className="ex-band-head ex-heat-head">
        <h2 id="heat-title">
          <RichText text={question.title} />
        </h2>
        <Segmented label="Shade the code by" value={mode} options={MODES} onChange={setMode} />
      </div>
      {top ? (
        <div className="ex-heat-board" aria-label="Code heat map">
          <CodeBlock code={code} heat={heat} trail={(n) => (by.get(n) ? <span className="num">{FIGURE[mode](by.get(n)!)}</span> : null)} />
        </div>
      ) : (
        <Empty>{question.heat.length ? `No ${mode === "ms" ? "time" : mode} recorded on this code yet.` : "Nobody has worked on this code yet."}</Empty>
      )}
    </section>
  );
}
