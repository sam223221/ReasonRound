import copy
import os
import re

import pytest

from backend import lessons, runner

CODE = "class A\n{\n    public int X()\n    {\n        // ___\n    }\n}\n"
NEEDS_CSHARP = pytest.mark.skipif(os.environ.get("RUN_CODE_TESTS") != "1", reason="needs C#")


def fresh():
    return copy.deepcopy(lessons.BUILTIN)


def test_split_and_fill_gap():
    before, indent, after = lessons.split_gap(CODE)
    assert before.endswith("{\n") and indent == "        " and after.startswith("\n    }")
    assert lessons.fill_gap(CODE, "return 1;") == CODE.replace("// ___", "return 1;")
    assert "        a();\n        b();" in lessons.fill_gap(CODE, "a();\nb();")


def test_gap_on_the_last_line_without_a_newline():
    before, indent, after = lessons.split_gap("class A { }\n  // ___")
    assert before == "class A { }\n" and indent == "  " and after == ""
    assert lessons.fill_gap("// ___", "x();") == "x();"


def test_builtin_is_valid():
    assert lessons.problems(lessons.BUILTIN) == {}


def test_problems_name_the_field():
    bad = fresh()
    bad["tasks"]["code"][2]["code"] = bad["tasks"]["code"][2]["code"].replace("// ___", "")
    bad["tasks"]["choice"][1]["mode"] = "ai_hints"  # a code mode on a choice question
    p = lessons.problems(bad)
    assert "tasks.code.2.code" in p and "tasks.choice.1.mode" in p


def test_problems_cover_each_field():
    bad = fresh()
    bad["title"] = " "
    bad["coding"]["code"] = ""
    bad["tasks"]["choice"][0]["options"] = ["Moo", "Moo"]
    bad["tasks"]["choice"][1]["answer"] = "Not an option"
    bad["tasks"]["choice"][2]["prompt"] = ""
    bad["tasks"]["open"][0]["model_answer"] = ""
    bad["tasks"]["open"][1]["prompt"] = ""
    code = bad["tasks"]["code"]
    code[0]["code"] += "    // ___\n"
    code[1]["solution"] = "a;\nb;\nc;\nd;\ne;\nf;"
    code[2]["tests"] = []
    code[3]["tests"] = [["Same", "return 1;", "1"], ["Same", "return 2;", "2"]]
    p = lessons.problems(bad)
    assert set(p) == {
        "title", "coding.code", "tasks.choice.0.options", "tasks.choice.1.answer", "tasks.choice.2.prompt",
        "tasks.open.0.model_answer", "tasks.open.1.prompt", "tasks.code.0.code", "tasks.code.1.solution",
        "tasks.code.2.tests", "tasks.code.3.tests",
    }
    assert all(p.values())


def test_problems_cope_with_missing_and_wrong_shapes():
    assert "title" in lessons.problems({})
    p = lessons.problems({"title": "T", "coding": {"code": "x"}, "tasks": {"code": [{"tests": [["only a name"]]}], "open": "oops"}})
    assert "tasks.open" in p and "tasks.code.0.tests" in p
    assert lessons.problems({"title": "T", "coding": {"code": "x"}, "tasks": {"code": None}}) == {}


def test_a_type_can_have_any_number_of_questions_up_to_the_limit():
    skipped = fresh()
    skipped["tasks"]["open"] = []
    assert lessons.problems(skipped) == {}
    one = fresh()
    one["tasks"]["open"] = one["tasks"]["open"][:1]
    assert lessons.problems(one) == {}
    many = fresh()
    many["tasks"]["choice"] = [dict(many["tasks"]["choice"][0]) for _ in range(lessons.MAX_QUESTIONS + 1)]
    assert "tasks.choice" in lessons.problems(many)


def test_every_question_gets_a_mode():
    # The built-in lesson predates modes: its questions keep the conditions they had, one each, in order.
    b = lessons.normalize(lessons.BUILTIN)
    for t, modes in lessons.CONDITIONS.items():
        assert [q["mode"] for q in b["tasks"][t]] == modes
    # Any other lesson without modes gets the AI mode; a mode that is set stays.
    l = fresh()
    l["tasks"]["choice"] = l["tasks"]["choice"][:2]
    l["tasks"]["code"][0]["mode"] = "no_help"
    n = lessons.normalize(l)
    assert [q["mode"] for q in n["tasks"]["choice"]] == ["explain_ai", "explain_ai"]
    assert [q["mode"] for q in n["tasks"]["code"]] == ["no_help", "ai_hints", "ai_hints", "ai_hints"]
    assert "mode" not in l["tasks"]["choice"][0]  # a copy: the lesson itself is untouched


