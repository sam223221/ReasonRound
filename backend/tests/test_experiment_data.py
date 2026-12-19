"""What the experiment's data records: truthful feedback sources, AI fallbacks, the survey of students who
stopped sharing, the export's completeness and the class-level view of answers."""

import json
import sqlite3

from backend import ai, config, db
from backend.tests.test_summary import BUILTIN, answer_choice, part, pid_of, room, rows_of, slot, summary
from backend.tests.test_survey import answers


def current(teacher):
    return teacher.get("/api/teacher/sessions/current").json()


# ---- B3: sources ----------------------------------------------------------------------


def test_an_old_database_gets_the_notes_source_without_losing_messages(tmp_path, monkeypatch):
    path = tmp_path / "old.sqlite3"
    old = sqlite3.connect(path)
    old.executescript(
        """
        CREATE TABLE messages (
          id INTEGER PRIMARY KEY, participant_id INTEGER NOT NULL, position INTEGER,
          kind TEXT NOT NULL CHECK (kind IN ('feedback','help_reply','on_my_way')),
          text TEXT NOT NULL, source TEXT NOT NULL CHECK (source IN ('ai','teacher','ai_approved')),
          created_at REAL NOT NULL, read_at REAL);
        CREATE TABLE help_requests (
          id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL, participant_id INTEGER NOT NULL, position INTEGER NOT NULL,
          message TEXT, code TEXT, status TEXT NOT NULL CHECK (status IN ('open','answered')),
          created_at REAL NOT NULL, answered_at REAL);
        INSERT INTO messages VALUES (7, 1, 2, 'feedback', 'kept', 'teacher', 1, NULL);
        """
    )
    old.commit()
    old.close()
    monkeypatch.setattr(config, "DB_PATH", path)
    db.init()
    db.init()  # a second start changes nothing
    with db.transaction() as conn:
        assert [tuple(r) for r in conn.execute("SELECT id, text, source FROM messages")] == [(7, "kept", "teacher")]
        conn.execute("INSERT INTO messages (participant_id, position, kind, text, source, created_at) VALUES (1, 2, 'feedback', 'n', 'notes', 2)")
        assert {r["name"] for r in conn.execute("PRAGMA table_info(help_requests)")} >= {"draft", "draft_source"}


def help_request(teacher, session, join):
    part(teacher, session, "tasks")
    s = join()
    pos, _, _ = slot(s, "code", "ask_teacher")
    s.get(f"/api/tasks/{pos}")
    assert s.post(f"/api/tasks/{pos}/help", json={"message": "stuck"}).status_code == 200
    return s, pos, current(teacher)["help"][-1]["id"]


def reply_source(s, pos):
    return [m["source"] for m in s.get(f"/api/tasks/{pos}").json()["messages"] if m["kind"] == "help_reply"]


def test_a_help_reply_says_whether_the_draft_went_out_unchanged(teacher, session, join, monkeypatch):
    # Offline, the draft is the task's first hint: sent as it is, it is prepared notes.
    s, pos, hid = help_request(teacher, session, join)
    draft = teacher.post(f"/api/teacher/help/{hid}/draft").json()["text"]
    teacher.post(f"/api/teacher/help/{hid}/reply", json={"text": draft})
    assert reply_source(s, pos) == ["notes"]
    # The AI's draft unchanged is AI-approved.
    t, tpos, hid = help_request(teacher, session, join)
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "complete", lambda *a, **k: "What does the interface promise?")
    draft = teacher.post(f"/api/teacher/help/{hid}/draft").json()["text"]
    teacher.post(f"/api/teacher/help/{hid}/reply", json={"text": draft})
    assert reply_source(t, tpos) == ["ai_approved"]
    # Edited, or written without a draft, it is the teacher's.
    u, upos, hid = help_request(teacher, session, join)
    teacher.post(f"/api/teacher/help/{hid}/draft")
    teacher.post(f"/api/teacher/help/{hid}/reply", json={"text": "Look at line 3 with me."})
    assert reply_source(u, upos) == ["teacher"]
    data = teacher.get(f"/api/teacher/sessions/{session['id']}/export.json").json()
    helps = [h for p in data["participants"] for t in p["tasks"] for h in t["help"]]
    assert [(h["draft_used"], h["draft_source"]) for h in helps] == [(True, "notes"), (True, "ai"), (True, "ai")]


