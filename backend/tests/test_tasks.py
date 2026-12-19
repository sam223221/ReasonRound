import json
import os

import pytest

from backend import ai, db, lessons

NEEDS_CSHARP = pytest.mark.skipif(os.environ.get("RUN_CODE_TESTS") != "1", reason="needs C#")


def at(client, condition, type=None):
    """The task under this condition. `teacher_ai` is both an open and a code condition, so say which."""
    s = client.get("/api/state").json()
    for item in s["tasks"]["items"]:
        v = client.get(f"/api/tasks/{item['position']}").json()
        if v["condition"] == condition and type in (None, v["type"]):
            return v
    raise AssertionError(condition)


def participant_id(client):
    name = client.get("/api/me").json()["name"]
    with db.transaction() as conn:
        return conn.execute("SELECT id FROM participants WHERE name = ?", (name,)).fetchone()["id"]


def add_message(pid, position, text="Good thinking.", kind="feedback", source="ai_approved"):
    with db.transaction() as conn:
        cur = conn.execute(
            "INSERT INTO messages (participant_id, position, kind, text, source, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (pid, position, kind, text, source, db.now()),
        )
        return cur.lastrowid


@pytest.fixture()
def student(teacher, session, join):
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
    return join()


def test_tasks_closed_outside_the_block(session, join):
    s = join()
    assert s.get("/api/tasks/0").status_code == 409
    assert s.get("/api/tasks/0").json()["detail"] == "The exercises aren't open."
    assert s.post("/api/tasks/0/check", json={"answer": "x"}).status_code == 409


def test_unknown_position_is_404(student):
    assert student.get("/api/tasks/10").status_code == 404
    assert student.get("/api/tasks/-1").status_code == 404
    assert student.post("/api/tasks/10/answer", json={"text": "hi there"}).status_code == 404


def test_choice_conditions(student):
    plain = at(student, "plain")
    assert not plain["allows"]["reason"] and plain["options"]
    wrong = next(o for o in plain["options"])
    r = student.post(f"/api/tasks/{plain['position']}/check", json={"answer": wrong}).json()
    assert "correct" in r and student.get(f"/api/tasks/{plain['position']}").json()["state"]["done"]

    ex = at(student, "explain_ai")
    assert ex["allows"]["reason_required"]
    assert student.post(f"/api/tasks/{ex['position']}/check", json={"answer": ex["options"][0]}).status_code == 422
    r = student.post(f"/api/tasks/{ex['position']}/check", json={"answer": ex["options"][0], "reason": "because the reference points at the same object"}).json()
    assert r["feedback"] is None or r["feedback"]["feedback"]


def test_choice_validation_and_last_answer_counts(student):
    plain = at(student, "plain")
    pos = plain["position"]
    r = student.post(f"/api/tasks/{pos}/check", json={"answer": "not an option"})
    assert r.status_code == 422 and r.json()["detail"] == "Pick one of the options."
    q = next(q for q in lessons.BUILTIN["tasks"]["choice"] if q["title"] == plain["title"])
    wrong = next(o for o in q["options"] if o != q["answer"])
    first = student.post(f"/api/tasks/{pos}/check", json={"answer": wrong}).json()
    assert first == {"correct": False}  # nothing about the explanation until it's right
    second = student.post(f"/api/tasks/{pos}/check", json={"answer": q["answer"]}).json()
    assert second["correct"] is True and second["explanation"] == q["explanation"]
    state = student.get(f"/api/tasks/{pos}").json()["state"]
    assert state["done"] and state["answer"] == q["answer"] and state["correct"] is True

    explain = at(student, "explain")
    r = student.post(f"/api/tasks/{explain['position']}/check", json={"answer": explain["options"][0], "reason": "  "})
    assert r.status_code == 422 and r.json()["detail"] == "Say why in one line."
    r = student.post(f"/api/tasks/{explain['position']}/check", json={"answer": explain["options"][0], "reason": "x" * 400})
    assert r.status_code == 422
    ok = student.post(f"/api/tasks/{explain['position']}/check", json={"answer": explain["options"][0], "reason": "I think so"}).json()
    assert "feedback" not in ok
    assert student.get(f"/api/tasks/{explain['position']}").json()["state"]["reason"] == "I think so"


