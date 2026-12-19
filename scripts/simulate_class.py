"""Run a simulated lecture session, so the teacher's live room and summary have something to show.

    LEAGUE_DB=/tmp/aita-demo.sqlite3 .venv/bin/python -m scripts.simulate_class
    LEAGUE_DB=/tmp/aita-demo.sqlite3 .venv/bin/python -m scripts.simulate_class --students 30 --close

It opens a session on the built-in lesson through the same HTTP API the browsers use (FastAPI's
TestClient, no server needed), then plays the lecture: students join, one live-coding question gets
a mix of right, wrong and spacing-variant lines, the exercise block runs under every condition
(wrong answers, reasons, open answers, real C# runs with compile errors, hints, help requests,
highlight-to-explain, activity events with backdated times), a few students switch sharing off,
the teacher answers part of the queues, and the survey comes in. The program ends in the
exercises part, so the live room is full; add --close for the summary.

Starting a session closes any session that is still open in that database, and the students are fake.
So the script refuses to run against a database that already holds any lecture session (for example the
one a running app or the Docker image uses) unless you pass --yes, and it refuses to run without LEAGUE_DB
unless you pass --yes. It never calls an AI unless you pass --ai. Code runs need a .NET SDK or Docker (like the app itself) and are skipped without one.
"""

import argparse
import os
import random
import sqlite3
import sys
import time

PARTS = ("lobby", "coding", "tasks", "survey")

# Live coding: what the class writes for Square.Area() (the line is removed from the teacher's code first).
CODING_ANSWERS = [
    (0.50, ["return side * side;"]),
    (0.12, ["return side*side;", "return  side * side ;", "return (side * side);"]),  # same thing, different spacing
    (0.10, ["return Math.Pow(side, 2);"]),
    (0.12, ["return side + side;", "return side * 2;", "return side * side * side;"]),
    (0.06, ["return 0;", "return side;"]),
    (0.10, ["return side * side"]),  # missing semicolon
]
OFF_TOPIC = "this is bullshit, who cares about squares"

CHOICE_REASONS_WRONG = ["I guessed.", "Seemed right to me.", "The type on the left decides which method runs.", "It looks like the first one."]
OPEN_WEAK = ["It loops over the shapes and prints them.", "I think it just runs the code in order.", "The interface does the work."]
KEYWORDS = ["interface", "override", "virtual", "abstract", "base", "static", "foreach", "new", "public", "return"]
COMMENTS = [
    "The hints helped, but I wanted them a bit sooner.",
    "Typing a line instead of a whole program made it easy to start.",
    "I liked getting feedback right away.",
    "Waiting for the teacher's feedback felt slow.",
    "More tasks like the code ones, please.",
]


class Sim:
    def __init__(self, app, rng, lesson, use_code):
        from fastapi.testclient import TestClient

        self.TestClient, self.app, self.rng, self.lesson, self.use_code = TestClient, app, rng, lesson, use_code
        self.refused = 0  # 4xx the app sent back on purpose (hidden text, closed asks)
        self.skipped_runs = 0

    def client(self):
        return self.TestClient(self.app)

    def call(self, client, method, path, ok=(200, 201), **kw):
        r = client.request(method, path, **kw)
        if r.status_code in ok:
            return r.json()
        if r.status_code in (409, 422, 503):
            self.refused += 1
            return None
        raise RuntimeError(f"{method} {path} -> {r.status_code}: {r.text[:200]}")

    def pick(self, weighted):
        x, acc = self.rng.random(), 0.0
        for weight, options in weighted:
            acc += weight
            if x <= acc:
                return self.rng.choice(options)
        return self.rng.choice(weighted[-1][1])


