/* Shapes of the HTTP API. The block under "Contracts" is copied from
   .superpowers/sdd/2026-10-15-aita-lecture-session/contracts.md; keep them in step with backend/app.py. */

export type Part = "lobby" | "presentation" | "coding" | "tasks" | "survey" | "closed";
export type TaskType = "choice" | "open" | "code";

/** GET /api/me, POST /api/join, PUT /api/me/sharing */
export type Me = { name: string; sharing: boolean; session: { id: number; title: string; part: Part } };

/** GET /api/teacher/me */
export type TeacherMe = { ai: boolean; provider: string };

/** GET /api/teacher/lessons */
export type LessonListItem = { id: string; title: string; topic: string; builtin: boolean; archived: boolean; counts: { choice: number; open: number; code: number };
  /** How many sessions were run from it. */
  sessions: number };
/** GET /api/teacher/sessions. `with_lesson`: archived because its lesson is (restore the lesson to bring it back). */
export type PastSession = { id: number; title: string; created_at: number; closed_at: number | null; participants: number; archived: boolean; with_lesson: boolean };

/** Lesson JSON (GET/PUT /api/teacher/lessons/{id}) */
/** `mode`: the feedback the question runs under (CONDITIONS in backend/lessons.py); the server fills it in. */
export type ChoiceQ = { mode?: string; title: string; prompt: string; code?: string; options: string[]; answer: string; misconceptions: Record<string, string>; key_ideas: string[]; explanation: string };
export type OpenQ = { mode?: string; title: string; prompt: string; code?: string; model_answer: string; key_ideas: string[] };
export type CodeQ = { mode?: string; title: string; prompt: string; code: string; solution: string; tests: [string, string, string][]; hints: string[] };
export type CodingExample = { id: string; title: string; code: string };
/** A lesson's slides: an uploaded deck (POST /api/teacher/slides), its file's name and how many slides it has. */
export type Deck = { deck: string; name: string; count: number };
export type Lesson = { id?: string; title: string; topic: string; presentation?: Deck | null; coding: { code: string; examples?: CodingExample[] }; tasks: { choice: ChoiceQ[]; open: OpenQ[]; code: CodeQ[] }; builtin?: boolean };
/** POST /api/teacher/slides: the deck, and its slides' width over height. */
export type UploadedDeck = Deck & { aspect: number };

// ---- Contracts --------------------------------------------------------------

/** Where feedback came from: the AI, the teacher's prepared notes (rule-based, no AI), the teacher, or the AI's draft the teacher sent unchanged. */
export type Source = "ai" | "notes" | "teacher" | "ai_approved";
export type Feedback = { verdict?: "solid" | "partly" | "off"; feedback: string; source: Source };
export type RunResult = { status: "passed" | "failed" | "compile_error" | "timeout"; tests: { name: string; passed: boolean; message: string | null }[]; compile_error: string | null; output: string };
export type Message = { id: number; position: number | null; kind: "feedback" | "help_reply" | "on_my_way"; text: string; source: string; created_at: number; read: boolean };
export type TaskView = {
  position: number; total: number; type: "choice" | "open" | "code"; condition: string;
  title: string; prompt: string; code: string | null;            // choice/open snippet; for code: null
  options?: string[];                                            // choice
  gap?: { before: string; after: string; indent: string; line: number };  // code; line = 1-based gap line
  tests?: string[];                                              // code: test names
  allows: { reason: boolean; reason_required: boolean; hints: boolean; help: boolean; explain: boolean };
  state: { done: boolean; answer: string | null; reason: string | null; draft: string | null; correct: boolean | null;
           feedback: Feedback | null; last_run: RunResult | null; hints: { text: string; source: string }[];
           hint_count: number; help: { status: "open" | "answered" } | null; waiting: boolean;
           /** Code: a run or submit passed. A code task can be done (handed in) without passing. */
           passed: boolean };
  messages: Message[];
};
export type StudentState = { part: Part; title: string; name: string; sharing: boolean;
  coding: CodingStudentView | null;
  presentation: ClassPresentation | null;
  /** Only a slide's drawings; live coding's are for the projector. */
  drawings: Drawings | null;
  tasks: { total: number; done: number; current: number;
           items: { position: number; type: string; done: boolean; status: "passed" | "correct" | "submitted" | "done" | null }[] } | null;
  survey_done: boolean; unread: Message[] };
/** One shape of the live drawing. Points are fractions of the surface (the slide picture, or the projector's screen); `color` is one of four hex values (backend/live.py). */
export type InkItem = { id: string; tool: "rect" | "ellipse" | "arrow" | "line" | "dashed" | "pen"; color: string; points: [number, number][] };
/** The shapes on what the room is looking at: `surface` is "slide:N" (N counts from 0) or "coding". */
export type Drawings = { surface: string; items: InkItem[] };
/** The slides as the projector and the students get them: no file name, no notes. `slide` counts from 0. */
export type ClassPresentation = { deck: string; count: number; slide: number };
/** The teacher's side of the slides: the file's name, and the speaker notes of each slide ("" where it has none). */
export type TeacherPresentation = ClassPresentation & { name: string; notes: string[] };
export type CodingStudentView = { code: string; output: { stdout: string; compile_error: string | null } | null;
  ask: { no: number; prompt: string; after_line: number; open: boolean; max_lines: number } | null; mine: string | null; spotlight: string | null; used: string | null };
