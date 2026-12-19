import csv
import io
import json

import pytest

from backend import db



def part(teacher, session, name):
    assert teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": name}).status_code == 200


def pid_of(client):
    name = client.get("/api/me").json()["name"]
    with db.transaction() as conn:
        return conn.execute("SELECT id FROM participants WHERE name = ?", (name,)).fetchone()["id"]


def meet(teacher, session, *clients, only=None):
    """Each client opens its tasks under the conditions in `only` (or all of them); then the room moves to the survey."""
    part(teacher, session, "tasks")
    for c in clients:
        with db.transaction() as conn:
            mine = conn.execute("SELECT position, type, condition FROM assignments WHERE participant_id = ?", (pid_of(c),)).fetchall()
        for a in mine:
            if only is None or (a["type"], a["condition"]) in only:
                assert c.get(f"/api/tasks/{a['position']}").status_code == 200  # opening a task is meeting its condition
    part(teacher, session, "survey")


def answers(**over):
    body = {
        "switch": "yes",
        "followed_live": 4,
        "explain_useful": 3,
        "exercises_liked": 4,
        "explain_made_think": 2,
        "ai_helped": 5,
        "ai_trusted": 3,
        "prefer": "explain_ai",
        "ai_change": "Shorter, please.",
        "comment": "Good pace.",
    }
    body.update(over)
    return body


def test_survey_is_only_open_in_the_survey_part(teacher, session, join):
    c = join()
    part(teacher, session, "tasks")
    assert c.get("/api/survey").status_code == 409
    assert c.post("/api/survey", json={"answers": answers()}).status_code == 409
    meet(teacher, session, c)
    assert c.get("/api/survey").status_code == 200
    assert c.post("/api/survey", json={"answers": answers()}).json() == {"ok": True}


def test_the_survey_asks_nothing_about_the_tasks(teacher, session, join):
    c = join()
    meet(teacher, session, c)
    # The default lesson asks for a reason on its choice questions; opening a task gives no AI feedback.
    assert c.get("/api/survey").json() == {"submitted": False, "asks": {"exercises": True, "explain": True, "ai_feedback": False, "compare": True}}
    # No rating per condition, and anything sent about them is not kept.
    assert c.post("/api/survey", json={"answers": answers(conditions={"choice:plain": {"helpful": 9}}, preferred={"x": "y"})}).status_code == 200
    with db.transaction() as conn:
        data = db.loads(conn.execute("SELECT data FROM survey_responses").fetchone()["data"])
    assert data == {
        "conditions": {}, "preferred": {}, "switch": "yes", "followed_live": 4, "explain_useful": 3,
        "exercises_liked": 4, "explain_made_think": 2, "prefer": "explain_ai",
        "ai_helped": None, "ai_trusted": None, "ai_change": "",  # not asked: no AI feedback, so not kept
        "comment": "Good pace.",
    }


def test_a_student_who_met_no_exercise_is_not_asked_about_them(teacher, session, join):
    c = join()
    part(teacher, session, "survey")
    assert c.get("/api/survey").json() == {"submitted": False, "asks": {"exercises": False, "explain": False, "ai_feedback": False, "compare": False}}
    assert c.post("/api/survey", json={"answers": {"switch": "no", "followed_live": 2, "explain_useful": None, "comment": ""}}).status_code == 200
    with db.transaction() as conn:
        data = db.loads(conn.execute("SELECT data FROM survey_responses").fetchone()["data"])
    assert {k: data[k] for k in ("exercises_liked", "explain_made_think", "ai_helped", "ai_trusted", "prefer", "ai_change")} == {
        "exercises_liked": None, "explain_made_think": None, "ai_helped": None, "ai_trusted": None, "prefer": None, "ai_change": "",
    }


def test_explain_is_asked_only_after_a_question_that_wanted_a_reason(teacher, session, join):
    """Only a choice question in a "say why" mode asks the student to explain their answer."""
    c = join()
    meet(teacher, session, c, only={("open", "ai"), ("code", "ai_hints")})
    asks = c.get("/api/survey").json()["asks"]
    assert asks["exercises"] is True and asks["explain"] is False and asks["compare"] is False
    # Not asked, so an answer sent anyway is not kept, and none is needed.
    assert c.post("/api/survey", json={"answers": answers(explain_made_think=None, prefer=None)}).status_code == 200
    assert c.post("/api/survey", json={"answers": answers(explain_made_think=5)}).status_code == 200
    with db.transaction() as conn:
        data = db.loads(conn.execute("SELECT data FROM survey_responses").fetchone()["data"])
    assert data["explain_made_think"] is None and data["prefer"] is None


