"""The exercise block: what each student sees for each of their tasks, and what they can do there.

Every student has ten tasks (see sessions.assignment), each under one feedback condition. This
module is where the conditions live: which buttons a task has, what checking or submitting does,
and what comes back. Text a student types is moderated before it is kept for anyone else.
"""

import json

from fastapi import HTTPException

from . import db, feedback, hints, lessons, live, livecoding, moderation, reasoning, runner, sessions, survey

NOT_ALLOWED = "Not available for this task."
MAX_REASON = 300
MAX_ANSWER = 600
MAX_LINE = 500
MAX_LINES = 5
MAX_HELP = 500


# ---- loading and gating --------------------------------------------------------


def _load(conn, p: dict, position: int, types: tuple[str, ...] | None = None) -> tuple[dict, dict]:
    """(assignment, question) for one of the student's tasks. 409 while the room isn't in the block,
    404 for a position they don't have, 403 when the task isn't one of `types`."""
    if p["session"]["part"] != "tasks":
        raise HTTPException(409, "The exercises aren't open.")
    row = conn.execute("SELECT * FROM assignments WHERE participant_id = ? AND position = ?", (p["id"], position)).fetchone()
    if not row:
        raise HTTPException(404, "That task doesn't exist.")
    a = dict(row)
    if types is not None and a["type"] not in types:
        raise HTTPException(403, NOT_ALLOWED)
    return a, sessions.question(sessions.lesson_of(p["session"]), a)


def _forbid_unless(ok: bool) -> None:
    if not ok:
        raise HTTPException(403, NOT_ALLOWED)


def allows(a: dict) -> dict:
    cond, kind = a["condition"], a["type"]
    reason = kind == "choice" and cond in ("explain", "explain_ai")
    return {
        "reason": reason,
        "reason_required": reason,
        "hints": kind == "code" and cond == "ai_hints",
        "help": kind == "code" and cond == "ask_teacher",
        "explain": not (kind == "code" and cond == "no_help"),
    }


def _touch(conn, pid: int, position: int) -> None:
    conn.execute(
        "INSERT INTO progress (participant_id, position, started_at) VALUES (?, ?, ?) "
        "ON CONFLICT (participant_id, position) DO UPDATE SET started_at = COALESCE(started_at, excluded.started_at)",
        (pid, position, db.now()),
    )


def _done(conn, pid: int, position: int) -> None:
    _touch(conn, pid, position)
    conn.execute(
        "UPDATE progress SET done_at = COALESCE(done_at, ?) WHERE participant_id = ? AND position = ?", (db.now(), pid, position)
    )


def _store(conn, pid: int, position: int, kind: str, *, answer=None, reason=None, correct=None, result=None, flagged=False) -> None:
    _touch(conn, pid, position)
    conn.execute(
        "INSERT INTO submissions (participant_id, position, kind, answer, reason, correct, result, flagged, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            pid, position, kind, answer, reason, None if correct is None else int(correct),
            None if result is None else json.dumps(result), int(flagged), db.now(),
        ),
    )


def _task_text(q: dict) -> str:
    return f"{q.get('title', '')}: {q['prompt']}"


def _moderated(conn, p: dict, position: int, kind: str, q: dict, text: str, *, answer=None, reason=None) -> None:
    """Hides off-topic text: stores it flagged and answers 422. Does nothing for fine text."""
    if not text or not moderation.flagged(conn, text, _task_text(q)):
        return
    _store(conn, p["id"], position, kind, answer=answer, reason=reason, flagged=True)
    conn.commit()  # the 422 below would roll the transaction back and the hidden text would be lost
    raise HTTPException(422, {"message": moderation.HIDDEN_MESSAGE, "flagged": True})


def _line(line: str | None, *, required: bool = True) -> str:
    line = (line or "").strip("\n").rstrip()
    if required and not line.strip():
        raise HTTPException(422, "Write your line first.")
    if len(line) > MAX_LINE:
        raise HTTPException(422, f"Keep it to {MAX_LINE} characters or fewer.")
    if line.count("\n") + 1 > MAX_LINES:
        raise HTTPException(422, f"Keep it to {MAX_LINES} lines or fewer.")
    return line


# ---- choice ----------------------------------------------------------------------