def test_ai_fallbacks_are_counted_per_condition_and_flagged_in_the_export(teacher, session, join):
    a, *_ = room(teacher, session, join, 1)
    # AI is off: an `ai` open answer, an `explain_ai` wrong pick and an `ai_hints` hint all come from the notes.
    opos, _, _ = slot(a, "open", "ai")
    a.get(f"/api/tasks/{opos}")
    r = a.post(f"/api/tasks/{opos}/answer", json={"text": "Each shape has its own Area."})
    assert r.json()["feedback"]["source"] == "notes"
    answer_choice(a, "explain_ai", right=False)
    hpos, _, _ = slot(a, "code", "ai_hints")
    a.get(f"/api/tasks/{hpos}")
    assert [h["source"] for h in a.post(f"/api/tasks/{hpos}/hint", json={"line": ""}).json()["hints"]] == ["teacher"]
    answer_choice(a, "explain")  # no AI promised: never a fallback
    by = {(x["type"], x["condition"]): x for x in summary(teacher, session)["slots"]}
    assert by[("open", "ai")]["ai_fallbacks"] == 1
    assert by[("code", "ai_hints")]["ai_fallbacks"] == 1
    assert by[("choice", "explain_ai")]["ai_fallbacks"] == 1
    assert by[("choice", "explain")]["ai_fallbacks"] is None and by[("open", "teacher_ai")]["ai_fallbacks"] == 0
    rows = {(x["type"], x["condition"]): x for x in rows_of(teacher.get(f"/api/teacher/sessions/{session['id']}/export.csv").text)}
    assert (rows[("open", "ai")]["feedback_source"], rows[("open", "ai")]["ai_fallback"], rows[("open", "ai")]["feedback_received"]) == ("notes", "1", "1")
    assert rows[("code", "ai_hints")]["ai_fallback"] == "1" and rows[("code", "ai_hints")]["feedback_source"] == "none"
    assert rows[("choice", "explain")]["ai_fallback"] == "0"
    data = teacher.get(f"/api/teacher/sessions/{session['id']}/export.json").json()
    tasks = {(t["type"], t["condition"]): t for t in data["participants"][0]["tasks"]}
    assert tasks[("open", "ai")]["submissions"][0]["feedback"] == {"source": "notes", "verdict": "partly"}
    assert [(h["source"], bool(h["text"])) for h in tasks[("code", "ai_hints")]["hints"]] == [("teacher", True)]


def test_feedback_received_counts_inline_feedback_and_messages_and_names_the_first_source(teacher, session, join):
    a, *_ = room(teacher, session, join, 1)
    pos, variant, _ = slot(a, "open", "teacher_ai")
    a.get(f"/api/tasks/{pos}")
    a.post(f"/api/tasks/{pos}/answer", json={"text": "It prints stuff."})
    drafted = teacher.post(f"/api/teacher/sessions/{session['id']}/feedback/draft", json={"type": "open", "variant": variant}).json()
    group = next(e for e in drafted["feedback"] if e["variant"] == variant)["groups"][0]
    teacher.post(f"/api/teacher/feedback/{group['id']}/send", json={"text": group["draft"]})
    row = next(x for x in rows_of(teacher.get(f"/api/teacher/sessions/{session['id']}/export.csv").text) if x["condition"] == "teacher_ai" and x["type"] == "open")
    assert (row["feedback_received"], row["feedback_source"], row["ai_fallback"]) == ("1", "notes", "1")
    groups = teacher.get(f"/api/teacher/sessions/{session['id']}/export.json").json()["feedback_groups"]
    assert len(groups) == 1 and groups[0]["source"] == "notes" and groups[0]["status"] == "sent" and groups[0]["members"] == 1
    assert set(groups[0]) == {"type", "variant", "source", "status", "created_at", "sent_at", "members"}


def test_first_correct_is_the_first_try_and_correct_the_last(teacher, session, join):
    a, *_ = room(teacher, session, join, 1)
    answer_choice(a, "plain", right=False)
    answer_choice(a, "plain", right=True)
    row = next(x for x in rows_of(teacher.get(f"/api/teacher/sessions/{session['id']}/export.csv").text) if x["condition"] == "plain")
    assert (row["first_correct"], row["correct"], row["attempts"]) == ("0", "1", "2")


# ---- B2: students who stopped sharing --------------------------------------------------


def test_survey_answers_of_students_who_stopped_sharing_are_survey_only_rows(teacher, session, join):
    a, b, c = room(teacher, session, join)
    answer_choice(a, "plain")
    answer_choice(c, "plain")
    answer_choice(c, "explain")
    c.put("/api/me/sharing", json={"sharing": False})
    b.put("/api/me/sharing", json={"sharing": False})
    b.put("/api/me/sharing", json={"sharing": True})
    part(teacher, session, "survey")
    assert a.post("/api/survey", json={"answers": answers()}).status_code == 200
    assert c.post("/api/survey", json={"answers": answers(followed_live=1, switch="no")}).status_code == 200
    s = summary(teacher, session)
    assert s["survey"]["answered"] == 2 and s["survey"]["switch"]["no"] == 1
    assert s["sharing"] == {"ever_off": 2, "off_at_end": 1, "changes": 3, "off_in": {"lobby": 0, "presentation": 0, "coding": 0, "tasks": 2, "survey": 0}}
    rows = rows_of(teacher.get(f"/api/teacher/sessions/{session['id']}/export.csv").text)
    only = [x for x in rows if x["participant"].startswith("S")]
    assert {x["participant"] for x in only} == {"S01"}
    assert [(x["type"], x["condition"], x["survey_followed_live"]) for x in only] == [("", "", "1")]  # one row: the lecture questions
    activity = ("join_order", "position", "question", "question_title", "met", "done", "attempts", "active_ms", "hints", "explains", "sharing_changes")
    assert all(x[k] == "" for x in only for k in activity)
    assert {x["participant"] for x in rows} == {"P01", "P02", "S01"}
    data = teacher.get(f"/api/teacher/sessions/{session['id']}/export.json").json()
    assert [x["label"] for x in data["survey_only"]] == ["S01"]
    assert data["survey_only"][0]["survey"] == {
        **answers(followed_live=1, switch="no"), "ai_helped": None, "ai_trusted": None, "ai_change": "", "prefer": None,  # c met neither AI feedback nor both kinds: not asked, not kept
        "conditions": {}, "preferred": {},
    }
    assert [p["label"] for p in data["participants"]] == ["P01", "P02"]
    assert "participant_id" not in json.dumps(data["survey_only"])
    assert data["sharing"] == s["sharing"]


