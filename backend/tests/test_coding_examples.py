"""Prepared examples retain separate lecture work without changing historical answers."""
import copy

import pytest
from fastapi import HTTPException

from backend import db, lessons, livecoding, sessions, runner


def lesson():
    return {"id": "examples", "title": "Examples", "coding": {"code": "legacy", "examples": [
        {"id": "one", "title": "First", "code": "Console.WriteLine(1);"},
        {"id": "two", "title": "Second", "code": "Console.WriteLine(2);"},
    ]}, "tasks": {}}


def test_legacy_and_examples_normalize_without_mutating_source(teacher):
    with db.transaction() as conn:
        old = lessons.get(conn, "builtin-interfaces")
        assert old["coding"]["examples"] == [{"id": "example-1", "title": "Example 1", "code": old["coding"]["code"]}]
        source = lesson()
        lessons.save(conn, source)
        saved = lessons.get(conn, "examples")
        assert saved["coding"]["code"] == source["coding"]["examples"][0]["code"]
        assert source["coding"]["code"] == "legacy"


def test_example_validation_bounds_and_field_paths():
    value = lesson()
    value["coding"]["examples"][1] = {"id": "one", "title": "", "code": "x" * 50001}
    errors = lessons.problems(value)
    assert {"coding.examples.1.id", "coding.examples.1.title", "coding.examples.1.code"} <= errors.keys()
    value["coding"]["examples"] *= 11
    assert "coding.examples" in lessons.problems(value)
    value["coding"]["examples"] = []
    assert "coding.examples" in lessons.problems(value)


def test_every_example_verified_and_bad_inactive_blocks_save(teacher, monkeypatch):
    monkeypatch.setattr(runner, "backend", lambda: "fake")
    monkeypatch.setattr(runner, "run_program", lambda source: {"compiled": "bad" not in source, "compile_error": "error" if "bad" in source else None, "output": source, "timed_out": False})
    value = lesson()
    value["coding"]["examples"][1]["code"] = "bad"
    response = teacher.post("/api/teacher/lessons", json=value)
    assert response.status_code == 422
    verification = response.json()["verification"]
    assert verification["coding"]["compiled"]
    assert verification["coding_examples"][1]["id"] == "two"
    assert not verification["coding_examples"][1]["compiled"]
    assert not verification["ok"]


def test_switch_preserves_work_and_history_and_rejects_stale_requests(teacher, monkeypatch):
    with db.transaction() as conn:
        created = sessions.create(conn, lesson())
        sid = created["id"]
        conn.execute("UPDATE lecture_sessions SET part = 'coding' WHERE id = ?", (sid,))
    base = f"/api/teacher/sessions/{sid}/coding"
    view = teacher.get("/api/teacher/sessions/current").json()["coding"]
    assert view["active_example_id"] == "one" and view["revision"] == 0
    assert teacher.put(base + "/code", json={"code": "edited", "example_id": "one", "revision": 0}).status_code == 200
    monkeypatch.setattr(livecoding, "run_result", lambda source: {"stdout": "first output", "compile_error": None})
    teacher.post(base + "/run", json={"code": "edited", "example_id": "one", "revision": 0})
    first = teacher.post(base + "/ask", json={"prompt": "First question", "after_line": 1}).json()
    assert teacher.post(base + "/example", json={"example_id": "two", "revision": 0}).status_code == 409
    second = teacher.post(base + "/example", json={"example_id": "two", "revision": 0, "close_answers": True}).json()
    assert second["active_example_id"] == "two" and second["revision"] == 1
    assert second["ask"] is None and second["output"] is None and second["groups"] == []
    assert teacher.put(base + "/code", json={"code": "stale", "example_id": "one", "revision": 0}).status_code == 409
    assert teacher.post(base + "/example", json={"example_id": "one", "revision": 0}).status_code == 409
    second_ask = teacher.post(base + "/ask", json={"prompt": "Second question", "after_line": 1}).json()
    assert second_ask["ask"]["no"] == first["ask"]["no"] + 1
    restored = teacher.post(base + "/example", json={"example_id": "one", "revision": 1, "close_answers": True}).json()
    assert restored["code"] == "edited" and restored["output"]["stdout"] == "first output"
    with db.transaction() as conn:
        asks = conn.execute("SELECT example_id FROM coding_asks WHERE session_id = ? ORDER BY ask_no", (sid,)).fetchall()
        assert [a["example_id"] for a in asks] == ["one", "two"]
        assert sessions.lesson_of(sessions.by_id(conn, sid))["coding"]["code"] == "Console.WriteLine(1);"


def test_old_session_migration_preserves_teacher_code(teacher, session):
    with db.transaction() as conn:
        conn.execute("UPDATE coding_state SET code = 'existing edits', output = ?, active_example_id = NULL WHERE session_id = ?", (db.dumps({"stdout": "old"}), session["id"]))
        view = livecoding.teacher_view(conn, session["id"])
        assert view["code"] == "existing edits" and view["output"]["stdout"] == "old"
        assert view["active_example_id"] == "example-1"


def test_delayed_run_cannot_overwrite_new_example_output(teacher, monkeypatch):
    with db.transaction() as conn:
        sid = sessions.create(conn, lesson())["id"]
    base = f"/api/teacher/sessions/{sid}/coding"
    def delayed(source):
        with db.transaction() as conn:
            livecoding.select_example(conn, sid, "two", False, 0)
        return {"stdout": "wrong example", "compile_error": None}
    monkeypatch.setattr(livecoding, "run_result", delayed)
    response = teacher.post(base + "/run", json={"code": "edited", "example_id": "one", "revision": 0})
    assert response.status_code == 409
    with db.transaction() as conn:
        assert livecoding.teacher_view(conn, sid)["output"] is None


