import pytest

from backend import ai, db, explain, lessons

BUILTIN = lessons.BUILTIN


def pid_of(client):
    name = client.get("/api/me").json()["name"]
    with db.transaction() as conn:
        return conn.execute("SELECT id FROM participants WHERE name = ?", (name,)).fetchone()["id"]


def position_of(client, type, condition):
    with db.transaction() as conn:
        return conn.execute(
            "SELECT position, variant FROM assignments WHERE participant_id = ? AND type = ? AND condition = ?",
            (pid_of(client), type, condition),
        ).fetchone()


@pytest.fixture()
def student(teacher, session, join):
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
    return join()


def ask(client, context, selection, level="simple"):
    return client.post("/api/explain", json={"context": context, "selection": selection, "level": level})


def explains_rows():
    with db.transaction() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM explains ORDER BY id")]


@pytest.fixture()
def fake_ai(monkeypatch):
    calls = []
    monkeypatch.setattr(ai, "available", lambda: True)

    def complete(system, user, max_tokens=600, timeout=None):
        calls.append((system, user))
        return "It says who is allowed to use it."

    monkeypatch.setattr(ai, "complete", complete)
    return calls


def test_glossary_answers_a_keyword_offline(student):
    pos = position_of(student, "code", "ask_teacher")["position"]
    r = ask(student, f"task:{pos}", "public")
    assert r.status_code == 200
    assert r.json()["source"] == "glossary" and r.json()["text"] == explain.GLOSSARY["public"]


def test_glossary_covers_the_c_sharp_keywords():
    required = {
        "public", "private", "protected", "class", "interface", "abstract", "virtual", "override", "new", "static", "void",
        "return", "this", "base", "get", "set", "int", "string", "bool", "List", "foreach", "var", "null", "readonly", "const",
    }
    assert required <= set(explain.GLOSSARY) and len(explain.GLOSSARY) >= 25
    assert all(isinstance(v, str) and v for v in explain.GLOSSARY.values())


def test_anything_else_needs_ai_offline(student):
    row = position_of(student, "code", "ask_teacher")
    snippet = next(l.strip() for l in BUILTIN["tasks"]["code"][row["variant"]]["code"].splitlines() if l.strip().startswith(("public", "interface", "class")))
    assert snippet not in explain.GLOSSARY
    r = ask(student, f"task:{row['position']}", snippet)
    assert r.status_code == 503 and r.json()["detail"] == "Explanations need AI, which isn't set up."


def test_second_student_hits_the_cache(teacher, session, join, fake_ai):
    a, b = join(), join()
    sel = "foreach (IShape shape in shapes)"
    assert sel in BUILTIN["coding"]["code"]
    ra, rb = ask(a, "coding", sel, "medium"), ask(b, "coding", sel, "medium")
    assert ra.status_code == rb.status_code == 200
    assert ra.json() == rb.json() == {"text": "It says who is allowed to use it.", "source": "ai"}
    assert len(fake_ai) == 1
    assert len(explains_rows()) == 2  # every call is logged, cache hits too
    ask(a, "coding", sel, "technical")  # another level is another entry
    assert len(fake_ai) == 2


def test_ai_prompt_carries_the_selection_the_code_and_the_word_limit(student, fake_ai):
    pos = position_of(student, "code", "ask_teacher")["position"]
    ask(student, f"task:{pos}", "public", "technical")
    system, user = fake_ai[0]
    assert "120" in system and "never" in system.lower() and "solution" in system.lower()
    assert "public" in user


@pytest.mark.parametrize("level,limit", [("simple", "60"), ("medium", "90"), ("technical", "120")])
def test_word_limits_per_level(student, fake_ai, level, limit):
    pos = position_of(student, "code", "ask_teacher")["position"]
    ask(student, f"task:{pos}", "public", level)
    assert limit in fake_ai[0][0]


def test_ai_junk_or_leak_falls_back(student, monkeypatch):
    monkeypatch.setattr(ai, "available", lambda: True)
    row = position_of(student, "code", "ask_teacher")
    q = BUILTIN["tasks"]["code"][row["variant"]]

    def down(*a, **k):
        raise ai.SummaryError("down")

    monkeypatch.setattr(ai, "complete", down)
    assert ask(student, f"task:{row['position']}", "public").json()["source"] == "glossary"
    r = ask(student, f"task:{row['position']}", "class")
    assert r.status_code == 200 and r.json()["source"] == "glossary"
    gap_neighbour = next(l.strip() for l in q["code"].splitlines() if l.strip() and l.strip() != lessons.GAP_MARK and "(" in l)
    down_reply = ask(student, f"task:{row['position']}", gap_neighbour)  # not a keyword, AI down
    assert down_reply.status_code == 503 and down_reply.json()["detail"] == "Couldn't get an explanation just now. Try again."
    monkeypatch.setattr(ai, "complete", lambda *a, **k: f"Use this: {q['solution']}")
    assert ask(student, f"task:{row['position']}", "public").json()["source"] == "glossary"  # a leaking answer is dropped


