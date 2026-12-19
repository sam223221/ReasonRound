"""The end of the lecture: class-level numbers, the AI note on what to repeat, one participant's summary, and the export.

Activity of students who turned sharing off is left out of everything here; their survey answers are
kept (answering is explicit and voluntary) as survey-only rows labelled S01, S02... in submission order,
with no link to anyone's activity. Nothing carries a participant's random name. The export labels the
people who share P01, P02... by join order.

Feedback sources: `ai`, `notes` (rule-based text from the teacher's prepared notes, key ideas or hints:
no AI and no teacher writing live), `teacher`, `ai_approved` (the AI's draft, sent unchanged by the teacher).
In a condition that promises AI, `notes` (or a teacher-written hint) means the AI fell back.
"""

import csv
import io
import json
import statistics
from collections import Counter, defaultdict

from fastapi import HTTPException

from . import ai, analytics, config, db, explain, lessons, sessions, survey

CSV_COLUMNS = [
    "participant", "join_order", "position", "type", "condition", "question", "question_title", "met", "done", "attempts",
    "first_correct", "correct", "hints", "help_requests", "explains", "active_ms", "feedback_received", "feedback_source",
    "ai_fallback", "survey_helpful", "survey_liked", "preferred_for_type", *(f"survey_{k}" for k in survey.RATINGS), "survey_prefer",
    "sharing_changes",
]
# The conditions in which the student was promised AI; prepared notes there mean the AI fell back.
AI_CONDITIONS = {("choice", "explain_ai"), ("open", "ai"), ("open", "teacher_ai"), ("code", "ai_hints"), ("code", "teacher_ai")}
GROUP_SOURCE = {"ai": "ai", "offline": "notes"}  # feedback_groups.source as the export names it
NO_AI = "Offline summary (no AI configured)"
AI_FAILED = "Offline summary (the AI didn't answer)"  # set up, but it failed or came back empty

NOTE_SYSTEM = """You help a teacher of an introductory C# object-oriented programming course decide what to repeat in the next lecture.
You receive class-level numbers from one lecture session: for each kind of task and feedback condition how many students started and finished, the median time, hints, help requests and highlights; the terms students asked to have explained; common compile errors; and the survey means per condition. The numbers are approximate. Students were rotated through the conditions, so compare conditions, not people.

Write for the teacher, in plain English, at most 150 words:
- 2 to 4 short bullet points, each starting with "- ", on what the class found hard and which way of working helped or was liked. Cite the numbers.
- Then a final line starting "In the lecture:" with one or two concrete things to repeat or show.

Talk about the class, never about individual students. Do not invent data that is not in the input."""

PARTICIPANT_SYSTEM = """You help a teacher of an introductory C# object-oriented programming course understand how one student worked on a set of exercises.
You receive, for each task, the feedback condition, whether it was finished, the number of attempts, hints used, whether help was asked, the student's last answer, and how time was spent (active and idle minutes, times they left the tab, characters typed and deleted, pastes). The student has no name in the data and you must not guess one.

Write for the teacher, in plain English, at most 120 words: 2 to 4 short bullet points starting with "- " on where the student was fluent and where they struggled, citing the data. Do not invent data that is not in the input."""


# ---- shared queries ----------------------------------------------------------------


def _sharing(conn, session_id: int) -> list[dict]:
    """Participants who share, in join order."""
    return [dict(r) for r in conn.execute("SELECT * FROM participants WHERE session_id = ? AND sharing = 1 ORDER BY join_index, id", (session_id,))]


def _present(lesson: dict) -> list[tuple[str, str]]:
    """(type, condition) of every mode the lesson's questions use, in the order of CONDITIONS."""
    used = {(t, q["mode"]) for t in lessons.CONDITIONS for q in lesson["tasks"].get(t) or []}
    return [(t, c) for t, cs in lessons.CONDITIONS.items() for c in cs if (t, c) in used]


