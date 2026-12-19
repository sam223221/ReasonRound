"""The presentation part: a lesson carries a slide deck, a session snapshots it and remembers which slide the room is on."""

import copy
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend import config, db, lessons
from backend.tests.test_slides import make_pdf

NO_SLIDES = "This lesson has no slides."
UPLOAD_AGAIN = "Upload the slides again."


def upload(teacher, pages: int, name: str) -> dict:
    r = teacher.post("/api/teacher/slides", content=make_pdf(pages), headers={"X-Filename": name})
    assert r.status_code == 201, r.text
    got = r.json()
    return {"deck": got["deck"], "name": got["name"], "count": got["count"]}


def lesson_with(presentation) -> dict:
    lesson = copy.deepcopy(lessons.BUILTIN)
    lesson.pop("id")
    lesson["title"] = "With slides"
    lesson["presentation"] = presentation
    return lesson


@pytest.fixture()
def talk(teacher, monkeypatch):
    """A saved copy of the built-in lesson with a three-slide deck: {"id", "deck": {deck, name, count}}."""
    monkeypatch.setattr(lessons, "verify", lambda lesson: {"ok": True})
    deck = upload(teacher, 3, "talk.pdf")
    r = teacher.post("/api/teacher/lessons", json=lesson_with(deck))
    assert r.status_code == 201, r.text
    return {"id": r.json()["id"], "deck": deck}


@pytest.fixture()
def live(teacher, talk):
    """A session on that lesson: (session id, join code)."""
    session = teacher.post("/api/teacher/sessions", json={"lesson_id": talk["id"]}).json()["session"]
    return session["id"], session["join_code"]


def student(app, code: str) -> TestClient:
    c = TestClient(app)
    c.__enter__()
    r = c.post("/api/join", json={"code": code})
    assert r.status_code == 200, r.text
    return c


def set_part(teacher, sid: int, part: str):
    return teacher.post(f"/api/teacher/sessions/{sid}/part", json={"part": part})


def set_slide(teacher, sid: int, index: int):
    return teacher.post(f"/api/teacher/sessions/{sid}/slide", json={"index": index})


def current(teacher) -> dict:
    return teacher.get("/api/teacher/sessions/current").json()


def test_lesson_keeps_presentation(teacher, talk):
    got = teacher.get(f"/api/teacher/lessons/{talk['id']}").json()
    assert got["presentation"] == talk["deck"]
    assert teacher.get("/api/teacher/lessons/builtin-interfaces").json()["presentation"] is None

    unknown = lesson_with({"deck": "0123456789abcdef", "name": "gone.pdf", "count": 5})
    assert lessons.problems(unknown)["presentation"] == UPLOAD_AGAIN
    assert lessons.problems(lesson_with({"name": "no deck", "count": 1}))["presentation"] == UPLOAD_AGAIN
    assert "presentation" not in lessons.problems(lesson_with(talk["deck"]))
    assert "presentation" not in lessons.problems(lesson_with(None))

    r = teacher.put(f"/api/teacher/lessons/{talk['id']}", json={**unknown, "id": talk["id"]})
    assert r.status_code == 422 and r.json()["errors"]["presentation"] == UPLOAD_AGAIN
    assert teacher.get(f"/api/teacher/lessons/{talk['id']}").json()["presentation"] == talk["deck"]

    r = teacher.put(f"/api/teacher/lessons/{talk['id']}", json={**lesson_with(None), "id": talk["id"]})
    assert r.status_code == 200, r.text
    assert teacher.get(f"/api/teacher/lessons/{talk['id']}").json()["presentation"] is None


def test_part_and_slide(app, teacher, talk, live):
    sid, code = live
    deck = talk["deck"]
    s = student(app, code)

    assert set_part(teacher, sid, "presentation").status_code == 200
    assert set_slide(teacher, sid, 2).json() == {"slide": 2}

    seen = current(teacher)
    assert seen["session"]["part"] == "presentation"
    assert seen["presentation"] == {**deck, "slide": 2, "notes": ["", "", ""]}

    # The projector and the class never see the deck's file name ("week5-with-solutions.pptx").
    shown = {"deck": deck["deck"], "count": deck["count"], "slide": 2}
    projector = teacher.get("/api/projector").json()
    assert projector["session"]["part"] == "presentation"
    assert projector["presentation"] == shown

    state = s.get("/api/state").json()
    assert state["part"] == "presentation"
    assert state["presentation"] == shown


def test_part_switch_answers_with_the_presentation(teacher, talk, live):
    sid, _ = live
    view = set_part(teacher, sid, "presentation").json()
    assert view["session"]["part"] == "presentation"
    assert view["presentation"] == {**talk["deck"], "slide": 0, "notes": ["", "", ""]}


def test_slide_is_clamped(teacher, live):
    sid, _ = live
    assert set_slide(teacher, sid, 99).json() == {"slide": 2}
    assert current(teacher)["presentation"]["slide"] == 2
    assert set_slide(teacher, sid, -5).json() == {"slide": 0}
    assert current(teacher)["presentation"]["slide"] == 0
    assert set_slide(teacher, sid, 1).json() == {"slide": 1}


def test_slide_survives_part_switch(teacher, live):
    sid, _ = live
    set_part(teacher, sid, "presentation")
    set_slide(teacher, sid, 2)
    assert set_part(teacher, sid, "coding").status_code == 200
    assert set_part(teacher, sid, "presentation").json()["presentation"]["slide"] == 2
    assert current(teacher)["presentation"]["slide"] == 2


