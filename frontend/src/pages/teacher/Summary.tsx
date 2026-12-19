import { useState } from "react";
import { Breadcrumbs } from "../../components/Breadcrumbs";
import { Button, Empty, ErrorState, Loading, Pill, RichText } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { ago, CONDITION_LABEL, dayTime, minutes, typeLabel } from "../../lib/format";
import { Link } from "../../lib/router";
import type { QuestionAnswers, Summary as SummaryData } from "../../lib/types";
import { useApi } from "../../lib/useApi";

const label = (condition: string) => CONDITION_LABEL[condition] ?? condition;
const mean = (n: number | null) => (n === null ? "—" : n.toFixed(1));
/** The word after a count, as `plural` in lib/format writes it, so the figure can be set in ink and the word in grey. */
const unit = (n: number, word: string) => (n === 1 ? word : `${word}s`);

/** Consecutive rows with the same value in `key`, so a table can show the type once for its rows. */
function runs<T>(rows: T[], key: (r: T) => string): { key: string; rows: T[] }[] {
  const out: { key: string; rows: T[] }[] = [];
  for (const r of rows) {
    const last = out[out.length - 1];
    if (last && last.key === key(r)) last.rows.push(r);
    else out.push({ key: key(r), rows: [r] });
  }
  return out;
}

type FirstTry = { correct: number; of: number };
const firstTry = (q: QuestionAnswers): FirstTry | null => (q.first_try && q.first_try.of > 0 ? q.first_try : null);

/** "6 of 23": the count in ink, what it is out of in grey. */
function OutOf({ n, of }: { n: number; of: number }) {
  return (
    <>
      {n}
      <span className="muted"> of {of}</span>
    </>
  );
}

/** A count with a thin bar at its true length, `of` being what a full bar means. The group's largest is set in ink. */
function Share({ value, of, text, top }: { value: number | null; of: number; text: string; top?: boolean }) {
  return (
    <span className="sum-share">
      <span className="sum-share-value">{text}</span>
      <span className={`sum-share-bar${top ? " sum-share-top" : ""}`} aria-hidden>
        <span style={{ width: `${value === null || of <= 0 ? 0 : Math.min(100, (value / of) * 100)}%` }} />
      </span>
    </span>
  );
}

