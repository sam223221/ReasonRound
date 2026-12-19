import copy
import json

import pytest

from backend import analytics, db, lessons, runner, sessions

BUILTIN = lessons.BUILTIN


# ---- helpers -----------------------------------------------------------------


def pid_of(client):
    name = client.get("/api/me").json()["name"]
    with db.transaction() as conn:
        return conn.execute("SELECT id FROM participants WHERE name = ?", (name,)).fetchone()["id"]


def slot(client, type, condition):
    """(position, variant, question) of the student's task of this type and condition."""
    pid = pid_of(client)
    with db.transaction() as conn:
        a = conn.execute(
            "SELECT position, variant FROM assignments WHERE participant_id = ? AND type = ? AND condition = ?", (pid, type, condition)
        ).fetchone()
    return a["position"], a["variant"], BUILTIN["tasks"][type][a["variant"]]


def current(teacher):
    return teacher.get("/api/teacher/sessions/current").json()


def tasks_part(teacher, session):
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})


def tile_of(view, client):
    name = client.get("/api/me").json()["name"]
    return next((t for t in view["tiles"] if t["name"] == name), None)


def telemetry(client, context, events, **extra):
    return client.post("/api/telemetry", json={"context": context, "visit_id": "v", "events": events, **extra})


# ---- tiles ---------------------------------------------------------------------


def test_tiles_show_sharing_students_only(teacher, session, join):
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
    a, b = join(), join()
    b.put("/api/me/sharing", json={"sharing": False})
    view = teacher.get("/api/teacher/sessions/current").json()
    names = [t["name"] for t in view["tiles"]]
    assert names == [a.get("/api/me").json()["name"]]
    assert view["room"] == {**view["room"], "joined": 2, "not_sharing": 1}
    assert b.post("/api/telemetry", json={"context": "task:0", "visit_id": "v", "events": [{"t": 1, "type": "hidden"}]}).json()["stored"] == 0


def test_tile_fields_and_sort_order(teacher, session, join):
    tasks_part(teacher, session)
    a, b, c = join(), join(), join()
    view = current(teacher)
    tile = tile_of(view, a)
    assert set(tile) == {"id", "name", "position", "total", "done", "type", "condition", "status", "title"}
    assert tile["total"] == 10 and tile["done"] == 0 and tile["status"] == "working"
    # b finishes a task, c asks for help: needs_you first, then working, names break ties.
    pos, _, _ = slot(c, "code", "ask_teacher")
    c.get(f"/api/tasks/{pos}")
    c.post(f"/api/tasks/{pos}/help", json={"message": "stuck"})
    view = current(teacher)
    assert [t["status"] for t in view["tiles"]][0] == "needs_you"
    assert tile_of(view, c)["status"] == "needs_you" and tile_of(view, c)["position"] == pos
    rest = [t["name"] for t in view["tiles"][1:]]
    assert rest == sorted(rest)
    assert view["room"]["needs_you"] == 1


