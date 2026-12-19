/* Where a live-coding answer goes: after line `afterLine` (1-based) of the teacher's code.
   The same rule as backend/livecoding.py `insert_after`, so the student's screen, the teacher's
   "Use" and the backend's compile check all put the line in the same place. */

const LEVEL = "    ";

/** Lines a student can write for an ask: 5 unless the teacher gives more, at most 30 (backend/livecoding.py). */
export const ANSWER_LINES = 5;
export const ANSWER_LINES_LIMIT = 30;

/** The indentation of a line inserted after `anchor`: the same as it, or one level deeper after "{". */
export function answerIndent(anchor: string): string {
  const indent = anchor.slice(0, anchor.length - anchor.trimStart().length);
  return anchor.trim().endsWith("{") ? indent + LEVEL : indent;
}

/** The code split around the inserted line: `before + indent + line + after`. */
export function splitAfter(code: string, afterLine: number) {
  const lines = code.split("\n");
  const at = Math.max(0, Math.min(afterLine, lines.length));
  const rest = lines.slice(at);
  return {
    before: lines.slice(0, at).join("\n") + "\n",
    indent: answerIndent(lines[at - 1] ?? ""),
    after: rest.length ? "\n" + rest.join("\n") : "",
  };
}

/** `answer`'s lines as they read once inserted after `anchor` (blank lines stay blank). */
export function indentAnswer(anchor: string, answer: string): string {
  const indent = answerIndent(anchor);
  return answer
    .replace(/\r\n?/g, "\n")
    .replace(/^\n+|\n+$/g, "")
    .split("\n")
    .map((l) => (l.trim() ? indent + l : l))
    .join("\n");
}

/* A string or char literal (kept as typed), a run of whitespace, or any other single character. */
const PIECE = /"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\s+|[\s\S]/g;
const wordy = (ch: string) => /[\p{L}\p{N}_]/u.test(ch);

/**
 * The same rule as backend/livecoding.py `normalise` (its tests list the cases): outside string and
 * char literals whitespace goes, except between two identifier or number characters, where it is one space.
 */
export function normaliseAnswer(code: string): string {
  let out = "";
  let space = false;
  for (const [piece] of code.trim().matchAll(PIECE)) {
    if (/^\s+$/.test(piece)) {
      space = true;
      continue;
    }
    if (space && out && wordy(out[out.length - 1]) && wordy(piece[0])) out += " ";
    space = false;
    out += piece;
  }
  return out;
}

/** Spacing that doesn't matter doesn't count: "Console.WriteLine( x );" and "Console.WriteLine(x);" are the same answer. */
export const sameAnswer = (a: string | null | undefined, b: string | null | undefined) => normaliseAnswer(a ?? "") === normaliseAnswer(b ?? "");