def test_the_preference_is_asked_only_of_a_student_who_met_both_kinds(teacher, session, join):
    """Just picking an answer against explaining it and getting AI feedback: a student needs to have met both."""
    a, b = join(), join()
    meet(teacher, session, a, only={("choice", "plain")})
    assert a.get("/api/survey").json()["asks"]["compare"] is False
    meet(teacher, session, b, only={("choice", "plain"), ("choice", "explain_ai")})
    assert b.get("/api/survey").json()["asks"]["compare"] is True
    assert b.post("/api/survey", json={"answers": answers(prefer="maybe")}).status_code == 422
    assert b.post("/api/survey", json={"answers": answers(prefer=None)}).status_code == 422
    assert b.post("/api/survey", json={"answers": answers(prefer="just_pick")}).status_code == 200
    a.post("/api/survey", json={"answers": answers()})
    s = teacher.get(f"/api/teacher/sessions/{session['id']}/summary").json()["survey"]
    assert s["prefer"] == {"just_pick": 1, "explain_ai": 0, "no_preference": 0}


@pytest.mark.parametrize("how", ["inline", "message", "hint"])
def test_ai_feedback_is_asked_once_the_student_got_some(teacher, session, join, how):
    c = join()
    meet(teacher, session, c)
    pid = pid_of(c)
    with db.transaction() as conn:
        position = conn.execute("SELECT position FROM assignments WHERE participant_id = ? ORDER BY position", (pid,)).fetchone()["position"]
        if how == "inline":
            result = json.dumps({"correct": False, "feedback": {"verdict": "partly", "feedback": "Close.", "source": "ai"}})
            conn.execute(
                "INSERT INTO submissions (participant_id, position, kind, answer, result, created_at) VALUES (?, ?, 'check', 'A', ?, ?)",
                (pid, position, result, db.now()),
            )
        elif how == "message":
            conn.execute(
                "INSERT INTO messages (participant_id, position, kind, text, source, created_at) VALUES (?, ?, 'feedback', 'Look again.', 'ai_approved', ?)",
                (pid, position, db.now()),
            )
        else:
            conn.execute(
                "INSERT INTO hints_given (participant_id, position, text, source, created_at) VALUES (?, ?, 'Try a loop.', 'ai', ?)",
                (pid, position, db.now()),
            )
    assert c.get("/api/survey").json()["asks"]["ai_feedback"] is True
    assert c.post("/api/survey", json={"answers": answers(ai_helped=9)}).status_code == 422
    assert c.post("/api/survey", json={"answers": answers(ai_trusted="4")}).status_code == 422
    assert c.post("/api/survey", json={"answers": answers(ai_change=7)}).status_code == 422
    assert c.post("/api/survey", json={"answers": answers(ai_helped=5, ai_trusted=2, ai_change="  Shorter.  ")}).status_code == 200
    with db.transaction() as conn:
        data = db.loads(conn.execute("SELECT data FROM survey_responses").fetchone()["data"])
    assert (data["ai_helped"], data["ai_trusted"], data["ai_change"]) == (5, 2, "Shorter.")
    # AI feedback can arrive after the form opened: a form that didn't show these questions may leave them out.
    body = {k: v for k, v in answers().items() if k not in ("ai_helped", "ai_trusted", "ai_change")}
    assert c.post("/api/survey", json={"answers": body}).status_code == 200


def test_feedback_from_notes_or_the_teacher_is_not_ai_feedback(teacher, session, join):
    c = join()
    meet(teacher, session, c)
    pid = pid_of(c)
    with db.transaction() as conn:
        result = json.dumps({"feedback": {"verdict": "partly", "feedback": "Close.", "source": "notes"}})
        conn.execute("INSERT INTO submissions (participant_id, position, kind, answer, result, created_at) VALUES (?, 1, 'answer', 'x', ?, ?)", (pid, result, db.now()))
        conn.execute("INSERT INTO messages (participant_id, position, kind, text, source, created_at) VALUES (?, 1, 'feedback', 'Hi', 'teacher', ?)", (pid, db.now()))
        conn.execute("INSERT INTO hints_given (participant_id, position, text, source, created_at) VALUES (?, 1, 'Hi', 'teacher', ?)", (pid, db.now()))
    assert c.get("/api/survey").json()["asks"]["ai_feedback"] is False