def test_open_conditions(student):
    ai_task = at(student, "ai")
    r = student.post(f"/api/tasks/{ai_task['position']}/answer", json={"text": "An interface is a contract the class promises to fulfil."}).json()
    assert r["feedback"]["feedback"] and r["waiting"] is False
    t = at(student, "teacher_ai", "open")
    r = student.post(f"/api/tasks/{t['position']}/answer", json={"text": "It lets code use any shape the same way."}).json()
    assert r["waiting"] is True and student.get(f"/api/tasks/{t['position']}").json()["state"]["waiting"]
    only = at(student, "teacher_only")
    assert student.post(f"/api/tasks/{only['position']}/answer", json={"text": "It hides the details."}).json() == {"waiting": False}


def test_open_validation(student):
    t = at(student, "teacher_only")
    url = f"/api/tasks/{t['position']}/answer"
    assert student.post(url, json={"text": "   "}).status_code == 422
    assert student.post(url, json={"text": "a" * 601}).status_code == 422
    assert student.post(url, json={"text": "a" * 600}).status_code == 200


def test_open_feedback_is_kept_on_reload(student):
    t = at(student, "ai")
    sent = student.post(f"/api/tasks/{t['position']}/answer", json={"text": "Each shape runs its own Area."}).json()
    assert student.get(f"/api/tasks/{t['position']}").json()["state"]["feedback"] == sent["feedback"]


def test_wrong_kind_of_action_is_forbidden(student):
    o = at(student, "teacher_only")
    c = at(student, "plain")
    k = at(student, "no_help")
    assert student.post(f"/api/tasks/{o['position']}/check", json={"answer": "x"}).status_code == 403
    assert student.post(f"/api/tasks/{c['position']}/answer", json={"text": "hello there"}).status_code == 403
    assert student.post(f"/api/tasks/{o['position']}/run", json={"line": "return 1;"}).status_code == 403
    r = student.post(f"/api/tasks/{c['position']}/hint", json={})
    assert r.status_code == 403 and r.json()["detail"] == "Not available for this task."
    assert student.post(f"/api/tasks/{k['position']}/answer", json={"text": "hello there"}).status_code == 403


def test_code_conditions_gate_help(student):
    no_help = at(student, "no_help")
    assert no_help["gap"]["indent"] and not no_help["allows"]["explain"]
    assert no_help["code"] is None and no_help["tests"]
    assert student.post(f"/api/tasks/{no_help['position']}/hint", json={}).status_code == 403
    assert student.post(f"/api/tasks/{no_help['position']}/help", json={"message": "stuck"}).status_code == 403
    hints = at(student, "ai_hints")
    r = student.post(f"/api/tasks/{hints['position']}/hint", json={"line": ""}).json()
    assert r["hints"][0]["source"] == "teacher"  # offline
    ask = at(student, "ask_teacher")
    assert student.post(f"/api/tasks/{ask['position']}/help", json={"message": "I don't get the interface"}).json()["help"]["status"] == "open"


def test_allows_per_condition(student):
    flags = {c: at(student, c)["allows"] for c in ("plain", "explain", "explain_ai", "teacher_only", "no_help", "ai_hints", "ask_teacher")}
    assert flags["plain"] == {"reason": False, "reason_required": False, "hints": False, "help": False, "explain": True}
    assert flags["explain"]["reason"] and flags["explain"]["reason_required"]
    assert flags["explain_ai"]["reason_required"]
    assert flags["teacher_only"]["explain"] and not flags["teacher_only"]["reason"]
    assert flags["no_help"] == {"reason": False, "reason_required": False, "hints": False, "help": False, "explain": False}
    assert flags["ai_hints"]["hints"] and not flags["ai_hints"]["help"] and flags["ai_hints"]["explain"]
    assert flags["ask_teacher"]["help"] and not flags["ask_teacher"]["hints"]


