import csv
import io
import json

from backend import ai, db, lessons
from backend.tests.test_survey import answers

BUILTIN = lessons.BUILTIN
HEADER = (
    "participant,join_order,position,type,condition,question,question_title,met,done,attempts,first_correct,correct,hints,"
    "help_requests,explains,active_ms,feedback_received,feedback_source,ai_fallback,survey_helpful,survey_liked,"
    "preferred_for_type,survey_followed_live,survey_explain_useful,survey_exercises_liked,survey_explain_made_think,"
    "survey_ai_helped,survey_ai_trusted,survey_prefer,sharing_changes"
)


def part(teacher, session, name):
    assert teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": name}).status_code == 200


def pid_of(client):
    name = client.get("/api/me").json()["name"]
    with db.transaction() as conn:
        return conn.execute("SELECT id FROM participants WHERE name = ?", (name,)).fetchone()["id"]


def name_of(client):
    return client.get("/api/me").json()["name"]


def slot(client, type, condition):
    with db.transaction() as conn:
        a = conn.execute(
            "SELECT position, variant FROM assignments WHERE participant_id = ? AND type = ? AND condition = ?",
            (pid_of(client), type, condition),
        ).fetchone()
    return a["position"], a["variant"], BUILTIN["tasks"][type][a["variant"]]


def time_on(client, position, active):
    r = client.post("/api/telemetry", json={"context": f"task:{position}", "visit_id": "v",
                                            "events": [{"t": 1, "type": "time", "active": active, "idle": 0, "away": 0}]})
    assert r.status_code == 200, r.text


def answer_choice(client, condition, right=True):
    pos, _, q = slot(client, "choice", condition)
    client.get(f"/api/tasks/{pos}")
    pick = q["answer"] if right else next(o for o in q["options"] if o != q["answer"])
    body = {"answer": pick, **({"reason": "because"} if condition != "plain" else {})}
    assert client.post(f"/api/tasks/{pos}/check", json=body).status_code == 200
    return pos


def rows_of(text):
    return list(csv.DictReader(io.StringIO(text)))


def room(teacher, session, join, n=3):
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
    return [join() for _ in range(n)]


def summary(teacher, session):
    r = teacher.get(f"/api/teacher/sessions/{session['id']}/summary")
    assert r.status_code == 200, r.text
    return r.json()


# ---- numbers -------------------------------------------------------------------


def test_slots_count_started_done_time_hints_and_explains(teacher, session, join):
    a, b, c = room(teacher, session, join)
    pos_a = answer_choice(a, "plain")
    pos_b = answer_choice(b, "plain")
    c.get(f"/api/tasks/{slot(c, 'choice', 'plain')[0]}")  # c starts but doesn't finish, and stops sharing
    time_on(a, pos_a, 10_000)
    time_on(b, pos_b, 30_000)
    c.put("/api/me/sharing", json={"sharing": False})
    s = summary(teacher, session)
    assert s["participants"] == 2  # c turned sharing off
    assert [(x["type"], x["condition"]) for x in s["slots"]][:3] == [("choice", "plain"), ("choice", "explain"), ("choice", "explain_ai")]
    assert len(s["slots"]) == 10
    plain = s["slots"][0]
    assert plain["started"] == 2 and plain["done"] == 2 and plain["median_ms"] == 20_000
    assert s["slots"][1]["median_ms"] is None and s["slots"][1]["started"] == 0


def test_hints_help_and_explains_are_counted_per_slot_for_sharing_students(teacher, session, join):
    a, b, _ = room(teacher, session, join)
    pos, _, _ = slot(a, "code", "ask_teacher")
    a.get(f"/api/tasks/{pos}")
    a.post(f"/api/tasks/{pos}/help", json={"message": "stuck"})
    hint_pos, _, _ = slot(a, "code", "ai_hints")
    a.get(f"/api/tasks/{hint_pos}")
    assert a.post(f"/api/tasks/{hint_pos}/hint", json={"line": ""}).status_code == 200
    # a highlight in a task where explaining is allowed
    cpos, _, cq = slot(a, "choice", "plain")
    a.get(f"/api/tasks/{cpos}")
    with db.transaction() as conn:
        for who in (a, b):
            p = pid_of(who)
            conn.execute(
                "INSERT INTO explains (session_id, participant_id, context, selection, term, level, created_at) VALUES (?, ?, ?, 'public', 'public', 'simple', 1)",
                (session["id"], p, f"task:{cpos}"),
            )
        # b turns sharing off afterwards: their rows must not count
    b.put("/api/me/sharing", json={"sharing": False})
    s = summary(teacher, session)
    by = {(x["type"], x["condition"]): x for x in s["slots"]}
    assert by[("code", "ask_teacher")]["help"] == 1 and by[("code", "ask_teacher")]["started"] == 1
    assert by[("code", "ai_hints")]["hints"] == 1
    assert by[("choice", "plain")]["explains"] == 1