def test_no_help_code_tasks_have_no_explain(student):
    pos = position_of(student, "code", "no_help")["position"]
    r = ask(student, f"task:{pos}", "public")
    assert r.status_code == 403 and r.json()["detail"] == "Not available for this task."
    assert explains_rows() == []


def test_selection_must_come_from_the_visible_code(student):
    row = position_of(student, "code", "ask_teacher")
    ctx = f"task:{row['position']}"
    q = BUILTIN["tasks"]["code"][row["variant"]]
    for bad in ("zzzz not in the code", "", "   ", "x" * 401):
        r = ask(student, ctx, bad)
        assert r.status_code == 422 and r.json()["detail"] == "Select code from the task."
    # The solution line is not on screen: only the gap marker is.
    assert ask(student, ctx, q["solution"]).status_code == 422
    assert ask(student, ctx, lessons.GAP_MARK).status_code == 503  # the marker is on screen, but offline can't explain it
    assert ask(student, "task:99", "public").status_code == 404
    assert ask(student, "match", "public").status_code == 422
    assert ask(student, ctx, "public", "expert").status_code == 422
    assert {r["selection"] for r in explains_rows()} == {lessons.GAP_MARK}


def test_choice_and_open_snippets_are_explainable(student):
    for type, cond in (("choice", "plain"), ("open", "teacher_only")):
        row = position_of(student, type, cond)
        q = BUILTIN["tasks"][type][row["variant"]]
        assert q["code"]
        assert ask(student, f"task:{row['position']}", "interface").json()["source"] == "glossary"
        assert ask(student, f"task:{row['position']}", q["code"].splitlines()[0]).status_code == 503


def test_selection_in_a_task_without_code_is_rejected(student):
    rows = [position_of(student, "open", c) for c in ("teacher_only", "ai", "teacher_ai")]
    row = next(r for r in rows if not BUILTIN["tasks"]["open"][r["variant"]].get("code"))  # "Design an interface" has none
    r = ask(student, f"task:{row['position']}", "interface")
    assert r.status_code == 422 and r.json()["detail"] == "Select code from the task."


def test_windows_line_endings_still_match(student):
    row = position_of(student, "code", "ask_teacher")
    q = BUILTIN["tasks"]["code"][row["variant"]]
    sel = "\r\n".join([l for l in q["code"].splitlines() if l.strip()][:2])
    assert ask(student, f"task:{row['position']}", sel).status_code == 503  # found in the code; offline can't explain it


def test_live_coding_reads_the_teachers_code(teacher, session, join, fake_ai):
    s = join()
    teacher.put(f"/api/teacher/sessions/{session['id']}/coding/code", json={"code": "int teacherOnly = 42;\n"})
    assert ask(s, "coding", "teacherOnly").status_code == 200
    assert ask(s, "coding", "foreach").status_code == 422  # the lesson's starter is no longer what is shown


def test_term_is_trimmed_collapsed_first_line_forty_chars():
    assert explain.term("  public  ") == "public"
    assert explain.term("foreach   (var x\n in y)") == "foreach (var x"
    assert explain.term("a" * 60) == "a" * 40
    assert explain.term("\n\n  return   width *  height;\nmore") == "return width * height;"


def test_top_terms_count_sharing_students_only(teacher, session, join):
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
    a, b, c = join(), join(), join()
    for client in (a, b, c):
        pos = position_of(client, "code", "ask_teacher")["position"]
        ask(client, f"task:{pos}", "public")
    ask(a, f"task:{position_of(a, 'code', 'ask_teacher')['position']}", "class")
    c.put("/api/me/sharing", json={"sharing": False})
    with db.transaction() as conn:
        assert explain.top_terms(conn, session["id"]) == [{"term": "public", "count": 2}, {"term": "class", "count": 1}]
        assert explain.top_terms(conn, session["id"], limit=1) == [{"term": "public", "count": 2}]
    assert teacher.get("/api/teacher/sessions/current").json()["explained"][0] == {"term": "public", "count": 2}


def test_explain_logs_the_selection_context_level(student):
    pos = position_of(student, "code", "ask_teacher")["position"]
    ask(student, f"task:{pos}", "public", "medium")
    (row,) = explains_rows()
    assert (row["context"], row["selection"], row["term"], row["level"]) == (f"task:{pos}", "public", "public", "medium")
    assert row["participant_id"] == pid_of(student)


def test_explain_needs_a_participant(app, session):
    from fastapi.testclient import TestClient

    assert ask(TestClient(app), "coding", "public").status_code == 401