def test_tile_follows_the_current_task_and_done_count(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, variant, _ = slot(s, "open", "teacher_only")
    s.get(f"/api/tasks/{pos}")
    s.post(f"/api/tasks/{pos}/answer", json={"text": "It hides the details behind a contract."})
    tile = tile_of(current(teacher), s)
    assert (tile["position"], tile["done"], tile["type"], tile["condition"]) == (pos, 1, "open", "teacher_only")
    assert tile["title"] == lessons.BUILTIN["tasks"]["open"][variant]["title"]  # the question, not the shuffled position


def test_done_when_every_task_is_done(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pid = pid_of(s)
    with db.transaction() as conn:
        for i in range(10):
            conn.execute("INSERT INTO progress (participant_id, position, started_at, done_at) VALUES (?, ?, 1, 2)", (pid, i))
    view = current(teacher)
    assert tile_of(view, s)["status"] == "done" and view["room"]["done"] == 1


def test_idle_after_two_minutes_without_a_request(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pid = pid_of(s)
    with db.transaction() as conn:
        conn.execute("UPDATE participants SET last_seen = ? WHERE id = ?", (db.now() - 300, pid))
    assert tile_of(current(teacher), s)["status"] == "idle"
    s.get("/api/state")  # any request brings them back
    assert tile_of(current(teacher), s)["status"] == "working"


def test_last_seen_is_written_at_most_every_ten_seconds(teacher, session, join):
    s = join()
    pid = pid_of(s)
    with db.transaction() as conn:
        conn.execute("UPDATE participants SET last_seen = ? WHERE id = ?", (db.now() - 5, pid))
    before = db.now() - 5
    s.get("/api/state")
    with db.transaction() as conn:
        assert conn.execute("SELECT last_seen FROM participants WHERE id = ?", (pid,)).fetchone()[0] == pytest.approx(before)
        conn.execute("UPDATE participants SET last_seen = ? WHERE id = ?", (db.now() - 11, pid))
    s.get("/api/state")
    with db.transaction() as conn:
        assert conn.execute("SELECT last_seen FROM participants WHERE id = ?", (pid,)).fetchone()[0] > db.now() - 3


def test_a_struggling_student_is_stuck_and_listed_first(teacher, session, join):
    tasks_part(teacher, session)
    calm, rough = join(), join()
    pos, _, _ = slot(rough, "code", "no_help")
    rough.get(f"/api/tasks/{pos}")
    pid = pid_of(rough)
    failed = json.dumps({"status": "failed", "tests": [{"name": "t", "passed": False, "message": None}], "compile_error": None, "output": ""})
    with db.transaction() as conn:
        for i in range(5):
            conn.execute(
                "INSERT INTO submissions (participant_id, position, kind, answer, correct, result, created_at) VALUES (?, ?, 'run', 'return;', 0, ?, ?)",
                (pid, pos, failed, db.now() + i),
            )
    r = telemetry(rough, f"task:{pos}", [
        {"t": 1, "type": "edit", "line": 1, "ins": 60, "del": 0},
        {"t": 2, "type": "edit", "line": 1, "ins": 0, "del": 60},
        {"t": 3, "type": "time", "active": 1000, "idle": 300000, "away": 0},
    ])
    assert r.json()["stored"] == 3
    view = current(teacher)
    assert tile_of(view, rough)["status"] == "stuck"
    assert view["tiles"][0]["id"] == pid and view["room"]["stuck"] == 1
    assert tile_of(view, calm)["status"] == "working"


def test_needs_you_beats_stuck_and_help_from_a_non_sharing_student_still_counts(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, _, _ = slot(s, "code", "ask_teacher")
    s.get(f"/api/tasks/{pos}")
    s.post(f"/api/tasks/{pos}/help", json={"message": "help"})
    s.put("/api/me/sharing", json={"sharing": False})
    view = current(teacher)
    assert view["tiles"] == [] and view["room"]["needs_you"] == 1
    assert [h["name"] for h in view["help"]] == [s.get("/api/me").json()["name"]]


# ---- per question: where the class is, and where in the code ---------------------------


def same_question(client, type, variant):
    """(position, condition) of the client's task that is this question."""
    with db.transaction() as conn:
        a = conn.execute(
            "SELECT position, condition FROM assignments WHERE participant_id = ? AND type = ? AND variant = ?", (pid_of(client), type, variant)
        ).fetchone()
    return a["position"], a["condition"]


def question_of(view, type, variant):
    return next(q for q in view["questions"] if q["type"] == type and q["variant"] == variant)


def test_each_question_says_how_many_are_on_it_stuck_and_done(teacher, session, join):
    tasks_part(teacher, session)
    a, b, c, quiet = join(), join(), join(), join()
    quiet.put("/api/me/sharing", json={"sharing": False})
    view = current(teacher)
    assert [(q["type"], q["variant"]) for q in view["questions"]] == [
        (t, v) for t in ("choice", "open", "code") for v in range(len(BUILTIN["tasks"][t]))
    ]
    assert all(q["on_it"] == q["stuck"] == q["done"] == 0 for q in view["questions"])

    pos, variant, q = slot(a, "code", "no_help")
    a.get(f"/api/tasks/{pos}")
    b_pos, _ = same_question(b, "code", variant)
    b.get(f"/api/tasks/{b_pos}")
    b.post(f"/api/tasks/{b_pos}/submit", json={"line": "return 1;"})
    q_pos, _ = same_question(quiet, "code", variant)
    quiet.get(f"/api/tasks/{q_pos}")  # not sharing: not counted anywhere
    c_pos, _ = same_question(c, "code", variant)
    c.get(f"/api/tasks/{c_pos}")
    with db.transaction() as conn:  # c asks for help (whatever its condition): a tile that needs you counts as stuck
        conn.execute(
            "INSERT INTO help_requests (session_id, participant_id, position, status, created_at) VALUES (?, ?, ?, 'open', ?)",
            (session["id"], pid_of(c), c_pos, db.now()),
        )
    view = current(teacher)
    assert tile_of(view, c)["status"] == "needs_you"
    entry = question_of(view, "code", variant)
    assert entry["title"] == q["title"] and entry["code"] == q["code"]
    # a and c are on it (c stuck); b handed it in and is done with it.
    assert (entry["on_it"], entry["stuck"], entry["done"]) == (2, 1, 1)


def test_the_code_heat_map_counts_time_edits_and_rewrites_per_line(teacher, session, join):
    tasks_part(teacher, session)
    a, b, quiet = join(), join(), join()
    pos, variant, q = slot(a, "code", "no_help")
    b_pos, _ = same_question(b, "code", variant)
    q_pos, _ = same_question(quiet, "code", variant)
    for client, at in ((a, pos), (b, b_pos), (quiet, q_pos)):
        client.get(f"/api/tasks/{at}")
    telemetry(a, f"task:{pos}", [
        {"t": 1, "type": "caret", "line": 5, "ms": 3000},
        {"t": 2, "type": "dwell", "r": "editor", "line": 5, "ms": 1000},
        {"t": 3, "type": "edit", "line": 5, "ins": 10, "del": 0},
        {"t": 4, "type": "edit", "line": 5, "ins": 0, "del": 4},
        {"t": 5, "type": "edit", "line": 5, "ins": 5, "del": 0},  # typed, deleted, typed again: one rewrite
        {"t": 6, "type": "dwell", "r": "prompt", "ms": 9000},  # not over the code
    ])
    telemetry(b, f"task:{b_pos}", [
        {"t": 1, "type": "caret", "line": 2, "ms": 500},
        {"t": 2, "type": "edit", "line": 5, "ins": 3, "del": 3},
    ])
    quiet.put("/api/me/sharing", json={"sharing": False})
    telemetry(quiet, f"task:{q_pos}", [{"t": 1, "type": "caret", "line": 1, "ms": 99000}])
    heat = question_of(current(teacher), "code", variant)["heat"]
    assert heat == [
        {"line": 2, "ms": 500, "edits": 0, "rewrites": 0},
        {"line": 5, "ms": 4000, "edits": 25, "rewrites": 1},  # edits count characters typed and deleted
    ]
    # Questions with no code to shade have no heat map.
    assert all(x["heat"] == [] and x["code"] is None for x in current(teacher)["questions"] if x["type"] == "open" and not BUILTIN["tasks"]["open"][x["variant"]].get("code"))


# ---- telemetry -----------------------------------------------------------------


def test_telemetry_stores_cleaned_events_and_updates_the_draft(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, _, _ = slot(s, "code", "no_help")
    s.get(f"/api/tasks/{pos}")
    events = [
        {"t": 1, "type": "edit", "line": 3, "ins": 4, "del": 0, "junk": "x"},
        {"t": 2, "type": "nonsense"},
        {"t": "x", "type": "hidden"},
        {"t": 3, "type": "dwell", "r": "option:A", "ms": 500},
    ]
    r = telemetry(s, f"task:{pos}", events, draft="return 1;")
    assert r.status_code == 200 and r.json() == {"stored": 2}
    with db.transaction() as conn:
        rows = conn.execute("SELECT context, type, data FROM events ORDER BY id").fetchall()
        assert [(x["context"], x["type"]) for x in rows] == [(f"task:{pos}", "edit"), (f"task:{pos}", "dwell")]
        assert json.loads(rows[0]["data"]) == {"line": 3, "ins": 4, "del": 0}
        assert conn.execute("SELECT draft FROM progress WHERE participant_id = ? AND position = ?", (pid_of(s), pos)).fetchone()[0] == "return 1;"
    assert s.get(f"/api/tasks/{pos}").json()["state"]["draft"] == "return 1;"


def test_telemetry_accepts_coding_and_rejects_other_contexts(teacher, session, join):
    s = join()
    assert telemetry(s, "coding", [{"t": 1, "type": "hidden"}], draft="ignored").json()["stored"] == 1
    for bad in ("task:99", "task:x", "match", "task:-1", ""):
        assert telemetry(s, bad, [{"t": 1, "type": "hidden"}]).status_code == 422
    assert s.post("/api/telemetry", json={"context": "coding", "visit_id": "", "events": []}).status_code == 422


def test_sharing_off_stores_no_events_but_keeps_the_draft(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, _, _ = slot(s, "code", "no_help")
    s.put("/api/me/sharing", json={"sharing": False})
    assert telemetry(s, f"task:{pos}", [{"t": 1, "type": "hidden"}], draft="return 2;").json() == {"stored": 0}
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
        # The draft is what brings a typed answer back after a reload: functional, not tracking.
        assert [r["draft"] for r in conn.execute("SELECT draft FROM progress WHERE draft IS NOT NULL")] == ["return 2;"]


# ---- participant detail ----------------------------------------------------------


def test_participant_detail(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, _, q = slot(s, "choice", "plain")
    s.get(f"/api/tasks/{pos}")
    wrong = next(o for o in q["options"] if o != q["answer"])
    s.post(f"/api/tasks/{pos}/check", json={"answer": wrong})
    s.post(f"/api/tasks/{pos}/check", json={"answer": q["answer"]})
    d = teacher.get(f"/api/teacher/participants/{pid_of(s)}").json()
    assert set(d) == {"id", "name", "sharing", "position", "tasks", "summary"} and d["summary"] is None
    assert d["sharing"] is True and d["position"] == pos and len(d["tasks"]) == 10
    t = next(t for t in d["tasks"] if t["position"] == pos)
    assert set(t) == {"position", "type", "condition", "title", "done", "attempts", "hints", "help", "last"}
    assert (t["type"], t["condition"], t["title"], t["done"], t["attempts"], t["last"]) == ("choice", "plain", q["title"], True, 2, q["answer"])
    other = next(t for t in d["tasks"] if t["position"] != pos)
    assert (other["done"], other["attempts"], other["last"], other["help"]) == (False, 0, None, False)


def test_detail_last_leaves_out_hidden_text_and_shows_the_reason(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, _, q = slot(s, "choice", "explain")
    s.post(f"/api/tasks/{pos}/check", json={"answer": q["options"][0], "reason": "the variable holds one object"})
    s.post(f"/api/tasks/{pos}/check", json={"answer": q["options"][0], "reason": "this is shit"})
    d = teacher.get(f"/api/teacher/participants/{pid_of(s)}").json()
    t = next(t for t in d["tasks"] if t["position"] == pos)
    assert t["last"] == "the variable holds one object" and t["attempts"] == 1


def test_detail_404_when_not_sharing(teacher, session, join):
    s = join()
    s.put("/api/me/sharing", json={"sharing": False})
    r = teacher.get(f"/api/teacher/participants/{pid_of(s)}")
    assert r.status_code == 404 and r.json()["detail"] == "This student isn't sharing their activity."
    assert teacher.get("/api/teacher/participants/9999").status_code == 404


def test_detail_needs_the_teacher(app, session, join):
    from fastapi.testclient import TestClient

    s = join()
    assert TestClient(app).get(f"/api/teacher/participants/{pid_of(s)}").status_code == 401
    assert s.get(f"/api/teacher/participants/{pid_of(s)}").status_code == 401


# ---- help --------------------------------------------------------------------------


def test_help_request_reaches_teacher_and_reply_reaches_student(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, _, q = slot(s, "code", "ask_teacher")
    s.get(f"/api/tasks/{pos}")
    s.post(f"/api/tasks/{pos}/help", json={"message": "I don't get the interface", "line": "return 1;"})
    view = current(teacher)
    assert len(view["help"]) == 1
    h = view["help"][0]
    assert (h["name"], h["position"], h["title"], h["message"], h["code"]) == (
        s.get("/api/me").json()["name"], pos, q["title"], "I don't get the interface", "return 1;",
    )
    assert h["participant_id"] == pid_of(s) and h["created_at"] > 0
    assert tile_of(view, s)["status"] == "needs_you"

    draft = teacher.post(f"/api/teacher/help/{h['id']}/draft").json()["text"]
    assert draft == q["hints"][0]  # offline: the task's first hint

    assert teacher.post(f"/api/teacher/help/{h['id']}/reply", json={"text": "Look at the name of the method."}).json() == {"ok": True}
    view = s.get(f"/api/tasks/{pos}").json()
    assert [(m["kind"], m["text"], m["source"]) for m in view["messages"]] == [("help_reply", "Look at the name of the method.", "teacher")]
    assert view["state"]["help"] == {"status": "answered"}
    after = current(teacher)
    assert after["help"] == [] and tile_of(after, s)["status"] == "working"
    assert after["room"]["needs_you"] == 0
    # Answered once; a second reply can't go out.
    assert teacher.post(f"/api/teacher/help/{h['id']}/reply", json={"text": "again"}).status_code == 409


def test_on_my_way_closes_the_request(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, _, _ = slot(s, "code", "ask_teacher")
    s.get(f"/api/tasks/{pos}")
    s.post(f"/api/tasks/{pos}/help", json={"message": ""})
    hid = current(teacher)["help"][0]["id"]
    assert teacher.post(f"/api/teacher/help/{hid}/coming").json() == {"ok": True}
    m = s.get(f"/api/tasks/{pos}").json()["messages"]
    assert [(x["kind"], x["text"], x["source"]) for x in m] == [("on_my_way", "On my way.", "teacher")]
    assert current(teacher)["help"] == []
    assert teacher.post(f"/api/teacher/help/{hid}/coming").status_code == 409


def test_help_endpoints_404_and_validation(teacher, session, join):
    assert teacher.post("/api/teacher/help/999/draft").status_code == 404
    assert teacher.post("/api/teacher/help/999/reply", json={"text": "x"}).status_code == 404
    assert teacher.post("/api/teacher/help/999/coming").status_code == 404
    tasks_part(teacher, session)
    s = join()
    pos, _, _ = slot(s, "code", "ask_teacher")
    s.post(f"/api/tasks/{pos}/help", json={"message": "x"})
    hid = current(teacher)["help"][0]["id"]
    assert teacher.post(f"/api/teacher/help/{hid}/reply", json={"text": "   "}).status_code == 422


def test_help_draft_from_ai_is_used_unless_it_leaks(teacher, session, join, monkeypatch):
    from backend import ai

    tasks_part(teacher, session)
    s = join()
    pos, _, q = slot(s, "code", "ask_teacher")
    s.post(f"/api/tasks/{pos}/help", json={"message": "stuck", "line": "return 1;"})
    hid = current(teacher)["help"][0]["id"]
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "complete", lambda *a, **k: "What does the interface ask the class to provide?")
    assert teacher.post(f"/api/teacher/help/{hid}/draft").json()["text"] == "What does the interface ask the class to provide?"
    monkeypatch.setattr(ai, "complete", lambda *a, **k: f"Just write {q['solution']}")
    assert teacher.post(f"/api/teacher/help/{hid}/draft").json()["text"] == q["hints"][0]

    def down(*a, **k):
        raise ai.SummaryError("down")

    monkeypatch.setattr(ai, "complete", down)
    assert teacher.post(f"/api/teacher/help/{hid}/draft").json()["text"] == q["hints"][0]


# ---- feedback queue --------------------------------------------------------------


def open_students(teacher, session, join, n=4):
    """n students who have joined the tasks part, grouped by the variant of their teacher_ai open task."""
    tasks_part(teacher, session)
    by_variant = {}
    for _ in range(n):
        c = join()
        pos, variant, q = slot(c, "open", "teacher_ai")
        by_variant.setdefault(variant, []).append((c, pos))
    return by_variant


def test_feedback_queue_round_trip(teacher, session, join):
    by_variant = open_students(teacher, session, join, 4)
    variant, group = next((v, g) for v, g in by_variant.items() if len(g) >= 2)
    q = BUILTIN["tasks"]["open"][variant]
    (named, pos_a), (missed, pos_b) = group[0], group[1]
    named.post(f"/api/tasks/{pos_a}/answer", json={"text": f"The loop only needs the {q['key_ideas'][0]} to work."})
    missed.post(f"/api/tasks/{pos_b}/answer", json={"text": "It just prints stuff for every item."})

    view = current(teacher)
    entry = next(e for e in view["feedback"] if e["variant"] == variant)
    assert (entry["type"], entry["title"], entry["waiting"], entry["groups"]) == ("open", q["title"], 2, [])

    drafted = teacher.post(f"/api/teacher/sessions/{session['id']}/feedback/draft", json={"type": "open", "variant": variant}).json()
    entry = next(e for e in drafted["feedback"] if e["variant"] == variant)
    assert entry["waiting"] == 0 and [g["status"] for g in entry["groups"]] == ["draft", "draft"]
    assert sum(g["count"] for g in entry["groups"]) == 2
    assert {g["label"] for g in entry["groups"]} == {"Named a key idea", "Missed the key idea"}
    for g in entry["groups"]:
        assert g["reason"] and g["draft"] and g["examples"]
    hit = next(g for g in entry["groups"] if g["label"] == "Named a key idea")
    miss = next(g for g in entry["groups"] if g["label"] == "Missed the key idea")
    assert hit["examples"] == [f"The loop only needs the {q['key_ideas'][0]} to work."]

    assert teacher.post(f"/api/teacher/feedback/{hit['id']}/send", json={"text": "Good: now say why it matters."}).json() == {"ok": True}
    seen = named.get(f"/api/tasks/{pos_a}").json()
    assert [(m["kind"], m["text"], m["source"]) for m in seen["messages"]] == [("feedback", "Good: now say why it matters.", "teacher")]
    assert seen["state"]["waiting"] is False
    assert seen["state"]["feedback"] == {"feedback": "Good: now say why it matters.", "source": "teacher"}

    assert teacher.post(f"/api/teacher/feedback/{miss['id']}/skip").json() == {"ok": True}
    kept = missed.get(f"/api/tasks/{pos_b}").json()
    assert kept["messages"] == [] and kept["state"]["waiting"] is True  # skipped: nothing sent

    final = current(teacher)
    entry = next(e for e in final["feedback"] if e["variant"] == variant)
    assert {g["status"] for g in entry["groups"]} == {"sent", "skipped"} and entry["waiting"] == 0
    # A group can only be answered once.
    assert teacher.post(f"/api/teacher/feedback/{hit['id']}/send", json={"text": "again"}).status_code == 409
    assert teacher.post(f"/api/teacher/feedback/{miss['id']}/skip").status_code == 409


def draft_one(teacher, session, client, pos, variant):
    drafted = teacher.post(f"/api/teacher/sessions/{session['id']}/feedback/draft", json={"type": "open", "variant": variant}).json()
    return next(e for e in drafted["feedback"] if e["variant"] == variant)["groups"][0]


def test_an_offline_draft_sent_unedited_is_prepared_notes_never_ai_approved(teacher, session, join):
    by_variant = open_students(teacher, session, join, 4)
    variant, group = next((v, g) for v, g in by_variant.items() if len(g) >= 3 or len(g) >= 2)
    (a, pos_a), (b, pos_b) = group[0], group[1]
    a.post(f"/api/tasks/{pos_a}/answer", json={"text": "It prints stuff."})
    g = draft_one(teacher, session, a, pos_a, variant)
    teacher.post(f"/api/teacher/feedback/{g['id']}/send", json={"text": g["draft"]})  # unedited, but the draft was not the AI's
    m = a.get(f"/api/tasks/{pos_a}").json()["messages"]
    assert [(x["text"], x["source"]) for x in m] == [(g["draft"], "notes")]
    b.post(f"/api/tasks/{pos_b}/answer", json={"text": "It loops."})
    g = draft_one(teacher, session, b, pos_b, variant)
    teacher.post(f"/api/teacher/feedback/{g['id']}/send", json={"text": g["draft"] + " Try again."})  # edited: the teacher's
    assert [x["source"] for x in b.get(f"/api/tasks/{pos_b}").json()["messages"]] == ["teacher"]


@pytest.fixture()
def ai_groups(monkeypatch):
    """AI on: the off-topic check says fine, the grouping call answers with box["groups"]."""
    from backend import ai

    box = {"groups": None}
    monkeypatch.setattr(ai, "available", lambda: True)

    def complete(system, user, max_tokens=600, timeout=None):
        if '{"groups"' in system:
            return json.dumps(box["groups"]) if not isinstance(box["groups"], str) else box["groups"]
        return json.dumps({"related": True, "abusive": False})

    monkeypatch.setattr(ai, "complete", complete)
    return box


def test_the_ais_own_draft_sent_unchanged_is_ai_approved_and_edited_is_the_teachers(teacher, session, join, ai_groups):
    by_variant = open_students(teacher, session, join, 4)
    variant, group = next((v, g) for v, g in by_variant.items() if len(g) >= 2)
    (a, pos_a), (b, pos_b) = group[0], group[1]
    a.post(f"/api/tasks/{pos_a}/answer", json={"text": "It prints stuff."})
    b.post(f"/api/tasks/{pos_b}/answer", json={"text": "It loops."})
    ai_groups["groups"] = {"groups": [
        {"answers": [1], "label": "Prints", "reason": "r", "feedback": "You describe what shows up. What makes it show up?"},
        {"answers": [2], "label": "Loops", "reason": "r", "feedback": "You mention looping. What does each pass touch?"},
    ]}
    drafted = teacher.post(f"/api/teacher/sessions/{session['id']}/feedback/draft", json={"type": "open", "variant": variant}).json()
    groups = next(e for e in drafted["feedback"] if e["variant"] == variant)["groups"]
    assert [g["label"] for g in groups] == ["Prints", "Loops"]
    teacher.post(f"/api/teacher/feedback/{groups[0]['id']}/send", json={"text": groups[0]["draft"]})
    teacher.post(f"/api/teacher/feedback/{groups[1]['id']}/send", json={"text": groups[1]["draft"] + " Try again."})
    assert [(x["text"], x["source"]) for x in a.get(f"/api/tasks/{pos_a}").json()["messages"]] == [(groups[0]["draft"], "ai_approved")]
    assert [x["source"] for x in b.get(f"/api/tasks/{pos_b}").json()["messages"]] == ["teacher"]


def test_an_ai_group_whose_draft_was_replaced_is_not_ai_approved(teacher, session, join, ai_groups):
    by_variant = open_students(teacher, session, join, 4)
    variant, group = next((v, g) for v, g in by_variant.items() if len(g) >= 2)
    (a, pos_a) = group[0]
    a.post(f"/api/tasks/{pos_a}/answer", json={"text": "It prints stuff."})
    ai_groups["groups"] = {"groups": [{"answers": [1], "label": "Prints", "reason": "r", "feedback": "word " * 41}]}
    g = draft_one(teacher, session, a, pos_a, variant)
    assert g["label"] == "Prints" and len(g["draft"].split()) <= 40
    teacher.post(f"/api/teacher/feedback/{g['id']}/send", json={"text": g["draft"]})
    assert [x["source"] for x in a.get(f"/api/tasks/{pos_a}").json()["messages"]] == ["notes"]


def test_two_drafts_over_the_same_answers_make_one_group_and_one_message(teacher, session, join):
    by_variant = open_students(teacher, session, join, 4)
    variant, group = next((v, g) for v, g in by_variant.items() if len(g) >= 2)
    (a, pos_a), (b, pos_b) = group[0], group[1]
    a.post(f"/api/tasks/{pos_a}/answer", json={"text": "It prints stuff."})
    b.post(f"/api/tasks/{pos_b}/answer", json={"text": "It loops."})
    url = f"/api/teacher/sessions/{session['id']}/feedback/draft"
    teacher.post(url, json={"type": "open", "variant": variant})
    teacher.post(url, json={"type": "open", "variant": variant})  # a double click: nothing left to group
    entry = next(e for e in current(teacher)["feedback"] if e["variant"] == variant)
    assert sum(g["count"] for g in entry["groups"]) == 2
    for g in entry["groups"]:
        teacher.post(f"/api/teacher/feedback/{g['id']}/send", json={"text": "Think about it."})
    assert len(a.get(f"/api/tasks/{pos_a}").json()["messages"]) == 1
    assert len(b.get(f"/api/tasks/{pos_b}").json()["messages"]) == 1


def test_later_answers_wait_for_the_next_draft(teacher, session, join):
    by_variant = open_students(teacher, session, join, 4)
    variant, group = next((v, g) for v, g in by_variant.items() if len(g) >= 2)
    (a, pos_a), (b, pos_b) = group[0], group[1]
    a.post(f"/api/tasks/{pos_a}/answer", json={"text": "It prints stuff."})
    url = f"/api/teacher/sessions/{session['id']}/feedback/draft"
    teacher.post(url, json={"type": "open", "variant": variant})
    b.post(f"/api/tasks/{pos_b}/answer", json={"text": "Something else entirely."})
    entry = next(e for e in current(teacher)["feedback"] if e["variant"] == variant)
    assert entry["waiting"] == 1 and len(entry["groups"]) == 1
    entry = next(e for e in teacher.post(url, json={"type": "open", "variant": variant}).json()["feedback"] if e["variant"] == variant)
    assert entry["waiting"] == 0 and sum(g["count"] for g in entry["groups"]) == 2


def test_hidden_and_non_teacher_ai_answers_stay_out_of_the_queue(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, variant, _ = slot(s, "open", "teacher_ai")
    r = s.post(f"/api/tasks/{pos}/answer", json={"text": "fuck this"})
    assert r.status_code == 422
    other, _, _ = slot(s, "open", "teacher_only")
    s.post(f"/api/tasks/{other}/answer", json={"text": "It hides the details."})
    view = current(teacher)
    assert view["feedback"] == [] and view["hidden"] == 1


def test_non_sharing_students_answers_still_reach_the_queue(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, variant, _ = slot(s, "open", "teacher_ai")
    s.put("/api/me/sharing", json={"sharing": False})
    s.post(f"/api/tasks/{pos}/answer", json={"text": "It prints stuff."})
    view = current(teacher)
    assert view["tiles"] == []
    assert [(e["type"], e["variant"], e["waiting"]) for e in view["feedback"]] == [("open", variant, 1)]


def test_feedback_draft_with_nothing_waiting(teacher, session, join):
    tasks_part(teacher, session)
    r = teacher.post(f"/api/teacher/sessions/{session['id']}/feedback/draft", json={"type": "open", "variant": 0})
    assert r.status_code == 200 and r.json()["feedback"] == []
    assert teacher.post(f"/api/teacher/sessions/{session['id']}/feedback/draft", json={"type": "choice", "variant": 0}).status_code == 422
    assert teacher.post("/api/teacher/feedback/999/send", json={"text": "x"}).status_code == 404
    assert teacher.post("/api/teacher/feedback/999/skip").status_code == 404


# ---- the session view ----------------------------------------------------------------


def test_session_view_is_complete(teacher, session, join):
    join()
    view = current(teacher)
    assert set(view) == {"session", "room", "tiles", "questions", "help", "feedback", "explained", "hidden", "coding", "survey", "presentation", "drawings", "ai"}
    assert set(view["room"]) == {"joined", "not_sharing", "done", "stuck", "needs_you"}
    assert view["coding"] == {
        "active_example_id": "example-1", "revision": 0, "examples": [{"id": "example-1", "title": "Example 1"}],
        "code": BUILTIN["coding"]["code"], "output": None, "ask": None, "answers": 0, "hidden": 0, "groups": [], "ai_groups": None,
        "explained": [],
    }
    assert view["survey"] == {"submitted": 0, "joined": 1}
    assert view["explained"] == [] and view["hidden"] == 0 and view["ai"] is False and view["presentation"] is None
    assert view["drawings"] is None  # the lobby has nothing to draw on


def test_explained_terms_appear_in_the_view(teacher, session, join):
    tasks_part(teacher, session)
    s = join()
    pos, _, _ = slot(s, "code", "ask_teacher")
    s.post("/api/explain", json={"context": f"task:{pos}", "selection": "public", "level": "simple"})
    assert current(teacher)["explained"] == [{"term": "public", "count": 1}]


def test_a_lesson_without_code_tasks_reads_no_activity_events_for_the_room(teacher, join, monkeypatch):
    # The heat map is for code tasks only. The room is polled every 1.5 s, and the events table grows all
    # lecture: a lesson with no code task must not scan it.
    monkeypatch.setattr(runner, "backend", lambda: "local")
    monkeypatch.setattr(lessons, "verify", lambda lesson: {"ok": True})
    lesson = copy.deepcopy(BUILTIN)
    lesson.pop("id")
    lesson["tasks"]["code"] = []
    made = teacher.post("/api/teacher/lessons", json=lesson)
    assert made.status_code == 201, made.text
    started = teacher.post("/api/teacher/sessions", json={"lesson_id": made.json()["id"]}).json()["session"]
    student = join(started["join_code"])
    telemetry(student, "coding", [{"t": 1, "type": "caret", "line": 3, "ms": 2000}])
    seen = []
    with db.transaction() as conn:
        conn.set_trace_callback(seen.append)
        out = analytics.questions(conn, sessions.by_id(conn, started["id"]), [])
    assert out and all(q["heat"] == [] for q in out)
    assert not [sql for sql in seen if "FROM events" in sql]
