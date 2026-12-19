import { useState, type FormEvent } from "react";
import { Button, ErrorState, Loading } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import type { Prefer, SurveyAnswers, SurveyQuestions } from "../../lib/types";
import { useApi } from "../../lib/useApi";

const SCALE = [1, 2, 3, 4, 5];
const SWITCH: { value: SurveyAnswers["switch"]; label: string }[] = [
  { value: "yes", label: "Yes" },
  { value: "no", label: "No" },
  { value: "dont_mind", label: "Don't mind" },
];
const PREFER: { value: Prefer; label: string }[] = [
  { value: "just_pick", label: "Just picking an answer" },
  { value: "explain_ai", label: "Explaining and getting AI feedback" },
  { value: "no_preference", label: "No preference" },
];
const AGREE: [string, string] = ["Strongly disagree", "Strongly agree"];
const PICK = "Pick one.";
/** The answer for a student who never highlighted anything (the explanations question only). */
const UNUSED = 0;

type Rating = "followed_live" | "explain_useful" | "exercises_liked" | "explain_made_think" | "ai_helped" | "ai_trusted";
type Asks = SurveyQuestions["asks"];

/** The 1–5 questions in the order they're asked. `asked`: shown only to a student it applies to (sent as
 * null otherwise); `none`: one more answer for a student it doesn't apply to. */
const RATINGS: { key: Rating; question: string; ends: [string, string]; none?: string; asked?: (a: Asks) => boolean }[] = [
  { key: "followed_live", question: "How well did you follow the live coding?", ends: ["Not at all", "Very well"] },
  {
    key: "explain_useful",
    question: "How useful were the explanations when you highlighted code?",
    ends: ["Not at all", "Very useful"],
    none: "I didn't use them",
  },
  { key: "exercises_liked", question: "I liked the exercises.", ends: AGREE, asked: (a) => a.exercises },
  { key: "explain_made_think", question: "Having to explain my answer made me think more about it.", ends: AGREE, asked: (a) => a.explain },
  {
    key: "ai_helped",
    question: "The AI feedback helped me understand what was right or wrong in my answer.",
    ends: AGREE,
    asked: (a) => a.ai_feedback,
  },
  { key: "ai_trusted", question: "I trusted the AI feedback.", ends: AGREE, asked: (a) => a.ai_feedback },
];

/** The survey part: two ratings about the lecture; the exercise questions, each only for a student it
 * applies to (four statements, which kind of question they preferred, what they'd change about the AI
 * feedback); the switch and a comment. Only mounted while the room is in it (GET /api/survey answers 409 otherwise). */
export function Survey({ done, onSent }: { done: boolean; onSent: () => void }) {
  const [sent, setSent] = useState(false);
  if (done || sent) return <Thanks />;
  return (
    <SurveyForm
      onSent={() => {
        setSent(true);
        onSent();
      }}
    />
  );
}

function Thanks() {
  return (
    <section className="entry-statement">
      <h1 className="entry-statement-title">Thanks. You can close this tab.</h1>
    </section>
  );
}