def test_submit_stores_and_a_second_submit_overwrites(teacher, session, join):
    c = join()
    meet(teacher, session, c)
    assert c.post("/api/survey", json={"answers": answers(followed_live=2)}).status_code == 200
    assert c.get("/api/survey").json()["submitted"] is True
    assert c.post("/api/survey", json={"answers": answers(followed_live=5, switch="no")}).status_code == 200
    with db.transaction() as conn:
        rows = conn.execute("SELECT data FROM survey_responses").fetchall()
    assert len(rows) == 1
    data = db.loads(rows[0]["data"])
    assert data["followed_live"] == 5 and data["switch"] == "no"


def bad_bodies():
    full = answers()
    yield "switch", answers(switch="maybe")
    yield "switch missing", {k: v for k, v in full.items() if k != "switch"}
    for value in (0, 6, True, "3", None):
        yield f"followed_live {value!r}", answers(followed_live=value)
    for value in (0, 6, False, "4"):
        yield f"explain_useful {value!r}", answers(explain_useful=value)
    yield "followed_live missing", {k: v for k, v in full.items() if k != "followed_live"}
    yield "explain_useful missing", {k: v for k, v in full.items() if k != "explain_useful"}
    # Asked (the student met exercises with a reason to give): a rating is needed.
    for key in ("exercises_liked", "explain_made_think"):
        for value in (None, 0, 6, True, "4"):
            yield f"{key} {value!r}", answers(**{key: value})
        yield f"{key} missing", {k: v for k, v in full.items() if k != key}
    yield "comment too long", answers(comment="x" * 1001)
    yield "comment not text", answers(comment=7)
    yield "prefer unknown", answers(prefer="both")
    yield "prefer missing", {k: v for k, v in full.items() if k != "prefer"}
    yield "not an object", "nope"


@pytest.mark.parametrize("label,body", list(bad_bodies()), ids=[l for l, _ in bad_bodies()])
def test_invalid_answers_are_422_and_not_stored(teacher, session, join, label, body):
    c = join()
    meet(teacher, session, c)
    assert c.post("/api/survey", json={"answers": body}).status_code == 422
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM survey_responses").fetchone()[0] == 0


def test_comment_is_optional_and_a_flagged_comment_is_stored_empty(teacher, session, join):
    a, b = join(), join()
    meet(teacher, session, a, b)
    body = answers()
    del body["comment"]
    assert a.post("/api/survey", json={"answers": body}).status_code == 200
    assert b.post("/api/survey", json={"answers": answers(comment="this is fucking useless")}).status_code == 200
    with db.transaction() as conn:
        comments = [db.loads(r["data"]).get("comment", "") for r in conn.execute("SELECT data FROM survey_responses")]
    assert comments == ["", ""]


def test_session_view_and_state_report_who_submitted(teacher, session, join):
    a, b = join(), join()
    meet(teacher, session, a, b)
    assert a.get("/api/state").json()["survey_done"] is False
    a.post("/api/survey", json={"answers": answers()})
    assert a.get("/api/state").json()["survey_done"] is True
    assert b.get("/api/state").json()["survey_done"] is False
    view = teacher.get("/api/teacher/sessions/current").json()
    assert view["survey"] == {"submitted": 1, "joined": 2}
    proj = teacher.get("/api/projector").json()
    assert proj["survey"] == {"submitted": 1, "joined": 2}
    assert proj["tasks"] == {"done_all": 0, "joined": 2}


def test_results_keep_the_answers_of_students_who_stopped_sharing(teacher, session, join):
    a, b, c = join(), join(), join()
    meet(teacher, session, a, b, c)
    c.put("/api/me/sharing", json={"sharing": False})
    a.post("/api/survey", json={"answers": answers(switch="yes", comment="Nice")})
    b.post("/api/survey", json={"answers": answers(switch="dont_mind", comment="")})
    c.post("/api/survey", json={"answers": answers(switch="no", comment="Kept")})
    s = teacher.get(f"/api/teacher/sessions/{session['id']}/summary").json()["survey"]
    assert s["answered"] == 3
    assert s["conditions"] == [] and s["preferred"] == {}  # nobody rated the tasks
    assert s["switch"] == {"yes": 1, "no": 1, "dont_mind": 1}
    assert s["comments"] == ["Nice", "Kept"]