# ---- B5: the class's answers ------------------------------------------------------------


def test_answers_per_question_show_picks_first_try_and_texts_without_names(teacher, session, join):
    a, b, c = room(teacher, session, join)
    for who in (a, b, c):
        pos, variant, q = slot(who, "choice", "explain")
        who.get(f"/api/tasks/{pos}")
    # Put a and b on the same question so its numbers add up.
    pa, va, qa = slot(a, "choice", "explain")
    pb, vb, _ = slot(b, "choice", "explain")
    with db.transaction() as conn:
        conn.execute("UPDATE assignments SET variant = ? WHERE participant_id = ? AND position = ?", (va, pid_of(b), pb))
    wrong = next(o for o in qa["options"] if o != qa["answer"])
    a.post(f"/api/tasks/{pa}/check", json={"answer": wrong, "reason": "it adds"})
    a.post(f"/api/tasks/{pa}/check", json={"answer": qa["answer"], "reason": "the object decides"})
    b.post(f"/api/tasks/{pb}/check", json={"answer": qa["answer"], "reason": "dynamic dispatch"})
    bad = b.post(f"/api/tasks/{pb}/check", json={"answer": qa["answer"], "reason": "this is fucking boring"})
    assert bad.status_code == 422
    opos, _, _ = slot(c, "open", "teacher_only")
    c.get(f"/api/tasks/{opos}")
    c.post(f"/api/tasks/{opos}/answer", json={"text": "A class promises members."})
    c.put("/api/me/sharing", json={"sharing": False})
    s = summary(teacher, session)
    entry = next(x for x in s["answers"] if x["type"] == "choice" and x["variant"] == va)
    assert entry["title"] == qa["title"] and entry["started"] == 2 and entry["done"] == 2
    assert entry["first_try"] == {"correct": 1, "of": 2}
    picks = {o["option"]: (o["first"], o["final"], o["correct"]) for o in entry["options"]}
    assert picks[wrong] == (1, 0, False) and picks[qa["answer"]] == (1, 2, True)
    assert sorted((t["condition"], t["text"]) for t in entry["texts"]) == [("explain", "dynamic dispatch"), ("explain", "the object decides")]
    assert all(set(t) == {"condition", "text"} for x in s["answers"] for t in x["texts"])
    assert not any(t["text"] == "A class promises members." for x in s["answers"] for t in x["texts"])  # c stopped sharing
    assert len(s["answers"]) == 10 and all(x["first_try"] is None for x in s["answers"] if x["type"] == "open")
    for who in (a, b, c):
        assert who.get("/api/me").json()["name"] not in json.dumps(s["answers"])


# ---- B6, B7 ----------------------------------------------------------------------------------


def test_explains_of_a_student_who_stopped_sharing_are_answered_but_not_kept(teacher, session, join):
    a, *_ = room(teacher, session, join, 1)
    pos, _, q = slot(a, "choice", "plain")
    a.get(f"/api/tasks/{pos}")
    a.put("/api/me/sharing", json={"sharing": False})
    r = a.post("/api/explain", json={"context": f"task:{pos}", "selection": "public", "level": "simple"})
    assert r.status_code == 200 and r.json()["source"] == "glossary"
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM explains").fetchone()[0] == 0


def test_per_student_views_end_with_the_session(teacher, session, join):
    a, *_ = room(teacher, session, join, 1)
    pid = pid_of(a)
    assert teacher.get(f"/api/teacher/participants/{pid}").status_code == 200
    teacher.post(f"/api/teacher/sessions/{session['id']}/close")
    for r in (teacher.get(f"/api/teacher/participants/{pid}"), teacher.post(f"/api/teacher/participants/{pid}/summary")):
        assert r.status_code == 404 and r.json()["detail"] == "The session has ended."
    assert summary(teacher, session)["participants"] == 1  # the class-level summary stays


def test_the_offline_participant_summary_keeps_hints_and_help_apart(teacher, session, join):
    a, *_ = room(teacher, session, join, 1)
    hpos, hv, _ = slot(a, "code", "ai_hints")
    a.get(f"/api/tasks/{hpos}")
    a.post(f"/api/tasks/{hpos}/hint", json={"line": ""})
    text = teacher.post(f"/api/teacher/participants/{pid_of(a)}/summary").json()["text"]
    title = BUILTIN["tasks"]["code"][hv]["title"]
    assert f'Used hints on: "{title}" (1 time).' in text
    assert "Asked the teacher" not in text