def test_no_slides_no_part(app, teacher, session):
    sid = session["id"]

    r = set_part(teacher, sid, "presentation")
    assert r.status_code == 409 and r.json()["detail"] == NO_SLIDES
    seen = current(teacher)
    assert seen["session"]["part"] == "lobby"
    assert seen["presentation"] is None

    assert teacher.get("/api/projector").json()["presentation"] is None
    assert student(app, session["join_code"]).get("/api/state").json()["presentation"] is None

    r = set_slide(teacher, sid, 1)
    assert r.status_code == 409 and r.json()["detail"] == NO_SLIDES


def test_a_student_gets_no_slide_more_than_two_ahead(app, teacher, monkeypatch):
    """The slide on screen and the two after it (the student's page fetches the next one early); the rest of the
    deck only as the teacher gets to it."""
    monkeypatch.setattr(lessons, "verify", lambda lesson: {"ok": True})
    deck = upload(teacher, 4, "four.pdf")["deck"]
    r = teacher.post("/api/teacher/lessons", json=lesson_with({"deck": deck, "name": "four.pdf", "count": 4}))
    assert r.status_code == 201, r.text
    session = teacher.post("/api/teacher/sessions", json={"lesson_id": r.json()["id"]}).json()["session"]
    s = student(app, session["join_code"])
    picture = f"/api/slides/{deck}/{{}}.png".format

    assert [s.get(picture(n)).status_code for n in (1, 2, 3, 4)] == [200, 200, 200, 404]
    assert teacher.get(picture(4)).status_code == 200  # the teacher's and the projector's screens get any slide

    assert set_slide(teacher, session["id"], 3).json() == {"slide": 3}
    assert s.get(picture(4)).status_code == 200


def test_replacing_the_lessons_deck_keeps_the_sessions(app, teacher, talk, live):
    sid, code = live
    old = talk["deck"]
    s = student(app, code)
    set_part(teacher, sid, "presentation")

    new = upload(teacher, 4, "newer.pdf")
    assert new["deck"] != old["deck"]
    changed = {**teacher.get(f"/api/teacher/lessons/{talk['id']}").json(), "presentation": new}
    assert teacher.put(f"/api/teacher/lessons/{talk['id']}", json=changed).status_code == 200
    assert teacher.get(f"/api/teacher/lessons/{talk['id']}").json()["presentation"] == new

    assert current(teacher)["presentation"]["deck"] == old["deck"]
    assert current(teacher)["presentation"]["count"] == 3
    assert s.get("/api/state").json()["presentation"] == {"deck": old["deck"], "count": 3, "slide": 0}
    picture = s.get(f"/api/slides/{old['deck']}/1.png")
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/png"
    assert s.get(f"/api/slides/{new['deck']}/1.png").status_code == 404

    fresh = teacher.post("/api/teacher/sessions", json={"lesson_id": talk["id"]}).json()
    assert fresh["presentation"]["deck"] == new["deck"] and fresh["presentation"]["count"] == 4


OLD_SESSIONS = """
CREATE TABLE lecture_sessions (
  id INTEGER PRIMARY KEY, lesson_id TEXT NOT NULL, lesson TEXT NOT NULL, title TEXT NOT NULL,
  join_code TEXT NOT NULL, part TEXT NOT NULL CHECK (part IN ('lobby','coding','tasks','survey','closed')),
  created_at REAL NOT NULL, closed_at REAL);
CREATE TABLE participants (
  id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES lecture_sessions(id),
  name TEXT NOT NULL, join_index INTEGER NOT NULL, token TEXT NOT NULL UNIQUE,
  sharing INTEGER NOT NULL DEFAULT 1, sharing_changes INTEGER NOT NULL DEFAULT 0,
  position INTEGER NOT NULL DEFAULT 0, joined_at REAL NOT NULL, last_seen REAL NOT NULL,
  UNIQUE (session_id, name));
INSERT INTO lecture_sessions VALUES (7, 'x', '{}', 'Old lecture', 'ABCDEF', 'tasks', 1, NULL);
INSERT INTO participants (id, session_id, name, join_index, token, joined_at, last_seen) VALUES (3, 7, 'Quiet Otter', 0, 't', 1, 1);
"""


def test_old_database_gets_slide_column(tmp_path, monkeypatch):
    path = tmp_path / "old.sqlite3"
    old = sqlite3.connect(path)
    old.executescript(OLD_SESSIONS)
    old.commit()
    old.close()
    monkeypatch.setattr(config, "DB_PATH", path)

    db.init()
    db.init()  # a second start changes nothing

    with db.transaction() as conn:
        assert "slide" in {r["name"] for r in conn.execute("PRAGMA table_info(lecture_sessions)")}
        assert tuple(conn.execute("SELECT id, title, part, slide FROM lecture_sessions").fetchone()) == (7, "Old lecture", "tasks", 0)
        # the old CHECK would have refused this part
        conn.execute("UPDATE lecture_sessions SET part = 'presentation', slide = 2 WHERE id = 7")
        assert tuple(conn.execute("SELECT part, slide FROM lecture_sessions").fetchone()) == ("presentation", 2)
        # participants still point at the session table, and the row that did survives
        assert [r["table"] for r in conn.execute("PRAGMA foreign_key_list(participants)")] == ["lecture_sessions"]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT COUNT(*) FROM participants WHERE session_id = 7").fetchone()[0] == 1
