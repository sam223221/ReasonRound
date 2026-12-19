"""What the teacher's live view shows: one tile per sharing student, and one student's detail.

Everything is computed on request from `events`, `submissions` and `progress`, so changing a
formula never needs a data migration. Students who turned sharing off have no tile and no
detail; their help requests and `teacher_ai` answers reach the teacher through other queues.
"""

import json
import re
import statistics
from collections import Counter, defaultdict

from fastapi import HTTPException

from . import ai, config, db, sessions

IDLE_AFTER = 120  # seconds without a request
STUCK_AT = 40  # score() at or above this
ORDER = {"needs_you": 0, "stuck": 1, "working": 2, "idle": 3, "done": 4}
MAX_EXTRA_LINES = 4  # a code task's answer can grow the code by this many lines (5 lines in the gap)

SIGNALS = {
    "fail_streak": "Several failing runs in a row",
    "repeated_error": "The same compile error again and again",
    "wrong_checks": "Several wrong answers",
    "churn": "Deleted most of what they typed",
    "rewrites": "Rewrote the same line many times",
    "idle": "Long idle stretches",
    "slow": "Much longer than the class median",
    "hints": "Used most of the hints",
    "answer_changes": "Changed their answer often",
    "away": "Left the tab often",
}


# ---- per-student metrics (internal only) -------------------------------------


def _rewrites_per_line(edits):
    """Count delete-then-retype cycles per line: typing, deleting, typing again."""
    seq = defaultdict(list)
    for e in edits:
        sign = "-" if e.get("del", 0) >= 2 else ("+" if e.get("ins", 0) > 0 else None)
        line = e.get("line", 0)
        if sign and (not seq[line] or seq[line][-1] != sign):
            seq[line].append(sign)
    return {line: "".join(s).count("-+") for line, s in seq.items() if "".join(s).count("-+")}


def compile_key(message):
    first = (message or "").strip().splitlines()[0] if message else ""
    return re.sub(r"^line \d+: ", "", first).strip() or "Compile error"


def metrics(exercise, events, attempts, progress_row=None):
    m = {
        "active_ms": 0, "idle_ms": 0, "away_count": 0,
        "typed": 0, "deleted": 0, "pastes": 0,
        "regions": defaultdict(int), "lines": defaultdict(lambda: {"caret_ms": 0, "pointer_ms": 0, "edits": 0, "rewrites": 0}),
        "choices": [], "hints": 0, "last_t": None,
    }
    edits = []
    for e in events:
        m["last_t"] = e["t"] if m["last_t"] is None else max(m["last_t"], e["t"])
        kind = e["type"]
        if kind == "time":
            m["active_ms"] += e.get("active", 0)
            m["idle_ms"] += e.get("idle", 0)
        elif kind == "hidden":
            m["away_count"] += 1
        elif kind == "dwell":
            region = e["r"]
            m["regions"][region.split(":")[0]] += e.get("ms", 0)
            if region.startswith("option:"):
                m["regions"][region] += e.get("ms", 0)
            if "line" in e:
                m["lines"][e["line"]]["pointer_ms"] += e.get("ms", 0)
        elif kind == "caret":
            m["lines"][e.get("line", 0)]["caret_ms"] += e.get("ms", 0)
        elif kind == "edit":
            edits.append(e)
            m["typed"] += e.get("ins", 0)
            m["deleted"] += e.get("del", 0)
            m["lines"][e.get("line", 0)]["edits"] += e.get("ins", 0) + e.get("del", 0)
        elif kind == "paste":
            m["pastes"] += 1
        elif kind == "choose":
            m["choices"].append(e["option"])
        elif kind == "hint":
            m["hints"] = max(m["hints"], e.get("level", 0))
    for line, count in _rewrites_per_line(edits).items():
        m["lines"][line]["rewrites"] = count
    m["churn"] = m["deleted"] / m["typed"] if m["typed"] >= 20 else None
    if progress_row:
        m["hints"] = max(m["hints"], progress_row["hints_used"])

    runs = [a for a in attempts if a["kind"] == "run"]
    checks = [a for a in attempts if a["kind"] == "check"]
    streak = longest = 0
    compile_errors = Counter()
    for run in runs:
        result = run["result"] or {}
        streak = 0 if run["correct"] else streak + 1
        longest = max(longest, streak)
        if result.get("status") == "compile_error":
            compile_errors[compile_key(result.get("compile_error"))] += 1
    m["runs"] = len(runs)
    m["compile_errors"] = compile_errors
    m["fail_streak"] = longest
    last_run = runs[-1]["result"] if runs else None
    m["last_run"] = (
        {"status": last_run.get("status"), "passed": sum(t["passed"] for t in last_run.get("tests", []))}
        if last_run else None
    )
    m["last_run_tests"] = last_run.get("tests", []) if last_run else []
    m["checks"] = len(checks)
    m["wrong_checks"] = sum(1 for c in checks if not c["correct"])
    m["solved"] = any(a["correct"] for a in attempts)
    m["last_correct"] = attempts[-1]["correct"] if attempts else False
    for a in attempts:
        m["last_t"] = a["t"] if m["last_t"] is None else max(m["last_t"], a["t"])
    if exercise["kind"] == "choice":
        answers = [c["answer"] for c in checks]
        m["first_answer"] = answers[0] if answers else None
        m["final_answer"] = answers[-1] if answers else None
        m["answer_changes"] = max(0, len(m["choices"]) - 1)
    m["started"] = bool(events or attempts)
    return m