def _active(conn, session_id: int) -> dict:
    """(participant_id, position) -> milliseconds of active time, from the `time` events of sharing participants."""
    out: dict = defaultdict(int)
    for r in conn.execute(
        "SELECT e.participant_id, e.context, e.data FROM events e JOIN participants p ON p.id = e.participant_id "
        "WHERE p.session_id = ? AND p.sharing = 1 AND e.type = 'time' AND e.context LIKE 'task:%'",
        (session_id,),
    ):
        out[(r["participant_id"], int(r["context"].split(":")[1]))] += db.loads(r["data"]).get("active", 0)
    return out


def _task_rows(conn, session_id: int) -> list[dict]:
    """One row per sharing participant per task, with what the numbers and the export need."""
    rows = conn.execute(
        """
        SELECT a.participant_id, a.position, a.type, a.condition, a.variant, p.join_index, g.started_at, g.done_at,
          (SELECT COUNT(*) FROM hints_given h WHERE h.participant_id = a.participant_id AND h.position = a.position) AS hints,
          (SELECT COUNT(*) FROM help_requests r WHERE r.participant_id = a.participant_id AND r.position = a.position) AS help,
          (SELECT COUNT(*) FROM explains x WHERE x.participant_id = a.participant_id AND x.context = 'task:' || a.position) AS explains,
          (SELECT COUNT(*) FROM messages m WHERE m.participant_id = a.participant_id AND m.position = a.position AND m.kind = 'feedback') AS feedback,
          (SELECT COUNT(*) FROM submissions s WHERE s.participant_id = a.participant_id AND s.position = a.position
             AND s.flagged = 0 AND s.kind IN ('check', 'run', 'answer')) AS tried,
          (SELECT COUNT(*) FROM submissions s WHERE s.participant_id = a.participant_id AND s.position = a.position
             AND s.flagged = 0 AND s.kind = 'submit') AS submitted,
          (SELECT s.correct FROM submissions s WHERE s.participant_id = a.participant_id AND s.position = a.position
             AND s.flagged = 0 AND s.kind = 'check' ORDER BY s.id DESC LIMIT 1) AS last_check,
          (SELECT MAX(s.correct) FROM submissions s WHERE s.participant_id = a.participant_id AND s.position = a.position
             AND s.flagged = 0 AND s.kind IN ('run', 'submit')) AS any_passed,
          (SELECT s.correct FROM submissions s WHERE s.participant_id = a.participant_id AND s.position = a.position
             AND s.flagged = 0 AND s.correct IS NOT NULL AND s.kind IN ('check', 'run', 'submit') ORDER BY s.id LIMIT 1) AS first_try
        FROM assignments a JOIN participants p ON p.id = a.participant_id
        LEFT JOIN progress g ON g.participant_id = a.participant_id AND g.position = a.position
        WHERE p.session_id = ? AND p.sharing = 1 ORDER BY p.join_index, p.id, a.position
        """,
        (session_id,),
    )
    return [dict(r) for r in rows]


def _feedback_seen(conn, session_id: int) -> dict:
    """(participant_id, position) -> {"seen": [(time, source)], "fallbacks": n} for sharing participants:
    the feedback a student saw on a task (inline after checking or answering, and feedback messages),
    oldest first, and how often a condition that promises AI gave prepared notes instead (teacher-written
    hints count in `ai_hints`)."""
    out: dict = defaultdict(lambda: {"seen": [], "fallbacks": 0})
    kinds = {}
    for r in conn.execute(
        "SELECT a.participant_id, a.position, a.type, a.condition FROM assignments a JOIN participants p ON p.id = a.participant_id "
        "WHERE p.session_id = ? AND p.sharing = 1",
        (session_id,),
    ):
        kinds[(r["participant_id"], r["position"])] = (r["type"], r["condition"])

    def add(key, t, source):
        if key not in kinds:
            return
        out[key]["seen"].append((t, source))
        if source == "notes" and kinds[key] in AI_CONDITIONS:
            out[key]["fallbacks"] += 1

    for r in conn.execute(
        "SELECT s.participant_id, s.position, s.result, s.created_at FROM submissions s JOIN participants p ON p.id = s.participant_id "
        "WHERE p.session_id = ? AND s.flagged = 0 AND s.kind IN ('check', 'answer') AND s.result LIKE '%feedback%'",
        (session_id,),
    ):
        fb = (db.loads(r["result"]) or {}).get("feedback")
        if fb:
            add((r["participant_id"], r["position"]), r["created_at"], fb.get("source"))
    for r in conn.execute(
        "SELECT m.participant_id, m.position, m.source, m.created_at FROM messages m JOIN participants p ON p.id = m.participant_id "
        "WHERE p.session_id = ? AND m.kind = 'feedback'",
        (session_id,),
    ):
        add((r["participant_id"], r["position"]), r["created_at"], r["source"])
    for key in out:
        out[key]["seen"].sort(key=lambda x: x[0])
    for r in conn.execute(
        "SELECT h.participant_id, h.position, COUNT(*) AS n FROM hints_given h JOIN participants p ON p.id = h.participant_id "
        "WHERE p.session_id = ? AND h.source = 'teacher' GROUP BY h.participant_id, h.position",
        (session_id,),
    ):
        key = (r["participant_id"], r["position"])
        if kinds.get(key) == ("code", "ai_hints"):
            out[key]["fallbacks"] += r["n"]
    return out