def test_errors_and_explained_terms_are_class_level(teacher, session, join):
    a, b, _ = room(teacher, session, join)
    with db.transaction() as conn:
        for who, n in ((a, 2), (b, 1)):
            p = pid_of(who)
            pos = slot(who, "code", "no_help")[0]
            for _ in range(n):
                conn.execute(
                    "INSERT INTO submissions (participant_id, position, kind, answer, correct, result, flagged, created_at) VALUES (?, ?, 'run', 'x', 0, ?, 0, 1)",
                    (p, pos, json.dumps({"status": "compile_error", "tests": [], "compile_error": "line 12: ; expected", "output": ""})),
                )
            conn.execute(
                "INSERT INTO explains (session_id, participant_id, context, selection, term, level, created_at) VALUES (?, ?, 'coding', 'virtual', 'virtual', 'simple', 1)",
                (session["id"], p),
            )
    s = summary(teacher, session)
    assert s["errors"] == [{"message": "; expected", "count": 3}]
    assert s["explained"] == [{"term": "virtual", "count": 2}]
    assert s["session"]["id"] == session["id"] and s["session"]["join_code"] == session["join_code"]
    assert s["note"] is None


def test_summary_works_after_the_session_closes(teacher, session, join):
    a, *_ = room(teacher, session, join, 1)
    answer_choice(a, "plain")
    teacher.post(f"/api/teacher/sessions/{session['id']}/close")
    s = summary(teacher, session)
    assert s["participants"] == 1 and s["slots"][0]["done"] == 1
    assert teacher.post(f"/api/teacher/sessions/{session['id']}/summary/note").status_code == 200
    assert teacher.get(f"/api/teacher/sessions/{session['id']}/export.csv").status_code == 200
    assert teacher.get(f"/api/teacher/sessions/{session['id']}/export.json").status_code == 200


def test_summary_needs_the_teacher_and_a_real_session(teacher, session, app):
    from fastapi.testclient import TestClient

    assert TestClient(app).get(f"/api/teacher/sessions/{session['id']}/summary").status_code == 401
    assert teacher.get("/api/teacher/sessions/999/summary").status_code == 404
    assert teacher.get("/api/teacher/sessions/999/export.csv").status_code == 404


# ---- the note --------------------------------------------------------------------


def test_offline_note_is_bullets_then_what_to_do_and_is_stored(teacher, session, join):
    a, b, c = room(teacher, session, join)
    for who in (a, b):
        answer_choice(who, "plain")
    pos = slot(c, "code", "no_help")[0]
    c.get(f"/api/tasks/{pos}")
    part(teacher, session, "survey")
    assert a.post("/api/survey", json={"answers": answers()}).status_code == 200
    note = teacher.post(f"/api/teacher/sessions/{session['id']}/summary/note").json()
    assert note["text"].startswith("- ")
    lines = note["text"].splitlines()
    assert lines[-1].startswith("In the lecture: ")
    assert all(l.startswith("- ") for l in lines[:-1] if l.strip())
    with db.transaction() as conn:
        variant = conn.execute("SELECT variant FROM assignments WHERE participant_id = ? AND position = ?", (pid_of(c), pos)).fetchone()["variant"]
    title = BUILTIN["tasks"]["code"][variant]["title"]
    assert f'"{title}"' in lines[0]  # started by one, finished by none: the hardest question, named by its title
    assert "Code without help" not in lines[0]
    assert note["provider"] and note["created_at"]
    assert summary(teacher, session)["note"]["text"] == note["text"]
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM summaries WHERE scope = ?", (f"session:{session['id']}",)).fetchone()[0] == 1


