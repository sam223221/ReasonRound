import pytest

from backend import ai, db, hints, lessons

CHOICE = lessons.BUILTIN["tasks"]["choice"][0]
CODE = lessons.BUILTIN["tasks"]["code"][0]


def exercise():
    return lessons.code_exercise(CODE, "task-0")


@pytest.fixture()
def fake_ai(monkeypatch):
    replies = []
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "complete", lambda *a, **k: replies.pop(0))
    return replies


@pytest.fixture()
def conn(app):
    db.init()
    with db.transaction() as c:
        c.execute("INSERT INTO lecture_sessions (lesson_id, lesson, title, join_code, part, created_at) VALUES ('x', '{}', 't', 'AAAAAA', 'tasks', 0)")
        c.execute("INSERT INTO participants (session_id, name, join_index, token, joined_at, last_seen) VALUES (1, 'A B', 0, 't', 0, 0)")
        yield c


def test_limit_is_the_teachers_list_offline_and_at_least_three_with_ai(monkeypatch):
    ex = exercise()
    assert hints.limit(ex) == len(CODE["hints"])
    monkeypatch.setattr(ai, "available", lambda: True)
    assert hints.limit(ex) == max(len(CODE["hints"]), 3)
    assert hints.limit({"hints": ["a"] * 5}) == 5


def test_offline_hints_are_the_teachers_in_order(conn):
    ex = exercise()
    got = [hints.next_hint(conn, 1, 2, ex, {"line": ""}) for _ in range(len(CODE["hints"]) + 1)]
    assert got[:-1] == [{"text": t, "source": "teacher"} for t in CODE["hints"]] and got[-1] is None
    assert [h["text"] for h in hints.given(conn, 1, 2)] == CODE["hints"]
    assert hints.given(conn, 1, 3) == [] and hints.given(conn, 2, 2) == []


def test_ai_hints_build_on_the_attempt_and_never_leak(conn, fake_ai):
    ex = exercise()
    fake_ai += ["Which fields does the area need to combine?", f"Just write {CODE['solution']}"]
    first = hints.next_hint(conn, 1, 2, ex, {"line": "return 0;"})
    assert first == {"text": "Which fields does the area need to combine?", "source": "ai"}
    # A hint that gives the line away is thrown away; the teacher's next hint is used instead.
    second = hints.next_hint(conn, 1, 2, ex, {"line": "return 0;"})
    assert second == {"text": CODE["hints"][1], "source": "teacher"}
    assert [h["source"] for h in hints.given(conn, 1, 2)] == ["ai", "teacher"]


def test_ai_hints_stop_at_the_limit(conn, fake_ai):
    ex = exercise()
    fake_ai += ["Think about width.", "Think about height.", "Think about the return type."]
    got = [hints.next_hint(conn, 1, 2, ex, {"line": ""}) for _ in range(4)]
    assert [g and g["source"] for g in got] == ["ai", "ai", "ai", None]


def test_ai_error_uses_the_teachers_hint(conn, monkeypatch):
    monkeypatch.setattr(ai, "available", lambda: True)

    def boom(*a, **k):
        raise ai.SummaryError("down")

    monkeypatch.setattr(ai, "complete", boom)
    assert hints.next_hint(conn, 1, 2, exercise(), {"line": ""}) == {"text": CODE["hints"][0], "source": "teacher"}


def test_leak_check_per_kind():
    choice = {**CHOICE, "kind": "choice"}
    assert hints.leaks(choice, "maybe it prints Moo?")
    assert not hints.leaks(choice, "Which object does noise point at after line 2?")
    hidden = {"kind": "choice", "answer": "animal", "code": "Animal pet = new Cat();\nclass Animal { }", "options": ["animal", "cat"]}
    assert not hints.leaks(hidden, "Check if `Name` is virtual in `Animal`.")
    assert hints.leaks(hidden, "It prints animal.")
    short = {"kind": "choice", "answer": "2", "code": "", "options": ["1", "2"]}
    assert hints.leaks(short, "it is 2") and not hints.leaks(short, "look at line 12")
    code = exercise()
    assert hints.leaks(code, f"write: {CODE['solution']}")
    assert not hints.leaks(code, "which two fields does an area combine?")


def test_teacher_suggestions_warn_when_one_gives_it_away(app, monkeypatch):
    ex = {**CHOICE, "kind": "choice"}
    replies = ["What does the second line change?", "The answer is Moo."]
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "complete", lambda *a, **k: replies.pop(0))
    assert hints.suggest_for_teacher(ex, []) == {"hint": "What does the second line change?", "gives_answer_away": False}
    assert hints.suggest_for_teacher(ex, [])["gives_answer_away"]


def test_hint_route_survives_an_ai_error(teacher, session, join, monkeypatch):
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
    student = join()
    monkeypatch.setattr(ai, "available", lambda: True)

    def boom(*a, **k):
        raise ai.SummaryError("down")

    monkeypatch.setattr(ai, "complete", boom)
    for item in student.get("/api/state").json()["tasks"]["items"]:
        v = student.get(f"/api/tasks/{item['position']}").json()
        if v["condition"] == "ai_hints":
            r = student.post(f"/api/tasks/{v['position']}/hint", json={"line": ""})
            assert r.status_code == 200 and r.json()["hints"][0]["source"] == "teacher"
            assert r.json()["hint_count"] == 3
            return
    raise AssertionError("no ai_hints task")