def test_gap_line_number(student):
    v = at(student, "no_help")
    q = next(q for q in lessons.BUILTIN["tasks"]["code"] if q["title"] == v["title"])
    assert q["code"].split("\n")[v["gap"]["line"] - 1].strip() == lessons.GAP_MARK
    before, indent, after = lessons.split_gap(q["code"])
    assert (v["gap"]["before"], v["gap"]["indent"], v["gap"]["after"]) == (before, indent, after)


def test_hints_stop_at_the_teachers_list_offline(student):
    v = at(student, "ai_hints")
    q = next(q for q in lessons.BUILTIN["tasks"]["code"] if q["title"] == v["title"])
    assert v["state"]["hint_count"] == len(q["hints"])
    url = f"/api/tasks/{v['position']}/hint"
    for _ in range(len(q["hints"]) + 2):
        r = student.post(url, json={"line": "return 1;"}).json()
    assert [h["text"] for h in r["hints"]] == q["hints"] and r["hint_count"] == len(q["hints"])
    assert student.get(f"/api/tasks/{v['position']}").json()["state"]["hints"] == r["hints"]


def test_one_open_help_request_per_task(student):
    v = at(student, "ask_teacher")
    url = f"/api/tasks/{v['position']}/help"
    student.post(url, json={"message": "first", "line": "return 1;"})
    again = student.post(url, json={"message": "second"}).json()
    assert again["help"]["status"] == "open"
    with db.transaction() as conn:
        rows = conn.execute("SELECT message, code FROM help_requests").fetchall()
    assert [(r["message"], r["code"]) for r in rows] == [("first", "return 1;")]
    assert student.get(f"/api/tasks/{v['position']}").json()["state"]["help"] == {"status": "open"}
    assert student.post(url, json={"message": ""}).status_code == 200  # empty is allowed


def test_empty_help_message_is_allowed(student):
    v = at(student, "ask_teacher")
    assert student.post(f"/api/tasks/{v['position']}/help", json={}).json()["help"]["status"] == "open"


def test_off_topic_text_is_hidden(student):
    t = at(student, "teacher_only")
    r = student.post(f"/api/tasks/{t['position']}/answer", json={"text": "fuck this"})
    assert r.status_code == 422 and r.json()["detail"]["flagged"] is True
    assert r.json()["detail"]["message"] == "That doesn't look related to the task. Try again."
    assert not student.get(f"/api/tasks/{t['position']}").json()["state"]["done"]
    with db.transaction() as conn:
        row = conn.execute("SELECT kind, answer, flagged FROM submissions").fetchone()
    assert (row["kind"], row["answer"], row["flagged"]) == ("answer", "fuck this", 1)
    # The student can write something else, and the hidden text never shows as their answer.
    assert student.get(f"/api/tasks/{t['position']}").json()["state"]["answer"] is None


def test_off_topic_reason_and_help_are_hidden(student):
    ex = at(student, "explain")
    r = student.post(f"/api/tasks/{ex['position']}/check", json={"answer": ex["options"][0], "reason": "this is shit"})
    assert r.status_code == 422 and r.json()["detail"]["flagged"] is True
    assert not student.get(f"/api/tasks/{ex['position']}").json()["state"]["done"]
    ask = at(student, "ask_teacher")
    r = student.post(f"/api/tasks/{ask['position']}/help", json={"message": "you are a bitch"})
    assert r.status_code == 422 and r.json()["detail"]["flagged"] is True
    assert student.get(f"/api/tasks/{ask['position']}").json()["state"]["help"] is None
    with db.transaction() as conn:
        assert conn.execute("SELECT COUNT(*) FROM help_requests").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM submissions WHERE flagged = 1").fetchone()[0] == 2


def test_ai_junk_falls_back(student, monkeypatch):
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "complete", lambda *a, **k: "not json at all")
    t = at(student, "ai")
    r = student.post(f"/api/tasks/{t['position']}/answer", json={"text": "A class implements the interface members."})
    assert r.status_code == 200 and r.json()["feedback"]["source"] == "notes"
    ex = at(student, "explain_ai")
    r = student.post(f"/api/tasks/{ex['position']}/check", json={"answer": ex["options"][0], "reason": "the variable holds one object"})
    assert r.status_code == 200


