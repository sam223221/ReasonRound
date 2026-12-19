import type { Part, TaskType } from "./types";

export function plural(n: number, word: string, many = word + "s"): string {
  return `${n} ${n === 1 ? word : many}`;
}

export function minutes(ms: number | null | undefined): string {
  if (!ms) return "—";
  const m = ms / 60000;
  if (m < 1) return `${Math.round(ms / 1000)} s`;
  return m < 10 ? `${m.toFixed(1)} min` : `${Math.round(m)} min`;
}

export function clock(ms: number): string {
  const s = Math.max(0, Math.round(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** "just now", "4 min ago"… for a backend time (epoch seconds, as every time from the API is). */
export function ago(epochSeconds: number | null | undefined): string {
  if (!epochSeconds) return "—";
  const s = Date.now() / 1000 - epochSeconds;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return day(epochSeconds);
}

/** "15 Oct" for a backend time (epoch seconds). */
export function day(epochSeconds: number): string {
  return new Date(epochSeconds * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

/** "15 Oct, 10:12" for a backend time (epoch seconds). */
export function dayTime(epochSeconds: number): string {
  const d = new Date(epochSeconds * 1000);
  return `${day(epochSeconds)}, ${d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}`;
}

export const PART_LABEL: Record<Part, string> = {
  lobby: "Lobby",
  presentation: "Presentation",
  coding: "Live coding",
  tasks: "Exercises",
  survey: "Survey",
  closed: "Closed",
};

export const TYPE_LABEL: Record<TaskType, string> = { choice: "Multiple choice", open: "Open answer", code: "Code" };

/** Short names of the conditions for the teacher's screens (the students' survey uses longer ones). */
export const CONDITION_LABEL: Record<string, string> = {
  plain: "Plain",
  explain: "Say why",
  explain_ai: "Say why, AI feedback",
  teacher_only: "Teacher only",
  ai: "AI feedback",
  teacher_ai: "Teacher checks AI",
  no_help: "No help",
  ai_hints: "AI hints",
  ask_teacher: "Ask the teacher",
};

export const typeLabel = (t: string) => TYPE_LABEL[t as TaskType] ?? t;