def _previous(conn, pid: int, position: int, kind: str) -> dict | None:
    """The student's last attempt at this task that got feedback, or None on a first try."""
    row = conn.execute(
        "SELECT answer, reason, result FROM submissions WHERE participant_id = ? AND position = ? AND kind = ? "
        "AND flagged = 0 AND result IS NOT NULL ORDER BY id DESC LIMIT 1",
        (pid, position, kind),
    ).fetchone()
    said = (json.loads(row["result"]).get("feedback") or {}) if row else {}
    if not said.get("feedback"):
        return None
    if kind == "check":
        return {"pick": row["answer"], "reason": row["reason"], "feedback": said["feedback"]}
    return {"answer": row["answer"], "feedback": said["feedback"]}


def check_choice(conn, p: dict, position: int, answer: str, reason: str | None) -> dict:
    a, q = _load(conn, p, position, ("choice",))
    cond = a["condition"]
    if answer not in q["options"]:
        raise HTTPException(422, "Pick one of the options.")
    reason = (reason or "").strip() if cond in ("explain", "explain_ai") else None
    if reason is not None:
        if not reason:
            raise HTTPException(422, "Say why in one line.")
        if len(reason) > MAX_REASON or "\n" in reason:
            raise HTTPException(422, f"Keep it to one line of {MAX_REASON} characters or fewer.")
        _moderated(conn, p, position, "check", q, reason, answer=answer, reason=reason)
    correct = answer == q["answer"]
    out: dict = {"correct": correct}
    if correct:
        out["explanation"] = q["explanation"]
    result = None
    if cond == "explain_ai":
        exercise = {k: q.get(k) for k in ("prompt", "code", "options", "answer", "explanation", "misconceptions", "key_ideas")}
        out["feedback"] = reasoning.feedback(exercise, answer, reason, previous=_previous(conn, p["id"], position, "check"))
        result = {"feedback": out["feedback"]}
    _store(conn, p["id"], position, "check", answer=answer, reason=reason, correct=correct, result=result)
    _done(conn, p["id"], position)  # one answer per task is what the experiment needs; the last one counts
    return out


# ---- open ------------------------------------------------------------------------


def answer_open(conn, p: dict, position: int, text: str) -> dict:
    a, q = _load(conn, p, position, ("open",))
    text = (text or "").strip()
    if not text:
        raise HTTPException(422, "Write your answer first.")
    if len(text) > MAX_ANSWER:
        raise HTTPException(422, f"Keep it to {MAX_ANSWER} characters or fewer.")
    _moderated(conn, p, position, "answer", q, text, answer=text)
    cond = a["condition"]
    out: dict = {"waiting": cond == "teacher_ai"}
    result = None
    if cond == "ai":
        out["feedback"] = feedback.open_feedback(q, text, previous=_previous(conn, p["id"], position, "answer"))
        result = {"feedback": out["feedback"]}
    _store(conn, p["id"], position, "answer", answer=text, result=result)
    _done(conn, p["id"], position)
    return out


# ---- code ------------------------------------------------------------------------


def _last_run(conn, pid: int, position: int) -> dict | None:
    row = conn.execute(
        "SELECT result FROM submissions WHERE participant_id = ? AND position = ? AND kind = 'run' AND flagged = 0 ORDER BY id DESC LIMIT 1",
        (pid, position),
    ).fetchone()
    return json.loads(row["result"]) if row and row["result"] else None


def run_code(conn, p: dict, position: int, line: str) -> dict:
    a, q = _load(conn, p, position, ("code",))
    line = _line(line)
    exercise = lessons.code_exercise(q, f"task-{position}")
    try:
        result = runner.run(exercise, lessons.fill_gap(q["code"], line))
    except runner.RunnerUnavailable as e:
        raise HTTPException(503, str(e)) from e
    passed = result["status"] == "passed"
    _store(conn, p["id"], position, "run", answer=line, correct=passed, result=result)
    conn.execute("UPDATE progress SET draft = ? WHERE participant_id = ? AND position = ?", (line, p["id"], position))
    if passed:
        _done(conn, p["id"], position)
    return result


def submit_code(conn, p: dict, position: int, line: str) -> dict:
    a, q = _load(conn, p, position, ("code",))
    line = _line(line)
    # The submitted line always carries a result, so the teacher can group lines by what they do:
    # the student's last run of this exact line, or a run now. No runner means no result, not a failed submit.
    last = conn.execute(
        "SELECT answer, result FROM submissions WHERE participant_id = ? AND position = ? AND kind = 'run' AND flagged = 0 ORDER BY id DESC LIMIT 1",
        (p["id"], position),
    ).fetchone()
    if last and last["answer"] == line and last["result"]:
        result = json.loads(last["result"])
    else:
        try:
            result = runner.run(lessons.code_exercise(q, f"task-{position}"), lessons.fill_gap(q["code"], line))
        except runner.RunnerUnavailable:
            result = None
    _store(conn, p["id"], position, "submit", answer=line, correct=None if result is None else result["status"] == "passed", result=result)
    conn.execute("UPDATE progress SET draft = ? WHERE participant_id = ? AND position = ?", (line, p["id"], position))
    _done(conn, p["id"], position)
    return {"waiting": a["condition"] == "teacher_ai", "result": result}