def test_results_still_sum_the_ratings_of_older_responses(teacher, session, join):
    """Responses from before the survey dropped the task questions rated each condition met."""
    a, b = join(), join()
    meet(teacher, session, a, b)
    old = [
        ({"choice:plain": {"helpful": 4, "liked": 2}, "open:ai": {"helpful": 5, "liked": 5}}, {"choice": "plain"}),
        ({"choice:plain": {"helpful": 2, "liked": 2}}, {"choice": "explain_ai"}),
    ]
    with db.transaction() as conn:
        for client, (conditions, preferred) in zip((a, b), old):
            data = {"conditions": conditions, "preferred": preferred, "switch": "yes", "followed_live": 3, "explain_useful": None, "comment": ""}
            conn.execute("INSERT INTO survey_responses (participant_id, data, created_at) VALUES (?, ?, ?)", (pid_of(client), json.dumps(data), db.now()))
    s = teacher.get(f"/api/teacher/sessions/{session['id']}/summary").json()["survey"]
    assert s["conditions"] == [
        {"type": "choice", "condition": "plain", "label": "Just pick an answer", "n": 2, "helpful": 3.0, "liked": 2.0},
        {"type": "open", "condition": "ai", "label": "Answer and get AI feedback", "n": 1, "helpful": 5.0, "liked": 5.0},
    ]
    assert s["preferred"] == {"choice": {"plain": 1, "explain": 0, "explain_ai": 1}}


def test_the_lecture_questions_in_the_summary_and_export(teacher, session, join):
    a, b, c = join(), join(), join()
    meet(teacher, session, a, b, c)
    a.post("/api/survey", json={"answers": answers(followed_live=5, explain_useful=4, exercises_liked=5, explain_made_think=1, prefer="just_pick")})
    b.post("/api/survey", json={"answers": answers(followed_live=2, explain_useful=None, exercises_liked=4, explain_made_think=2)})  # didn't use explain
    c.post("/api/survey", json={"answers": answers(followed_live=3, explain_useful=1, exercises_liked=3, explain_made_think=4, prefer="no_preference")})
    s = teacher.get(f"/api/teacher/sessions/{session['id']}/summary").json()["survey"]
    assert s["lecture"] == {
        "followed_live": {"n": 3, "mean": 3.33},
        "explain_useful": {"n": 2, "mean": 2.5, "unused": 1},
        "exercises_liked": {"n": 3, "mean": 4.0},
        "explain_made_think": {"n": 3, "mean": 2.33},
        "ai_helped": {"n": 0, "mean": None},  # nobody got AI feedback
        "ai_trusted": {"n": 0, "mean": None},
    }
    assert s["prefer"] == {"just_pick": 1, "explain_ai": 1, "no_preference": 1}
    assert s["ai_changes"] == []
    csv_text = teacher.get(f"/api/teacher/sessions/{session['id']}/export.csv").text
    rows = list(csv.DictReader(io.StringIO(csv_text)))
    columns = ("survey_followed_live", "survey_explain_useful", "survey_exercises_liked", "survey_explain_made_think", "survey_ai_helped", "survey_ai_trusted", "survey_prefer")
    assert sorted({tuple(r[k] for k in columns) for r in rows}) == [
        ("2", "", "4", "2", "", "", "explain_ai"), ("3", "1", "3", "4", "", "", "no_preference"), ("5", "4", "5", "1", "", "", "just_pick"),
    ]


def test_lecture_questions_without_responses_are_empty(teacher, session, join):
    join()
    s = teacher.get(f"/api/teacher/sessions/{session['id']}/summary").json()["survey"]
    assert s["lecture"] == {
        "followed_live": {"n": 0, "mean": None}, "explain_useful": {"n": 0, "mean": None, "unused": 0},
        "exercises_liked": {"n": 0, "mean": None}, "explain_made_think": {"n": 0, "mean": None},
        "ai_helped": {"n": 0, "mean": None}, "ai_trusted": {"n": 0, "mean": None},
    }
    assert s["prefer"] == {"just_pick": 0, "explain_ai": 0, "no_preference": 0} and s["ai_changes"] == []