def test_code_exercise_is_what_runner_and_hints_accept():
    q = lessons.BUILTIN["tasks"]["code"][0]
    ex = lessons.code_exercise(q, "task:1")
    assert ex["id"] == "task:1" and ex["kind"] == "code" and ex["hints"] == q["hints"]
    assert ex["solution"] == lessons.fill_gap(q["code"], q["solution"])
    assert lessons.GAP_MARK not in ex["solution"] and lessons.GAP_MARK not in ex["starter"]
    assert q["solution"] not in ex["starter"]
    assert ex["tests"] == q["tests"]


def test_hints_do_not_contain_the_solution_line():
    squash = lambda s: re.sub(r"\s+", " ", s.strip().lower())
    for i, q in enumerate(lessons.BUILTIN["tasks"]["code"]):
        for hint in q["hints"]:
            for line in q["solution"].splitlines():
                assert squash(line) not in squash(hint), (i, hint)


def test_builtin_open_question_one_stands_alone():
    first = lessons.BUILTIN["tasks"]["open"][0]
    assert first["code"].strip() and "live coding" not in first["prompt"]


def test_lessons_hand_out_copies(teacher):
    from backend import db

    with db.transaction() as conn:
        got = lessons.get(conn, "builtin-interfaces")
        got["title"] = "Changed"
        got["tasks"]["choice"].clear()
        listed = lessons.all_lessons(conn)
        listed[0]["tasks"]["code"].clear()
    assert lessons.BUILTIN["title"] != "Changed" and len(lessons.BUILTIN["tasks"]["choice"]) == 3
    assert len(lessons.BUILTIN["tasks"]["code"]) == 4


def test_builtin_cannot_be_changed(teacher):
    r = teacher.put("/api/teacher/lessons/builtin-interfaces", json=lessons.BUILTIN)
    assert r.status_code == 403 and r.json()["detail"] == "The built-in lesson can't be changed. Duplicate it instead."
    assert teacher.delete("/api/teacher/lessons/builtin-interfaces").status_code == 403
    listed = teacher.get("/api/teacher/lessons").json()
    assert listed[0]["id"] == "builtin-interfaces" and listed[0]["counts"] == {"choice": 3, "open": 3, "code": 4}


def test_routes_need_the_teacher(app):
    from fastapi.testclient import TestClient

    c = TestClient(app)
    assert c.get("/api/teacher/lessons/builtin-interfaces").status_code == 401
    assert c.post("/api/teacher/lessons", json={}).status_code == 401
    assert c.post("/api/teacher/lessons/check", json={}).status_code == 401


def test_get_one_lesson_and_a_missing_one(teacher):
    got = teacher.get("/api/teacher/lessons/builtin-interfaces").json()
    assert got["title"] == lessons.BUILTIN["title"] and got["builtin"] is True
    assert teacher.get("/api/teacher/lessons/nope").status_code == 404


def test_invalid_lesson_is_422_with_field_errors(teacher):
    bad = fresh()
    bad.pop("id")
    bad["title"] = ""
    r = teacher.post("/api/teacher/lessons", json=bad)
    assert r.status_code == 422
    assert r.json()["message"] == "Fix the highlighted fields." and "title" in r.json()["errors"]
    checked = teacher.post("/api/teacher/lessons/check", json=bad).json()
    assert "title" in checked["errors"] and checked["verification"] is None


def test_save_needs_a_runner(teacher, monkeypatch):
    monkeypatch.setattr(runner, "backend", lambda: None)
    dup = fresh()
    dup.pop("id")
    r = teacher.post("/api/teacher/lessons", json=dup)
    assert r.status_code == 503 and r.json()["verification"]["unavailable"]


def test_failing_solution_is_not_saved(teacher, monkeypatch):
    monkeypatch.setattr(lessons, "verify", lambda lesson: {"ok": False, "code": [{"index": 0, "status": "failed"}]})
    dup = fresh()
    dup.pop("id")
    r = teacher.post("/api/teacher/lessons", json=dup)
    assert r.status_code == 422
    assert r.json()["message"] == "A code task's solution doesn't pass its tests yet." and r.json()["verification"]["ok"] is False
    assert len(teacher.get("/api/teacher/lessons").json()) == 1