/** The teacher's end-of-lecture page: what to repeat and the evidence for it, the numbers per way of working, the survey, and the export. */
export function Summary({ id }: { id: string }) {
  const { data, error, reload, setData } = useApi<SummaryData>(`/api/teacher/sessions/${encodeURIComponent(id)}/summary`);
  const [writing, setWriting] = useState(false);
  const [noteError, setNoteError] = useState<string | null>(null);

  if (!data) {
    if (!error) return <Loading label="Loading the summary" />;
    // A session that doesn't exist won't appear on a retry: the way on is back to the lessons.
    if (error.status === 404)
      return (
        <div className="state state-error" role="alert">
          <p>{error.message}</p>
          <Link to="/teach/lessons" className="btn btn-secondary">
            Go to the lessons
          </Link>
        </div>
      );
    return <ErrorState message={error.message} onRetry={reload} />;
  }

  const writeNote = async () => {
    setWriting(true);
    setNoteError(null);
    try {
      const note = await api<NonNullable<SummaryData["note"]>>(`/api/teacher/sessions/${encodeURIComponent(id)}/summary/note`, { method: "POST" });
      setData({ ...data, note });
    } catch (e) {
      setNoteError(e instanceof ApiError ? e.message : "We couldn't write the note. Try again.");
    } finally {
      setWriting(false);
    }
  };

  const s = data.session;
  const answered = data.survey.answered;
  const open = s.part !== "closed";
  const exportUrl = `/api/teacher/sessions/${encodeURIComponent(id)}/export`;
  // The evidence beside the note: every question with a right answer to check, the fewest right first time first.
  const checked = data.answers
    .map((q) => ({ q, ft: firstTry(q) }))
    .filter((x): x is { q: QuestionAnswers; ft: FirstTry } => x.ft !== null)
    .sort((a, b) => a.ft.correct / a.ft.of - b.ft.correct / b.ft.of);
  const sw = data.survey.switch;
  const swTotal = sw.yes + sw.no + sw.dont_mind;
  const swMax = Math.max(sw.yes, sw.no, sw.dont_mind);
  const hasSurvey = answered > 0;

  return (
    <div className="sum">
      <header className="page-head">
        <div className="sum-title">
          <Breadcrumbs trail={[{ to: "/teach/lessons", label: "Lessons" }]} current="Summary" />
          <div className="sum-title-line">
            <h1>{s.title}</h1>
            {open && <Pill tone="live">Still open</Pill>}
          </div>
          <p className="page-sub">
            Started <span className="num">{dayTime(s.created_at)}</span>. <span className="num">{data.participants}</span>{" "}
            {unit(data.participants, "student")} sharing, <span className="num">{answered}</span> answered the survey.
          </p>
        </div>
        <div className="actions">
          <a className="btn btn-primary" href={`${exportUrl}.csv`}>
            Download CSV
          </a>
          <a className="btn btn-secondary" href={`${exportUrl}.json`}>
            Download JSON
          </a>
        </div>
      </header>

      <div className="sum-row">
        <section className="panel sum-span-7" aria-labelledby="note-h">
          <div className="panel-head">
            <h2 id="note-h">What to repeat</h2>
          </div>
          <div className="panel-body sum-note-body">
            {data.note ? <Note text={data.note.text} /> : !noteError && <Empty>No note yet.</Empty>}
            {/* With a note, its source and "Write again" close the panel; without one, "Write note" is the
                first thing to do here and sits right under the empty line, as the panel's one primary. */}
            <div className={`sum-note-foot${data.note ? "" : " sum-note-foot-first"}`}>
              {noteError ? (
                <p className="form-error" role="alert">
                  {noteError}
                </p>
              ) : (
                data.note && (
                  <p className="sum-source">
                    {data.note.provider}, {ago(data.note.created_at)}
                  </p>
                )
              )}
              <Button variant={data.note ? "secondary" : "primary"} busy={writing} onClick={writeNote}>
                {data.note ? "Write again" : "Write note"}
              </Button>
            </div>
          </div>
        </section>

        <section className="panel sum-span-5" aria-labelledby="first-h">
          <div className="panel-head">
            <h2 id="first-h">Right first time</h2>
          </div>
          {checked.length === 0 ? (
            <div className="panel-body">
              <Empty>No question had a right answer to check.</Empty>
            </div>
          ) : (
            <ol className="sum-first">
              {checked.map(({ q, ft }) => (
                <li key={`${q.type}:${q.variant}`}>
                  <span className="sum-first-name">
                    <span className="sum-first-title">{q.title}</span> <span className="sum-first-type">{typeLabel(q.type)}</span>
                  </span>
                  <span className="meter sum-first-meter" aria-hidden>
                    <span style={{ width: `${Math.min(100, (ft.correct / ft.of) * 100)}%` }} />
                  </span>
                  <span className="num sum-first-figure">
                    <OutOf n={ft.correct} of={ft.of} />
                  </span>
                </li>
              ))}
            </ol>
          )}
        </section>
      </div>

      <div className="sum-row sum-pair">
        <section className="panel sum-span-5" aria-labelledby="explained-h">
          <div className="panel-head">
            <h2 id="explained-h">Asked to explain</h2>
          </div>
          {data.explained.length === 0 ? (
            <div className="panel-body">
              <Empty>Nobody asked for an explanation.</Empty>
            </div>
          ) : (
            <ul className="sum-counts">
              {data.explained.map((t) => (
                <li key={t.term}>
                  <span className="sum-term">{t.term}</span>
                  <span className="sum-count">
                    <span className="num">{t.count}</span> <span className="muted">{unit(t.count, "time")}</span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="panel sum-span-7" aria-labelledby="errors-h">
          <div className="panel-head">
            <h2 id="errors-h">Compile errors</h2>
          </div>
          {data.errors.length === 0 ? (
            <div className="panel-body">
              <Empty>No compile errors.</Empty>
            </div>
          ) : (
            <ul className="sum-counts">
              {data.errors.map((e) => (
                <li key={e.message}>
                  <span className="sum-error">
                    <code>{e.message}</code>
                  </span>
                  <span className="sum-count">
                    <span className="num">{e.count}</span> <span className="muted">{unit(e.count, "time")}</span>
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <section className="panel" aria-labelledby="answers-h">
        <div className="panel-head">
          <h2 id="answers-h">Answers</h2>
        </div>
        {data.answers.length === 0 ? (
          <div className="panel-body">
            <Empty>This lesson had no exercises.</Empty>
          </div>
        ) : (
          <div className="sum-answers">
            <div className="sum-q-cols" aria-hidden>
              <span>Done</span>
              <span>Right first time</span>
            </div>
            {runs(data.answers, (q) => q.type).map((g) => (
              <div key={g.key} className="sum-q-group">
                <h3 className="sum-q-type">{typeLabel(g.key)}</h3>
                {g.rows.map((q) => (
                  <Question key={`${q.type}:${q.variant}`} q={q} />
                ))}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="panel" aria-labelledby="slots-h">
        <div className="panel-head">
          <h2 id="slots-h">Exercises</h2>
        </div>
        {data.slots.length === 0 ? (
          <div className="panel-body">
            <Empty>This lesson had no exercises.</Empty>
          </div>
        ) : (
          <div className="sum-scroll">
            <table className="table sum-table sum-slots">
              <thead>
                <tr>
                  <th scope="col">Way of working</th>
                  <th scope="col" className="num">
                    Done, of started
                  </th>
                  <th scope="col" className="num">
                    Median time
                  </th>
                  <th scope="col" className="num">
                    Hints
                  </th>
                  <th scope="col" className="num">
                    Help
                  </th>
                  <th scope="col" className="num">
                    Explains
                  </th>
                  <th scope="col" className="num">
                    AI fell back to notes
                  </th>
                </tr>
              </thead>
              {runs(data.slots, (r) => r.type).map((g) => (
                <tbody key={g.key}>
                  <tr className="sum-group-row">
                    <th scope="rowgroup" colSpan={7}>
                      <span>{typeLabel(g.key)}</span>
                    </th>
                  </tr>
                  {g.rows.map((r) => (
                    <tr key={r.condition}>
                      <th scope="row">{label(r.condition)}</th>
                      <td className="num">
                        <OutOf n={r.done} of={r.started} />
                      </td>
                      <td className="num">{minutes(r.median_ms)}</td>
                      <td className="num">{r.hints}</td>
                      <td className="num">{r.help}</td>
                      <td className="num">{r.explains}</td>
                      <td className="num">{r.ai_fallbacks ?? <span className="muted">—</span>}</td>
                    </tr>
                  ))}
                </tbody>
              ))}
            </table>
          </div>
        )}
      </section>

      {/* Ratings per way of working exist only in sessions from before the survey stopped asking about the tasks. */}
      {(answered === 0 || data.survey.conditions.length > 0) && (
        <section className="panel" aria-labelledby="survey-h">
          <div className="panel-head">
            <h2 id="survey-h">Survey</h2>
          </div>
          {answered === 0 ? (
            <div className="panel-body">
              <Empty>Nobody has answered the survey yet.</Empty>
            </div>
          ) : (
            <Ratings survey={data.survey} />
          )}
        </section>
      )}

      <div className="sum-row sum-pair">
        {hasSurvey && (
          <div className="sum-stack sum-span-6">
            <section className="panel" aria-labelledby="comments-h">
              <div className="panel-head">
                <h2 id="comments-h">Comments</h2>
              </div>
              {data.survey.comments.length === 0 ? (
                <div className="panel-body">
                  <Empty>No comments.</Empty>
                </div>
              ) : (
                <ul className="sum-comments">
                  {data.survey.comments.map((c, i) => (
                    <li key={i}>{c}</li>
                  ))}
                </ul>
              )}
            </section>
            {/* Asked only of students the AI feedback reached; a session where it reached nobody has no panel. */}
            {(data.survey.lecture?.ai_helped?.n ?? 0) + (data.survey.ai_changes?.length ?? 0) > 0 && (
              <section className="panel" aria-labelledby="ai-changes-h">
                <div className="panel-head">
                  <h2 id="ai-changes-h">What they would change about the AI feedback</h2>
                </div>
                {data.survey.ai_changes.length === 0 ? (
                  <div className="panel-body">
                    <Empty>Nobody wrote anything.</Empty>
                  </div>
                ) : (
                  <ul className="sum-comments">
                    {data.survey.ai_changes.map((c, i) => (
                      <li key={i}>{c}</li>
                    ))}
                  </ul>
                )}
              </section>
            )}
            <section className="panel" aria-labelledby="switch-h">
              <div className="panel-head">
                <h2 id="switch-h">Should students be able to turn off sharing?</h2>
              </div>
              <div className="sum-scroll">
                <table className="table sum-table">
                  <tbody>
                    {(
                      [
                        ["Yes", sw.yes],
                        ["No", sw.no],
                        ["Don't mind", sw.dont_mind],
                      ] as const
                    ).map(([name, n]) => (
                      <tr key={name}>
                        <th scope="row">{name}</th>
                        <td className="num">
                          <Share value={n} of={swTotal} text={String(n)} top={n === swMax && n > 0} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>
        )}

        <div className={`sum-stack ${hasSurvey ? "sum-span-6" : "sum-span-12"}`}>
          {answered > 0 && data.survey.lecture && <Lecture lecture={data.survey.lecture} />}
          {answered > 0 && data.survey.prefer && <Preferred prefer={data.survey.prefer} />}

          <section className="panel" aria-labelledby="sharing-h">
            <div className="panel-head">
              <h2 id="sharing-h">Share my activity</h2>
            </div>
            <div className="sum-scroll">
              <table className="table sum-table sum-sharing">
                <tbody>
                  <tr>
                    <th scope="row">Turned it off at some point</th>
                    <td className="num">{data.sharing.ever_off}</td>
                  </tr>
                  <tr>
                    <th scope="row">Off at the end</th>
                    <td className="num">{data.sharing.off_at_end}</td>
                  </tr>
                  <tr>
                    <th scope="row">Times switched</th>
                    <td className="num">{data.sharing.changes}</td>
                  </tr>
                  {/* Where in the lecture it was turned off: when the room stops sharing matters. */}
                  {Object.entries(data.sharing.off_in ?? {}).map(([part, n]) => (
                    <tr key={part}>
                      <th scope="row">Turned off in {IN_PART[part] ?? part}</th>
                      <td className="num">{n}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

/** "Turned off in …": each part of the lecture as it reads after "in". */
const IN_PART: Record<string, string> = {
  lobby: "the lobby", presentation: "the presentation", coding: "live coding", tasks: "the exercises", survey: "the survey",
};

/** The survey's ratings: the mean of 5 and how many answered. The exercise ones are asked only of students they apply to. */
/** The exercise statements (1 strongly disagree … 5 strongly agree), as the table names them. */
const EXERCISES = [
  ["exercises_liked", "Liked the exercises"],
  ["explain_made_think", "Explaining made them think more"],
  ["ai_helped", "AI feedback helped them understand"],
  ["ai_trusted", "Trusted the AI feedback"],
] as const;

function Lecture({ lecture }: { lecture: SummaryData["survey"]["lecture"] }) {
  const mean = (m: number | null) => (m === null ? "—" : `${m.toFixed(1)} of 5`);
  return (
    <section className="panel" aria-labelledby="lecture-h">
      <div className="panel-head">
        <h2 id="lecture-h">The lecture</h2>
      </div>
      <div className="sum-scroll">
        <table className="table sum-table">
          <thead>
            <tr>
              <th scope="col">Question</th>
              <th scope="col" className="num">
                Mean
              </th>
              <th scope="col" className="num">
                Answered
              </th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Followed the live coding</th>
              <td className="num">{mean(lecture.followed_live.mean)}</td>
              <td className="num">{lecture.followed_live.n}</td>
            </tr>
            <tr>
              <th scope="row">
                Explanations were useful
                {lecture.explain_useful.unused > 0 && <span className="row-sub">{lecture.explain_useful.unused} didn't use them</span>}
              </th>
              <td className="num">{mean(lecture.explain_useful.mean)}</td>
              <td className="num">{lecture.explain_useful.n}</td>
            </tr>
            {EXERCISES.map(([key, label]) => (
              <tr key={key}>
                <th scope="row">{label}</th>
                <td className="num">{mean(lecture[key].mean)}</td>
                <td className="num">{lecture[key].n}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Which kind of multiple-choice question students preferred. Asked only of students who met both, so a session where nobody did has no panel. */
function Preferred({ prefer }: { prefer: SummaryData["survey"]["prefer"] }) {
  const rows = [
    ["Just picking an answer", prefer.just_pick],
    ["Explaining and getting AI feedback", prefer.explain_ai],
    ["No preference", prefer.no_preference],
  ] as const;
  const total = rows.reduce((sum, [, n]) => sum + n, 0);
  if (total === 0) return null;
  const max = Math.max(...rows.map(([, n]) => n));
  return (
    <section className="panel" aria-labelledby="prefer-h">
      <div className="panel-head">
        <h2 id="prefer-h">Preferred kind of question</h2>
      </div>
      <div className="sum-scroll">
        <table className="table sum-table">
          <tbody>
            {rows.map(([name, n]) => (
              <tr key={name}>
                <th scope="row">{name}</th>
                <td className="num">
                  <Share value={n} of={total} text={String(n)} top={n === max && n > 0} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** One question's answers across the class, folded: done and right first time in columns; picks and what was written inside. */
function Question({ q }: { q: QuestionAnswers }) {
  const ft = firstTry(q);
  return (
    <details className="sum-q">
      <summary className="sum-q-row">
        <span className="sum-chevron" aria-hidden />
        <span className="sum-q-title">{q.title}</span>
        <span className="num sum-q-figure">
          <OutOf n={q.done} of={q.started} />
          <span className="visually-hidden"> done</span>
        </span>
        <span className="num sum-q-figure">
          {ft ? (
            <>
              <OutOf n={ft.correct} of={ft.of} />
              <span className="visually-hidden"> right first time</span>
            </>
          ) : (
            <span className="muted" aria-hidden>
              —
            </span>
          )}
        </span>
      </summary>
      <div className="sum-q-body">
        {q.options && (
          <div className="sum-q-table">
            <table className="table sum-table">
              <thead>
                <tr>
                  <th scope="col">Option</th>
                  <th scope="col" className="num">
                    First pick
                  </th>
                  <th scope="col" className="num">
                    Final pick
                  </th>
                </tr>
              </thead>
              <tbody>
                {q.options.map((o) => (
                  <tr key={o.option}>
                    <th scope="row">
                      <span className="sum-option">
                        <RichText text={o.option} /> {o.correct && <Pill tone="success">Right answer</Pill>}
                      </span>
                    </th>
                    <td className="num">
                      <Share value={o.first} of={q.started} text={String(o.first)} />
                    </td>
                    <td className="num">
                      <Share value={o.final} of={q.started} text={String(o.final)} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {q.texts.length === 0 ? (
          <p className="muted">Nothing written yet.</p>
        ) : (
          <ul className={`sum-texts${q.type === "code" ? " sum-texts-code" : ""}`}>
            {q.texts.map((t, i) => (
              <li key={i}>
                <span className="sum-text">{q.type === "code" ? <code>{t.text}</code> : <RichText text={t.text} />}</span>
                <span className="sum-text-source">{label(t.condition)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </details>
  );
}

/** The note as the backend writes it: "- " lines are the reasons, the rest ("In the lecture: …") is the answer, set first and larger. */
function Note({ text }: { text: string }) {
  const lines = text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
  const answer = lines.filter((l) => !l.startsWith("- "));
  const reasons = lines.filter((l) => l.startsWith("- ")).map((l) => l.slice(2));
  return (
    <div className="sum-note">
      {answer.map((l, i) => (
        <p key={i} className="sum-note-answer">
          {l}
        </p>
      ))}
      {reasons.length > 0 && (
        <ul className="sum-note-reasons">
          {reasons.map((l, i) => (
            <li key={i}>{l}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Where a mean of 1–5 sits on the strip, as a share of its width. */
const onScale = (v: number) => `${((Math.min(5, Math.max(1, v)) - 1) / 4) * 100}%`;
const SCALE = [1, 2, 3, 4, 5];

/** The two marks of the rating strip, also used as their own legend: helpful a filled dot, liked a hollow ring. */
function RatingMark({ kind, cx = 6, cy = 6 }: { kind: "helpful" | "liked"; cx?: number | string; cy?: number | string }) {
  return kind === "helpful" ? <circle className="sum-mark-helpful" cx={cx} cy={cy} r={3.5} /> : <circle className="sum-mark-liked" cx={cx} cy={cy} r={5} />;
}

function RatingKey({ kind }: { kind: "helpful" | "liked" }) {
  return (
    <svg className="sum-key" width="12" height="12" viewBox="0 0 12 12" aria-hidden focusable="false">
      <RatingMark kind={kind} />
    </svg>
  );
}

/** How each way of working was rated: the means in columns, and both on one 1–5 strip per row so the rows compare at a glance. */
function Ratings({ survey }: { survey: SummaryData["survey"] }) {
  return (
    <>
      <div className="sum-scroll">
        <table className="table sum-table sum-ratings">
          <thead>
            <tr>
              <th scope="col">Way of working</th>
              <th scope="col" className="num">
                Answers
              </th>
              <th scope="col" className="num">
                <RatingKey kind="helpful" /> Helpful
              </th>
              <th scope="col" className="num">
                <RatingKey kind="liked" /> Liked
              </th>
              <th scope="col" className="sum-scale">
                <span className="visually-hidden">Both on a scale of 1 to 5</span>
                <svg className="sum-axis" aria-hidden focusable="false">
                  {SCALE.map((v) => (
                    <text key={v} x={onScale(v)} y="70%" textAnchor="middle">
                      {v}
                    </text>
                  ))}
                </svg>
              </th>
            </tr>
          </thead>
          {runs(survey.conditions, (r) => r.type).map((g) => (
            <tbody key={g.key}>
              <tr className="sum-group-row">
                <th scope="rowgroup" colSpan={5}>
                  <span>{typeLabel(g.key)}</span>
                </th>
              </tr>
              {g.rows.map((r) => (
                <tr key={r.condition}>
                  <th scope="row">{label(r.condition)}</th>
                  <td className="num">{r.n}</td>
                  <td className="num">{mean(r.helpful)}</td>
                  <td className="num">{mean(r.liked)}</td>
                  <td className="sum-scale">
                    <svg className="sum-strip" aria-hidden focusable="false">
                      {SCALE.map((v) => (
                        <line key={v} className="sum-strip-grid" x1={onScale(v)} x2={onScale(v)} y1="0" y2="100%" />
                      ))}
                      <line className="sum-strip-track" x1="0" x2="100%" y1="50%" y2="50%" />
                      {r.liked !== null && (
                        <g>
                          <title>Liked {mean(r.liked)} of 5</title>
                          <RatingMark kind="liked" cx={onScale(r.liked)} cy="50%" />
                        </g>
                      )}
                      {r.helpful !== null && (
                        <g>
                          <title>Helpful {mean(r.helpful)} of 5</title>
                          <RatingMark kind="helpful" cx={onScale(r.helpful)} cy="50%" />
                        </g>
                      )}
                    </svg>
                  </td>
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>

      <div className="sum-prefs">
        <h3 className="sum-prefs-title">Preferred version</h3>
        <div className="sum-prefs-types">
          {Object.entries(survey.preferred).map(([type, counts]) => {
            const total = Object.values(counts).reduce((a, b) => a + b, 0);
            const max = Math.max(0, ...Object.values(counts));
            return (
              <table className="table sum-table" key={type}>
                <caption>{typeLabel(type)}</caption>
                <tbody>
                  {Object.entries(counts).map(([condition, n]) => (
                    <tr key={condition}>
                      <th scope="row">{label(condition)}</th>
                      <td className="num">
                        <Share value={n} of={total} text={String(n)} top={n === max && n > 0} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            );
          })}
        </div>
      </div>
    </>
  );
}
