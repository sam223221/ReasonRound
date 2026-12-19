import type { ChoiceQ, CodeQ, CodingExample, Deck, Lesson, OpenQ, TaskType } from "./types";

/** The feedback a question can run under (CONDITIONS in the backend). The first is a new question's: AI, no waiting. */
export const MODES: Record<TaskType, { value: string; label: string }[]> = {
  choice: [
    { value: "explain_ai", label: "Say why, AI feedback" },
    { value: "explain", label: "Say why" },
    { value: "plain", label: "Just pick" },
  ],
  open: [
    { value: "ai", label: "AI feedback" },
    { value: "teacher_ai", label: "AI feedback, teacher checks first" },
    { value: "teacher_only", label: "Teacher reads it" },
  ],
  code: [
    { value: "ai_hints", label: "AI hints" },
    { value: "no_help", label: "No help" },
    { value: "ask_teacher", label: "Ask the teacher" },
    { value: "teacher_ai", label: "AI feedback, teacher checks first" },
  ],
};
/** Per task type (MAX_QUESTIONS in the backend). */
export const MAX_QUESTIONS = 10;
export const GAP = "// ___";

/* The editor's working copy. It differs from the stored lesson where editing is easier that way:
   the correct option is an index (so renaming it keeps it correct) and the notes about wrong
   options sit next to their option instead of being keyed by its text. */
export type ChoiceD = { mode: string; title: string; prompt: string; code: string; options: string[]; correct: number; notes: string[]; key_ideas: string[]; explanation: string };
export type OpenD = { mode: string; title: string; prompt: string; code: string; model_answer: string; key_ideas: string[] };
export type CodeD = CodeQ & { mode: string };
export type Draft = { title: string; topic: string; presentation: Deck | null; coding: CodingExample[]; choice: ChoiceD[]; open: OpenD[]; code: CodeD[] };
export type QuestionOf = { choice: ChoiceD; open: OpenD; code: CodeD };

export const blank: { [K in TaskType]: () => QuestionOf[K] } = {
  choice: () => ({ mode: MODES.choice[0].value, title: "", prompt: "", code: "", options: ["", ""], correct: 0, notes: ["", ""], key_ideas: [], explanation: "" }),
  open: () => ({ mode: MODES.open[0].value, title: "", prompt: "", code: "", model_answer: "", key_ideas: [] }),
  code: () => ({ mode: MODES.code[0].value, title: "", prompt: "", code: "", solution: "", tests: [["", "", ""]], hints: [] }),
};

const fromChoice = (q: ChoiceQ): ChoiceD => {
  const options = q.options?.length ? q.options : ["", ""];
  return {
    mode: q.mode ?? MODES.choice[0].value,
    title: q.title ?? "",
    prompt: q.prompt ?? "",
    code: q.code ?? "",
    options,
    correct: Math.max(0, options.indexOf(q.answer)),
    notes: options.map((o) => (o === q.answer ? "" : (q.misconceptions ?? {})[o] ?? "")),
    key_ideas: q.key_ideas ?? [],
    explanation: q.explanation ?? "",
  };
};

export function toDraft(l: Lesson, copy: boolean): Draft {
  return {
    title: copy ? `${l.title} (copy)` : l.title,
    topic: l.topic ?? "",
    // A copy shows the same slides: a deck never changes, so both lessons can name it.
    presentation: l.presentation ? { deck: l.presentation.deck, name: l.presentation.name, count: l.presentation.count } : null,
    coding: l.coding?.examples?.length ? l.coding.examples.map((e) => ({ ...e })) : [{ id: "example-1", title: "Example 1", code: l.coding?.code ?? "" }],
    choice: (l.tasks?.choice ?? []).map(fromChoice),
    open: (l.tasks?.open ?? []).map((q) => ({ mode: q.mode ?? MODES.open[0].value, title: q.title ?? "", prompt: q.prompt ?? "", code: q.code ?? "", model_answer: q.model_answer ?? "", key_ideas: q.key_ideas ?? [] })),
    code: (l.tasks?.code ?? []).map((q) => ({ mode: q.mode ?? MODES.code[0].value, title: q.title ?? "", prompt: q.prompt ?? "", code: q.code ?? "", solution: q.solution ?? "", tests: q.tests?.length ? q.tests : [["", "", ""]], hints: q.hints ?? [] })),
  };
}

export const emptyDraft = (): Draft => ({ title: "", topic: "", presentation: null, coding: [{ id: "example-1", title: "Example 1", code: "" }], choice: [], open: [], code: [] });

const ideas = (list: string[]) => list.map((k) => k.trim()).filter(Boolean);
const named = (title: string, kind: string, i: number) => title.trim() || `${kind} ${i + 1}`;

const choiceBody = (q: ChoiceD, i: number): ChoiceQ => {
  const filled = q.options.map((text, k) => ({ text: text.trim(), k })).filter((o) => o.text);
  const answer = q.options[q.correct]?.trim() ?? "";
  return {
    mode: q.mode,
    title: named(q.title, "Question", i),
    prompt: q.prompt,
    ...(q.code.trim() ? { code: q.code } : {}),
    options: filled.map((o) => o.text),
    answer,
    misconceptions: Object.fromEntries(filled.filter((o) => o.k !== q.correct && q.notes[o.k]?.trim()).map((o) => [o.text, q.notes[o.k].trim()])),
    key_ideas: ideas(q.key_ideas),
    explanation: q.explanation,
  };
};

/** The lesson as the API stores it (the id travels in the URL). Empty option, key idea, hint and test rows are dropped; a blank title becomes "Question 2". */
export function toBody(d: Draft): Lesson {
  return {
    title: d.title,
    topic: d.topic,
    presentation: d.presentation,
    coding: { code: d.coding[0]?.code ?? "", examples: d.coding.map((e, i) => ({ ...e, title: e.title.trim() || `Example ${i + 1}` })) },
    tasks: {
      choice: d.choice.map(choiceBody),
      open: d.open.map((q, i): OpenQ => ({ mode: q.mode, title: named(q.title, "Question", i), prompt: q.prompt, ...(q.code.trim() ? { code: q.code } : {}), model_answer: q.model_answer, key_ideas: ideas(q.key_ideas) })),
      code: d.code.map((q, i): CodeQ => ({ ...q, title: named(q.title, "Question", i), tests: q.tests.filter((t) => t.some((x) => x.trim())), solution: q.solution.trim(), hints: q.hints.map((h) => h.trim()).filter(Boolean) })),
    },
  };
}

/** Line numbers (1-based) of every gap line in `code`. */
export const gapLines = (code: string) =>
  code.split("\n").flatMap((line, i) => (line.trim() === GAP ? [i + 1] : []));