def score(m, class_median_active, hint_count):
    """0-100 and the signals behind it. Used only in class-level counts."""
    if not m["started"]:
        return 0, []
    parts, signals = [], []

    def add(weight, value, key):
        parts.append(weight * max(0.0, min(1.0, value)))
        if value >= 0.4:
            signals.append(key)

    add(0.22, m["fail_streak"] / 5, "fail_streak")
    worst_error = max(m["compile_errors"].values(), default=0)
    if worst_error >= 2:
        add(0.08, worst_error / 4, "repeated_error")
    add(0.15, m["wrong_checks"] / 3, "wrong_checks")
    if m["churn"] is not None:
        add(0.15, (m["churn"] - 0.35) / 0.6, "churn")
    add(0.15, max((v["rewrites"] for v in m["lines"].values()), default=0) / 4, "rewrites")
    add(0.10, m["idle_ms"] / 300_000, "idle")
    if class_median_active and m["active_ms"]:
        add(0.15, (m["active_ms"] / class_median_active - 1) / 2, "slow")
    if hint_count:
        add(0.04, m["hints"] / hint_count, "hints")
    if m.get("answer_changes", 0) >= 3:
        add(0.04, m["answer_changes"] / 5, "answer_changes")
    if m["away_count"] >= 4:
        signals.append("away")
    value = sum(parts) * (0.5 if m["solved"] else 1)
    return round(min(1.0, value) * 100), signals


def status_of(m, value):
    if not m["started"]:
        return "not_started"
    if m["solved"]:
        return "solved"
    return "stuck" if value >= 40 else "working"


# ---- the teacher's tiles -------------------------------------------------------------


def _attempts(rows) -> list[dict]:
    """Submissions as the attempt-like dicts metrics() reads. Only checks and runs are attempts."""
    return [
        {
            "kind": r["kind"],
            "t": r["created_at"] * 1000,
            "correct": bool(r["correct"]),
            "answer": r["answer"],
            "result": json.loads(r["result"]) if r["result"] else None,
            "reason": r["reason"],
        }
        for r in rows
        if r["kind"] in ("check", "run")
    ]


def _exercise(a: dict, q: dict) -> dict:
    return {"kind": a["type"], "hints": (q.get("hints") or []) if a["condition"] == "ai_hints" else []}


def _events(conn, session_id: int) -> dict:
    """Events of every sharing participant's current task, by participant."""
    out = defaultdict(list)
    for r in conn.execute(
        "SELECT e.participant_id, e.visit_id, e.t, e.type, e.data FROM events e JOIN participants p ON p.id = e.participant_id "
        "AND e.context = 'task:' || p.position WHERE p.session_id = ? AND p.sharing = 1 ORDER BY e.t, e.id",
        (session_id,),
    ):
        out[r["participant_id"]].append({"t": r["t"], "type": r["type"], "visit": r["visit_id"], **db.loads(r["data"])})
    return out