def test_reload_keeps_progress(student):
    t = at(student, "teacher_only")
    student.post(f"/api/tasks/{t['position']}/answer", json={"text": "It hides the details behind a contract."})
    again = student.get(f"/api/tasks/{t['position']}").json()
    assert again["state"]["done"] and again["state"]["answer"].startswith("It hides")


def test_viewing_a_task_records_the_start_and_the_place(student):
    pid = participant_id(student)
    student.get("/api/tasks/3")
    with db.transaction() as conn:
        started = conn.execute("SELECT started_at FROM progress WHERE participant_id = ? AND position = 3", (pid,)).fetchone()["started_at"]
        assert started is not None
        assert conn.execute("SELECT position FROM participants WHERE id = ?", (pid,)).fetchone()["position"] == 3
    student.get("/api/tasks/5")
    student.get("/api/tasks/3")
    with db.transaction() as conn:
        assert conn.execute("SELECT started_at FROM progress WHERE participant_id = ? AND position = 3", (pid,)).fetchone()["started_at"] == started


def test_state_lists_tasks_and_unread_messages(student):
    s = student.get("/api/state").json()
    assert s["tasks"]["total"] == 10 and s["tasks"]["done"] == 0 and s["tasks"]["current"] == 0
    assert [i["position"] for i in s["tasks"]["items"]] == list(range(10))
    assert s["unread"] == []
    t = at(student, "teacher_only")
    student.post(f"/api/tasks/{t['position']}/answer", json={"text": "It hides the details."})
    s = student.get("/api/state").json()
    assert s["tasks"]["done"] == 1 and s["tasks"]["current"] == t["position"]
    assert next(i for i in s["tasks"]["items"] if i["position"] == t["position"])["done"]


def test_messages_reach_their_task_and_can_be_read(student):
    pid = participant_id(student)
    t = at(student, "teacher_ai", "open")
    student.post(f"/api/tasks/{t['position']}/answer", json={"text": "It lets code use any shape the same way."})
    assert student.get(f"/api/tasks/{t['position']}").json()["state"]["waiting"]
    other = (t["position"] + 1) % 10
    mid = add_message(pid, t["position"], "You named the key idea.")
    add_message(pid, other, "Something else.", kind="help_reply", source="teacher")
    view = student.get(f"/api/tasks/{t['position']}").json()
    assert [m["text"] for m in view["messages"]] == ["You named the key idea."]
    assert view["messages"][0]["read"] is False and view["messages"][0]["kind"] == "feedback"
    assert view["state"]["waiting"] is False
    assert view["state"]["feedback"] == {"feedback": "You named the key idea.", "source": "ai_approved"}
    unread = student.get("/api/state").json()["unread"]
    assert sorted(m["text"] for m in unread) == ["Something else.", "You named the key idea."]
    assert student.post("/api/messages/read", json={"ids": [mid]}).json() == {"ok": True}
    assert [m["text"] for m in student.get("/api/state").json()["unread"]] == ["Something else."]
    assert student.get(f"/api/tasks/{t['position']}").json()["messages"][0]["read"] is True


def test_cannot_read_someone_elses_messages(student, join):
    other = join()
    mid = add_message(participant_id(other), 0)
    student.post("/api/messages/read", json={"ids": [mid]})
    assert len(other.get("/api/state").json()["unread"]) == 1


def test_late_joiner_gets_tasks_straight_away(student, join):
    late = join()
    assert late.get("/api/state").json()["tasks"]["total"] == 10
    assert late.get("/api/tasks/0").status_code == 200


# ---- running real C# ---------------------------------------------------------


def solution_for(view):
    return next(q for q in lessons.BUILTIN["tasks"]["code"] if q["title"] == view["title"])["solution"]


@NEEDS_CSHARP
def test_run_passes_and_marks_done(student):
    v = at(student, "no_help")
    url = f"/api/tasks/{v['position']}"
    bad = student.post(f"{url}/run", json={"line": "return;"}).json()
    assert bad["status"] != "passed"
    state = student.get(url).json()["state"]
    assert not state["done"] and state["draft"] == "return;" and state["last_run"]["status"] == bad["status"]
    good = student.post(f"{url}/run", json={"line": solution_for(v)}).json()
    assert good["status"] == "passed" and all(t["passed"] for t in good["tests"])
    state = student.get(url).json()["state"]
    assert state["done"] and state["correct"] is True and state["draft"] == solution_for(v)


