"""The survey in the last part of the lecture: one short form per participant about the lecture as a whole.

How well the student followed the live coding (1-5), how useful the highlight-to-explain answers were
(1-5, or None when they didn't use it). Then the exercises, each asked only of a student it applies to (see
`asks`) and stored as None (or "" for text) when not asked: "I liked the exercises", "Having to explain my
answer made me think more about it", "The AI feedback helped me understand what was right or wrong in my
answer" and "I trusted the AI feedback" (1-5, strongly disagree to strongly agree), which they preferred
of just picking an answer and explaining it and getting AI feedback, and what they would change about
the AI feedback (optional text). Last, whether students should be able to turn off
sharing their activity with the teacher (the Share my activity switch), and a comment.

Responses from before 2026-10-31 also rated each feedback condition the student met and picked the one
they preferred per kind of task; those are stored under `conditions` and `preferred` and still summed in
`results`. New responses store both empty. Answers from students who turned sharing off are kept:
answering is explicit and voluntary, not activity tracking, and they are the ones whose view of the
switch matters most.
"""

import json

from fastapi import HTTPException

from . import db, lessons, moderation

CONDITION_LABELS = {
    "choice": {"plain": "Just pick an answer", "explain": "Pick and say why", "explain_ai": "Pick, say why, get AI feedback"},
    "open": {
        "teacher_only": "Answer for the teacher",
        "ai": "Answer and get AI feedback",
        "teacher_ai": "Answer and get feedback the teacher checked",
    },
    "code": {
        "no_help": "Code without help",
        "ai_hints": "Code with AI hints",
        "ask_teacher": "Code and ask the teacher",
        "teacher_ai": "Code and get feedback the teacher checked",
    },
}
SWITCH = ("yes", "no", "dont_mind")
PREFER = ("just_pick", "explain_ai", "no_preference")
MAX_COMMENT = 1000
NOT_OPEN = "The survey isn't open."


def _require_open(p: dict) -> None:
    if p["session"]["part"] != "survey":
        raise HTTPException(409, NOT_OPEN)


def questions(conn, p: dict) -> dict:
    """SurveyQuestions: whether this participant has sent theirs, and which exercise questions they're asked."""
    _require_open(p)
    return {"submitted": submitted(conn, p["id"]), "asks": asks(conn, p["id"])}


# The modes of a choice question that make the student say why they picked their answer.
REASON_MODES = ("explain", "explain_ai")


def asks(conn, pid: int) -> dict:
    """Which exercise questions apply to this participant: `exercises` once they opened a task, `explain`
    once they opened a choice question that wanted a reason, `ai_feedback` once AI feedback reached them
    (inline after checking or answering, a feedback message drafted by the AI, or an AI hint), `compare`
    once they opened both a choice question in `plain` mode and one in `explain_ai` mode."""
    started = conn.execute(
        "SELECT a.type, a.condition FROM assignments a JOIN progress g ON g.participant_id = a.participant_id AND g.position = a.position "
        "WHERE a.participant_id = ? AND g.started_at IS NOT NULL",
        (pid,),
    ).fetchall()
    choice = {r["condition"] for r in started if r["type"] == "choice"}
    return {
        "exercises": bool(started),
        "explain": bool(choice & set(REASON_MODES)),
        "ai_feedback": _got_ai_feedback(conn, pid),
        "compare": {"plain", "explain_ai"} <= choice,
    }


def _got_ai_feedback(conn, pid: int) -> bool:
    if conn.execute(
        "SELECT 1 FROM messages WHERE participant_id = ? AND kind = 'feedback' AND source IN ('ai', 'ai_approved') "
        "UNION ALL SELECT 1 FROM hints_given WHERE participant_id = ? AND source = 'ai' LIMIT 1",
        (pid, pid),
    ).fetchone():
        return True
    rows = conn.execute(
        "SELECT result FROM submissions WHERE participant_id = ? AND flagged = 0 AND kind IN ('check', 'answer') AND result LIKE '%feedback%'",
        (pid,),
    )
    return any(((db.loads(r["result"]) or {}).get("feedback") or {}).get("source") == "ai" for r in rows)


def _invalid(message: str):
    return HTTPException(422, message)


