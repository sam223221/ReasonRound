import type { Feedback, Message } from "../lib/types";
import { RichText } from "./ui";

/** What the student is told about where a message came from. Truthful: the experiment compares these. */
export const SOURCE_LABEL: Record<string, string> = {
  ai: "AI",
  notes: "Prepared feedback",
  teacher: "Teacher",
  ai_approved: "AI, checked by the teacher",
};

const VERDICT_LABEL: Record<NonNullable<Feedback["verdict"]>, string> = {
  solid: "On track",
  partly: "Partly there",
  off: "Not there yet",
};

export const ON_MY_WAY = "The teacher is on the way.";

/** One message to the student: a white block behind an ink rule, the source after the text. */
export function Note({ text, source, verdict }: { text: string; source: string; verdict?: Feedback["verdict"] }) {
  return (
    <div className="st-note">
      {verdict && <p className="st-note-label">{VERDICT_LABEL[verdict]}</p>}
      <p className="st-note-text">
        <RichText text={text} />
      </p>
      <p className="st-note-source">{SOURCE_LABEL[source] ?? source}</p>
    </div>
  );
}

/** Feedback, help replies and "on the way" for one task, oldest first. */
export function Messages({ messages }: { messages: Message[] }) {
  if (!messages.length) return null;
  return (
    <div className="st-notes" aria-live="polite">
      {messages.map((m) =>
        m.kind === "on_my_way" ? (
          <div className="st-note" key={m.id}>
            <p className="st-note-text">{ON_MY_WAY}</p>
          </div>
        ) : (
          <Note key={m.id} text={m.text} source={m.source} />
        ),
      )}
    </div>
  );
}