def sharing_stats(conn, session_id: int) -> dict:
    """How the Share my activity switch was used: who ever turned it off, who had it off at the end, all flips,
    and how many times it was turned off in each part of the lecture."""
    ever, off, changes = conn.execute(
        "SELECT COALESCE(SUM(sharing_changes > 0), 0), COALESCE(SUM(sharing = 0), 0), COALESCE(SUM(sharing_changes), 0) "
        "FROM participants WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    off_in = {part: 0 for part in sessions.PARTS if part != "closed"}
    for r in conn.execute(
        "SELECT part, COUNT(*) AS n FROM sharing_log WHERE session_id = ? AND sharing = 0 GROUP BY part", (session_id,)
    ):
        if r["part"] in off_in:
            off_in[r["part"]] = r["n"]
    return {"ever_off": ever, "off_at_end": off, "changes": changes, "off_in": off_in}


# ---- numbers -----------------------------------------------------------------------


def question_rates(conn, session: dict) -> list[dict]:
    """Per question (type + variant, across conditions): how many sharing students started and finished it."""
    lesson = sessions.lesson_of(session)
    rates: dict = {}
    for t in lessons.CONDITIONS:
        for v, q in enumerate(lesson["tasks"].get(t) or []):
            rates[(t, v)] = {"type": t, "title": q["title"], "started": 0, "done": 0}
    for r in _task_rows(conn, session["id"]):
        rate = rates[(r["type"], r["variant"])]
        rate["started"] += r["started_at"] is not None
        rate["done"] += r["done_at"] is not None
    return list(rates.values())


def numbers(conn, session: dict) -> dict:
    """Summary without `note`."""
    lesson = sessions.lesson_of(session)
    active = _active(conn, session["id"])
    seen = _feedback_seen(conn, session["id"])
    by_slot: dict = defaultdict(list)
    for r in _task_rows(conn, session["id"]):
        by_slot[(r["type"], r["condition"])].append(r)
    slots = []
    for t, c in _present(lesson):
        rs = by_slot[(t, c)]
        times = [active[(r["participant_id"], r["position"])] for r in rs if active[(r["participant_id"], r["position"])] > 0]
        slots.append({
            "type": t, "condition": c,
            "started": sum(1 for r in rs if r["started_at"] is not None),
            "done": sum(1 for r in rs if r["done_at"] is not None),
            "median_ms": round(statistics.median(times)) if times else None,
            "hints": sum(r["hints"] for r in rs), "help": sum(r["help"] for r in rs), "explains": sum(r["explains"] for r in rs),
            # Times feedback in a condition that promises AI came from the prepared notes instead.
            "ai_fallbacks": sum(seen[(r["participant_id"], r["position"])]["fallbacks"] for r in rs) if (t, c) in AI_CONDITIONS else None,
        })
    errors = Counter()
    for r in conn.execute(
        "SELECT s.result FROM submissions s JOIN participants p ON p.id = s.participant_id "
        "WHERE p.session_id = ? AND p.sharing = 1 AND s.flagged = 0 AND s.kind = 'run' AND s.result LIKE '%compile_error%'",
        (session["id"],),
    ):
        result = json.loads(r["result"])
        if result.get("status") == "compile_error":
            errors[analytics.compile_key(result.get("compile_error"))] += 1
    return {
        "session": sessions.public(session),
        "participants": len(_sharing(conn, session["id"])),
        "slots": slots,
        "explained": explain.top_terms(conn, session["id"]),
        "errors": [{"message": m, "count": n} for m, n in sorted(errors.items(), key=lambda kv: (-kv[1], kv[0]))[:5]],
        "survey": survey.results(conn, session["id"]),
        "sharing": sharing_stats(conn, session["id"]),
        "answers": answers(conn, session),
    }


# ---- what the class wrote ------------------------------------------------------------

MAX_TEXTS = 200  # texts listed per question


def answers(conn, session: dict) -> list[dict]:
    """Per question (type + variant), the class's answers from sharing participants, without names:
    started, done, first-try correct (choice, code), the options picked first and last (choice), and what
    was written (choice reasons, open answers, code lines) with the condition it was written under.
    Flagged text is left out."""
    lesson = sessions.lesson_of(session)
    out: dict = {}
    for t in lessons.CONDITIONS:
        for v, q in enumerate(lesson["tasks"].get(t) or []):
            out[(t, v)] = {
                "type": t, "variant": v, "title": q["title"], "started": 0, "done": 0,
                "first_try": {"correct": 0, "of": 0} if t != "open" else None,
                "options": [{"option": o, "correct": o == q["answer"], "first": 0, "final": 0} for o in q["options"]] if t == "choice" else None,
                "texts": [],
            }
    rows = conn.execute(
        "SELECT a.participant_id, a.position, a.type, a.condition, a.variant, g.started_at, g.done_at FROM assignments a "
        "JOIN participants p ON p.id = a.participant_id LEFT JOIN progress g ON g.participant_id = a.participant_id AND g.position = a.position "
        "WHERE p.session_id = ? AND p.sharing = 1 ORDER BY p.join_index, a.position",
        (session["id"],),
    ).fetchall()
    for r in rows:
        entry = out.get((r["type"], r["variant"]))
        if entry is None:
            continue
        entry["started"] += r["started_at"] is not None
        entry["done"] += r["done_at"] is not None
        subs = conn.execute(
            "SELECT kind, answer, reason, correct FROM submissions WHERE participant_id = ? AND position = ? AND flagged = 0 ORDER BY id",
            (r["participant_id"], r["position"]),
        ).fetchall()
        tried = [s for s in subs if s["correct"] is not None and s["kind"] in ("check", "run", "submit")]
        if entry["first_try"] is not None and tried:
            entry["first_try"]["of"] += 1
            entry["first_try"]["correct"] += bool(tried[0]["correct"])
        text = None
        if r["type"] == "choice":
            checks = [s for s in subs if s["kind"] == "check"]
            if checks:
                by = {o["option"]: o for o in entry["options"]}
                if checks[0]["answer"] in by:
                    by[checks[0]["answer"]]["first"] += 1
                if checks[-1]["answer"] in by:
                    by[checks[-1]["answer"]]["final"] += 1
                text = checks[-1]["reason"]
        elif r["type"] == "open":
            given = [s for s in subs if s["kind"] == "answer"]
            text = given[-1]["answer"] if given else None
        else:
            lines = [s for s in subs if s["kind"] == "submit"] or [s for s in subs if s["kind"] == "run"]
            text = lines[-1]["answer"] if lines else None
        if text and len(entry["texts"]) < MAX_TEXTS:
            entry["texts"].append({"condition": r["condition"], "text": text})
    return list(out.values())


# ---- the note ----------------------------------------------------------------------


def _label(s: dict) -> str:
    return survey.CONDITION_LABELS[s["type"]][s["condition"]]


def _times(n: int) -> str:
    return "1 time" if n == 1 else f"{n} times"


def offline_note(n: dict, questions: list[dict]) -> str:
    """Rule-based bullets from the numbers, then what to do in the lecture."""
    bullets = []
    started = [q for q in questions if q["started"]]
    hardest = min(started, key=lambda q: (q["done"] / q["started"], -q["started"], q["title"])) if started else None
    unfinished = hardest if hardest and hardest["done"] < hardest["started"] else None
    if unfinished:
        bullets.append(f"- Hardest to finish: \"{unfinished['title']}\", {unfinished['done']} of {unfinished['started']} who started finished.")
    elif hardest:
        bullets.append("- Everyone who started a task finished it.")
    if n["explained"]:
        top = n["explained"][0]
        bullets.append(f"- Most explained term: \"{top['term']}\", asked {_times(top['count'])}.")
    rated = [s for s in n["survey"]["conditions"] if s["liked"] is not None]
    if rated:
        low = min(rated, key=lambda s: s["liked"])
        bullets.append(f"- Liked least: \"{low['label']}\", {low['liked']} out of 5 from {low['n']} students.")
    if not bullets:
        bullets.append("- Not enough activity yet to say what was hard.")
    if unfinished:
        close = f"go back to \"{unfinished['title']}\" and walk through a correct answer step by step."
    elif n["explained"]:
        close = f"explain \"{n['explained'][0]['term']}\" again with one small example."
    else:
        close = "recap the main idea in two minutes, then take questions."
    return "\n".join(bullets) + f"\nIn the lecture: {close}"


def _provider_label() -> str:
    return f"AI ({config.AI_MODEL or config.AI_PROVIDER})"


def _store(conn, scope: str, provider: str, text: str) -> dict:
    created = db.now()
    conn.execute("INSERT INTO summaries (scope, provider, text, created_at) VALUES (?, ?, ?, ?)", (scope, provider, text, created))
    return {"text": text, "provider": provider, "created_at": created}


def _written(system: str, payload: dict, fallback: str, max_tokens: int) -> tuple[str, str]:
    """(text, provider label): the AI's answer, or `fallback` when there is none or it fails."""
    if ai.available():
        try:
            text = ai.complete(system, json.dumps(payload, ensure_ascii=False), max_tokens, timeout=ai.TIMEOUT_LONG).strip()
        except ai.SummaryError:
            text = ""
        if text:
            return text, _provider_label()
        return fallback, AI_FAILED
    return fallback, NO_AI


def note(conn, session: dict) -> dict:
    """What to repeat next lecture, from the class-level numbers only. Stored under `session:<id>`."""
    n = numbers(conn, session)
    questions = question_rates(conn, session)
    lesson = sessions.lesson_of(session)
    sent = {
        "lesson": {"title": lesson["title"], "topic": lesson.get("topic", "")},
        "participants": n["participants"],
        "slots": [{**s, "label": _label(s)} for s in n["slots"]],
        "questions": questions,
        "explained": n["explained"],
        "errors": n["errors"],
        "survey": {k: v for k, v in n["survey"].items() if k not in ("comments", "ai_changes")},  # numbers only, no text students wrote
        "sharing": n["sharing"],
    }
    text, provider = _written(NOTE_SYSTEM, sent, offline_note(n, questions), 600)
    return _store(conn, f"session:{session['id']}", provider, text)


# ---- one participant ---------------------------------------------------------------


def _time_by_task(conn, pid: int) -> dict:
    out: dict = defaultdict(lambda: Counter())
    for r in conn.execute("SELECT context, type, data FROM events WHERE participant_id = ? AND context LIKE 'task:%'", (pid,)):
        d, bucket = db.loads(r["data"]), out[int(r["context"].split(":")[1])]
        if r["type"] == "time":
            bucket["active_ms"] += d.get("active", 0)
            bucket["idle_ms"] += d.get("idle", 0)
        elif r["type"] == "hidden":
            bucket["left_tab"] += 1
        elif r["type"] == "paste":
            bucket["pastes"] += 1
        elif r["type"] == "edit":
            bucket["typed"] += d.get("ins", 0)
            bucket["deleted"] += d.get("del", 0)
    return out


def _offline_participant(tasks: list[dict]) -> str:
    done = sum(t["done"] for t in tasks)
    out = [f"- Finished {done} of {len(tasks)} tasks."]
    timed = [t for t in tasks if t["active_ms"]]
    if timed:
        slow = max(timed, key=lambda t: t["active_ms"])
        out.append(f"- Spent the longest on \"{slow['title']}\": {slow['active_ms'] / 60000:.1f} min active.")
    hinted = [t for t in tasks if t["hints"]]
    if hinted:
        out.append("- Used hints on: " + ", ".join(f"\"{t['title']}\" ({_times(t['hints'])})" for t in hinted) + ".")
    asked = [t for t in tasks if t["help"]]
    if asked:
        out.append("- Asked the teacher for help on: " + ", ".join(f"\"{t['title']}\"" for t in asked) + ".")
    hard = [t for t in tasks if t["attempts"] >= 3]
    if hard:
        out.append("- Needed three or more attempts on: " + ", ".join(f"\"{t['title']}\"" for t in hard) + ".")
    return "\n".join(out)


def participant_summary(conn, session: dict, pid: int) -> dict:
    """A short read of one sharing participant's work. 404 for sharing-off, as the detail is. Stored under `participant:<pid>`."""
    detail = analytics.participant_detail(conn, session, pid)
    spent = _time_by_task(conn, pid)
    tasks = [
        {**{k: t[k] for k in ("position", "type", "condition", "title", "done", "attempts", "hints", "help", "last")}, **spent[t["position"]]}
        for t in detail["tasks"]
    ]
    asked = {r["position"] for r in conn.execute("SELECT DISTINCT position FROM help_requests WHERE participant_id = ?", (pid,))}
    for t in tasks:
        for key in ("active_ms", "idle_ms", "left_tab", "pastes", "typed", "deleted"):
            t.setdefault(key, 0)
        t["help"] = t["position"] in asked  # asked at all, not only still waiting
    text, provider = _written(PARTICIPANT_SYSTEM, {"tasks": tasks}, _offline_participant(tasks), 500)
    saved = _store(conn, f"participant:{pid}", provider, text)
    return {"text": saved["text"], "provider": saved["provider"]}


# ---- export ------------------------------------------------------------------------


def _labels(conn, session_id: int) -> dict:
    """participant id -> (label, join order, row), by join order among those who share."""
    return {p["id"]: (f"P{i:02d}", i, p) for i, p in enumerate(_sharing(conn, session_id), start=1)}


def _correct(r: dict):
    """Eventually right: the last check (choice), any passing run or submit (code)."""
    if r["type"] == "choice":
        value = r["last_check"]
    elif r["type"] == "code":
        value = r["any_passed"]
    else:
        value = None
    return None if value is None else int(value)


def _task_export(r: dict, lesson: dict, active: dict, response: dict | None, seen: dict) -> dict:
    q = lesson["tasks"][r["type"]][r["variant"]]
    rated = (response or {}).get("conditions", {}).get(f"{r['type']}:{r['condition']}", {})
    fb = seen.get((r["participant_id"], r["position"]), {"seen": [], "fallbacks": 0})
    return {
        "position": r["position"], "type": r["type"], "condition": r["condition"], "question": r["variant"], "question_title": q["title"],
        "met": int(r["started_at"] is not None), "done": int(r["done_at"] is not None),
        "attempts": max(r["tried"], 1 if r["submitted"] else 0),
        "first_correct": None if r["type"] == "open" or r["first_try"] is None else int(r["first_try"]), "correct": _correct(r),
        "hints": r["hints"], "help_requests": r["help"], "explains": r["explains"],
        "active_ms": active[(r["participant_id"], r["position"])],
        "feedback_received": len(fb["seen"]), "feedback_source": fb["seen"][0][1] if fb["seen"] else "none",
        "ai_fallback": int(fb["fallbacks"] > 0),
        "survey_helpful": rated.get("helpful"), "survey_liked": rated.get("liked"),
        "preferred_for_type": (response or {}).get("preferred", {}).get(r["type"]),
        **_ratings(response),
    }


def _ratings(response: dict | None) -> dict:
    """The export's survey_* columns for the questions about the whole lecture (the written answers are in the JSON export)."""
    return {f"survey_{k}": (response or {}).get(k) for k in (*survey.RATINGS, "prefer")}


def _survey_only(conn, session_id: int) -> list[tuple[str, dict]]:
    """(S01, response)... for students who answered the survey with sharing off, in the order they answered."""
    return [
        (f"S{i:02d}", {k: v for k, v in r.items() if k not in ("participant_id", "sharing")})
        for i, r in enumerate((r for r in survey.responses(conn, session_id) if not r["sharing"]), start=1)
    ]


def export_rows(conn, session: dict) -> list[dict]:
    lesson = sessions.lesson_of(session)
    people = _labels(conn, session["id"])
    active = _active(conn, session["id"])
    seen = _feedback_seen(conn, session["id"])
    responses = {r["participant_id"]: r for r in survey.responses(conn, session["id"], sharing_only=True)}
    out = []
    for r in _task_rows(conn, session["id"]):
        label, order, p = people[r["participant_id"]]
        out.append({
            "participant": label, "join_order": order,
            **_task_export(r, lesson, active, responses.get(r["participant_id"]), seen),
            "sharing_changes": p["sharing_changes"],
        })
    # Survey-only rows: what a student who stopped sharing answered, and nothing about how they worked. A
    # response that rated conditions (an older survey) has a row per condition; any other has one row.
    for label, response in _survey_only(conn, session["id"]):
        if not response.get("conditions"):
            out.append({"participant": label, **_ratings(response)})
        for key, rated in response.get("conditions", {}).items():
            type, condition = key.split(":", 1)
            out.append({
                "participant": label, "type": type, "condition": condition,
                "survey_helpful": rated.get("helpful"), "survey_liked": rated.get("liked"),
                "preferred_for_type": response.get("preferred", {}).get(type),
                **_ratings(response),
            })
    return [{k: row.get(k) for k in CSV_COLUMNS} for row in out]


def export_csv(conn, session: dict) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for row in export_rows(conn, session):
        writer.writerow({k: "" if v is None else v for k, v in row.items()})
    return buffer.getvalue()


def export_json(conn, session: dict) -> dict:
    lesson = sessions.lesson_of(session)
    people = _labels(conn, session["id"])
    rows = [r for r in export_rows(conn, session) if r["participant"].startswith("P")]
    responses = {r["participant_id"]: r for r in survey.responses(conn, session["id"], sharing_only=True)}
    ids = list(people)
    marks = ",".join("?" * len(ids)) or "NULL"
    assignments = defaultdict(list)
    for a in conn.execute(f"SELECT * FROM assignments WHERE participant_id IN ({marks}) ORDER BY position", ids):
        assignments[a["participant_id"]].append({k: a[k] for k in ("position", "type", "condition", "variant")})
    # What students actually wrote, flagged text included on purpose: it shows real answers from noise.
    submissions: dict = defaultdict(list)
    for r in conn.execute(
        f"SELECT * FROM submissions WHERE participant_id IN ({marks}) ORDER BY id", ids
    ):
        fb = (db.loads(r["result"]) or {}).get("feedback") if r["result"] else None
        submissions[(r["participant_id"], r["position"])].append({
            "kind": r["kind"], "answer": r["answer"], "reason": r["reason"],
            "correct": None if r["correct"] is None else bool(r["correct"]), "flagged": bool(r["flagged"]), "created_at": r["created_at"],
            # The feedback shown right away, and where it came from (ai or notes).
            "feedback": {"source": fb.get("source"), "verdict": fb.get("verdict")} if fb else None,
        })
    helps: dict = defaultdict(list)
    for r in conn.execute(f"SELECT * FROM help_requests WHERE participant_id IN ({marks}) ORDER BY id", ids):
        helps[(r["participant_id"], r["position"])].append({
            "message": r["message"], "status": r["status"], "created_at": r["created_at"], "answered_at": r["answered_at"],
            # The teacher asked for a draft reply; the reply message's source says whether it went out unchanged.
            "draft_used": r["draft"] is not None, "draft_source": r["draft_source"],
        })
    messages: dict = defaultdict(list)
    for r in conn.execute(f"SELECT * FROM messages WHERE participant_id IN ({marks}) ORDER BY id", ids):
        messages[(r["participant_id"], r["position"])].append(
            {"kind": r["kind"], "source": r["source"], "created_at": r["created_at"], "text": r["text"]}
        )
    hints_given: dict = defaultdict(list)
    for r in conn.execute(f"SELECT * FROM hints_given WHERE participant_id IN ({marks}) ORDER BY id", ids):
        hints_given[(r["participant_id"], r["position"])].append({"text": r["text"], "source": r["source"], "created_at": r["created_at"]})
    participants = []
    for pid, (label, order, p) in people.items():
        response = responses.get(pid)
        mine = [row for row in rows if row["participant"] == label]
        participants.append({
            "label": label, "join_order": order, "sharing_changes": p["sharing_changes"], "assignment": assignments[pid],
            "met": [f"{row['type']}:{row['condition']}" for row in mine if row["met"]],
            "tasks": [
                {
                    **{k: v for k, v in row.items() if k not in ("participant", "join_order", "sharing_changes")},
                    "submissions": submissions[(pid, row["position"])],
                    "messages": messages[(pid, row["position"])],
                    "hints": hints_given[(pid, row["position"])],
                    "help": helps[(pid, row["position"])],
                    "flagged": sum(x["flagged"] for x in submissions[(pid, row["position"])]),
                }
                for row in mine
            ],
            "survey": {k: v for k, v in response.items() if k != "participant_id"} if response else None,
        })
    events = [
        {"participant": people[r["participant_id"]][0], "context": r["context"], "t": r["t"], "type": r["type"], **db.loads(r["data"])}
        for r in conn.execute(f"SELECT * FROM events WHERE participant_id IN ({marks}) ORDER BY participant_id, t, id", ids)
    ]
    explains = [
        {"participant": people[r["participant_id"]][0], "context": r["context"], "selection": r["selection"], "term": r["term"],
         "level": r["level"], "created_at": r["created_at"]}
        for r in conn.execute(f"SELECT * FROM explains WHERE session_id = ? AND participant_id IN ({marks}) ORDER BY id", [session["id"], *ids])
    ]
    asked = {r["ask_no"]: r for r in conn.execute("SELECT * FROM coding_asks WHERE session_id = ?", (session["id"],))}
    state = conn.execute("SELECT ask_no, prompt, after_line FROM coding_state WHERE session_id = ?", (session["id"],)).fetchone()
    if state and state["ask_no"] and state["ask_no"] not in asked:  # an ask from before prompts were kept per ask
        asked[state["ask_no"]] = state
    first = lesson["coding"]["examples"][0]["id"]  # asks from before examples were all on the one program
    asks: dict = {
        no: {"ask_no": no, "example_id": (a["example_id"] if "example_id" in a.keys() else None) or first,
             "prompt": a["prompt"], "after_line": a["after_line"], "answers": []}
        for no, a in sorted(asked.items())
    }
    for r in conn.execute(
        f"SELECT ask_no, participant_id, code, created_at FROM coding_answers WHERE session_id = ? AND flagged = 0 AND participant_id IN ({marks}) "
        "ORDER BY ask_no, created_at, participant_id",
        [session["id"], *ids],
    ):
        ask = asks.setdefault(r["ask_no"], {"ask_no": r["ask_no"], "example_id": None, "prompt": None, "after_line": None, "answers": []})
        ask["answers"].append({"participant": people[r["participant_id"]][0], "code": r["code"], "created_at": r["created_at"]})
    feedback_groups = [
        {
            "type": r["type"], "variant": r["variant"], "source": GROUP_SOURCE.get(r["source"], r["source"]), "status": r["status"],
            "created_at": r["created_at"], "sent_at": r["sent_at"], "members": len(json.loads(r["members"])),
        }
        for r in conn.execute("SELECT * FROM feedback_groups WHERE session_id = ? ORDER BY id", (session["id"],))
    ]
    return {
        "lesson": lesson,
        "participants": participants,
        "survey_only": [{"label": label, "survey": response} for label, response in _survey_only(conn, session["id"])],
        "sharing": sharing_stats(conn, session["id"]),
        "events": events,
        "explains": explains,
        "feedback_groups": feedback_groups,
        "coding": {"asks": list(asks.values())},
    }
