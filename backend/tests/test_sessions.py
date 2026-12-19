
from backend import db, lessons, sessions


def test_teacher_needs_the_password(app):
    from fastapi.testclient import TestClient
    c = TestClient(app)
    assert c.get("/api/teacher/sessions/current").status_code == 401
    assert c.post("/api/teacher/login", json={"password": "nope"}).status_code == 401


def test_join_code_is_forgiving_and_names_are_unique(session, join):
    code = session["join_code"]
    assert len(code) == 6 and not set(code) & set("0O1IL")
    sloppy = " " + code[:3].lower() + " " + code[3:].lower()
    a, b = join(sloppy), join()
    me_a, me_b = a.get("/api/me").json(), b.get("/api/me").json()
    assert me_a["name"] != me_b["name"] and " " in me_a["name"]
    assert me_a["sharing"] is True and me_a["session"]["part"] == "lobby"


def test_wrong_code(app, session):
    from fastapi.testclient import TestClient
    r = TestClient(app).post("/api/join", json={"code": "ZZZZZZ"})
    assert r.status_code == 404 and r.json()["detail"] == "No session with that code."


def test_students_follow_the_part_and_reload_keeps_identity(teacher, session, join):
    s = join()
    name = s.get("/api/me").json()["name"]
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
    state = s.get("/api/state").json()
    assert state["part"] == "tasks" and state["name"] == name
    late = join()
    assert late.get("/api/state").json()["part"] == "tasks"


def test_close_logs_everyone_out_and_kills_the_code(app, teacher, session, join):
    s = join()
    teacher.post(f"/api/teacher/sessions/{session['id']}/close")
    r = s.get("/api/state")
    assert r.status_code == 401 and r.json()["detail"] == "This session has ended."
    from fastapi.testclient import TestClient
    assert TestClient(app).post("/api/join", json={"code": session["join_code"]}).status_code == 404
    assert teacher.get("/api/teacher/sessions/current").json() == {"session": None}


def test_sharing_switch_counts_changes(teacher, session, join):
    s = join()
    assert s.put("/api/me/sharing", json={"sharing": False}).json()["sharing"] is False
    view = teacher.get("/api/teacher/sessions/current").json()
    assert view["room"]["joined"] == 1 and view["room"]["not_sharing"] == 1


def test_the_summary_says_in_which_part_students_turned_sharing_off(teacher, session, join):
    a, b = join(), join()
    a.put("/api/me/sharing", json={"sharing": False})  # in the lobby
    a.put("/api/me/sharing", json={"sharing": True})
    a.put("/api/me/sharing", json={"sharing": True})  # no change: not a switch
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "coding"})
    a.put("/api/me/sharing", json={"sharing": False})
    b.put("/api/me/sharing", json={"sharing": False})
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
    b.put("/api/me/sharing", json={"sharing": True})
    sharing = teacher.get(f"/api/teacher/sessions/{session['id']}/summary").json()["sharing"]
    assert sharing == {
        "ever_off": 2, "off_at_end": 1, "changes": 5,
        "off_in": {"lobby": 1, "presentation": 0, "coding": 2, "tasks": 0, "survey": 0},
    }


def test_assignment_is_every_question_in_the_lessons_order_under_its_mode():
    lesson = lessons.normalize(lessons.BUILTIN)
    a = sessions.assignment(lesson)
    assert [x["position"] for x in a] == list(range(10))
    assert [(x["type"], x["variant"]) for x in a] == [(t, v) for t in ("choice", "open", "code") for v in range(len(lesson["tasks"][t]))]
    assert [x["condition"] for x in a] == [q["mode"] for t in ("choice", "open", "code") for q in lesson["tasks"][t]]
    # The teacher's pick: every question can be in the same mode, and a type can have any number of questions.
    for q in lesson["tasks"]["open"]:
        q["mode"] = "ai"
    lesson["tasks"]["code"] = lesson["tasks"]["code"][:1]
    a = sessions.assignment(lesson)
    assert len(a) == 7 and {x["condition"] for x in a if x["type"] == "open"} == {"ai"}


def test_everyone_gets_the_same_tasks(teacher, session, join):
    a, b = join(), join()
    with db.transaction() as conn:
        rows = conn.execute("SELECT participant_id, position, type, condition, variant FROM assignments ORDER BY participant_id, position").fetchall()
    by = {}
    for r in rows:
        by.setdefault(r["participant_id"], []).append((r["position"], r["type"], r["condition"], r["variant"]))
    first, second = by.values()
    assert first == second and len(first) == 10


def test_builtin_lesson_has_the_shape_every_session_relies_on():
    lesson = lessons.BUILTIN
    assert lesson["id"] == "builtin-interfaces" and lesson["coding"]["code"].strip()
    for t, conds in lessons.CONDITIONS.items():
        assert len(lesson["tasks"][t]) == len(conds)
    for q in lesson["tasks"]["choice"]:
        assert q["answer"] in q["options"] and set(q["misconceptions"]) <= set(q["options"]) - {q["answer"]}
    for q in lesson["tasks"]["code"]:
        gaps = [line for line in q["code"].splitlines() if line.strip() == lessons.GAP_MARK]
        assert len(gaps) == 1 and len(q["hints"]) == 2 and 2 <= len(q["tests"]) <= 3
        assert q["solution"] == q["solution"].strip() and "\n" not in q["solution"]


def test_projector_is_for_the_teacher_only(app, teacher, session):
    from fastapi.testclient import TestClient
    assert TestClient(app).get("/api/projector").status_code == 401
    view = teacher.get("/api/projector").json()
    assert view["session"]["join_code"] == session["join_code"] and view["joined"] == 0


def test_joining_twice_with_the_same_browser_is_one_participant(app, teacher, session):
    from fastapi.testclient import TestClient
    c = TestClient(app)
    c.__enter__()
    first = c.post("/api/join", json={"code": session["join_code"]}).json()
    again = c.post("/api/join", json={"code": session["join_code"].lower()}).json()
    assert first["name"] == again["name"]
    assert teacher.get("/api/teacher/sessions/current").json()["room"]["joined"] == 1


def test_joining_a_new_session_with_an_old_cookie_makes_a_new_participant(app, teacher, session):
    from fastapi.testclient import TestClient
    c = TestClient(app)
    c.__enter__()
    c.post("/api/join", json={"code": session["join_code"]})
    new = teacher.post("/api/teacher/sessions", json={"lesson_id": "builtin-interfaces"}).json()["session"]
    r = c.post("/api/join", json={"code": new["join_code"]})
    assert r.status_code == 200 and r.json()["session"]["id"] == new["id"]
    assert teacher.get("/api/teacher/sessions/current").json()["room"]["joined"] == 1


def test_teacher_login_requires_a_configured_password(app, monkeypatch):
    import importlib
    from fastapi.testclient import TestClient
    from backend import config

    with TestClient(app) as client:
        for missing in (None, "", "   "):
            if missing is None:
                monkeypatch.delenv("LEAGUE_TEACHER_PASSWORD")
            else:
                monkeypatch.setenv("LEAGUE_TEACHER_PASSWORD", missing)
            importlib.reload(config)
            assert not config.TEACHER_PASSWORD.strip()
            response = client.post("/api/teacher/login", json={"password": missing or ""})
            assert response.status_code == 401