def test_save_update_and_delete_lifecycle(teacher, monkeypatch):
    monkeypatch.setattr(lessons, "verify", lambda lesson: {"ok": True})
    dup = fresh()
    dup.pop("id")
    dup["title"] = "My copy"
    made = teacher.post("/api/teacher/lessons", json=dup)
    assert made.status_code == 201
    lid = made.json()["id"]
    assert lid.startswith("my-copy") and lid != "builtin-interfaces"
    listed = teacher.get("/api/teacher/lessons").json()
    assert [l["id"] for l in listed] == ["builtin-interfaces", lid] and listed[1]["builtin"] is False
    # a second lesson with the same title gets its own id
    other = teacher.post("/api/teacher/lessons", json=dup).json()["id"]
    assert other != lid

    dup["title"] = "Renamed"
    dup["id"] = lid
    r = teacher.put(f"/api/teacher/lessons/{lid}", json=dup)
    assert r.status_code == 200 and r.json()["id"] == lid
    assert teacher.get(f"/api/teacher/lessons/{lid}").json()["title"] == "Renamed"
    assert teacher.put("/api/teacher/lessons/missing", json=dup).status_code == 404

    assert teacher.delete(f"/api/teacher/lessons/{lid}").json() == {"ok": True}
    assert teacher.get(f"/api/teacher/lessons/{lid}").status_code == 404
    assert teacher.delete(f"/api/teacher/lessons/{lid}").status_code == 404


def test_a_lesson_used_by_a_session_cannot_be_deleted(teacher, monkeypatch):
    monkeypatch.setattr(lessons, "verify", lambda lesson: {"ok": True})
    dup = fresh()
    dup.pop("id")
    lid = teacher.post("/api/teacher/lessons", json=dup).json()["id"]
    assert teacher.post("/api/teacher/sessions", json={"lesson_id": lid}).status_code == 200
    r = teacher.delete(f"/api/teacher/lessons/{lid}")
    assert r.status_code == 409
    assert teacher.get(f"/api/teacher/lessons/{lid}").status_code == 200


@NEEDS_CSHARP
def test_builtin_solutions_pass_and_save_round_trips(teacher, builtin_verification):
    v = builtin_verification
    assert v["ok"], v
    dup = {**copy.deepcopy(lessons.BUILTIN), "title": "My copy"}
    dup.pop("id")
    r = teacher.post("/api/teacher/lessons", json=dup)
    assert r.status_code == 201, r.text
    assert teacher.get(f"/api/teacher/lessons/{r.json()['id']}").json()["title"] == "My copy"


@pytest.fixture(scope="module")
def builtin_verification():
    return lessons.verify(lessons.BUILTIN)


@NEEDS_CSHARP
def test_empty_gap_runs_are_reported_and_fail(builtin_verification):
    v = builtin_verification
    assert [c["index"] for c in v["code"]] == [0, 1, 2, 3]
    assert all(c["status"] == "passed" and c["gap_empty"]["status"] != "passed" for c in v["code"])


@NEEDS_CSHARP
def test_builtin_choice_answers_that_are_outputs_really_are(builtin_verification):
    v = builtin_verification
    assert len(v["choice"]) == 3
    for item, q in zip(v["choice"], lessons.BUILTIN["tasks"]["choice"]):
        if q["answer"] in ("Moo", "13"):
            assert item["compiled"] and item["output"] == q["answer"], item
            assert item["matches_option"] == q["answer"] and item["matches_answer"]
        else:
            assert not item["compiled"] and item["compile_error"]
    assert v["open"][0]["compiled"]


@NEEDS_CSHARP
def test_verify_catches_a_wrong_solution_and_a_broken_program(teacher):
    bad = fresh()
    bad["tasks"]["code"][0]["solution"] = "public double Area() { return width + height; }"
    bad["coding"]["code"] = "Console.WriteLine(;"
    v = lessons.verify(bad)
    assert not v["ok"] and v["code"][0]["status"] == "failed" and v["coding"]["compiled"] is False


# ---- archive -------------------------------------------------------------------