def _hint_payload(conn, p: dict, position: int, q: dict) -> dict:
    return {"hints": hints.given(conn, p["id"], position), "hint_count": hints.limit(lessons.code_exercise(q, f"task-{position}"))}


def hint(conn, p: dict, position: int, line: str | None) -> dict:
    a, q = _load(conn, p, position, ("code",))
    _forbid_unless(allows(a)["hints"])
    line = _line(line, required=False)
    exercise = lessons.code_exercise(q, f"task-{position}")
    last = _last_run(conn, p["id"], position)
    attempt = {
        "line": line,
        "last_run": last and {
            "status": last["status"],
            "compile_error": last["compile_error"],
            "failed_tests": [t["name"] for t in last["tests"] if not t["passed"]],
        },
    }
    hints.next_hint(conn, p["id"], position, exercise, attempt)
    return _hint_payload(conn, p, position, q)


def _open_help(conn, pid: int, position: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM help_requests WHERE participant_id = ? AND position = ? AND status = 'open' ORDER BY id DESC LIMIT 1", (pid, position)
    ).fetchone()
    return dict(row) if row else None


def ask_help(conn, p: dict, position: int, message: str, line: str | None) -> dict:
    a, q = _load(conn, p, position, ("code",))
    _forbid_unless(allows(a)["help"])
    message = (message or "").strip()
    if len(message) > MAX_HELP:
        raise HTTPException(422, f"Keep it to {MAX_HELP} characters or fewer.")
    if _open_help(conn, p["id"], position):
        return {"help": {"status": "open"}}
    # A flagged help message is stored as a flagged `answer` so it still counts as hidden.
    _moderated(conn, p, position, "answer", q, message, answer=message)
    if line is None:
        row = conn.execute("SELECT draft FROM progress WHERE participant_id = ? AND position = ?", (p["id"], position)).fetchone()
        line = row["draft"] if row else None
    code = _line(line, required=False) or None
    _touch(conn, p["id"], position)
    conn.execute(
        "INSERT INTO help_requests (session_id, participant_id, position, message, code, status, created_at) VALUES (?, ?, ?, ?, ?, 'open', ?)",
        (p["session"]["id"], p["id"], position, message or None, code, db.now()),
    )
    return {"help": {"status": "open"}}


# ---- what the student sees ---------------------------------------------------------


def _message(row) -> dict:
    return {
        "id": row["id"], "position": row["position"], "kind": row["kind"], "text": row["text"],
        "source": row["source"], "created_at": row["created_at"], "read": row["read_at"] is not None,
    }


def _messages(conn, pid: int, position: int) -> list[dict]:
    return [_message(r) for r in conn.execute("SELECT * FROM messages WHERE participant_id = ? AND position = ? ORDER BY id", (pid, position))]


def _task_state(conn, a: dict, p: dict, q: dict, messages: list[dict]) -> dict:
    pid, position = p["id"], a["position"]
    progress = conn.execute("SELECT done_at, draft FROM progress WHERE participant_id = ? AND position = ?", (pid, position)).fetchone()
    subs = conn.execute(
        "SELECT * FROM submissions WHERE participant_id = ? AND position = ? AND flagged = 0 ORDER BY id", (pid, position)
    ).fetchall()
    submitted = [s for s in subs if s["kind"] in ("check", "answer", "submit")]
    last = submitted[-1] if submitted else None
    checked = [s for s in subs if s["correct"] is not None]
    passed = a["type"] == "code" and any(s["correct"] for s in subs if s["kind"] in ("run", "submit"))
    fb = None
    for s in reversed(subs):
        stored = json.loads(s["result"]).get("feedback") if s["result"] and s["kind"] in ("check", "answer") else None
        if stored:
            fb = stored
            break
    approved = [m for m in messages if m["kind"] == "feedback"]
    if approved:
        fb = {"feedback": approved[-1]["text"], "source": approved[-1]["source"]}
    allow = allows(a)
    teacher_ai_sent = any(s["kind"] in ("answer", "submit") for s in subs) and a["condition"] == "teacher_ai"
    help_row = conn.execute(
        "SELECT status FROM help_requests WHERE participant_id = ? AND position = ? ORDER BY id DESC LIMIT 1", (pid, position)
    ).fetchone()
    return {
        "done": bool(progress and progress["done_at"]),
        "answer": last["answer"] if last else None,
        "reason": last["reason"] if last and last["kind"] == "check" else None,
        "draft": progress["draft"] if progress else None,
        "correct": bool(checked[-1]["correct"]) if checked else None,
        "feedback": fb,
        "last_run": _last_run(conn, pid, position),
        "hints": hints.given(conn, pid, position) if allow["hints"] else [],
        "hint_count": hints.limit(lessons.code_exercise(q, f"task-{position}")) if allow["hints"] else 0,
        "help": {"status": help_row["status"]} if help_row else None,
        "waiting": teacher_ai_sent and not messages,
        # Code only: a passing run or submit. A code task can be done (handed in) without it.
        "passed": passed,
    }