def _rating(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 5


def _clean(conn, p: dict, answers) -> dict:
    """The answers as they will be stored, or a 422 saying what is wrong."""
    if not isinstance(answers, dict):
        raise _invalid("Answer the survey.")
    if answers.get("switch") not in SWITCH:
        raise _invalid("Answer the question about the switch.")
    if not _rating(answers.get("followed_live")):
        raise _invalid("Rate how well you followed the live coding from 1 to 5.")
    if "explain_useful" not in answers or not (answers["explain_useful"] is None or _rating(answers["explain_useful"])):
        raise _invalid("Rate the explanations from 1 to 5, or say you didn't use them.")
    asked = asks(conn, p["id"])
    if asked["exercises"] and not _rating(answers.get("exercises_liked")):
        raise _invalid("Answer whether you liked the exercises, from 1 to 5.")
    if asked["explain"] and not _rating(answers.get("explain_made_think")):
        raise _invalid("Answer whether explaining made you think more, from 1 to 5.")
    if asked["compare"] and answers.get("prefer") not in PREFER:
        raise _invalid("Answer which kind of question you preferred.")
    # AI feedback can reach a student after their form opened (the teacher sends a group's feedback late),
    # so a form that didn't show these questions may leave them out.
    ai = {}
    if asked["ai_feedback"]:
        for key, what in (("ai_helped", "whether the AI feedback helped"), ("ai_trusted", "whether you trusted the AI feedback")):
            ai[key] = answers.get(key)
            if not (ai[key] is None or _rating(ai[key])):
                raise _invalid(f"Answer {what}, from 1 to 5.")
        ai["ai_change"] = _text(conn, answers.get("ai_change"), "What a student would change about the AI feedback on lecture exercises")
    comment = _text(conn, answers.get("comment"), "Feedback on the lecture exercises")
    return {
        "conditions": {}, "preferred": {}, "switch": answers["switch"],
        "followed_live": answers["followed_live"], "explain_useful": answers["explain_useful"],
        "exercises_liked": answers["exercises_liked"] if asked["exercises"] else None,
        "explain_made_think": answers["explain_made_think"] if asked["explain"] else None,
        "ai_helped": ai.get("ai_helped"), "ai_trusted": ai.get("ai_trusted"), "ai_change": ai.get("ai_change", ""),
        "prefer": answers["prefer"] if asked["compare"] else None,
        "comment": comment,
    }


def _text(conn, value, context: str) -> str:
    """An optional free-text answer, trimmed; "" when left out. A flagged one is stored empty rather than
    refused: the form still counts."""
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > MAX_COMMENT:
        raise _invalid(f"Keep each written answer to {MAX_COMMENT} characters or fewer.")
    value = value.strip()
    return "" if value and moderation.flagged(conn, value, context) else value


def submit(conn, p: dict, answers: dict) -> None:
    _require_open(p)
    data = _clean(conn, p, answers)
    conn.execute(
        "INSERT INTO survey_responses (participant_id, data, created_at) VALUES (?, ?, ?) "
        "ON CONFLICT (participant_id) DO UPDATE SET data = excluded.data, created_at = excluded.created_at",
        (p["id"], json.dumps(data), db.now()),
    )


def submitted(conn, pid: int) -> bool:
    return conn.execute("SELECT 1 FROM survey_responses WHERE participant_id = ?", (pid,)).fetchone() is not None


def responses(conn, session_id: int, *, sharing_only: bool = False) -> list[dict]:
    """[{"participant_id", "sharing", **data}] in submission order. Everyone who answered, unless `sharing_only`."""
    rows = conn.execute(
        "SELECT r.participant_id, p.sharing, r.data FROM survey_responses r JOIN participants p ON p.id = r.participant_id "
        f"WHERE p.session_id = ?{' AND p.sharing = 1' if sharing_only else ''} ORDER BY r.created_at, r.participant_id",
        (session_id,),
    )
    return [{"participant_id": r["participant_id"], "sharing": bool(r["sharing"]), **json.loads(r["data"])} for r in rows]


def _mean(values):
    return round(sum(values) / len(values), 2) if values else None


def results(conn, session_id: int) -> dict:
    """Summary.survey: means per condition, preference counts per type, the switch, comments. Everyone who
    answered, sharing or not (see the module docstring)."""
    given = responses(conn, session_id)
    # Only older responses rated the conditions (see the module docstring); a session without them has none.
    rated = {key for r in given for key in r["conditions"]}
    conditions = []
    for t, cs in lessons.CONDITIONS.items():
        for c in cs:
            rs = [r["conditions"][f"{t}:{c}"] for r in given if f"{t}:{c}" in r["conditions"]]
            if f"{t}:{c}" in rated:
                conditions.append({
                    "type": t, "condition": c, "label": CONDITION_LABELS[t][c], "n": len(rs),
                    "helpful": _mean([r["helpful"] for r in rs]), "liked": _mean([r["liked"] for r in rs]),
                })
    picked = {t for r in given for t in r["preferred"]}
    preferred = {t: {c: sum(1 for r in given if r["preferred"].get(t) == c) for c in cs} for t, cs in lessons.CONDITIONS.items() if t in picked}
    return {
        "answered": len(given),
        "conditions": conditions,
        "preferred": preferred,
        "switch": {s: sum(1 for r in given if r["switch"] == s) for s in SWITCH},
        "lecture": _lecture(given),
        "prefer": {k: sum(1 for r in given if r.get("prefer") == k) for k in PREFER},
        "ai_changes": [r["ai_change"] for r in given if r.get("ai_change")],
        "comments": [r["comment"] for r in given if r["comment"]],
    }


# The 1-5 questions every response since 2026-11-02 has (None where not asked), in the order the form asks them.
RATINGS = ("followed_live", "explain_useful", "exercises_liked", "explain_made_think", "ai_helped", "ai_trusted")


def _lecture(given: list[dict]) -> dict:
    """The mean and count of each rating. Responses from before a question was asked lack its key, and a
    question not asked of a student is None; neither counts. `explain_useful` is None also for a student who
    didn't use the explanations, counted in `unused`."""
    out = {}
    for key in RATINGS:
        values = [r[key] for r in given if r.get(key) is not None]
        out[key] = {"n": len(values), "mean": _mean(values)}
    out["explain_useful"]["unused"] = sum(1 for r in given if "explain_useful" in r and r["explain_useful"] is None)
    return out