def test_offline_note_with_no_activity_still_reads(teacher, session):
    note = teacher.post(f"/api/teacher/sessions/{session['id']}/summary/note").json()
    assert note["text"].startswith("- ") and "In the lecture:" in note["text"]


def test_a_failed_ai_note_says_the_ai_failed_not_that_there_is_none(teacher, session, monkeypatch):
    monkeypatch.setattr(ai, "available", lambda: True)

    def boom(*a, **k):
        raise ai.SummaryError("down")

    monkeypatch.setattr(ai, "complete", boom)
    note = teacher.post(f"/api/teacher/sessions/{session['id']}/summary/note").json()
    assert note["text"].startswith("- ")
    assert note["provider"] == "Offline summary (the AI didn't answer)"


def test_ai_note_sends_numbers_without_names_and_failure_falls_back(teacher, session, join, monkeypatch):
    clients = room(teacher, session, join)
    answer_choice(clients[0], "plain")
    names = [name_of(c) for c in clients]
    sent = []
    monkeypatch.setattr(ai, "available", lambda: True)

    def fake(system, user, max_tokens=600, timeout=None):
        sent.append((system, user))
        return "- Repeat interfaces.\nIn the lecture: show Area()."

    monkeypatch.setattr(ai, "complete", fake)
    note = teacher.post(f"/api/teacher/sessions/{session['id']}/summary/note").json()
    assert note["text"].startswith("- Repeat interfaces.")
    assert len(sent) == 1
    assert not any(n in sent[0][0] + sent[0][1] for n in names)
    assert "participants" in sent[0][1]

    def boom(*a, **k):
        raise ai.SummaryError("down")

    monkeypatch.setattr(ai, "complete", boom)
    again = teacher.post(f"/api/teacher/sessions/{session['id']}/summary/note")
    assert again.status_code == 200 and again.json()["text"].startswith("- ")
    assert "In the lecture:" in again.json()["text"]


# ---- one participant --------------------------------------------------------------


def test_participant_summary_is_stored_and_shows_in_the_detail(teacher, session, join):
    a, *_ = room(teacher, session, join, 1)
    pos = answer_choice(a, "plain")
    time_on(a, pos, 4000)
    pid = pid_of(a)
    r = teacher.post(f"/api/teacher/participants/{pid}/summary")
    assert r.status_code == 200
    body = r.json()
    assert body["text"] and body["provider"]
    assert teacher.get(f"/api/teacher/participants/{pid}").json()["summary"] == {"text": body["text"], "provider": body["provider"]}
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM summaries WHERE scope = ?", (f"participant:{pid}",)).fetchone()[0] == 1


def test_participant_summary_never_sends_the_name_and_404s_when_not_sharing(teacher, session, join, monkeypatch):
    a, b, _ = room(teacher, session, join)
    sent = []
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "complete", lambda system, user, max_tokens=600, timeout=None: sent.append(system + user) or "- Fine.")
    assert teacher.post(f"/api/teacher/participants/{pid_of(a)}/summary").json()["text"] == "- Fine."
    assert name_of(a) not in sent[0] and name_of(b) not in sent[0]
    detail = teacher.get(f"/api/teacher/participants/{pid_of(b)}")
    b.put("/api/me/sharing", json={"sharing": False})
    off = teacher.post(f"/api/teacher/participants/{pid_of(b)}/summary")
    again = teacher.get(f"/api/teacher/participants/{pid_of(b)}")
    assert off.status_code == 404 and off.json() == again.json()
    assert teacher.post("/api/teacher/participants/9999/summary").status_code == 404
    assert detail.status_code == 200


# ---- export ------------------------------------------------------------------------


def export_setup(teacher, session, join):
    a, b, c = room(teacher, session, join)
    c.put("/api/me/sharing", json={"sharing": False})
    pos_a = answer_choice(a, "explain")
    answer_choice(c, "plain")
    time_on(a, pos_a, 7000)
    time_on(a, pos_a, 1500)
    ppos = slot(a, "choice", "explain_ai")[0]
    a.get(f"/api/tasks/{ppos}")
    with db.transaction() as conn:
        conn.execute("INSERT INTO messages (participant_id, position, kind, text, source, created_at) VALUES (?, ?, 'feedback', 'ok', 'ai', 1)", (pid_of(a), ppos))
        conn.execute("INSERT INTO messages (participant_id, position, kind, text, source, created_at) VALUES (?, ?, 'help_reply', 'hey', 'teacher', 1)", (pid_of(a), ppos))
    part(teacher, session, "survey")
    assert a.post("/api/survey", json={"answers": answers(followed_live=5)}).status_code == 200
    return a, b, c, pos_a