class Student:
    def __init__(self, sim, index):
        self.sim, self.index = sim, index
        self.c = sim.client()
        rng = sim.rng
        self.skill = min(0.97, max(0.2, rng.gauss(0.65, 0.2)))
        self.speed = rng.uniform(0.6, 1.7)  # multiplies the time spent
        self.tasks_done = 10 if rng.random() < 0.5 else rng.randint(3, 9)
        self.stuck_on_code = False
        self.me = None
        self.t0 = int(time.time() * 1000) - rng.randint(8, 40) * 60_000  # backdated activity

    # ---- plumbing ---------------------------------------------------------

    def get(self, path):
        return self.sim.call(self.c, "GET", path)

    def post(self, path, body):
        return self.sim.call(self.c, "POST", path, json=body)

    def join(self, code):
        self.me = self.sim.call(self.c, "POST", "/api/join", json={"code": code})

    def events(self, context, events, draft=None):
        body = {"context": context, "visit_id": f"sim-{self.index}-{context}", "events": events}
        if draft is not None:
            body["draft"] = draft
        self.post("/api/telemetry", body)

    def activity(self, context, *, minutes, line=None, typed=0, deleted=0, rewrites=0, regions=("prompt",)):
        """One visit's worth of events: time spent, where the pointer and caret rested, typing."""
        rng, t = self.sim.rng, self.t0
        active = int(minutes * 60_000 * self.speed)
        ev = [{"t": t, "type": "visit_start", "w": 1440, "h": 900}]
        for region in regions:
            ev.append({"t": t + 1000, "type": "dwell", "r": region, "ms": rng.randint(2, 20) * 1000})
        if line:
            ev.append({"t": t + 2000, "type": "caret", "line": line, "ms": rng.randint(5, 40) * 1000})
            ev.append({"t": t + 3000, "type": "edit", "line": line, "ins": typed, "del": 0})
            for k in range(rewrites):  # type, delete, retype: the rewrite signal
                ev.append({"t": t + 4000 + k * 3000, "type": "edit", "line": line, "ins": 0, "del": max(deleted, 2)})
                ev.append({"t": t + 5500 + k * 3000, "type": "edit", "line": line, "ins": typed, "del": 0})
        elif typed:
            ev.append({"t": t + 3000, "type": "edit", "line": 1, "ins": typed, "del": deleted})
        idle = int(active * rng.uniform(0.02, 0.25))
        ev.append({"t": t + 9000, "type": "time", "active": active, "idle": idle, "away": rng.choice([0, 0, 0, 4000, 15000])})
        ev.append({"t": t + 10_000, "type": "visit_end"})
        self.t0 += active + idle + 5000
        self.events(context, ev)


def reset_code(code: str, drop: str) -> tuple[str, int]:
    """The teacher's program without the line `drop`, and the number of the line before it."""
    lines = code.split("\n")
    at = next(i for i, l in enumerate(lines) if l.strip() == drop)
    del lines[at]
    return "\n".join(lines), at  # line `at` (1-based) is now the one before the gap


# ---- the parts -----------------------------------------------------------------------------


def live_coding(sim, teacher, session, students):
    base = f"/api/teacher/sessions/{session['id']}/coding"
    view = sim.call(teacher, "POST", f"/api/teacher/sessions/{session['id']}/part", json={"part": "coding"})
    code = view["coding"]["code"]
    if sim.use_code:
        sim.call(teacher, "POST", f"{base}/run", json={"code": code})
    code, after = reset_code(code, "return 0;")
    sim.call(teacher, "PUT", f"{base}/code", json={"code": code})
    sim.call(teacher, "POST", f"{base}/ask", json={"prompt": "What should `Square.Area()` return?", "after_line": after})

    for i, s in enumerate(students):
        if i == 1:
            s.post("/api/explain", {"context": "coding", "selection": "interface", "level": "simple"})
        s.activity("coding", minutes=0.4, line=after + 1, typed=18, regions=("code",))
        if i == 3:
            s.post("/api/coding/answer", {"code": OFF_TOPIC})  # hidden, and the student is told; they don't try again
            continue
        line = sim.pick(CODING_ANSWERS)
        s.post("/api/coding/answer", {"code": line})
        if sim.rng.random() < 0.15:  # changes their mind
            s.post("/api/coding/answer", {"code": "return side * side;"})

    sim.call(teacher, "POST", f"{base}/close")
    shown = sim.call(teacher, "POST", f"{base}/group")
    groups = (shown or {}).get("groups") or []
    if groups:
        sim.call(teacher, "POST", f"{base}/spotlight", json={"code": groups[0]["code"]})
        sim.call(teacher, "POST", f"{base}/use", json={"code": groups[0]["code"]})
    return len(groups)


def by_title(lesson, kind, title):
    return next(q for q in lesson["tasks"][kind] if q["title"] == title)


def mutations(solution: str) -> list[str]:
    """Plausible wrong lines for a code task: a compile error, a wrong operator, a wrong value."""
    out = [solution.rstrip().removesuffix("}").rstrip().removesuffix(";")]  # no semicolon / unbalanced: compile error
    for a, b in (("*", "+"), ("+", "-"), ("+=", "="), ("* 3", "* 2")):
        if a in solution:
            out.append(solution.replace(a, b, 1))
            break
    out.append("return 0;")
    return out