@NEEDS_CSHARP
def test_submit_marks_done_without_waiting_in_other_conditions(student):
    v = at(student, "ask_teacher")
    url = f"/api/tasks/{v['position']}"
    student.post(f"{url}/run", json={"line": "return;"})
    r = student.post(f"{url}/submit", json={"line": "return;"}).json()
    assert r["waiting"] is False and r["result"]["status"] != "passed"
    assert student.get(url).json()["state"]["done"]


@NEEDS_CSHARP
def test_code_submit_for_teacher_feedback(student):
    v = at(student, "teacher_ai", "code")
    url = f"/api/tasks/{v['position']}"
    student.post(f"{url}/run", json={"line": solution_for(v)})
    r = student.post(f"{url}/submit", json={"line": solution_for(v)}).json()
    assert r["waiting"] is True and r["result"]["status"] == "passed"
    assert student.get(url).json()["state"]["waiting"]


def test_code_line_limits(student):
    v = at(student, "no_help")
    url = f"/api/tasks/{v['position']}"
    assert student.post(f"{url}/run", json={"line": "x" * 501}).status_code == 422
    assert student.post(f"{url}/run", json={"line": "a;\n" * 6}).status_code == 422
    assert student.post(f"{url}/run", json={"line": "   "}).status_code == 422
    assert student.post(f"{url}/submit", json={"line": "x" * 501}).status_code == 422


def test_runner_down_is_a_503(student, monkeypatch):
    from backend import runner

    def down(*a, **k):
        raise runner.RunnerUnavailable("C# isn't available on the server.")

    monkeypatch.setattr(runner, "run", down)
    v = at(student, "no_help")
    r = student.post(f"/api/tasks/{v['position']}/run", json={"line": "return 1;"})
    assert r.status_code == 503 and "C#" in r.json()["detail"]


# ---- submit stores a run result for the line ------------------------------------------


def passing(exercise):
    return {"status": "passed", "tests": [{"name": t[0], "passed": True, "message": None} for t in exercise["tests"]], "compile_error": None, "output": ""}


def test_submit_reuses_the_last_run_of_the_same_line(student, monkeypatch):
    from backend import runner

    calls = []
    monkeypatch.setattr(runner, "run", lambda ex, code: calls.append(code) or passing(ex))
    v = at(student, "ask_teacher")
    url = f"/api/tasks/{v['position']}"
    student.post(f"{url}/run", json={"line": "return 1;"})
    r = student.post(f"{url}/submit", json={"line": "return 1;"}).json()
    assert len(calls) == 1 and r["result"]["status"] == "passed"
    with db.transaction() as conn:
        row = conn.execute("SELECT answer, correct, result FROM submissions WHERE kind = 'submit'").fetchone()
    assert (row["answer"], row["correct"]) == ("return 1;", 1) and json.loads(row["result"])["status"] == "passed"


def test_submit_runs_a_line_that_was_not_run(student, monkeypatch):
    from backend import runner

    calls = []
    monkeypatch.setattr(runner, "run", lambda ex, code: calls.append(code) or passing(ex))
    v = at(student, "ask_teacher")
    url = f"/api/tasks/{v['position']}"
    student.post(f"{url}/run", json={"line": "return 1;"})
    r = student.post(f"{url}/submit", json={"line": "return 2;"}).json()
    assert len(calls) == 2 and "return 2;" in calls[1] and r["result"]["status"] == "passed"
    # Submitting without ever running also runs it once.
    other = at(student, "no_help")
    student.post(f"/api/tasks/{other['position']}/submit", json={"line": "return 3;"})
    assert len(calls) == 3
    with db.transaction() as conn:
        # The submit's run isn't a student attempt: only the explicit run is stored as one.
        assert conn.execute("SELECT COUNT(*) FROM submissions WHERE kind = 'run'").fetchone()[0] == 1