def test_csv_header_labels_rows_and_no_names(teacher, session, join):
    a, b, c, pos_a = export_setup(teacher, session, join)
    r = teacher.get(f"/api/teacher/sessions/{session['id']}/export.csv")
    assert r.status_code == 200
    assert r.text.splitlines()[0] == HEADER
    assert r.headers["content-type"].startswith("text/csv")
    disposition = r.headers["content-disposition"]
    assert disposition.startswith("attachment") and f"aita-{session['id']}-" in disposition and disposition.rstrip('"').endswith(".csv")
    rows = rows_of(r.text)
    assert {x["participant"] for x in rows} == {"P01", "P02"}  # c is not sharing
    assert len(rows) == 20
    for who in (a, b, c):
        assert name_of(who) not in r.text
    mine = [x for x in rows if x["participant"] == "P01"]
    assert [x["position"] for x in mine] == [str(i) for i in range(10)]
    row = mine[pos_a]
    assert (row["join_order"], row["type"], row["condition"]) == ("1", "choice", "explain")
    assert row["question_title"] == BUILTIN["tasks"]["choice"][int(row["question"])]["title"]
    assert (row["met"], row["done"], row["attempts"], row["first_correct"], row["correct"], row["active_ms"]) == ("1", "1", "1", "1", "1", "8500")
    # The survey no longer rates the tasks; the lecture questions sit on every row of the student.
    assert (row["survey_helpful"], row["survey_liked"], row["preferred_for_type"], row["sharing_changes"]) == ("", "", "", "0")
    assert (row["survey_followed_live"], row["survey_explain_useful"]) == ("5", "3")
    assert (row["feedback_received"], row["feedback_source"], row["ai_fallback"]) == ("0", "none", "0")
    fb = next(x for x in mine if x["type"] == "choice" and x["condition"] == "explain_ai")
    assert fb["feedback_received"] == "1" and fb["feedback_source"] == "ai" and fb["met"] == "1"
    assert fb["done"] == "0" and fb["correct"] == "" and fb["first_correct"] == ""
    unmet = next(x for x in mine if x["type"] == "code" and x["condition"] == "no_help")
    assert unmet["met"] == "0" and unmet["survey_followed_live"] == "5"
    other = rows_of(r.text)[10]
    assert other["participant"] == "P02" and other["survey_helpful"] == "" and other["done"] == "0" and other["met"] == "0"


def test_labels_follow_join_order_among_sharing_students(teacher, session, join):
    a, b, c = room(teacher, session, join)
    a.put("/api/me/sharing", json={"sharing": False})
    rows = rows_of(teacher.get(f"/api/teacher/sessions/{session['id']}/export.csv").text)
    assert [(x["participant"], x["join_order"]) for x in rows if x["position"] == "0"] == [("P01", "1"), ("P02", "2")]
    assert {x["sharing_changes"] for x in rows} == {"0"}
    b.put("/api/me/sharing", json={"sharing": False})
    b.put("/api/me/sharing", json={"sharing": True})
    rows = rows_of(teacher.get(f"/api/teacher/sessions/{session['id']}/export.csv").text)
    assert {x["sharing_changes"] for x in rows if x["participant"] == "P01"} == {"2"}