def explain_something(s, view, pos):
    text = (view.get("code") or "") + (view["gap"]["before"] + view["gap"]["after"] if view.get("gap") else "")
    words = [w for w in KEYWORDS if w in text]
    if words and view["allows"]["explain"] and s.sim.rng.random() < 0.4:
        s.post("/api/explain", {"context": f"task:{pos}", "selection": s.sim.rng.choice(words), "level": s.sim.rng.choice(["simple", "medium", "technical"])})


def do_choice(s, view, pos, q):
    rng = s.sim.rng
    right = rng.random() < 0.25 + 0.7 * s.skill
    wrong = [o for o in view["options"] if o != q["answer"]]
    trap = next((o for o in q.get("misconceptions", {}) if o in wrong), None) or rng.choice(wrong)
    pick = q["answer"] if right else trap
    reason = None
    if view["allows"]["reason"]:
        good = (q["key_ideas"][0] if q.get("key_ideas") else "It follows the object's real type.")[:200]
        reason = good if right else rng.choice(CHOICE_REASONS_WRONG)
    explain_something(s, view, pos)
    s.activity(f"task:{pos}", minutes=rng.uniform(0.4, 1.2), regions=("prompt", "options", "code"))
    s.events(f"task:{pos}", [{"t": s.t0, "type": "choose", "option": pick}])
    result = s.post(f"/api/tasks/{pos}/check", {"answer": pick, "reason": reason})
    if result and not result["correct"] and rng.random() < 0.6:  # thinks again
        s.activity(f"task:{pos}", minutes=0.3, regions=("options",))
        s.post(f"/api/tasks/{pos}/check", {"answer": q["answer"], "reason": "On second thought, the object decides, not the variable's type." if reason else None})


def do_open(s, view, pos, q, is_off_topic_student):
    rng = s.sim.rng
    full = q["model_answer"]
    sentence = full.split(". ")[0].rstrip(".") + "."
    text = full if rng.random() < s.skill * 0.7 else (sentence if rng.random() < 0.6 else rng.choice(OPEN_WEAK))
    text = text[:590]
    s.activity(f"task:{pos}", minutes=rng.uniform(0.8, 2.5), typed=len(text), deleted=rng.randint(0, 25), regions=("prompt", "answer"))
    if is_off_topic_student:
        s.post(f"/api/tasks/{pos}/answer", {"text": OFF_TOPIC})  # refused: the student is told, the teacher counts it as hidden
    s.post(f"/api/tasks/{pos}/answer", {"text": text})


def do_code(s, view, pos, q, will_finish):
    sim, rng = s.sim, s.sim.rng
    gap = view["gap"]
    wrongs = mutations(q["solution"])
    attempts = [] if rng.random() < s.skill * 0.5 else wrongs[: rng.randint(1, len(wrongs))]
    if not will_finish:
        attempts = (wrongs * 3)[:5]  # keeps failing
    final = q["solution"] if will_finish else None
    cond = view["condition"]

    s.activity(
        f"task:{pos}", minutes=rng.uniform(1.0, 3.0) * (1 + len(attempts) * 0.4), line=gap["line"], typed=len(q["solution"]),
        deleted=rng.randint(3, 20), rewrites=rng.randint(2, 5) if (len(attempts) > 1 or not will_finish) else rng.randint(0, 1),
        regions=("prompt", "code", "tests"),
    )
    explain_something(s, view, pos)
    for line in attempts:
        if sim.use_code:
            s.post(f"/api/tasks/{pos}/run", {"line": line})
        else:
            sim.skipped_runs += 1
        if view["allows"]["hints"] and rng.random() < 0.7:
            s.post(f"/api/tasks/{pos}/hint", {"line": line})
    if cond == "ask_teacher" and (not will_finish or rng.random() < 0.4):
        s.post(f"/api/tasks/{pos}/help", {"message": rng.choice(["Why does it not compile?", "I don't see what is wrong.", "", "Is it the return type?"]), "line": (attempts or [""])[-1] or None})
    if final:
        if sim.use_code:
            s.post(f"/api/tasks/{pos}/run", {"line": final})
        s.post(f"/api/tasks/{pos}/submit", {"line": final})
    elif attempts and cond == "teacher_ai":
        s.post(f"/api/tasks/{pos}/submit", {"line": attempts[-1]})