def view(conn, p: dict, position: int) -> dict:
    a, q = _load(conn, p, position)
    _touch(conn, p["id"], position)
    conn.execute("UPDATE participants SET position = ? WHERE id = ?", (position, p["id"]))
    total = conn.execute("SELECT COUNT(*) FROM assignments WHERE participant_id = ?", (p["id"],)).fetchone()[0]
    messages = _messages(conn, p["id"], position)
    out = {
        "position": position, "total": total, "type": a["type"], "condition": a["condition"],
        "title": q["title"], "prompt": q["prompt"], "code": None if a["type"] == "code" else q.get("code"),
        "allows": allows(a), "state": _task_state(conn, a, p, q, messages), "messages": messages,
    }
    if a["type"] == "choice":
        out["options"] = q["options"]
    if a["type"] == "code":
        before, indent, after = lessons.split_gap(q["code"])
        out["gap"] = {"before": before, "after": after, "indent": indent, "line": before.count("\n") + 1}
        out["tests"] = [t[0] for t in q["tests"]]
    return out


def mark_read(conn, p: dict, ids: list[int]) -> None:
    conn.executemany(
        "UPDATE messages SET read_at = COALESCE(read_at, ?) WHERE id = ? AND participant_id = ?", [(db.now(), i, p["id"]) for i in ids]
    )


def _item_status(r) -> str | None:
    """How a task stands for the strip: passed or submitted (code), correct or done (choice: its last answer),
    done (open), or None while open."""
    if r["done_at"] is None:
        return None
    if r["type"] == "choice":
        return "correct" if r["right"] else "done"
    if r["type"] == "open":
        return "done"
    return "passed" if r["passed"] else "submitted"


def state(conn, p: dict) -> dict:
    """What the student's screen needs between tasks: where the room is, their progress, new messages."""
    session = p["session"]
    items = [
        {"position": r["position"], "type": r["type"], "done": r["done_at"] is not None, "status": _item_status(r)}
        for r in conn.execute(
            "SELECT a.position, a.type, g.done_at, (SELECT MAX(s.correct) FROM submissions s WHERE s.participant_id = a.participant_id "
            "AND s.position = a.position AND s.flagged = 0 AND s.kind IN ('run', 'submit')) AS passed, "
            "(SELECT s.correct FROM submissions s WHERE s.participant_id = a.participant_id AND s.position = a.position "
            "AND s.kind = 'check' ORDER BY s.id DESC LIMIT 1) AS right FROM assignments a LEFT JOIN progress g "
            "ON g.participant_id = a.participant_id AND g.position = a.position WHERE a.participant_id = ? ORDER BY a.position",
            (p["id"],),
        )
    ]
    current = conn.execute("SELECT position FROM participants WHERE id = ?", (p["id"],)).fetchone()["position"]
    unread = [_message(r) for r in conn.execute("SELECT * FROM messages WHERE participant_id = ? AND read_at IS NULL ORDER BY id", (p["id"],))]
    return {
        "part": session["part"],
        "title": session["title"],
        "name": p["name"],
        "sharing": bool(p["sharing"]),
        "coding": livecoding.student_view(conn, session["id"], p["id"]),
        "presentation": sessions.presentation_for_class(session),
        "drawings": live.drawings(conn, session, student=True),
        "tasks": {"total": len(items), "done": sum(i["done"] for i in items), "current": current, "items": items} if items else None,
        "survey_done": survey.submitted(conn, p["id"]),
        "unread": unread,
    }