def test_json_export_has_no_names_and_the_whole_story(teacher, session, join):
    a, b, c, pos_a = export_setup(teacher, session, join)
    with db.transaction() as conn:
        conn.execute("INSERT INTO explains (session_id, participant_id, context, selection, term, level, created_at) VALUES (?, ?, 'coding', 'virtual', 'virtual', 'simple', 1)", (session["id"], pid_of(a)))
        conn.execute("INSERT INTO explains (session_id, participant_id, context, selection, term, level, created_at) VALUES (?, ?, 'coding', 'secret', 'secret', 'simple', 1)", (session["id"], pid_of(c)))
        conn.execute("INSERT INTO coding_answers (session_id, ask_no, participant_id, code, flagged, created_at) VALUES (?, 1, ?, 'return 1;', 0, 1)", (session["id"], pid_of(a)))
        conn.execute("INSERT INTO coding_answers (session_id, ask_no, participant_id, code, flagged, created_at) VALUES (?, 1, ?, 'return 2;', 0, 1)", (session["id"], pid_of(c)))
        conn.execute("INSERT INTO events (participant_id, context, visit_id, t, type, data) VALUES (?, 'task:0', 'v', 5, 'hidden', '{}')", (pid_of(c),))
    r = teacher.get(f"/api/teacher/sessions/{session['id']}/export.json")
    assert r.status_code == 200
    assert r.headers["content-disposition"].rstrip('"').endswith(".json") and f"aita-{session['id']}-" in r.headers["content-disposition"]
    data = r.json()
    for who in (a, b, c):
        assert name_of(who) not in r.text
    assert data["lesson"]["id"] == "builtin-interfaces"
    assert [p["label"] for p in data["participants"]] == ["P01", "P02"]
    p1 = data["participants"][0]
    assert p1["join_order"] == 1 and len(p1["assignment"]) == 10 and len(p1["tasks"]) == 10
    assert p1["survey"]["switch"] == "yes" and data["participants"][1]["survey"] is None
    assert set(p1["met"]) == {"choice:explain", "choice:explain_ai"} and data["participants"][1]["met"] == []
    assert data["survey_only"] == [] and data["sharing"] == {"ever_off": 1, "off_at_end": 1, "changes": 1, "off_in": {"lobby": 0, "presentation": 0, "coding": 0, "tasks": 1, "survey": 0}}
    fb_task = next(t for t in p1["tasks"] if t["condition"] == "explain_ai")
    assert [(m["kind"], m["source"], m["text"]) for m in fb_task["messages"]] == [("feedback", "ai", "ok"), ("help_reply", "teacher", "hey")]
    assert data["feedback_groups"] == []
    assert {e["participant"] for e in data["events"]} == {"P01"}
    ev = next(e for e in data["events"] if e["type"] == "time")
    assert {"participant", "context", "t", "type", "active"} <= set(ev) and ev["context"] == f"task:{pos_a}"
    assert [(e["participant"], e["term"]) for e in data["explains"]] == [("P01", "virtual")]
    assert [x["participant"] for ask in data["coding"]["asks"] for x in ask["answers"]] == ["P01"]


# ---- history -------------------------------------------------------------------------


def test_session_history_lists_newest_first(teacher, session, join):
    join(), join()
    teacher.post(f"/api/teacher/sessions/{session['id']}/close")
    second = teacher.post("/api/teacher/sessions", json={"lesson_id": "builtin-interfaces"}).json()["session"]
    history = teacher.get("/api/teacher/sessions").json()
    assert [h["id"] for h in history] == [second["id"], session["id"]]
    old = history[1]
    assert set(old) == {"id", "title", "created_at", "closed_at", "participants", "archived", "with_lesson"}
    assert old["participants"] == 2 and old["closed_at"] and history[0]["closed_at"] is None


def test_projector_counts_participants_who_finished_every_task(teacher, session, join):
    a, b = room(teacher, session, join, 2)
    with db.transaction() as conn:
        for pos in range(10):
            conn.execute("INSERT INTO progress (participant_id, position, started_at, done_at) VALUES (?, ?, 1, 2)", (pid_of(a), pos))
        conn.execute("UPDATE progress SET done_at = NULL WHERE participant_id = ? AND position = 3", (pid_of(a),))
        for pos in range(10):
            conn.execute("INSERT INTO progress (participant_id, position, started_at, done_at) VALUES (?, ?, 1, 2)", (pid_of(b), pos))
    assert teacher.get("/api/projector").json()["tasks"] == {"done_all": 1, "joined": 2}