def work(sim, students):
    off_topic = sim.rng.choice(students[4:] or students).index
    for s in students:
        state = s.get("/api/state")
        items = state["tasks"]["items"]
        for n, item in enumerate(items):
            if n >= s.tasks_done:
                break
            pos = item["position"]
            view = s.get(f"/api/tasks/{pos}")
            if view is None:
                continue
            kind = view["type"]
            q = by_title(sim.lesson, kind, view["title"])
            if kind == "choice":
                do_choice(s, view, pos, q)
            elif kind == "open":
                explain_something(s, view, pos)
                do_open(s, view, pos, q, s.index == off_topic)
            else:
                stuck_here = s.stuck_on_code and n == s.tasks_done - 1
                do_code(s, view, pos, q, will_finish=not stuck_here)


def teacher_work(sim, teacher, session):
    """What a teacher does while the room works: send one piece of feedback, answer some questions."""
    sid = session["id"]
    view = sim.call(teacher, "GET", "/api/teacher/sessions/current")
    sent = 0
    for q in view["feedback"]:
        if not q["waiting"]:
            continue
        drafted = sim.call(teacher, "POST", f"/api/teacher/sessions/{sid}/feedback/draft", json={"type": q["type"], "variant": q["variant"]})
        for g in next((x for x in (drafted or view)["feedback"] if x["variant"] == q["variant"] and x["type"] == q["type"]), {"groups": []})["groups"]:
            if sent < 2 and g["status"] == "draft":
                sim.call(teacher, "POST", f"/api/teacher/feedback/{g['id']}/send", json={"text": g["draft"]})
                sent += 1
    view = sim.call(teacher, "GET", "/api/teacher/sessions/current")
    answered = 0
    for i, h in enumerate(view["help"]):
        if i % 2 == 0:
            draft = sim.call(teacher, "POST", f"/api/teacher/help/{h['id']}/draft")
            sim.call(teacher, "POST", f"/api/teacher/help/{h['id']}/reply", json={"text": (draft or {}).get("text") or "Look at the line before the gap."})
            answered += 1
        elif i % 4 == 1:
            sim.call(teacher, "POST", f"/api/teacher/help/{h['id']}/coming")
            answered += 1
    return sent, answered


def survey(sim, students):
    done = 0
    for s in students:
        if sim.rng.random() < 0.12:
            continue  # didn't get to it
        q = s.get("/api/survey")
        if not q or q["submitted"]:
            continue
        def rate(mean):
            return max(1, min(5, round(sim.rng.gauss(mean, 1))))

        asks = q.get("asks", {})
        answers = {
            "switch": sim.rng.choices(["yes", "no", "dont_mind"], [0.5, 0.15, 0.35])[0],
            "followed_live": rate(3.6),
            "explain_useful": None if sim.rng.random() < 0.3 else rate(3.8),
            "exercises_liked": rate(3.7) if asks.get("exercises") else None,
            "explain_made_think": rate(3.4) if asks.get("explain") else None,
            "ai_helped": rate(3.9) if asks.get("ai_feedback") else None,
            "ai_trusted": rate(3.5) if asks.get("ai_feedback") else None,
            "prefer": sim.rng.choices(["just_pick", "explain_ai", "no_preference"], [0.35, 0.45, 0.2])[0] if asks.get("compare") else None,
            "ai_change": "Shorter feedback." if asks.get("ai_feedback") and sim.rng.random() < 0.15 else "",
            "comment": sim.rng.choice(COMMENTS) if sim.rng.random() < 0.3 else "",
        }
        if s.post("/api/survey", {"answers": answers}):
            done += 1
    return done


def existing_sessions(path) -> int:
    """How many lecture sessions the database file already holds.

    0 only when there is no file or no `lecture_sessions` table yet. Any other problem (locked,
    unreadable, not a database) raises sqlite3.Error: the caller must not assume the database is empty.
    """
    if not os.path.exists(path):
        return 0
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
    try:
        return conn.execute("SELECT COUNT(*) FROM lecture_sessions").fetchone()[0]
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return 0
        raise
    finally:
        conn.close()


