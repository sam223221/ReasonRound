import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import type { EditorView } from "@codemirror/view";
import { Breadcrumbs } from "../../components/Breadcrumbs";
import { CodeEditor } from "../../components/lazy";
import { RunResult } from "../../components/RunResult";
import { TabPanel, Tabs } from "../../components/Tabs";
import { Button, ConfirmDialog, ErrorState, Loading, Pill, Segmented } from "../../components/ui";
import { api, ApiError } from "../../lib/api";
import { plural, TYPE_LABEL } from "../../lib/format";
import { blank, emptyDraft, MAX_QUESTIONS, MODES, GAP, gapLines, toBody, toDraft, type ChoiceD, type CodeD, type Draft, type OpenD, type QuestionOf } from "../../lib/lessonDraft";
import { Link, navigate, setNavigationBlocker, useLocation } from "../../lib/router";
import type { CodingExample, Deck, Lesson, RunResult as Run, TaskType } from "../../lib/types";
import { SlidesPanel, useSlideUpload } from "./LessonSlides";

/* ---- what the server says about the C# ------------------------------------------------ */

type Program = { compiled: boolean; compile_error: string | null; output: string; timed_out: boolean };
type Verification = {
  ok: boolean;
  unavailable?: string;
  coding?: Program;
  coding_examples?: (Program & { id: string; index: number })[];
  choice?: (Program & { index: number; matches_option: string | null; matches_answer: boolean })[];
  open?: (Program & { index: number })[];
  code?: { index: number; status: string; solution: Run | null; gap_empty: Run | null }[];
};
/** A result stays on screen only while the part it was about is unchanged. */
type Results = { v: Verification; snaps: Record<string, string> };

const TYPES: TaskType[] = ["choice", "open", "code"];
const enc = encodeURIComponent;
const BUILTIN_ID = "builtin-interfaces";

const ReadOnly = createContext(false);

/* ---- the page: loads the lesson, then hands a working copy to the editor ----------------- */

type Loaded = { initial: Draft; lessonId: string | null; builtin: boolean };

export function LessonEditorPage({ id }: { id: string }) {
  const { query } = useLocation();
  const source = id === "new" ? query.get("from") : id;
  const adopted = useRef<string | null>(null);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [epoch, setEpoch] = useState(0);
  const [tick, setTick] = useState(0);

  useEffect(() => {
    // A lesson just created here already is the editor's state; only the address changed.
    if (id === adopted.current) return;
    adopted.current = null;
    setError(null);
    const copy = id === "new";
    const show = (l: Lesson | null) => {
      setLoaded({
        initial: l ? toDraft(l, copy) : emptyDraft(),
        lessonId: copy ? null : id,
        builtin: !copy && (!!l?.builtin || id === BUILTIN_ID),
      });
      setEpoch((n) => n + 1);
    };
    if (!source) return show(null);
    let live = true;
    setLoaded(null);
    api<Lesson>(`/api/teacher/lessons/${enc(source)}`)
      .then((l) => live && show(l))
      .catch((e) => live && setError(e instanceof ApiError ? e : new ApiError(0, "We couldn't load the lesson. Try again.")));
    return () => {
      live = false;
    };
  }, [id, source, tick]);

  if (error) return <ErrorState message={error.message} onRetry={() => setTick((n) => n + 1)} />;
  if (!loaded) return <Loading label="Loading the lesson" />;
  return (
    <Editor
      key={epoch}
      {...loaded}
      onCreated={(created) => {
        adopted.current = created;
        navigate(`/teach/lessons/${enc(created)}`, true, true);
      }}
    />
  );
}

/* ---- form parts ------------------------------------------------------------------------ */

type ControlProps = { id: string; "aria-invalid"?: true; "aria-describedby"?: string; readOnly: boolean };

/** A label above one input or textarea; the error sits right under it and is tied to it. */
function Field({ label, error, optional, children }: { label: string; error?: string; optional?: boolean; children: (p: ControlProps) => ReactNode }) {
  const id = useId();
  const ro = useContext(ReadOnly);
  return (
    <div className="field">
      <label className="field-label" htmlFor={id}>
        {label}
        {optional && <span className="ls-opt"> (optional)</span>}
      </label>
      {children({ id, readOnly: ro, "aria-invalid": error ? true : undefined, "aria-describedby": error ? `${id}-error` : undefined })}
      {error && (
        <p className="form-error" id={`${id}-error`}>
          {error}
        </p>
      )}
    </div>
  );
}

/** A labelled set of controls (a code editor, a list of rows). */
function Group({ label, error, optional, children, className = "" }: { label: string; error?: string; optional?: boolean; children: ReactNode; className?: string }) {
  const id = useId();
  return (
    <div className={`field ${className}`} role="group" aria-labelledby={`${id}-label`} aria-describedby={error ? `${id}-error` : undefined} data-invalid={error ? "true" : undefined}>
      <span className="field-label" id={`${id}-label`}>
        {label}
        {optional && <span className="ls-opt"> (optional)</span>}
      </span>
      {children}
      {error && (
        <p className="form-error" id={`${id}-error`}>
          {error}
        </p>
      )}
    </div>
  );
}

function CodeField({
  label,
  value,
  onChange,
  error,
  optional,
  tall,
  viewRef,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  error?: string;
  optional?: boolean;
  tall?: boolean;
  viewRef?: React.MutableRefObject<EditorView | null>;
}) {
  const ro = useContext(ReadOnly);
  return (
    <Group label={label} error={error} optional={optional}>
      <div className={`ls-board ${error ? "is-invalid" : ""} ${tall ? "is-tall" : ""}`}>
        <CodeEditor initial={value} onChange={onChange} tracker={null} label={label} compact readOnly={ro} viewRef={viewRef} />
      </div>
    </Group>
  );
}

/** Rows of text with Add and Remove (hints). */
function TextList({ label, noun, values, onChange, max, optional }: { label: string; noun: string; values: string[]; onChange: (v: string[]) => void; max: number; optional?: boolean }) {
  const ro = useContext(ReadOnly);
  return (
    <Group label={label} optional={optional}>
      {values.map((v, i) => (
        <div className="ls-row-edit" key={i}>
          <input className="input" value={v} readOnly={ro} aria-label={`${noun} ${i + 1}`} onChange={(e) => onChange(values.map((x, k) => (k === i ? e.target.value : x)))} />
          {!ro && (
            <Button variant="ghost" aria-label={`Remove ${noun.toLowerCase()} ${i + 1}`} onClick={() => onChange(values.filter((_, k) => k !== i))}>
              Remove
            </Button>
          )}
        </div>
      ))}
      {!ro && values.length < max && (
        <div>
          <Button variant="ghost" onClick={() => onChange([...values, ""])}>
            Add {noun.toLowerCase()}
          </Button>
        </div>
      )}
      {ro && values.length === 0 && <p className="muted">None</p>}
    </Group>
  );
}