def test_note_ranks_questions_not_conditions_and_the_ai_gets_their_rates(teacher, session, join, monkeypatch):
    a, b, c = room(teacher, session, join)
    # a and b finish their plain choice question; c starts a different one and does not finish it.
    for who in (a, b):
        answer_choice(who, "plain")
    pos = slot(c, "choice", "explain")[0]
    c.get(f"/api/tasks/{pos}")
    with db.transaction() as conn:
        v = conn.execute("SELECT variant FROM assignments WHERE participant_id = ? AND position = ?", (pid_of(c), pos)).fetchone()["variant"]
    title = BUILTIN["tasks"]["choice"][v]["title"]
    sent = []
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "complete", lambda system, user, max_tokens=600, timeout=None: sent.append(user) or "- ok\nIn the lecture: x.")
    teacher.post(f"/api/teacher/sessions/{session['id']}/summary/note")
    payload = json.loads(sent[0])
    rates = {(q["type"], q["title"]): q for q in payload["questions"]}
    assert rates[("choice", title)]["started"] >= 1 and "done" in rates[("choice", title)]
    assert len(payload["questions"]) == 10
    for who in (a, b, c):
        assert name_of(who) not in sent[0]
    monkeypatch.undo()
    text = teacher.post(f"/api/teacher/sessions/{session['id']}/summary/note").json()["text"]
    assert f'"{title}"' in text.splitlines()[0]


def test_json_export_carries_the_text_students_wrote_flagged_included(teacher, session, join):
    a, b, _ = room(teacher, session, join)
    pos, _, _ = slot(a, "open", "teacher_only")
    a.get(f"/api/tasks/{pos}")
    bad = a.post(f"/api/tasks/{pos}/answer", json={"text": "this is fucking pointless"})
    assert bad.status_code == 422
    assert a.post(f"/api/tasks/{pos}/answer", json={"text": "A class promises members."}).status_code == 200
    hpos, _, _ = slot(a, "code", "ask_teacher")
    a.get(f"/api/tasks/{hpos}")
    assert a.post(f"/api/tasks/{hpos}/help", json={"message": "what is the gap?"}).status_code == 200
    cpos = answer_choice(a, "explain")
    data = teacher.get(f"/api/teacher/sessions/{session['id']}/export.json").json()
    for who in (a, b):
        assert name_of(who) not in json.dumps(data)
    p1 = data["participants"][0]
    task = next(t for t in p1["tasks"] if t["position"] == pos)
    assert [(x["kind"], x["answer"], x["flagged"]) for x in task["submissions"]] == [
        ("answer", "this is fucking pointless", True), ("answer", "A class promises members.", False)]
    assert set(task["submissions"][0]) == {"kind", "answer", "reason", "correct", "flagged", "created_at", "feedback"}
    assert task["flagged"] == 1
    help_task = next(t for t in p1["tasks"] if t["position"] == hpos)
    assert [(h["message"], h["status"], h["draft_used"]) for h in help_task["help"]] == [("what is the gap?", "open", False)]
    assert set(help_task["help"][0]) == {"message", "status", "created_at", "answered_at", "draft_used", "draft_source"}
    choice = next(t for t in p1["tasks"] if t["position"] == cpos)
    assert choice["submissions"][0]["reason"] == "because" and choice["submissions"][0]["correct"] is True
    assert choice["flagged"] == 0 and choice["help"] == []
    assert all(t["submissions"] == [] and t["help"] == [] for t in data["participants"][1]["tasks"])
    assert teacher.get(f"/api/teacher/sessions/{session['id']}/export.csv").text.splitlines()[0] == HEADER


def test_every_live_coding_ask_keeps_its_prompt_in_the_export(teacher, session, join):
    a, b, _ = room(teacher, session, join)
    part(teacher, session, "coding")
    base = f"/api/teacher/sessions/{session['id']}/coding"
    for prompt, line, student, line_answer in (("What goes in the loop?", 3, a, "Console.WriteLine(1);"), ("And the next line?", 4, b, "Console.WriteLine(2);")):
        assert teacher.post(f"{base}/ask", json={"prompt": prompt, "after_line": line}).status_code == 200
        assert student.post("/api/coding/answer", json={"code": line_answer}).status_code == 200
        teacher.post(f"{base}/close")
    asks = teacher.get(f"/api/teacher/sessions/{session['id']}/export.json").json()["coding"]["asks"]
    assert [(x["ask_no"], x["prompt"], x["after_line"]) for x in asks] == [(1, "What goes in the loop?", 3), (2, "And the next line?", 4)]
    assert [[y["participant"] for y in x["answers"]] for x in asks] == [["P01"], ["P02"]]