def test_submit_without_a_runner_stores_no_result_and_still_succeeds(student, monkeypatch):
    from backend import runner

    def down(*a, **k):
        raise runner.RunnerUnavailable("C# isn't available on the server.")

    monkeypatch.setattr(runner, "run", down)
    v = at(student, "teacher_ai", "code")
    url = f"/api/tasks/{v['position']}"
    r = student.post(f"{url}/submit", json={"line": "return 1;"})
    assert r.status_code == 200 and r.json() == {"waiting": True, "result": None}
    with db.transaction() as conn:
        row = conn.execute("SELECT correct, result FROM submissions WHERE kind = 'submit'").fetchone()
    assert (row["correct"], row["result"]) == (None, None)
    assert student.get(url).json()["state"]["done"]


@NEEDS_CSHARP
def test_submit_runs_real_csharp_for_an_unrun_line(student):
    v = at(student, "teacher_ai", "code")
    r = student.post(f"/api/tasks/{v['position']}/submit", json={"line": solution_for(v)}).json()
    assert r["result"]["status"] == "passed"


def test_a_handed_in_code_task_is_submitted_not_passed(student, monkeypatch):
    from backend import runner

    failing = {"status": "failed", "tests": [{"name": "t", "passed": False, "message": None}], "compile_error": None, "output": ""}
    passing = {**failing, "status": "passed", "tests": [{"name": "t", "passed": True, "message": None}]}
    monkeypatch.setattr(runner, "run", lambda exercise, code: failing)
    t = at(student, "teacher_ai", "code")
    student.post(f"/api/tasks/{t['position']}/submit", json={"line": "return 0;"})
    item = next(i for i in student.get("/api/state").json()["tasks"]["items"] if i["position"] == t["position"])
    assert (item["done"], item["status"]) == (True, "submitted")
    assert student.get(f"/api/tasks/{t['position']}").json()["state"]["passed"] is False
    monkeypatch.setattr(runner, "run", lambda exercise, code: passing)
    student.post(f"/api/tasks/{t['position']}/run", json={"line": "return 1;"})
    item = next(i for i in student.get("/api/state").json()["tasks"]["items"] if i["position"] == t["position"])
    assert item["status"] == "passed" and student.get(f"/api/tasks/{t['position']}").json()["state"]["passed"] is True
    # A choice is "correct" while its last answer is right, else "done".
    from backend import lessons

    choice = at(student, "plain")
    right = next(q["answer"] for q in lessons.BUILTIN["tasks"]["choice"] if q["title"] == choice["title"])
    wrong = next(o for o in choice["options"] if o != right)
    status = lambda: next(i["status"] for i in student.get("/api/state").json()["tasks"]["items"] if i["position"] == choice["position"])
    student.post(f"/api/tasks/{choice['position']}/check", json={"answer": wrong})
    assert status() == "done"
    student.post(f"/api/tasks/{choice['position']}/check", json={"answer": right})
    statuses = {i["position"]: i["status"] for i in student.get("/api/state").json()["tasks"]["items"]}
    assert statuses[choice["position"]] == "correct" and list(statuses.values()).count(None) == 8


def test_a_new_attempt_hands_the_last_comment_to_the_feedback(student, monkeypatch):
    from backend import feedback, reasoning

    seen = []
    monkeypatch.setattr(reasoning, "feedback", lambda ex, pick, reason, previous=None: seen.append(previous) or {"verdict": "partly", "feedback": f"on {reason}", "source": "ai"})
    monkeypatch.setattr(feedback, "open_feedback", lambda q, text, previous=None: seen.append(previous) or {"verdict": "partly", "feedback": f"on {text}", "source": "ai"})

    ex = at(student, "explain_ai")
    url = f"/api/tasks/{ex['position']}/check"
    student.post(url, json={"answer": ex["options"][0], "reason": "first try"})
    student.post(url, json={"answer": ex["options"][1], "reason": "second try"})
    assert seen == [None, {"pick": ex["options"][0], "reason": "first try", "feedback": "on first try"}]

    seen.clear()
    t = at(student, "ai")
    url = f"/api/tasks/{t['position']}/answer"
    student.post(url, json={"text": "first answer here"})
    student.post(url, json={"text": "second answer here"})
    assert seen == [None, {"answer": "first answer here", "feedback": "on first answer here"}]