# ---- main ----------------------------------------------------------------------------------


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--students", type=int, default=24)
    ap.add_argument("--seed", type=int, default=7, help="same seed, same class")
    ap.add_argument("--close", action="store_true", help="close the session at the end, for the summary")
    ap.add_argument("--part", choices=PARTS, default="tasks", help="the part the room is left in (default: tasks)")
    ap.add_argument("--no-code", action="store_true", help="don't run any C# (also the case without .NET or Docker)")
    ap.add_argument("--ai", action="store_true", help="use the configured AI provider (default: offline)")
    ap.add_argument("--yes", action="store_true", help="run even without LEAGUE_DB, or against a database that already has sessions (closes an open one)")
    args = ap.parse_args(argv)

    if not os.environ.get("LEAGUE_DB") and not args.yes:
        sys.exit("Set LEAGUE_DB to a database file you can throw away (or pass --yes to use the default one).\nThis writes demo data.")
    if not args.ai:
        os.environ["AI_PROVIDER"] = "offline"

    from backend import config, lessons, runner

    if not args.yes:
        try:
            have = existing_sessions(config.DB_PATH)
        except sqlite3.Error as e:
            sys.exit(
                f"Could not check {config.DB_PATH} for existing sessions ({e}). Nothing was changed.\n"
                "If a live app is using it, point the simulator at a throwaway database instead: "
                "LEAGUE_DB=/tmp/aita-demo.sqlite3 python -m scripts.simulate_class\n"
                "or pass --yes to run anyway."
            )
        if have:
            sys.exit(
                f"{config.DB_PATH} already holds {have} lecture session(s), possibly a live one. Nothing was changed.\n"
                "Point the simulator at a throwaway database: LEAGUE_DB=/tmp/aita-demo.sqlite3 python -m scripts.simulate_class\n"
                "or pass --yes to add the class to this one (an open session would be closed)."
            )
    from backend.app import app

    rng = random.Random(args.seed)
    can_run = not args.no_code and runner.backend() is not None
    if not can_run and not args.no_code:
        print("No .NET SDK or Docker found: skipping code runs.")

    from fastapi.testclient import TestClient

    if not config.TEACHER_PASSWORD.strip():
        sys.exit("Set LEAGUE_TEACHER_PASSWORD before running the simulator.")
    with TestClient(app) as teacher:  # runs the app's startup, which creates the database
        sim = Sim(app, rng, lessons.BUILTIN, can_run)
        if sim.call(teacher, "POST", "/api/teacher/login", json={"password": config.TEACHER_PASSWORD}) is None:
            sys.exit("The teacher password was refused.")
        session = sim.call(teacher, "POST", "/api/teacher/sessions", json={"lesson_id": "builtin-interfaces"})["session"]
        print(f"Session {session['id']}: {session['title']}")

        students = [Student(sim, i) for i in range(args.students)]
        for s in students:
            s.join(session["join_code"])
        print(f"{len(students)} students joined")

        groups = live_coding(sim, teacher, session, students)
        print(f"Live coding: {groups} different answers")

        sim.call(teacher, "POST", f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
        quiet = rng.sample(students, min(3, len(students)))
        for s in quiet:
            sim.call(s.c, "PUT", "/api/me/sharing", json={"sharing": False})
        for s in rng.sample([s for s in students if s not in quiet], min(3, max(0, len(students) - 3))):
            s.stuck_on_code = True
            s.tasks_done = max(s.tasks_done, 5)
        work(sim, students)
        sent, answered = teacher_work(sim, teacher, session)
        print(f"Exercises: {len(quiet)} not sharing; teacher sent {sent} feedback, answered {answered} help requests")

        sim.call(teacher, "POST", f"/api/teacher/sessions/{session['id']}/part", json={"part": "survey"})
        print(f"Survey: {survey(sim, students)} sent")

        view = sim.call(teacher, "POST", f"/api/teacher/sessions/{session['id']}/part", json={"part": args.part})
        room = view["room"]
        print(f"Room: {room['joined']} joined, {room['not_sharing']} not sharing, {room['done']} done, {room['stuck']} stuck, {room['needs_you']} need you; {view['hidden']} hidden")
        if sim.skipped_runs:
            print(f"{sim.skipped_runs} code runs skipped")
        print(f"{sim.refused} requests refused by the app (hidden texts and closed asks are expected; a high number means the API has drifted)")

        if args.close:
            sim.call(teacher, "POST", f"/api/teacher/sessions/{session['id']}/close")
            sim.call(teacher, "POST", f"/api/teacher/sessions/{session['id']}/summary/note")
            summary = sim.call(teacher, "GET", f"/api/teacher/sessions/{session['id']}/summary")
            print(f"Closed. Summary: {summary['participants']} participants")

    print()
    print(f"Join code   {session['join_code']}")
    print(f"Teacher     {config.PUBLIC_URL}/teach   (use LEAGUE_TEACHER_PASSWORD)")
    if args.close:
        print(f"Summary     {config.PUBLIC_URL}/teach/sessions/{session['id']}")
    print(f"Database    {config.DB_PATH}")


if __name__ == "__main__":
    main()