export type Tile = { id: number; name: string; position: number; total: number; done: number; type: string; condition: string;
  status: "working" | "stuck" | "done" | "needs_you" | "idle";
  /** The title of the question the student is on (positions are shuffled per student). */
  title: string };
export type SessionView = { session: { id: number; title: string; join_code: string; part: string; created_at: number; join_url: string };
  room: { joined: number; not_sharing: number; done: number; stuck: number; needs_you: number };
  tiles: Tile[];
  questions: QuestionLive[];
  help: { id: number; participant_id: number; name: string; position: number; title: string; message: string | null; code: string | null; created_at: number }[];
  feedback: { type: string; variant: number; title: string; waiting: number;
              groups: { id: number; label: string; reason: string; draft: string; count: number; status: string; examples: string[] }[] }[];
  explained: { term: string; count: number }[]; hidden: number;
  coding: TeacherCodingView; survey: { submitted: number; joined: number };
  /** The slides the session started with; null when its lesson had none (then there is no Presentation part). */
  presentation: TeacherPresentation | null;
  drawings: Drawings | null;
  ai: boolean };
/** One question in the exercises: sharing students on it now (stuck: of those, stuck or asking for help), done with it,
 * and for a code task the heat map of its code (only lines with activity; `ms` is caret and pointer time). */
export type QuestionLive = { type: TaskType; variant: number; title: string; on_it: number; stuck: number; done: number; code: string | null;
  heat: { line: number; ms: number; edits: number; rewrites: number }[] };
/** What the class highlighted in the live code to have explained: still in the code, most asked first. */
export type Explained = { selection: string; count: number; line: number; lines: number };
export type TeacherCodingView = { active_example_id: string; examples: { id: string; title: string }[]; revision: number; code: string; output: CodingStudentView["output"]; ask: CodingStudentView["ask"]; answers: number; hidden: number;
  groups: { code: string; count: number; spotlight: boolean; used: boolean }[];
  /** checked: what `works` rests on. "ai": the model judged it; "compiled": it was only compiled (yes = compiles); "none": unchecked. */
  ai_groups: { label: string; why: string; works: "yes" | "no" | "maybe"; bug: string | null; rank: number; rank_reason: string; students: number; example: string;
               checked: "ai" | "compiled" | "none" }[] | null;
  explained: Explained[] };
export type ParticipantDetail = { id: number; name: string; sharing: boolean; position: number;
  tasks: { position: number; type: string; condition: string; title: string; done: boolean; attempts: number; hints: number; help: boolean; last: string | null }[];
  summary: { text: string; provider: string } | null };
/** `asks`: which exercise questions apply to this student (they opened a task; a choice question wanted a reason; AI feedback
 * reached them; they met both a plain and an explain-and-AI choice question). */
export type SurveyQuestions = { submitted: boolean; asks: { exercises: boolean; explain: boolean; ai_feedback: boolean; compare: boolean } };
export type Prefer = "just_pick" | "explain_ai" | "no_preference";
export type QuestionAnswers = { type: TaskType; variant: number; title: string; started: number; done: number;
  first_try: { correct: number; of: number } | null;
  options: { option: string; correct: boolean; first: number; final: number }[] | null;
  texts: { condition: string; text: string }[] };
export type Summary = { session: SessionView["session"]; participants: number;
  slots: { type: string; condition: string; started: number; done: number; median_ms: number | null; hints: number; help: number; explains: number;
           ai_fallbacks: number | null }[];
  explained: { term: string; count: number }[]; errors: { message: string; count: number }[];
  survey: { answered: number; conditions: { type: string; condition: string; label: string; n: number; helpful: number | null; liked: number | null }[];
            preferred: Record<string, Record<string, number>>; switch: { yes: number; no: number; dont_mind: number };
            lecture: { followed_live: Mean; explain_useful: Mean & { unused: number }; exercises_liked: Mean; explain_made_think: Mean; ai_helped: Mean; ai_trusted: Mean };
            prefer: Record<Prefer, number>; ai_changes: string[];
            comments: string[] };
  sharing: { ever_off: number; off_at_end: number; changes: number; off_in: Record<Exclude<Part, "closed">, number> };
  answers: QuestionAnswers[];
  note: { text: string; provider: string; created_at: number } | null };
export type ProjectorView = { session: null } | { session: { title: string; join_code: string; part: string; join_url: string };
  joined: number; coding: CodingStudentView & { answers: number }; presentation: ClassPresentation | null; drawings: Drawings | null;
  tasks: { done_all: number; joined: number }; survey: { submitted: number; joined: number } };

/** A survey question's mean of 5 and how many answered it. */
export type Mean = { n: number; mean: number | null };

/** Survey POST body. */
export type SurveyAnswers = {
  switch: "yes" | "no" | "dont_mind";
  /** 1-5. */
  followed_live: number;
  /** 1-5, or null: didn't use the explanations. */
  explain_useful: number | null;
  /** 1-5 each (strongly disagree to strongly agree), or null when the question wasn't asked (see SurveyQuestions.asks). */
  exercises_liked: number | null;
  explain_made_think: number | null;
  ai_helped: number | null;
  ai_trusted: number | null;
  /** null when not asked. */
  prefer: Prefer | null;
  /** Optional: what they would change about the AI feedback. */
  ai_change: string;
  comment: string;
};