def live(app, teacher):
    """A coding session on the two-example lesson, and one joined student."""
    from fastapi.testclient import TestClient
    with db.transaction() as conn:
        created = sessions.create(conn, lesson())
        conn.execute("UPDATE lecture_sessions SET part = 'coding' WHERE id = ?", (created["id"],))
    student = TestClient(app)
    student.__enter__()
    assert student.post("/api/join", json={"code": created["join_code"]}).status_code == 200
    return created["id"], f"/api/teacher/sessions/{created['id']}/coding", student


def test_late_answer_for_previous_example_is_refused_and_export_keeps_example(app, teacher):
    sid, base, student = live(app, teacher)
    first = teacher.post(base + "/ask", json={"prompt": "Next line?", "after_line": 1}).json()["ask"]["no"]
    assert student.post("/api/coding/answer", json={"code": "return 1;", "ask_no": first}).status_code == 200
    teacher.post(base + "/example", json={"example_id": "two", "revision": 0, "close_answers": True})
    assert student.post("/api/coding/answer", json={"code": "late", "ask_no": first}).status_code == 409
    assert student.post("/api/coding/answer", json={"code": "late"}).status_code == 409
    seen = student.get("/api/state").json()["coding"]
    assert seen["ask"] is None and seen["mine"] is None and seen["code"] == "Console.WriteLine(2);"
    asks = teacher.get(f"/api/teacher/sessions/{sid}/export.json").json()["coding"]["asks"]
    assert [(a["ask_no"], a["example_id"], len(a["answers"])) for a in asks] == [(first, "one", 1)]


def test_legacy_bodies_unknown_example_and_same_example(app, teacher):
    sid, base, _ = live(app, teacher)
    assert teacher.put(base + "/code", json={"code": "no ids"}).status_code == 200
    assert teacher.post(base + "/example", json={"example_id": "missing", "revision": 0}).status_code == 404
    same = teacher.post(base + "/example", json={"example_id": "one", "revision": 0}).json()
    assert same["revision"] == 0 and same["code"] == "no ids"
    fresh = teacher.post(base + "/example", json={"example_id": "two", "revision": 0}).json()
    assert fresh["code"] == "Console.WriteLine(2);" and [e["id"] for e in fresh["examples"]] == ["one", "two"]


def test_run_output_is_refused_when_code_changed_while_running(app, teacher, monkeypatch):
    sid, base, _ = live(app, teacher)
    def edited_meanwhile(source):
        with db.transaction() as conn:
            livecoding.set_code(conn, sid, "newer")
        return {"stdout": "old", "compile_error": None}
    monkeypatch.setattr(livecoding, "run_result", edited_meanwhile)
    assert teacher.post(base + "/run", json={"code": "older", "example_id": "one", "revision": 0}).status_code == 409
    with db.transaction() as conn:
        assert livecoding.teacher_view(conn, sid)["output"] is None


def test_database_from_before_examples_migrates(tmp_path, monkeypatch):
    import importlib, sqlite3
    path = tmp_path / "old.sqlite3"
    old = sqlite3.connect(path)
    old.executescript("""
    CREATE TABLE coding_state (session_id INTEGER PRIMARY KEY, code TEXT NOT NULL, output TEXT,
      ask_no INTEGER NOT NULL DEFAULT 0, ask_open INTEGER NOT NULL DEFAULT 0,
      prompt TEXT, after_line INTEGER, spotlight TEXT, used TEXT, ai_groups TEXT);
    CREATE TABLE coding_asks (session_id INTEGER NOT NULL, ask_no INTEGER NOT NULL, prompt TEXT NOT NULL,
      after_line INTEGER NOT NULL, created_at REAL NOT NULL, PRIMARY KEY (session_id, ask_no));
    INSERT INTO coding_state (session_id, code) VALUES (1, 'kept');
    """)
    old.close()
    monkeypatch.setenv("LEAGUE_DB", str(path))
    from backend import config
    importlib.reload(config)
    db.init()
    with db.transaction() as conn:
        state = {r["name"] for r in conn.execute("PRAGMA table_info(coding_state)")}
        asks = {r["name"] for r in conn.execute("PRAGMA table_info(coding_asks)")}
        assert {"active_example_id", "revision"} <= state and "example_id" in asks
        assert conn.execute("SELECT code, revision FROM coding_state").fetchone()[:] == ("kept", 0)



def test_grouping_finished_after_a_switch_does_not_land_on_the_new_example(app, teacher, monkeypatch):
    sid, base, student = live(app, teacher)
    teacher.post(base + "/ask", json={"prompt": "Next line?", "after_line": 1})
    assert student.post("/api/coding/answer", json={"code": "return 1;"}).status_code == 200
    teacher.post(base + "/close")
    real = livecoding.offline_groups
    def switched_meanwhile(*args):
        with db.transaction() as conn:
            livecoding.select_example(conn, sid, "two", False, 0)
        return real(*args)
    monkeypatch.setattr(livecoding, "offline_groups", switched_meanwhile)
    view = teacher.post(base + "/group").json()
    assert view["active_example_id"] == "two" and view["ai_groups"] is None and view["groups"] == []


@pytest.mark.skipif(__import__("os").environ.get("RUN_CODE_TESTS") != "1", reason="set RUN_CODE_TESTS=1 with Docker or the .NET SDK")
def test_real_csharp_compiles_every_example():
    value = lesson()
    value["coding"]["examples"][1]["code"] = "Console.WriteLine(2)"  # missing ;
    v = lessons.verify(value)
    assert v["coding"]["compiled"] and v["coding_examples"][0]["compiled"]
    assert not v["coding_examples"][1]["compiled"] and v["coding_examples"][1]["compile_error"]
    assert not v["ok"]