def saved_lesson(teacher, monkeypatch, title="Test run"):
    monkeypatch.setattr(lessons, "verify", lambda lesson: {"ok": True})
    dup = fresh()
    dup.pop("id")
    dup["title"] = title
    return teacher.post("/api/teacher/lessons", json=dup).json()["id"]


def lesson_ids(teacher, archived=False):
    return [l["id"] for l in teacher.get("/api/teacher/lessons" + ("?archived=1" if archived else "")).json()]


def session_ids(teacher, archived=False):
    return [s["id"] for s in teacher.get("/api/teacher/sessions" + ("?archived=1" if archived else "")).json()]


def test_archiving_a_lesson_hides_it_and_its_sessions_and_restoring_brings_them_back(teacher, monkeypatch):
    lid = saved_lesson(teacher, monkeypatch)
    keep = teacher.post("/api/teacher/sessions", json={"lesson_id": "builtin-interfaces"}).json()["session"]["id"]
    first = teacher.post("/api/teacher/sessions", json={"lesson_id": lid}).json()["session"]["id"]
    second = teacher.post("/api/teacher/sessions", json={"lesson_id": lid}).json()["session"]
    teacher.post(f"/api/teacher/sessions/{second['id']}/close")

    r = teacher.post(f"/api/teacher/lessons/{lid}/archive")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert lesson_ids(teacher) == ["builtin-interfaces"] and lesson_ids(teacher, archived=True) == [lid]
    assert session_ids(teacher) == [keep] and session_ids(teacher, archived=True) == [second["id"], first]
    # Archived, not deleted: the lesson and the summaries are still there.
    assert teacher.get(f"/api/teacher/lessons/{lid}").status_code == 200
    assert teacher.get(f"/api/teacher/sessions/{first}/summary").status_code == 200
    archived = teacher.get("/api/teacher/lessons?archived=1").json()[0]
    assert archived["archived"] is True and archived["sessions"] == 2

    assert teacher.post(f"/api/teacher/lessons/{lid}/restore").json() == {"ok": True}
    assert lesson_ids(teacher) == ["builtin-interfaces", lid] and lesson_ids(teacher, archived=True) == []
    assert session_ids(teacher) == [second["id"], first, keep] and session_ids(teacher, archived=True) == []


def test_an_archived_lesson_cant_start_a_session(teacher, monkeypatch):
    lid = saved_lesson(teacher, monkeypatch)
    teacher.post(f"/api/teacher/lessons/{lid}/archive")
    r = teacher.post("/api/teacher/sessions", json={"lesson_id": lid})
    assert r.status_code == 409


def test_a_lesson_with_an_open_session_and_the_builtin_lesson_cant_be_archived(teacher, monkeypatch):
    lid = saved_lesson(teacher, monkeypatch)
    teacher.post("/api/teacher/sessions", json={"lesson_id": lid})
    assert teacher.post(f"/api/teacher/lessons/{lid}/archive").status_code == 409
    assert teacher.post("/api/teacher/lessons/builtin-interfaces/archive").status_code == 403
    assert teacher.post("/api/teacher/lessons/missing/archive").status_code == 404
    assert lesson_ids(teacher) == ["builtin-interfaces", lid]


def test_a_single_session_can_be_archived_and_restored(teacher):
    a = teacher.post("/api/teacher/sessions", json={"lesson_id": "builtin-interfaces"}).json()["session"]["id"]
    b = teacher.post("/api/teacher/sessions", json={"lesson_id": "builtin-interfaces"}).json()["session"]["id"]
    assert teacher.post(f"/api/teacher/sessions/{b}/archive").status_code == 409  # still open
    assert teacher.post(f"/api/teacher/sessions/{a}/archive").json() == {"ok": True}
    assert session_ids(teacher) == [b] and session_ids(teacher, archived=True) == [a]
    assert teacher.post(f"/api/teacher/sessions/{a}/restore").json() == {"ok": True}
    assert session_ids(teacher) == [b, a]
    assert teacher.post("/api/teacher/sessions/999/archive").status_code == 404


def test_archive_routes_need_the_teacher(app):
    from fastapi.testclient import TestClient

    c = TestClient(app)
    for path in ("/api/teacher/lessons/x/archive", "/api/teacher/lessons/x/restore", "/api/teacher/sessions/1/archive", "/api/teacher/sessions/1/restore"):
        assert c.post(path).status_code == 401
