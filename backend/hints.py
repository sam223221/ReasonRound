"""Hints for code tasks in the `ai_hints` condition: AI-written when the AI is set up, else the teacher's.

AI hints are written for the student's current attempt (their code, their last test run,
the hints they already had), so each one goes a step further. Guardrail: a hint that
names the correct option or quotes the reference solution is thrown away and the teacher's
next hint is used instead. Research on hint ladders (feedback ladders; guarded tutors) points
the same way: nudge, never hand over the answer.
"""

import json
import re

from . import ai, db

AI_HINT_LIMIT = 3

STUDENT_SYSTEM = """You are a teaching assistant for an introductory C# object-oriented programming course.
Write ONE hint for a student who is stuck. At most 30 words, plain text.
Never give the answer: never name the correct option, never write solution code.
Ask a guiding question or point at the concept that matters, using what the student has tried.
Each hint should go one step further than the hints they already had."""

TEACHER_SYSTEM = """You help a teacher of an introductory C# object-oriented programming course write hints.
Write ONE hint that students who are stuck will see. At most 30 words, plain text.
Don't give the answer away: no correct option, no solution code. Point at the idea, or ask a guiding question.
If hints already exist, write the next step: a little more specific than the last one."""


def ai_available() -> bool:
    return ai.available()


def limit(exercise: dict) -> int:
    """How many hints a student can ask for: the teacher's list, or at least three when the AI writes them."""
    return max(len(exercise["hints"]), AI_HINT_LIMIT) if ai.available() else len(exercise["hints"])


def given(conn, participant_id: int, position: int) -> list[dict]:
    return [
        {"text": r["text"], "source": r["source"]}
        for r in conn.execute(
            "SELECT text, source FROM hints_given WHERE participant_id = ? AND position = ? ORDER BY id", (participant_id, position)
        )
    ]


def leaks(exercise: dict, hint: str) -> bool:
    """True when a hint gives the answer away."""
    text = re.sub(r"\s+", " ", hint.lower())
    if exercise["kind"] == "choice":
        answer = exercise["answer"]
        # An answer that is also a word in the code (the answer "animal", the class Animal) is
        # only a giveaway written exactly as the answer; naming the class is fine.
        if answer.lower() in (exercise.get("code") or "").lower():
            return bool(re.search(rf"(?<![\w]){re.escape(answer)}(?![\w])", re.sub(r"\s+", " ", hint)))
        answer = answer.lower()
        # Short answers like "2" would match everywhere; check them as whole words.
        return bool(re.search(rf"(?<![\w]){re.escape(answer)}(?![\w])", text)) if len(answer) <= 3 else answer in text
    solution = [re.sub(r"\s+", " ", l.strip().lower()) for l in exercise.get("solution", "").splitlines()]
    starter = {re.sub(r"\s+", " ", l.strip().lower()) for l in exercise.get("starter", "").splitlines()}
    return any(len(l) >= 12 and l not in starter and l in text for l in solution)


def _clean(text: str) -> str:
    text = text.strip().strip('"').strip()
    text = re.sub(r"^(hint\s*\d*\s*:\s*)", "", text, flags=re.I)
    return text[:300]


def next_hint(conn, participant_id: int, position: int, exercise: dict, attempt: dict) -> dict | None:
    """The next hint for this student on this task, or None when they've had them all.

    With AI, the hint is written for the student's attempt; if it gives the answer away, or the AI
    is down, the teacher's next hint is used instead.
    """
    had = given(conn, participant_id, position)
    if len(had) >= limit(exercise):
        return None
    teacher_next = exercise["hints"][min(len(had), len(exercise["hints"]) - 1)] if exercise["hints"] else None
    hint = None
    if ai.available():
        payload = {
            "task": exercise["prompt"],
            "kind": "write C#",
            "code_shown": exercise.get("code") or exercise.get("starter"),
            "options": exercise.get("options"),
            "teacher_hints": exercise["hints"],
            "concept": exercise["concept"],
            "hints_already_given": [h["text"] for h in had],
            "student_attempt": attempt,
        }
        try:
            text = _clean(ai.complete(STUDENT_SYSTEM, json.dumps(payload, ensure_ascii=False), 200, timeout=ai.TIMEOUT))
            if text and not leaks(exercise, text):
                hint = {"text": text, "source": "ai"}
        except ai.SummaryError:
            pass
    if hint is None and teacher_next and (len(had) < len(exercise["hints"]) or not had):
        hint = {"text": teacher_next, "source": "teacher"}
    if hint is None:
        return None
    conn.execute(
        "INSERT INTO hints_given (participant_id, position, text, source, created_at) VALUES (?, ?, ?, ?, ?)",
        (participant_id, position, hint["text"], hint["source"], db.now()),
    )
    return hint


def suggest_for_teacher(exercise: dict, existing: list[str]) -> dict:
    """A hint the teacher can accept or edit. Raises ai.SummaryError without AI."""
    if not ai_available():
        raise ai.SummaryError(ai.NOT_SET_UP)
    payload = {k: exercise.get(k) for k in ("title", "concept", "prompt", "code", "options", "answer", "lines", "starter", "explanation") if exercise.get(k)}
    payload["hints_already_written"] = [h for h in existing if h.strip()]
    text = _clean(ai.complete(TEACHER_SYSTEM, json.dumps(payload, ensure_ascii=False), 200))
    if not text:
        raise ai.SummaryError("The AI didn't suggest anything. Try again.")
    return {"hint": text, "gives_answer_away": leaks(exercise, text) if exercise.get("kind") else False}