const asIdeas = (v: string) => v.split(",").map((s) => s.trimStart());

function Ideas({ label, values, onChange }: { label: string; values: string[]; onChange: (v: string[]) => void }) {
  return (
    <Field label={label} optional>
      {(p) => <input {...p} className="input" value={values.join(", ")} onChange={(e) => onChange(asIdeas(e.target.value))} />}
    </Field>
  );
}

/** A snippet shown with the question. Optional, so it starts as a button. */
function Snippet({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const ro = useContext(ReadOnly);
  const [shown, setShown] = useState(value.trim() !== "");
  if (!shown) return ro ? null : <div><Button variant="ghost" onClick={() => setShown(true)}>Add code snippet</Button></div>;
  return <CodeField label="Code snippet" optional value={value} onChange={onChange} />;
}

/* ---- marks and pickers ------------------------------------------------------------------- */

/** What Check said about a code task, in the words its picker entry uses. */
function RunMark({ status }: { status: string }) {
  return <Pill tone={status === "passed" ? "success" : "failed"}>{status === "passed" ? "Passes" : status === "compile_error" ? "Doesn't compile" : "Fails"}</Pill>;
}

function ProgramMark({ r }: { r: Program }) {
  return <Pill tone={r.compiled ? "success" : "failed"}>{r.compiled ? "Runs" : r.timed_out ? "Took too long" : "Doesn't compile"}</Pill>;
}

/**
 * One question or example at a time: a row of its siblings, the open one marked as current. Each entry's
 * name is its title; what Check said about it is its description. The row scrolls on its own on a phone.
 */
function Picker({ label, items, value, onChange, end }: { label: string; items: { key: string; name: string; text: ReactNode; mark?: ReactNode }[]; value: number; onChange: (i: number) => void; end?: ReactNode }) {
  const id = useId();
  return (
    <div className="ls-pick-row">
      <ul className="ls-pick" role="list" aria-label={label}>
        {items.map((it, i) => (
          <li key={it.key}>
            <button
              type="button"
              className="ls-pick-item"
              aria-current={i === value ? "true" : undefined}
              aria-label={it.name}
              aria-describedby={it.mark ? `${id}-${i}` : undefined}
              onClick={() => onChange(i)}
            >
              {it.text}
              {it.mark && (
                <span className="ls-pick-mark" id={`${id}-${i}`}>
                  {it.mark}
                </span>
              )}
            </button>
          </li>
        ))}
      </ul>
      {end}
    </div>
  );
}

/**
 * The Lesson tab's answer to "is this lesson ready to run?": each part with what is in it, one row each,
 * the row opens its tab. A part with something to fix says so, in the error language.
 */
function Contents({ d, problems, open }: { d: Draft; problems: Record<Tab, boolean>; open: (t: Tab) => void }) {
  const id = useId();
  const rows = TAB_ORDER.filter((t): t is Exclude<Tab, "lesson"> => t !== "lesson").map((t) => {
    if (t === "presentation") return { t, count: d.presentation?.count ?? 0, unit: "slide", items: d.presentation?.name ?? "" };
    if (t === "coding") return { t, count: d.coding.length, unit: "example", items: d.coding.map(exampleName).join(", ") };
    const list = d[t] as { title: string }[];
    return { t, count: list.length, unit: "question", items: list.map((q, n) => q.title.trim() || `Question ${n + 1}`).join(", ") };
  });
  return (
    <section className="ls-contents" aria-labelledby={id}>
      <h2 className="ls-contents-title" id={id}>
        Contents
      </h2>
      <ul className="ls-contents-list">
        {rows.map((row) => (
          <li key={row.t}>
            <button type="button" className="ls-contents-row" onClick={() => open(row.t)}>
              <span className="ls-contents-part">{TAB_LABEL[row.t]}</span>
              <span className={`ls-contents-count ${row.count ? "" : "muted"}`}>
                <span className="num">{row.count}</span> {row.count === 1 ? row.unit : `${row.unit}s`}
              </span>
              <span className="ls-contents-items">{row.items}</span>
              {problems[row.t] && <span className="ls-fix">Needs fixing</span>}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** How students get feedback on this question. The built-in lesson shows its mode as text. */
function ModeField({ kind, value, error, onChange }: { kind: TaskType; value: string; error?: string; onChange: (mode: string) => void }) {
  const ro = useContext(ReadOnly);
  return (
    <Group label="Feedback" error={error} className="ls-mode">
      {ro ? <p>{MODES[kind].find((m) => m.value === value)?.label ?? value}</p> : <Segmented label="Feedback" value={value} options={MODES[kind]} onChange={onChange} />}
    </Group>
  );
}

type Patch<T> = (patch: Partial<T>) => void;
const names = (q: CodeD) => q.tests.map((t) => t[0]);

function SnippetResult({ r, answer }: { r: Program & { matches_option?: string | null; matches_answer?: boolean }; answer?: boolean }) {
  return (
    <div className="ls-result" role="status">
      <div className="run-head">
        <h4 className="run-title">Code snippet</h4>
        <Pill tone={r.compiled ? "success" : "failed"}>{r.compiled ? "Runs" : r.timed_out ? "Took too long" : "Doesn't compile"}</Pill>
        {answer && r.compiled && (r.matches_answer ? <Pill tone="success">Prints the correct answer</Pill> : <Pill>{r.matches_option ? `Prints the option “${r.matches_option}”` : "Prints none of the options"}</Pill>)}
      </div>
      {r.compile_error && <pre className="board run-error">{r.compile_error}</pre>}
      {r.compiled && <pre className="board run-output">{r.output.trim() ? r.output : "(no output)"}</pre>}
    </div>
  );
}

function ChoiceFields({ q, set, errors, result }: { q: ChoiceD; set: Patch<ChoiceD>; errors: Errors; result?: Program & { matches_option: string | null; matches_answer: boolean } }) {
  const ro = useContext(ReadOnly);
  const radio = useId();
  const wrong = q.options.map((o, k) => ({ o: o.trim(), k })).filter((x) => x.o && x.k !== q.correct);
  const [notesOpen, setNotesOpen] = useState(q.notes.some((n) => n.trim()));
  const setOption = (k: number, v: string) => set({ options: q.options.map((x, i) => (i === k ? v : x)) });
  return (
    <>
      <Field label="Title" optional>{(p) => <input {...p} className="input" value={q.title} onChange={(e) => set({ title: e.target.value })} />}</Field>
      <Field label="Question" error={errors.prompt}>{(p) => <textarea {...p} className="textarea" rows={3} value={q.prompt} onChange={(e) => set({ prompt: e.target.value })} />}</Field>
      <Snippet value={q.code} onChange={(code) => set({ code })} />
      {result && <SnippetResult r={result} answer />}
      <Group label="Answer options" error={errors.options ?? errors.answer}>
        <div className="ls-options" role="radiogroup" aria-label="Correct option" aria-invalid={errors.options ?? errors.answer ? true : undefined}>
          <div className="ls-option-head" aria-hidden>
            <span>Correct</span>
            <span>Option</span>
          </div>
          {q.options.map((o, k) => (
            <div className="ls-option-row" key={k}>
              {/* The label is the 44px target around the radio; the radio keeps its own name. */}
              <label className="ls-correct">
                <input
                  type="radio"
                  name={radio}
                  checked={q.correct === k}
                  disabled={ro}
                  aria-label={`Option ${k + 1} is correct`}
                  onChange={() => set({ correct: k })}
                />
              </label>
              <input className="input" value={o} readOnly={ro} aria-label={`Option ${k + 1}`} onChange={(e) => setOption(k, e.target.value)} />
              {!ro && q.options.length > 2 && (
                <Button
                  variant="ghost"
                  aria-label={`Remove option ${k + 1}`}
                  onClick={() =>
                    set({
                      options: q.options.filter((_, i) => i !== k),
                      notes: q.notes.filter((_, i) => i !== k),
                      correct: q.correct === k ? 0 : q.correct > k ? q.correct - 1 : q.correct,
                    })
                  }
                >
                  Remove
                </Button>
              )}
            </div>
          ))}
        </div>
        {!ro && q.options.length < 6 && (
          <div>
            <Button variant="ghost" onClick={() => set({ options: [...q.options, ""], notes: [...q.notes, ""] })}>
              Add option
            </Button>
          </div>
        )}
      </Group>
      {wrong.length > 0 && (
        <details className="ls-disclosure" open={notesOpen} onToggle={(e) => setNotesOpen(e.currentTarget.open)}>
          <summary>Why students pick the wrong options (optional)</summary>
          <div className="ls-disclosure-body">
            {wrong.map(({ o, k }) => (
              <Field key={k} label={o}>
                {(p) => <input {...p} className="input" value={q.notes[k] ?? ""} onChange={(e) => set({ notes: q.notes.map((x, i) => (i === k ? e.target.value : x)) })} />}
              </Field>
            ))}
          </div>
        </details>
      )}
      <Ideas label="Key ideas a good reason mentions" values={q.key_ideas} onChange={(key_ideas) => set({ key_ideas })} />
      <Field label="Explanation" optional>{(p) => <textarea {...p} className="textarea" rows={3} value={q.explanation} onChange={(e) => set({ explanation: e.target.value })} />}</Field>
    </>
  );
}

function OpenFields({ q, set, errors, result }: { q: OpenD; set: Patch<OpenD>; errors: Errors; result?: Program }) {
  return (
    <>
      <Field label="Title" optional>{(p) => <input {...p} className="input" value={q.title} onChange={(e) => set({ title: e.target.value })} />}</Field>
      <Field label="Question" error={errors.prompt}>{(p) => <textarea {...p} className="textarea" rows={3} value={q.prompt} onChange={(e) => set({ prompt: e.target.value })} />}</Field>
      <Snippet value={q.code} onChange={(code) => set({ code })} />
      {result && <SnippetResult r={result} />}
      <Field label="Model answer" error={errors.model_answer}>
        {(p) => <textarea {...p} className="textarea" rows={4} value={q.model_answer} onChange={(e) => set({ model_answer: e.target.value })} />}
      </Field>
      <Ideas label="Key ideas a good answer mentions" values={q.key_ideas} onChange={(key_ideas) => set({ key_ideas })} />
    </>
  );
}

const dedent = (lines: string[]) => {
  const indents = lines.filter((l) => l.trim()).map((l) => /^\s*/.exec(l)![0].length);
  const cut = indents.length ? Math.min(...indents) : 0;
  return lines.map((l) => l.slice(cut)).join("\n").trim();
};

function CodeFields({ q, set, errors, result }: { q: CodeD; set: Patch<CodeD>; errors: Errors; result?: NonNullable<Verification["code"]>[number] }) {
  const ro = useContext(ReadOnly);
  const view = useRef<EditorView | null>(null);
  const gaps = gapLines(q.code);

  /** Marks the cursor's line as the gap. A line that has code in it moves to the solution field, unless that is filled in. */
  const insertGap = () => {
    const v = view.current;
    if (!v) return;
    const { doc, selection } = v.state;
    const first = doc.lineAt(selection.main.from);
    const last = doc.lineAt(selection.main.to);
    const lines = Array.from({ length: last.number - first.number + 1 }, (_, i) => doc.line(first.number + i).text);
    const hasCode = lines.some((l) => l.trim());
    if (hasCode && q.solution.trim()) {
      const at = last.to;
      const indent = /^\s*/.exec(first.text)![0];
      v.dispatch({ changes: { from: at, insert: `\n${indent}${GAP}` }, selection: { anchor: at + 1 + indent.length + GAP.length } });
    } else {
      const indent = /^\s*/.exec(first.text)![0];
      v.dispatch({ changes: { from: first.from, to: last.to, insert: indent + GAP }, selection: { anchor: first.from + indent.length + GAP.length } });
      if (hasCode) set({ solution: dedent(lines) });
    }
    v.focus();
  };

  const setTest = (i: number, k: number, value: string) =>
    set({ tests: q.tests.map((t, n) => (n === i ? (t.map((x, m) => (m === k ? value : x)) as [string, string, string]) : t)) });

  return (
    <>
      <Field label="Title" optional>{(p) => <input {...p} className="input" value={q.title} onChange={(e) => set({ title: e.target.value })} />}</Field>
      <Field label="Task" error={errors.prompt}>{(p) => <textarea {...p} className="textarea" rows={3} value={q.prompt} onChange={(e) => set({ prompt: e.target.value })} />}</Field>
      <div className="ls-gap-field">
        <CodeField label="Code with the gap" value={q.code} onChange={(code) => set({ code })} error={errors.code} viewRef={view} />
        {!ro && (
          <div className="ls-gap-bar">
            {gaps.length === 0 ? (
              <Button onClick={insertGap}>Insert gap</Button>
            ) : (
              <span className="muted" role="status">{gaps.length === 1 ? `Gap on line ${gaps[0]}` : `Gaps on lines ${gaps.join(", ")}`}</span>
            )}
          </div>
        )}
      </div>
      <Field label="Line that fills the gap" error={errors.solution}>
        {(p) => <textarea {...p} className="textarea ls-mono" rows={Math.min(5, Math.max(1, q.solution.split("\n").length))} value={q.solution} onChange={(e) => set({ solution: e.target.value })} />}
      </Field>
      <Group label="Tests" error={errors.tests}>
        <div className="ls-tests" role="group" aria-label="Test rows" aria-invalid={errors.tests ? true : undefined}>
          <div className="ls-tests-head" aria-hidden>
            <span>Name</span>
            <span>C# that returns the value</span>
            <span>Expected</span>
          </div>
          {q.tests.map((t, i) => (
            <div className="ls-tests-row" key={i}>
              <input className="input" value={t[0]} readOnly={ro} aria-label={`Test ${i + 1} name`} onChange={(e) => setTest(i, 0, e.target.value)} />
              <input className="input ls-mono" value={t[1]} readOnly={ro} aria-label={`Test ${i + 1} C#`} onChange={(e) => setTest(i, 1, e.target.value)} />
              <input className="input ls-mono" value={t[2]} readOnly={ro} aria-label={`Test ${i + 1} expected value`} onChange={(e) => setTest(i, 2, e.target.value)} />
              {!ro && q.tests.length > 1 && (
                <Button variant="ghost" aria-label={`Remove test ${i + 1}`} onClick={() => set({ tests: q.tests.filter((_, n) => n !== i) })}>
                  Remove
                </Button>
              )}
            </div>
          ))}
        </div>
        {!ro && (
          <div>
            <Button variant="ghost" onClick={() => set({ tests: [...q.tests, ["", "", ""]] })}>
              Add test
            </Button>
          </div>
        )}
      </Group>
      {/* What Check found sits right under the tests it ran, not after the hints. */}
      {result && result.solution && (
        <div className="ls-result" tabIndex={-1} data-invalid={result.status !== "passed" ? "true" : undefined}>
          <RunResult tests={names(q).filter((n) => n.trim())} result={result.solution} />
          {result.gap_empty?.status === "passed" && <p className="form-error">These tests pass with the gap left empty. Add a test that needs the solution.</p>}
        </div>
      )}
      <TextList label="Hints" noun="Hint" values={q.hints} onChange={(hints) => set({ hints })} max={5} optional />
    </>
  );
}

/* ---- the editor ------------------------------------------------------------------------ */

type Errors = Record<string, string>;
type Message = { tone: "ok" | "error"; text: string } | null;
type Tab = "lesson" | "presentation" | "coding" | TaskType;
/** The tabs that show one question or example at a time. */
type Picked = Exclude<Tab, "lesson" | "presentation">;
/** Where a problem is: a tab, and the question or example in it. */
type Spot = { tab: Tab; index: number };

const TAB_ORDER: Tab[] = ["lesson", "presentation", "coding", ...TYPES];
const TAB_LABEL: Record<Tab, string> = { lesson: "Lesson", presentation: "Presentation", coding: "Live coding", ...TYPE_LABEL };
const MAX_EXAMPLES = 20;
const PREFIX = "ls";

/** Errors of one question, with the "tasks.code.2." prefix cut off. */
const forQuestion = (errors: Errors, kind: TaskType, i: number): Errors => {
  const prefix = `tasks.${kind}.${i}.`;
  return Object.fromEntries(Object.entries(errors).filter(([k]) => k.startsWith(prefix)).map(([k, v]) => [k.slice(prefix.length), v]));
};

/** Errors of one example ("code", "title", "id"). The first example also answers for the legacy "coding.code". */
const forExample = (errors: Errors, i: number): Errors => {
  const prefix = `coding.examples.${i}.`;
  const mine = Object.fromEntries(Object.entries(errors).filter(([k]) => k.startsWith(prefix)).map(([k, v]) => [k.slice(prefix.length), v]));
  if (i === 0 && errors["coding.code"] && !mine.code) mine.code = errors["coding.code"];
  return mine;
};

/** Every place the server found a problem, in the order of the tabs and then of the questions. */
function spotsOf(errs: Errors, v: Verification | null, examples: CodingExample[]): Spot[] {
  const out: Spot[] = [];
  for (const path of Object.keys(errs)) {
    const ex = /^coding\.examples\.(\d+)\./.exec(path);
    const q = /^tasks\.(choice|open|code)(?:\.(\d+)\.)?/.exec(path);
    if (ex) out.push({ tab: "coding", index: Number(ex[1]) });
    else if (path === "presentation") out.push({ tab: "presentation", index: 0 });
    else if (path.startsWith("coding")) out.push({ tab: "coding", index: 0 });
    else if (q) out.push({ tab: q[1] as TaskType, index: Number(q[2] ?? 0) });
    else out.push({ tab: "lesson", index: 0 });
  }
  if (v) {
    for (const r of v.coding_examples ?? []) {
      const at = examples.findIndex((e) => e.id === r.id);
      if (!r.compiled) out.push({ tab: "coding", index: at >= 0 ? at : r.index });
    }
    if (!v.coding_examples && v.coding && !v.coding.compiled) out.push({ tab: "coding", index: 0 });
    for (const c of v.code ?? []) if (c.status !== "passed") out.push({ tab: "code", index: c.index });
  }
  return out.sort((a, b) => TAB_ORDER.indexOf(a.tab) - TAB_ORDER.indexOf(b.tab) || a.index - b.index);
}

const newExampleId = (taken: CodingExample[]) => {
  for (;;) {
    const id = `example-${Math.random().toString(36).slice(2, 10)}`;
    if (!taken.some((e) => e.id === id)) return id;
  }
};
const exampleName = (e: CodingExample, i: number) => e.title.trim() || `Example ${i + 1}`;

function useElapsed(active: boolean) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (!active) return setSeconds(0);
    const start = Date.now();
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  return seconds;
}

function Editor({ initial, lessonId, builtin, onCreated }: { initial: Draft; lessonId: string | null; builtin: boolean; onCreated: (id: string) => void }) {
  const [d, setD] = useState<Draft>(initial);
  const [savedId, setSavedId] = useState(lessonId);
  const [errors, setErrors] = useState<Errors>({});
  const [message, setMessage] = useState<Message>(null);
  const [results, setResults] = useState<Results | null>(null);
  const [busy, setBusy] = useState<"save" | "check" | null>(null);
  const [tab, setTab] = useState<Tab>("lesson");
  // The open question of each type and the open example: kept while the teacher moves between tabs.
  const [sel, setSel] = useState<Record<Picked, number>>({ coding: 0, choice: 0, open: 0, code: 0 });
  const [focusErrors, setFocusErrors] = useState(0);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<number | null>(null);
  const [removingQ, setRemovingQ] = useState<{ kind: TaskType; i: number } | null>(null);
  const stash = useRef<Partial<Record<TaskType, unknown[]>>>({});
  const seconds = useElapsed(busy !== null);
  // A new lesson starts in its Title; coming back to the Lesson tab later leaves the focus on the tab.
  const titleFirst = useRef(!lessonId && !builtin);
  useEffect(() => {
    titleFirst.current = false;
  }, []);

  const body = useMemo(() => toBody(d), [d]);
  const fingerprint = useMemo(() => JSON.stringify(body), [body]);
  const [savedPrint, setSavedPrint] = useState(fingerprint);
  const dirty = fingerprint !== savedPrint;
  const [leaving, setLeaving] = useState<(() => void) | null>(null);

  // Slides: an upload lands in the draft when the server has made the pictures. Remove keeps the deck
  // here (a deck never changes on the server), so Bring them back can put it back until the next upload.
  const removedDeck = useRef<Deck | null>(null);
  const upload = useSlideUpload((presentation) => {
    removedDeck.current = null;
    edit({ presentation }, ["presentation"]);
  });
  const removeDeck = () => {
    removedDeck.current = d.presentation;
    upload.dismiss();
    edit({ presentation: null }, ["presentation"]);
  };
  const restoreDeck = () => {
    const presentation = removedDeck.current;
    removedDeck.current = null;
    upload.dismiss();
    edit({ presentation }, ["presentation"]);
  };
  // Slides on their way count as unsaved work: leaving would drop them.
  const unsaved = dirty || upload.stage !== null;

  useEffect(() => {
    if (!unsaved || builtin) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsaved, builtin]);

  // In-app navigation (links, back) asks first while there is unsaved work.
  useEffect(() => {
    if (!unsaved || builtin) return;
    setNavigationBlocker((go) => setLeaving(() => go));
    return () => setNavigationBlocker(null);
  }, [unsaved, builtin]);

  const clearErrors = useCallback((...paths: string[]) => {
    setErrors((prev) => {
      if (!paths.some((p) => p in prev)) return prev;
      const next = { ...prev };
      for (const p of paths) delete next[p];
      return next;
    });
  }, []);

  const edit = (patch: Partial<Draft>, clear: string[] = []) => {
    setD((p) => ({ ...p, ...patch }));
    clearErrors(...clear);
    setMessage(null);
  };

  const editQuestion = <K extends TaskType>(kind: K, i: number, patch: Partial<QuestionOf[K]>) => {
    setD((p) => ({ ...p, [kind]: (p[kind] as QuestionOf[K][]).map((q, n) => (n === i ? { ...q, ...patch } : q)) }) as Draft);
    const keys = Object.keys(patch).flatMap((k) => (k === "options" || k === "correct" ? ["options", "answer"] : k === "tests" ? ["tests"] : [k]));
    clearErrors(...keys.map((k) => `tasks.${kind}.${i}.${k}`));
    setMessage(null);
  };

  /* Examples: renamed and edited in place; adding, moving and removing renumbers them, so their errors go until the next Check. */
  const editExample = (i: number, patch: Partial<CodingExample>) => {
    setD((p) => ({ ...p, coding: p.coding.map((e, n) => (n === i ? { ...e, ...patch } : e)) }));
    clearErrors(...Object.keys(patch).flatMap((k) => [`coding.examples.${i}.${k}`, ...(k === "title" ? [`coding.examples.${i}.id`] : []), ...(i === 0 && k === "code" ? ["coding.code"] : [])]));
    setMessage(null);
  };
  const reshapeExamples = (coding: CodingExample[], open: number) => {
    setD((p) => ({ ...p, coding }));
    setSel((s) => ({ ...s, coding: open }));
    setErrors((prev) => Object.fromEntries(Object.entries(prev).filter(([k]) => !k.startsWith("coding"))));
    setMessage(null);
  };
  const addExample = () => {
    if (d.coding.length >= MAX_EXAMPLES) return;
    reshapeExamples([...d.coding, { id: newExampleId(d.coding), title: `Example ${d.coding.length + 1}`, code: "" }], d.coding.length);
  };
  const moveExample = (i: number, by: -1 | 1) => {
    const j = i + by;
    if (j < 0 || j >= d.coding.length) return;
    const next = [...d.coding];
    [next[i], next[j]] = [next[j], next[i]];
    reshapeExamples(next, j);
  };
  const removeExample = (i: number) => {
    if (d.coding.length <= 1) return;
    reshapeExamples(
      d.coding.filter((_, n) => n !== i),
      Math.min(i, d.coding.length - 2),
    );
  };

  const removeType = (kind: TaskType) => {
    stash.current[kind] = d[kind];
    setD((p) => ({ ...p, [kind]: [] }));
    setErrors((prev) => Object.fromEntries(Object.entries(prev).filter(([k]) => !k.startsWith(`tasks.${kind}`))));
    setMessage(null);
  };
  const addType = (kind: TaskType) => {
    const restored = stash.current[kind];
    setD((p) => ({ ...p, [kind]: restored ?? [blank[kind]()] }) as Draft);
    setSel((s) => ({ ...s, [kind]: 0 }));
    delete stash.current[kind];
    setMessage(null);
  };

  /* Questions: adding, moving and removing renumbers them, so their errors go until the next Check. */
  const reshapeQuestions = (kind: TaskType, list: unknown[], open: number) => {
    setD((p) => ({ ...p, [kind]: list }) as Draft);
    setSel((s) => ({ ...s, [kind]: open }));
    setErrors((prev) => Object.fromEntries(Object.entries(prev).filter(([k]) => !k.startsWith(`tasks.${kind}`))));
    setMessage(null);
  };
  const addQuestion = (kind: TaskType) => {
    if (d[kind].length >= MAX_QUESTIONS) return;
    reshapeQuestions(kind, [...d[kind], blank[kind]()], d[kind].length);
  };
  const moveQuestion = (kind: TaskType, i: number, by: -1 | 1) => {
    const j = i + by;
    if (j < 0 || j >= d[kind].length) return;
    const next: unknown[] = [...d[kind]];
    [next[i], next[j]] = [next[j], next[i]];
    reshapeQuestions(kind, next, j);
  };
  const removeQuestion = (kind: TaskType, i: number) => {
    if (d[kind].length <= 1) return;
    reshapeQuestions(
      kind,
      d[kind].filter((_: unknown, n: number) => n !== i),
      Math.min(i, d[kind].length - 2),
    );
  };

  /** Opens the tab and the question or example of the first problem, then puts the focus on its field. */
  const showProblems = (errs: Errors, v: Verification | null, examples: CodingExample[]) => {
    const first = spotsOf(errs, v, examples)[0];
    if (first) {
      setTab(first.tab);
      if (first.tab !== "lesson" && first.tab !== "presentation") setSel((s) => ({ ...s, [first.tab]: first.index }));
    }
    setFocusErrors((n) => n + 1);
  };

  // The field to fix may be a code editor that is still loading: look again for a few frames.
  useEffect(() => {
    if (!focusErrors) return;
    let frame = 0;
    let tries = 0;
    const find = () => {
      const panel = document.getElementById(`${PREFIX}-panel`);
      const target = panel?.querySelector<HTMLElement>("[aria-invalid='true'], [data-invalid='true']");
      const focusable = target && (target.matches("input, textarea, [tabindex]") ? target : target.querySelector<HTMLElement>("input:not([disabled]), textarea, .cm-content"));
      if (focusable || tries++ > 30) {
        (target ?? panel)?.scrollIntoView({ block: "center", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
        (focusable ?? panel)?.focus({ preventScroll: true });
        return;
      }
      frame = requestAnimationFrame(find);
    };
    find();
    return () => cancelAnimationFrame(frame);
  }, [focusErrors]);

  const snapshots = (b: Lesson) => ({
    coding: JSON.stringify(b.coding),
    ...Object.fromEntries((b.coding.examples ?? []).map((e) => [`coding.${e.id}`, JSON.stringify(e)])),
    ...Object.fromEntries(TYPES.flatMap((kind) => b.tasks[kind].map((q, i) => [`${kind}.${i}`, JSON.stringify(q)]))),
  });
  const keep = (b: Lesson, v: Verification) => setResults({ v, snaps: snapshots(b) });

  const fail = (e: unknown, fallback: string, sent: Lesson) => {
    if (!(e instanceof ApiError)) return setMessage({ tone: "error", text: fallback });
    const errs = (e.data?.errors as Errors | undefined) ?? {};
    const v = (e.data?.verification as Verification | undefined) ?? null;
    setErrors(errs);
    if (v && !v.unavailable) keep(sent, v);
    setMessage({ tone: "error", text: e.message });
    showProblems(errs, v && !v.unavailable ? v : null, sent.coding.examples ?? []);
  };

  const summary = (v: Verification, sent: Lesson) => {
    const tasks = v.code ?? [];
    const broken = (v.coding_examples ?? []).filter((r) => !r.compiled);
    if (broken.length === 1) {
      const at = (sent.coding.examples ?? []).findIndex((e) => e.id === broken[0].id);
      return `The live-coding example “${at >= 0 ? exampleName(sent.coding.examples![at], at) : broken[0].id}” doesn't compile.`;
    }
    if (broken.length > 1) return `${broken.length} live-coding examples don't compile.`;
    if (!v.coding_examples && v.coding && !v.coding.compiled) return "The live-coding program doesn't compile.";
    if (tasks.length === 0) return "Nothing to run in the code tasks.";
    const bad = tasks.filter((c) => c.status !== "passed").length;
    return bad ? `${bad} of ${tasks.length} solutions fail their tests.` : `All ${tasks.length} solutions pass their tests.`;
  };

  const check = async () => {
    setBusy("check");
    setMessage(null);
    const sent = body;
    try {
      const res = await api<{ errors: Errors; verification: Verification | null }>("/api/teacher/lessons/check", { body: sent });
      setErrors(res.errors);
      if (Object.keys(res.errors).length) {
        setMessage({ tone: "error", text: "Fix the highlighted fields." });
        showProblems(res.errors, null, sent.coding.examples ?? []);
      } else if (res.verification?.unavailable) {
        setMessage({ tone: "error", text: res.verification.unavailable });
      } else if (res.verification) {
        keep(sent, res.verification);
        setMessage({ tone: res.verification.ok ? "ok" : "error", text: summary(res.verification, sent) });
        if (!res.verification.ok) showProblems({}, res.verification, sent.coding.examples ?? []);
      }
    } catch (e) {
      fail(e, "We couldn't check the lesson. Try again.", sent);
    } finally {
      setBusy(null);
    }
  };

  const save = async () => {
    setBusy("save");
    setMessage(null);
    const sent = body;
    try {
      const res = await api<{ id: string; verification: Verification }>(savedId ? `/api/teacher/lessons/${enc(savedId)}` : "/api/teacher/lessons", {
        method: savedId ? "PUT" : "POST",
        body: sent,
      });
      setErrors({});
      keep(sent, res.verification);
      setSavedPrint(JSON.stringify(sent));
      setMessage({ tone: "ok", text: `Saved. ${summary(res.verification, sent)}` });
      if (!savedId) {
        setSavedId(res.id);
        onCreated(res.id);
      }
    } catch (e) {
      fail(e, "We couldn't save the lesson. Try again.", sent);
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    if (!savedId) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await api(`/api/teacher/lessons/${enc(savedId)}`, { method: "DELETE" });
      setSavedPrint(fingerprint);
      navigate("/teach/lessons", false, true);
    } catch (e) {
      setDeleteError(e instanceof ApiError ? e.message : "We couldn't delete the lesson. Try again.");
      setDeleting(false);
    }
  };

  /* What the last Check or Save said, for the parts that haven't changed since. */
  const fresh = (key: string, part: string) => (results && results.snaps[key] === part ? results.v : null);
  const resultFor = <K extends "choice" | "open" | "code">(kind: K, i: number) => {
    const v = fresh(`${kind}.${i}`, JSON.stringify(body.tasks[kind][i]));
    return (v?.[kind] as { index: number }[] | undefined)?.find((r) => r.index === i);
  };
  const examples = body.coding.examples ?? [];
  const exampleResult = (i: number): Program | undefined => {
    const e = examples[i];
    if (!e) return undefined;
    const v = fresh(`coding.${e.id}`, JSON.stringify(e));
    if (!v) return undefined;
    return v.coding_examples ? v.coding_examples.find((r) => r.id === e.id) : i === 0 ? v.coding : undefined;
  };

  /* Marks: fields to fix first, then what Check ran. The same mark on the picker entry and, summed up, on the tab. */
  const questionFix = (kind: TaskType, i: number) => Object.keys(forQuestion(errors, kind, i)).length;
  const questionFails = (kind: TaskType, i: number) => kind === "code" && (resultFor("code", i) as NonNullable<Verification["code"]>[number] | undefined)?.status !== undefined && (resultFor("code", i) as NonNullable<Verification["code"]>[number]).status !== "passed";
  const markFor = (kind: TaskType, i: number): ReactNode => {
    const n = questionFix(kind, i);
    if (n) return <span className="ls-fix">{n} to fix</span>;
    const run = kind === "code" ? (resultFor("code", i) as NonNullable<Verification["code"]>[number] | undefined) : undefined;
    return run ? <RunMark status={run.status} /> : null;
  };
  const exampleFix = (i: number) => Object.keys(forExample(errors, i)).length;
  const exampleMark = (i: number): ReactNode => {
    const n = exampleFix(i);
    if (n) return <span className="ls-fix">{n} to fix</span>;
    const r = exampleResult(i);
    return r ? <ProgramMark r={r} /> : null;
  };
  const tabProblem: Record<Tab, boolean> = {
    lesson: Object.keys(errors).some((k) => k !== "presentation" && !k.startsWith("coding") && !k.startsWith("tasks.")),
    presentation: !!errors.presentation || !!upload.failure,
    coding: !!errors["coding.examples"] || d.coding.some((_, i) => exampleFix(i) > 0 || exampleResult(i)?.compiled === false),
    ...(Object.fromEntries(TYPES.map((kind) => [kind, !!errors[`tasks.${kind}`] || d[kind].some((_, i) => questionFix(kind, i) > 0 || questionFails(kind, i))])) as Record<TaskType, boolean>),
  };

  // The h1 names the lesson (DESIGN.md: the title row's noun is the object's name); the Title field edits it.
  const heading = d.title.trim() || (savedId ? "Untitled lesson" : "New lesson");
  const problemCount = Object.keys(errors).length;
  // Not while slides are on their way: they aren't in the saved lesson yet.
  const showOk = message?.tone === "ok" && !dirty && upload.stage === null;

  const ex = Math.min(sel.coding, d.coding.length - 1);
  const example = d.coding[ex];
  const exErrors = forExample(errors, ex);
  const exResult = exampleResult(ex);

  const panel = (): ReactNode => {
    if (tab === "lesson")
      return (
        <div className="ls-panel-body ls-lesson">
          <div className="ls-meta">
            <Field label="Title" error={errors.title}>
              {(p) => <input {...p} className="input" value={d.title} autoFocus={titleFirst.current} autoComplete="off" onChange={(e) => edit({ title: e.target.value }, ["title"])} />}
            </Field>
            <Field label="Topic" optional>
              {(p) => <input {...p} className="input" value={d.topic} autoComplete="off" onChange={(e) => edit({ topic: e.target.value })} />}
            </Field>
          </div>
          <Contents d={d} problems={tabProblem} open={setTab} />
        </div>
      );

    if (tab === "presentation")
      return (
        <div className="ls-panel-body">
          <SlidesPanel
            deck={d.presentation}
            readOnly={builtin}
            upload={upload}
            error={errors.presentation}
            onRemove={removeDeck}
            onRestore={removedDeck.current ? restoreDeck : undefined}
          />
        </div>
      );

    if (tab === "coding")
      return (
        <div className="ls-split">
          <Picker
            label="Examples"
            value={ex}
            onChange={(i) => setSel((s) => ({ ...s, coding: i }))}
            items={d.coding.map((e, i) => ({ key: e.id, name: exampleName(e, i), text: <><span className="ls-pick-n num" aria-hidden>{i + 1}</span><span className="ls-pick-name">{exampleName(e, i)}</span></>, mark: exampleMark(i) }))}
            end={!builtin && d.coding.length < MAX_EXAMPLES && <Button variant="ghost" onClick={addExample}>Add example</Button>}
          />
          <div className="ls-split-main">
          {errors["coding.examples"] && <p className="form-error ls-panel-error">{errors["coding.examples"]}</p>}
          <div className="ls-panel-body ls-fields" key={example.id}>
            <div className="ls-example-head">
              <Field label="Example title" error={exErrors.title ?? exErrors.id}>
                {(p) => <input {...p} className="input" value={example.title} autoComplete="off" maxLength={80} onChange={(e) => editExample(ex, { title: e.target.value })} />}
              </Field>
              {!builtin && (
                <div className="ls-example-actions">
                  <Button variant="ghost" onClick={() => moveExample(ex, -1)} disabled={ex === 0}>
                    Move earlier
                  </Button>
                  <Button variant="ghost" onClick={() => moveExample(ex, 1)} disabled={ex === d.coding.length - 1}>
                    Move later
                  </Button>
                  {d.coding.length > 1 && (
                    <Button variant="ghost" onClick={() => setRemoving(ex)}>
                      Remove example
                    </Button>
                  )}
                </div>
              )}
            </div>
            <CodeField label="Starting code" value={example.code} tall onChange={(code) => editExample(ex, { code })} error={exErrors.code} />
            {exResult && (
              <div className="ls-result" role="status">
                <div className="run-head">
                  <h4 className="run-title">Program</h4>
                  <ProgramMark r={exResult} />
                </div>
                {exResult.compile_error && <pre className="board run-error">{exResult.compile_error}</pre>}
                {exResult.compiled && <pre className="board run-output">{exResult.output.trim() ? exResult.output : "(no output)"}</pre>}
              </div>
            )}
          </div>
          </div>
        </div>
      );

    const kind = tab;
    const list = d[kind] as { title: string; mode: string }[];
    if (list.length === 0)
      return (
        <div className="ls-panel-body">
          {errors[`tasks.${kind}`] && <p className="form-error">{errors[`tasks.${kind}`]}</p>}
          <div className="empty ls-slot">
            <p>No {TYPE_LABEL[kind].toLowerCase()} questions.</p>
            {!builtin && <Button onClick={() => addType(kind)}>{stash.current[kind] ? "Bring them back" : "Add a question"}</Button>}
          </div>
        </div>
      );
    const i = Math.min(sel[kind], list.length - 1);
    const qErrors = forQuestion(errors, kind, i);
    const r = resultFor(kind, i);
    return (
      <div className="ls-split">
        <Picker
          label="Questions"
          value={i}
          onChange={(n) => setSel((s) => ({ ...s, [kind]: n }))}
          items={list.map((q, n) => ({
            key: String(n),
            name: q.title.trim() ? `Question ${n + 1}: ${q.title.trim()}` : `Question ${n + 1}`,
            text: q.title.trim() ? <><span className="ls-pick-n num" aria-hidden>{n + 1}</span><span className="ls-pick-name">{q.title.trim()}</span></> : <span className="ls-pick-name">Question {n + 1}</span>,
            mark: markFor(kind, n),
          }))}
          end={
            !builtin && (
              <>
                {list.length < MAX_QUESTIONS && (
                  <Button variant="ghost" onClick={() => addQuestion(kind)}>
                    Add question
                  </Button>
                )}
                <Button variant="ghost" className="ls-remove-type" onClick={() => removeType(kind)}>
                  Remove this task type
                </Button>
              </>
            )
          }
        />
        <div className="ls-split-main">
        {errors[`tasks.${kind}`] && <p className="form-error ls-panel-error">{errors[`tasks.${kind}`]}</p>}
        <div className="ls-panel-body ls-fields" key={`${kind}.${i}`}>
          <div className="ls-example-head">
            <ModeField kind={kind} value={list[i].mode} error={qErrors.mode} onChange={(mode) => editQuestion(kind, i, { mode } as Partial<QuestionOf[typeof kind]>)} />
            {!builtin && list.length > 1 && (
              <div className="ls-example-actions">
                <Button variant="ghost" onClick={() => moveQuestion(kind, i, -1)} disabled={i === 0}>
                  Move earlier
                </Button>
                <Button variant="ghost" onClick={() => moveQuestion(kind, i, 1)} disabled={i === list.length - 1}>
                  Move later
                </Button>
                <Button variant="ghost" onClick={() => setRemovingQ({ kind, i })}>
                  Remove question
                </Button>
              </div>
            )}
          </div>
          {kind === "choice" && <ChoiceFields q={list[i] as ChoiceD} errors={qErrors} result={r as (Program & { matches_option: string | null; matches_answer: boolean }) | undefined} set={(p) => editQuestion("choice", i, p)} />}
          {kind === "open" && <OpenFields q={list[i] as OpenD} errors={qErrors} result={r as Program | undefined} set={(p) => editQuestion("open", i, p)} />}
          {kind === "code" && <CodeFields q={list[i] as CodeD} errors={qErrors} result={r as NonNullable<Verification["code"]>[number] | undefined} set={(p) => editQuestion("code", i, p)} />}
        </div>
        </div>
      </div>
    );
  };

  return (
    <ReadOnly.Provider value={builtin}>
      {/* The lesson's name, then one bar with the six parts and Check and Save (it sticks under the top bar),
          then the one part that is open. Below 1100px Check and Save stick to the bottom of the screen. */}
      <div className="ls-editor">
        <div className="page-head ls-editor-head">
          <div className="page-title">
            <Breadcrumbs trail={[{ to: "/teach/lessons", label: "Lessons" }]} current={heading} />
            <div className="ls-head-title">
              <h1>{heading}</h1>
              {builtin && <Pill>Built in, read only</Pill>}
            </div>
          </div>
          {builtin ? (
            <Link to={`/teach/lessons/new?from=${enc(BUILTIN_ID)}`} className="btn btn-primary">
              Duplicate
            </Link>
          ) : (
            savedId && (
              <Button variant="ghost" className="ls-delete" onClick={() => setConfirmDelete(true)} disabled={busy !== null}>
                Delete lesson
              </Button>
            )
          )}
        </div>

        <div className="ls-bar">
          <Tabs
            prefix={PREFIX}
            label="Lesson parts"
            value={tab}
            onChange={setTab}
            items={TAB_ORDER.map((t) => ({
              id: t,
              label: TAB_LABEL[t],
              count: t === "lesson" ? undefined : t === "presentation" ? (d.presentation?.count ?? 0) : t === "coding" ? d.coding.length : d[t].length,
              problem: tabProblem[t],
            }))}
          />
          {!builtin && (
            <div className="ls-actions">
              <div className="ls-status">
                {busy ? (
                  // The pressed button spins; this line says what is happening and for how long.
                  <p role="status">
                    <span>
                      {busy === "save" ? "Compiling and testing, then saving" : "Compiling and testing"}… <span className="num">{seconds}</span> s
                    </span>
                  </p>
                ) : message?.tone === "error" ? (
                  <p className="form-error" role="alert">
                    {problemCount > 0 && message.text === "Fix the highlighted fields." ? `Fix the ${plural(problemCount, "highlighted field")}.` : message.text}
                  </p>
                ) : showOk ? (
                  <p className="status-ok" role="status">
                    {message?.text}
                  </p>
                ) : dirty ? (
                  <p className="muted" role="status">
                    Unsaved changes
                  </p>
                ) : null}
              </div>
              <div className="ls-actions-buttons">
                <Button onClick={check} busy={busy === "check"} disabled={busy === "save"}>
                  Check
                </Button>
                <Button variant="primary" onClick={save} busy={busy === "save"} disabled={busy === "check"}>
                  Save
                </Button>
              </div>
            </div>
          )}
        </div>

        <TabPanel prefix={PREFIX} value={tab} className="panel ls-panel">
          <div className="ls-form" inert={busy !== null}>
            {panel()}
          </div>
        </TabPanel>

        <ConfirmDialog
          open={removing !== null}
          title={`Remove ${removing !== null && d.coding[removing] ? exampleName(d.coding[removing], removing) : "this example"}?`}
          confirm="Remove example"
          onConfirm={() => {
            if (removing !== null) removeExample(removing);
            setRemoving(null);
          }}
          onCancel={() => setRemoving(null)}
        >
          Its program goes from this lesson when you save. Lectures already started keep their copy.
        </ConfirmDialog>

        <ConfirmDialog
          open={removingQ !== null}
          title={`Remove question ${removingQ ? removingQ.i + 1 : ""}?`}
          confirm="Remove question"
          onConfirm={() => {
            if (removingQ) removeQuestion(removingQ.kind, removingQ.i);
            setRemovingQ(null);
          }}
          onCancel={() => setRemovingQ(null)}
        >
          It goes from this lesson when you save. Lectures already started keep their copy.
        </ConfirmDialog>

        <ConfirmDialog
          open={leaving !== null}
          title="Leave without saving?"
          confirm="Leave"
          cancel="Keep editing"
          onConfirm={() => {
            const go = leaving;
            setLeaving(null);
            go?.();
          }}
          onCancel={() => setLeaving(null)}
        >
          Your changes to {d.title || "this lesson"} are lost.
        </ConfirmDialog>

        <ConfirmDialog
          open={confirmDelete}
          title="Delete this lesson?"
          confirm="Delete lesson"
          busy={deleting}
          error={deleteError}
          onConfirm={remove}
          onCancel={() => {
            setConfirmDelete(false);
            setDeleteError(null);
          }}
        >
          {d.title || "This lesson"} and its questions are removed. This can't be undone.
        </ConfirmDialog>
      </div>
    </ReadOnly.Provider>
  );
}