def tiles(conn, session: dict) -> dict:
    """{"room": counts, "tiles": [...]}: one tile per participant who shares, most in need first."""
    lesson = sessions.lesson_of(session)
    people = [dict(r) for r in conn.execute("SELECT * FROM participants WHERE session_id = ?", (session["id"],))]
    sharing = [p for p in people if p["sharing"]]
    ids = [p["id"] for p in people]
    marks = ",".join("?" * len(ids))
    assignments = defaultdict(dict)
    done = Counter()
    asking = set()
    if ids:
        for r in conn.execute(f"SELECT * FROM assignments WHERE participant_id IN ({marks})", ids):
            assignments[r["participant_id"]][r["position"]] = dict(r)
        for r in conn.execute(f"SELECT participant_id FROM progress WHERE done_at IS NOT NULL AND participant_id IN ({marks})", ids):
            done[r["participant_id"]] += 1
        asking = {
            r["participant_id"]
            for r in conn.execute(f"SELECT participant_id FROM help_requests WHERE status = 'open' AND participant_id IN ({marks})", ids)
        }
    events = _events(conn, session["id"])
    now = db.now()

    measured = {}
    for p in sharing:
        a = assignments[p["id"]].get(p["position"])
        if not a:
            continue
        q = sessions.question(lesson, a)
        progress = conn.execute(
            "SELECT done_at FROM progress WHERE participant_id = ? AND position = ?", (p["id"], p["position"])
        ).fetchone()
        rows = conn.execute(
            "SELECT * FROM submissions WHERE participant_id = ? AND position = ? AND flagged = 0 ORDER BY id", (p["id"], p["position"])
        ).fetchall()
        used = conn.execute(
            "SELECT COUNT(*) FROM hints_given WHERE participant_id = ? AND position = ?", (p["id"], p["position"])
        ).fetchone()[0]
        exercise = _exercise(a, q)
        m = metrics(exercise, events[p["id"]], _attempts(rows), {"hints_used": used})
        measured[p["id"]] = (a, exercise, m, bool(progress and progress["done_at"]))

    # "Much longer than the class" compares students on the same question.
    actives = defaultdict(list)
    for a, _, m, _ in measured.values():
        if m["active_ms"]:
            actives[(a["type"], a["variant"])].append(m["active_ms"])

    out = []
    for p in sharing:
        total = len(assignments[p["id"]])
        entry = measured.get(p["id"])
        a, stuck = entry[0] if entry else None, False
        if entry:
            a, exercise, m, task_done = entry
            peers = actives[(a["type"], a["variant"])]
            median = statistics.median(peers) if len(peers) >= config.MIN_GROUP else 0
            stuck = not task_done and score(m, median, len(exercise["hints"]))[0] >= STUCK_AT
        if p["id"] in asking:
            status = "needs_you"
        elif total and done[p["id"]] >= total:
            status = "done"
        elif stuck:
            status = "stuck"
        elif now - p["last_seen"] > IDLE_AFTER:
            status = "idle"
        else:
            status = "working"
        out.append({
            "id": p["id"], "name": p["name"], "position": p["position"], "total": total, "done": done[p["id"]],
            "type": a["type"] if a else "", "condition": a["condition"] if a else "", "status": status,
            # The question itself: positions are shuffled per student, so "task 3" means nothing across tiles.
            "title": sessions.question(lesson, a)["title"] if a else "",
        })
    out.sort(key=lambda t: (ORDER[t["status"]], t["name"]))
    counts = Counter(t["status"] for t in out)
    return {
        "room": {
            "joined": len(people),
            "not_sharing": len(people) - len(sharing),
            "done": counts["done"],
            "stuck": counts["stuck"],
            "needs_you": len(asking),
        },
        "tiles": out,
    }


# ---- per question -----------------------------------------------------------------------