function SurveyForm({ onSent }: { onSent: () => void }) {
  const { data, error, reload } = useApi<SurveyQuestions>("/api/survey");
  const [choice, setChoice] = useState<SurveyAnswers["switch"] | null>(null);
  const [prefer, setPrefer] = useState<Prefer | null>(null);
  const [aiChange, setAiChange] = useState("");
  const [rated, setRated] = useState<Partial<Record<Rating, number>>>({}); // UNUSED: didn't use the explanations
  const [comment, setComment] = useState("");
  const [missing, setMissing] = useState<Set<string>>(new Set());
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!data) return error ? <ErrorState message={error.message} onRetry={reload} /> : <Loading />;
  if (data.submitted) return <Thanks />;
  const shown = RATINGS.filter((r) => !r.asked || r.asked(data.asks));

  const clear = (key: string) => {
    if (!missing.has(key)) return;
    const next = new Set(missing);
    next.delete(key);
    setMissing(next);
    if (next.size === 0) setFormError(null);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const gaps: string[] = shown.filter((r) => rated[r.key] === undefined).map((r) => r.key);
    if (data.asks.compare && !prefer) gaps.push("prefer");
    if (!choice) gaps.push("switch");
    setMissing(new Set(gaps));
    if (gaps.length) {
      setFormError(gaps.length === 1 ? "One question still needs an answer." : `${gaps.length} questions still need an answer.`);
      document.getElementById(`q-${gaps[0]}`)?.scrollIntoView({ block: "center" });
      document.querySelector<HTMLInputElement>(`#q-${gaps[0]} input`)?.focus({ preventScroll: true });
      return;
    }
    setBusy(true);
    setFormError(null);
    const value = (key: Rating) => {
      const v = rated[key];
      return v === undefined || v === UNUSED || !shown.some((r) => r.key === key) ? null : v;
    };
    const answers: SurveyAnswers = {
      switch: choice!,
      followed_live: value("followed_live")!,
      explain_useful: value("explain_useful"),
      exercises_liked: value("exercises_liked"),
      explain_made_think: value("explain_made_think"),
      ai_helped: value("ai_helped"),
      ai_trusted: value("ai_trusted"),
      prefer: data.asks.compare ? prefer : null,
      ai_change: data.asks.ai_feedback ? aiChange : "",
      comment,
    };
    try {
      await api("/api/survey", { body: { answers } });
      onSent();
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : "That didn't send. Try again.");
      setBusy(false);
    }
  };

  return (
    <form className="entry-survey" onSubmit={submit} noValidate>
      <h1>Survey</h1>
      <div className="panel entry-survey-body">
        {shown.map((r) => (
          <Scale
            key={r.key}
            id={r.key}
            question={r.question}
            ends={r.ends}
            value={rated[r.key]}
            none={r.none}
            missing={missing.has(r.key)}
            onChange={(v) => {
              setRated((prev) => ({ ...prev, [r.key]: v }));
              clear(r.key);
            }}
          />
        ))}
        {data.asks.compare && (
          <Choices
            id="prefer"
            question="Which did you prefer: questions where you just picked an answer, or ones where you explained and got AI feedback?"
            options={PREFER}
            value={prefer ?? undefined}
            missing={missing.has("prefer")}
            onChange={(v) => {
              setPrefer(v as Prefer);
              clear("prefer");
            }}
          />
        )}
        {data.asks.ai_feedback && (
          <div className="field entry-comment">
            <label className="field-label" htmlFor="survey-ai-change">
              What would you change about the AI feedback? (optional)
            </label>
            <textarea id="survey-ai-change" className="textarea" rows={3} maxLength={1000} value={aiChange} onChange={(e) => setAiChange(e.target.value)} />
          </div>
        )}
        <Choices
          id="switch"
          question="Should students be able to turn off sharing their activity with the teacher?"
          options={SWITCH}
          value={choice ?? undefined}
          missing={missing.has("switch")}
          onChange={(v) => {
            setChoice(v as SurveyAnswers["switch"]);
            clear("switch");
          }}
        />
        <div className="field entry-comment">
          <label className="field-label" htmlFor="survey-comment">
            Comment (optional)
          </label>
          <textarea id="survey-comment" className="textarea" rows={3} maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} />
        </div>
      </div>
      <div className="entry-survey-send">
        <Button variant="primary" type="submit" busy={busy} className="entry-submit">
          Send
        </Button>
        {formError && (
          <p className="form-error" role="alert">
            {formError}
          </p>
        )}
      </div>
    </form>
  );
}

/** A 1–5 scale as five radio buttons, its two ends labelled under it. With `none`, one more answer under
 * the scale for a student it doesn't apply to (its value is UNUSED). */
function Scale({
  id,
  question,
  ends,
  value,
  none,
  missing,
  onChange,
}: {
  id: string;
  question: string;
  ends: [string, string];
  value: number | undefined;
  none?: string;
  missing: boolean;
  onChange: (v: number) => void;
}) {
  return (
    <fieldset className="scale entry-scale" id={`q-${id}`} aria-invalid={missing || undefined} aria-describedby={missing ? `q-${id}-error` : undefined}>
      <legend className="field-label">{question}</legend>
      <div className="entry-scale-points">
        {SCALE.map((n) => (
          <label key={n} className={`scale-point ${value === n ? "on" : ""}`}>
            <input
              type="radio"
              name={id}
              value={n}
              checked={value === n}
              onChange={() => onChange(n)}
              aria-label={n === 1 ? `1, ${ends[0].toLowerCase()}` : n === 5 ? `5, ${ends[1].toLowerCase()}` : String(n)}
            />
            <span aria-hidden>{n}</span>
          </label>
        ))}
      </div>
      <span className="entry-scale-ends" aria-hidden>
        <span>{ends[0]}</span>
        <span>{ends[1]}</span>
      </span>
      {none && (
        <div className="entry-options">
          <label className={`option ${value === UNUSED ? "on" : ""}`}>
            <input type="radio" name={id} value={UNUSED} checked={value === UNUSED} onChange={() => onChange(UNUSED)} />
            <span className="option-text">{none}</span>
          </label>
        </div>
      )}
      {missing && (
        <p className="form-error" id={`q-${id}-error`}>
          {PICK}
        </p>
      )}
    </fieldset>
  );
}

function Choices({
  id,
  question,
  options,
  value,
  missing,
  onChange,
}: {
  id: string;
  question: string;
  options: { value: string; label: string }[];
  value: string | undefined;
  missing: boolean;
  onChange: (v: string) => void;
}) {
  return (
    <fieldset className="choices entry-choices" id={`q-${id}`} aria-invalid={missing || undefined} aria-describedby={missing ? `q-${id}-error` : undefined}>
      <legend className="field-label">{question}</legend>
      <div className="entry-options">
        {options.map((o) => (
          <label key={o.value} className={`option ${value === o.value ? "on" : ""}`}>
            <input type="radio" name={id} value={o.value} checked={value === o.value} onChange={() => onChange(o.value)} />
            <span className="option-text">{o.label}</span>
          </label>
        ))}
      </div>
      {missing && (
        <p className="form-error" id={`q-${id}-error`}>
          {PICK}
        </p>
      )}
    </fieldset>
  );
}