def questions(conn, session: dict, tiles_out: list[dict]) -> list[dict]:
    """One entry per question of the lesson, in the lesson's order: how many sharing students are on it
    now (opened it and still have it open; and how many of those are stuck or asking for help), how many
    are done with it, and for a code task a heat map of its code: per line, the class's time there (caret
    and pointer), the characters typed and deleted, and the rewrites (typed, deleted, typed again).
    Students who turned sharing off count nowhere."""
    lesson = sessions.lesson_of(session)
    status = {t["id"]: t["status"] for t in tiles_out}
    out, by_key = [], {}
    for t in ("choice", "open", "code"):
        for v, q in enumerate(lesson["tasks"].get(t) or []):
            entry = {"type": t, "variant": v, "title": q["title"], "on_it": 0, "stuck": 0, "done": 0,
                     "code": q["code"] if t == "code" else None, "heat": []}
            out.append(entry)
            by_key[(t, v)] = entry

    rows = conn.execute(
        "SELECT p.id AS pid, p.position AS here, a.position, a.type, a.variant, g.started_at, g.done_at FROM participants p "
        "JOIN assignments a ON a.participant_id = p.id "
        "LEFT JOIN progress g ON g.participant_id = a.participant_id AND g.position = a.position "
        "WHERE p.session_id = ? AND p.sharing = 1",
        (session["id"],),
    ).fetchall()
    slot = {}  # (participant, position) -> the question it is
    for r in rows:
        entry = by_key.get((r["type"], r["variant"]))
        if entry is None:
            continue
        slot[(r["pid"], r["position"])] = entry
        if r["done_at"] is not None:
            entry["done"] += 1
        elif r["started_at"] is not None and r["here"] == r["position"] and r["pid"] in status:
            entry["on_it"] += 1
            entry["stuck"] += status[r["pid"]] in ("stuck", "needs_you")

    # Only the code tasks' events, and none without a code task: this runs on every poll of the room, and the
    # table holds every visit of the lecture (live coding and the other tasks too).
    events = defaultdict(list)
    if any(e["code"] is not None for e in out):
        for r in conn.execute(
            "SELECT e.participant_id, a.position, e.t, e.type, e.data FROM events e JOIN participants p ON p.id = e.participant_id "
            "JOIN assignments a ON a.participant_id = e.participant_id AND a.type = 'code' AND e.context = 'task:' || a.position "
            "WHERE p.session_id = ? AND p.sharing = 1 AND e.type IN ('caret', 'dwell', 'edit') ORDER BY e.t, e.id",
            (session["id"],),
        ):
            events[(r["participant_id"], r["position"])].append({"t": r["t"], "type": r["type"], **db.loads(r["data"])})
    heat = defaultdict(lambda: defaultdict(lambda: {"ms": 0, "edits": 0, "rewrites": 0}))
    for key, evs in events.items():
        entry = slot.get(key)
        if entry is None or entry["code"] is None:
            continue
        lines = entry["code"].count("\n") + 1
        for line, x in metrics({"kind": "code", "hints": []}, evs, [])["lines"].items():
            if not 1 <= line <= lines + MAX_EXTRA_LINES:
                continue
            h = heat[(entry["type"], entry["variant"])][line]
            h["ms"] += x["caret_ms"] + x["pointer_ms"]
            h["edits"] += x["edits"]
            h["rewrites"] += x["rewrites"]
    for (t, v), lines in heat.items():
        by_key[(t, v)]["heat"] = [{"line": n, **h} for n, h in sorted(lines.items()) if h["ms"] or h["edits"] or h["rewrites"]]
    return out


# ---- one student ----------------------------------------------------------------------


def participant_detail(conn, session: dict, pid: int) -> dict:
    """ParticipantDetail for the teacher's panel. 404 unless the student is sharing."""
    row = conn.execute("SELECT * FROM participants WHERE id = ? AND session_id = ?", (pid, session["id"])).fetchone()
    if not row:
        raise HTTPException(404, "That student isn't in this session.")
    if not row["sharing"]:
        raise HTTPException(404, "This student isn't sharing their activity.")
    lesson = sessions.lesson_of(session)
    tasks = []
    for a in conn.execute("SELECT * FROM assignments WHERE participant_id = ? ORDER BY position", (pid,)):
        a = dict(a)
        q = sessions.question(lesson, a)
        progress = conn.execute("SELECT done_at FROM progress WHERE participant_id = ? AND position = ?", (pid, a["position"])).fetchone()
        subs = conn.execute(
            "SELECT * FROM submissions WHERE participant_id = ? AND position = ? AND flagged = 0 ORDER BY id", (pid, a["position"])
        ).fetchall()
        tried = sum(1 for s in subs if s["kind"] in ("check", "run", "answer"))
        submitted = [s for s in subs if s["kind"] in ("check", "answer", "submit")]
        last = None
        if subs:
            s = (submitted or subs)[-1]
            last = s["reason"] or s["answer"]
        tasks.append({
            "position": a["position"], "type": a["type"], "condition": a["condition"], "title": q["title"],
            "done": bool(progress and progress["done_at"]),
            "attempts": max(tried, 1 if any(s["kind"] == "submit" for s in subs) else 0),
            "hints": conn.execute("SELECT COUNT(*) FROM hints_given WHERE participant_id = ? AND position = ?", (pid, a["position"])).fetchone()[0],
            "help": bool(conn.execute(
                "SELECT 1 FROM help_requests WHERE participant_id = ? AND position = ? AND status = 'open'", (pid, a["position"])
            ).fetchone()),
            "last": last,
        })
    saved = ai.latest(conn, f"participant:{pid}")
    return {
        "id": pid, "name": row["name"], "sharing": True, "position": row["position"], "tasks": tasks,
        "summary": {"text": saved["text"], "provider": saved["provider"]} if saved else None,
    }
