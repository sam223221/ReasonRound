import json
import os

import pytest

from backend import ai, db, lessons, livecoding, runner

CODE = lessons.BUILTIN["coding"]["code"]
AFTER = 4  # the "{" of the foreach loop
GUARD = "if (shapes.Length > 0) Console.WriteLine(1);"


def base(session):
    return f"/api/teacher/sessions/{session['id']}/coding"


def coding_part(teacher, session):
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "coding"})


def ask(teacher, session, prompt="What goes in the loop?", after_line=AFTER):
    return teacher.post(f"{base(session)}/ask", json={"prompt": prompt, "after_line": after_line})


def current(teacher):
    return teacher.get("/api/teacher/sessions/current").json()


def offline_ai(monkeypatch, reply):
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "complete", lambda *a, **k: reply)


def no_runner(monkeypatch):
    monkeypatch.setattr(runner, "backend", lambda: None)


def test_session_starts_with_the_lessons_code(teacher, session, join):
    view = current(teacher)["coding"]
    assert view["code"] == CODE and view["ask"] is None and view["groups"] == [] and view["ai_groups"] is None
    s = join()
    assert s.get("/api/state").json()["coding"] == {
        "code": CODE, "output": None, "ask": None, "mine": None, "spotlight": None, "used": None,
    }


def test_students_answer_and_the_teacher_sees_them_grouped_without_names(teacher, session, join):
    a, b, c = join(), join(), join()
    coding_part(teacher, session)

    # Nothing asked yet: nothing to answer.
    r = a.post("/api/coding/answer", json={"code": GUARD})
    assert r.status_code == 409 and r.json()["detail"] == "The teacher isn't asking right now."

    view = ask(teacher, session).json()
    assert view["ask"] == {"no": 1, "prompt": "What goes in the loop?", "after_line": AFTER, "open": True, "max_lines": 5}
    assert a.get("/api/state").json()["coding"]["ask"] == view["ask"]

    a.post("/api/coding/answer", json={"code": "Console.WriteLine(2);"})
    # Students can change their mind; it's one answer each.
    assert a.post("/api/coding/answer", json={"code": GUARD}).json()["mine"] == GUARD
    b.post("/api/coding/answer", json={"code": "  if (shapes.Length > 0)   Console.WriteLine(1);  "})
    c.post("/api/coding/answer", json={"code": "Console.WriteLine(3);"})

    panel = current(teacher)["coding"]
    assert panel["answers"] == 3 and panel["hidden"] == 0
    assert [(g["code"], g["count"]) for g in panel["groups"]] == [(GUARD, 2), ("Console.WriteLine(3);", 1)]
    assert "student" not in str(panel) and a.get("/api/me").json()["name"] not in str(panel)
    assert b.get("/api/state").json()["coding"]["mine"].strip() == "if (shapes.Length > 0)   Console.WriteLine(1);"

    # Spotlight one for the projector, close the ask, then use it.
    teacher.post(f"{base(session)}/close")
    assert a.post("/api/coding/answer", json={"code": "x"}).status_code == 409
    teacher.post(f"{base(session)}/spotlight", json={"code": GUARD})
    projector = teacher.get("/api/projector").json()["coding"]
    assert projector["spotlight"] == GUARD and projector["answers"] == 3 and not projector["ask"]["open"]
    assert "mine" not in projector and "groups" not in projector
    assert teacher.post(f"{base(session)}/use", json={"code": "Console.WriteLine(99);"}).status_code == 404
    used = teacher.post(f"{base(session)}/use", json={"code": GUARD}).json()
    assert used["groups"][0] == {"code": GUARD, "count": 2, "spotlight": True, "used": True}
    assert a.get("/api/state").json()["coding"]["used"] == GUARD
    teacher.post(f"{base(session)}/spotlight", json={"code": None})
    assert current(teacher)["coding"]["groups"][0]["spotlight"] is False

    # A new ask starts empty.
    again = ask(teacher, session, "And after the loop?", 8).json()
    assert again["ask"]["no"] == 2 and again["groups"] == [] and again["answers"] == 0 and again["ai_groups"] is None
    assert a.get("/api/state").json()["coding"]["mine"] is None
    assert a.get("/api/state").json()["coding"]["spotlight"] is None


def test_answers_only_while_coding_is_on_and_the_ask_is_open(teacher, session, join):
    s = join()
    r = ask(teacher, session)
    assert r.status_code == 409 and r.json()["detail"] == "Live coding isn't on right now."
    coding_part(teacher, session)
    ask(teacher, session)
    teacher.post(f"/api/teacher/sessions/{session['id']}/part", json={"part": "tasks"})
    r = s.post("/api/coding/answer", json={"code": GUARD})
    assert r.status_code == 409 and r.json()["detail"] == "Live coding isn't on right now."


def test_after_line_must_be_inside_the_code(teacher, session):
    coding_part(teacher, session)
    lines = len(CODE.splitlines())
    for bad in (0, -1, lines + 1):
        assert ask(teacher, session, after_line=bad).status_code == 422
    assert ask(teacher, session, after_line=lines).status_code == 200
    assert ask(teacher, session, after_line=1).json()["ask"]["no"] == 2


def test_the_question_is_optional(teacher, session, join):
    s = join()
    coding_part(teacher, session)
    view = ask(teacher, session, prompt="   ").json()
    assert view["ask"] == {"no": 1, "prompt": "", "after_line": AFTER, "open": True, "max_lines": 5}
    assert s.post("/api/coding/answer", json={"code": GUARD}).json()["mine"] == GUARD
    assert current(teacher)["coding"]["answers"] == 1
    # Without a question the ask still survives a save and a run's bookkeeping.
    teacher.put(f"{base(session)}/code", json={"code": CODE, "after_line": AFTER + 1})
    assert current(teacher)["coding"]["ask"]["after_line"] == AFTER + 1
    teacher.post(f"{base(session)}/close")
    assert current(teacher)["coding"]["ask"]["open"] is False


# ---- what the class asks to have explained ---------------------------------------


def explain_it(client, selection):
    return client.post("/api/explain", json={"context": "coding", "selection": selection, "level": "simple"})


def test_the_teacher_sees_what_the_class_highlights_in_the_live_code(teacher, session, join):
    a, b, quiet = join(), join(), join()
    quiet.put("/api/me/sharing", json={"sharing": False})
    coding_part(teacher, session)
    assert current(teacher)["coding"]["explained"] == []
    explain_it(a, "foreach")
    explain_it(b, "foreach")
    explain_it(quiet, "foreach")  # answered, not counted
    explain_it(a, "Math.PI * radius * radius")  # no glossary entry: unanswered offline, still counted
    seen = current(teacher)["coding"]["explained"]
    assert seen == [
        {"selection": "foreach", "count": 2, "line": 3, "lines": 1},
        {"selection": "Math.PI * radius * radius", "count": 1, "line": 27, "lines": 1},
    ]
    assert a.get("/api/me").json()["name"] not in str(seen)


def test_highlights_count_only_while_their_code_is_still_on_screen(teacher, session, join):
    a = join()
    coding_part(teacher, session)
    explain_it(a, "foreach")
    explain_it(a, "foreach (IShape shape in shapes)\n{")
    assert [e["lines"] for e in current(teacher)["coding"]["explained"]] == [1, 2]
    teacher.put(f"{base(session)}/code", json={"code": CODE.replace("foreach", "for")})
    assert current(teacher)["coding"]["explained"] == []


def test_answer_limits(teacher, session, join):
    s = join()
    coding_part(teacher, session)
    ask(teacher, session)
    assert s.post("/api/coding/answer", json={"code": "  \n "}).status_code == 422
    assert s.post("/api/coding/answer", json={"code": "\n".join(["x;"] * 6)}).status_code == 422
    assert s.post("/api/coding/answer", json={"code": "x" * 501}).status_code == 422
    assert s.post("/api/coding/answer", json={"code": "\n".join(["x;"] * 5)}).status_code == 200


def test_the_teacher_sets_how_many_lines_students_can_write(teacher, session, join):
    s = join()
    coding_part(teacher, session)
    view = teacher.post(f"{base(session)}/ask", json={"prompt": "", "after_line": AFTER, "max_lines": 8}).json()
    assert view["ask"]["max_lines"] == 8
    assert s.get("/api/state").json()["coding"]["ask"]["max_lines"] == 8
    assert s.post("/api/coding/answer", json={"code": "\n".join(["x;"] * 9)}).status_code == 422
    assert s.post("/api/coding/answer", json={"code": "\n".join(["x;"] * 8)}).status_code == 200
    for bad in (0, livecoding.MAX_LINES_LIMIT + 1):
        r = teacher.post(f"{base(session)}/ask", json={"prompt": "", "after_line": AFTER, "max_lines": bad})
        assert r.status_code == 422


def test_the_teacher_gives_more_lines_while_the_ask_is_open(teacher, session, join):
    s = join()
    coding_part(teacher, session)
    ask(teacher, session)
    six = "\n".join(["x;"] * 6)
    assert s.post("/api/coding/answer", json={"code": six}).status_code == 422
    view = teacher.post(f"{base(session)}/lines", json={"max_lines": 7}).json()
    assert view["ask"] == {"no": 1, "prompt": "What goes in the loop?", "after_line": AFTER, "open": True, "max_lines": 7}
    # Same ask: what students already sent stays, and the longer answer now goes in.
    assert s.get("/api/state").json()["coding"]["ask"]["max_lines"] == 7
    assert s.post("/api/coding/answer", json={"code": six, "ask_no": 1}).status_code == 200
    # Back down (an extra click undone), but never below an answer already sent.
    assert teacher.post(f"{base(session)}/lines", json={"max_lines": 6}).json()["ask"]["max_lines"] == 6
    r = teacher.post(f"{base(session)}/lines", json={"max_lines": 5})
    assert r.status_code == 422 and r.json()["detail"] == "An answer already sent has 6 lines."
    assert teacher.post(f"{base(session)}/lines", json={"max_lines": livecoding.MAX_LINES_LIMIT + 1}).status_code == 422
    # Nothing to extend once the answers are closed.
    teacher.post(f"{base(session)}/close")
    r = teacher.post(f"{base(session)}/lines", json={"max_lines": 9})
    assert r.status_code == 409 and r.json()["detail"] == "The teacher isn't asking right now."
    assert s.post(f"{base(session)}/lines", json={"max_lines": 9}).status_code == 401


def test_a_new_ask_starts_from_its_own_line_limit(teacher, session, join):
    coding_part(teacher, session)
    ask(teacher, session)
    teacher.post(f"{base(session)}/lines", json={"max_lines": 12})
    assert ask(teacher, session).json()["ask"]["max_lines"] == 5


def test_only_teachers_run_the_session(teacher, session, join):
    s = join()
    for path, body in (("ask", {"prompt": "x", "after_line": 1}), ("close", None), ("group", None), ("spotlight", {"code": None}), ("run", {"code": "x"})):
        assert s.post(f"{base(session)}/{path}", json=body).status_code == 401
    assert s.put(f"{base(session)}/code", json={"code": "x"}).status_code == 401
    assert teacher.post("/api/coding/answer", json={"code": "x"}).status_code == 401


def test_flagged_answers_are_hidden_from_groups_and_counted(teacher, session, join):
    a, b = join(), join()
    coding_part(teacher, session)
    ask(teacher, session)
    a.post("/api/coding/answer", json={"code": GUARD})
    r = b.post("/api/coding/answer", json={"code": "Console.WriteLine(\"fuck you\");"})
    assert r.status_code == 422 and r.json()["detail"] == {"message": "That doesn't look related to the task. Try again.", "flagged": True}
    view = current(teacher)
    assert view["coding"]["hidden"] == 1 and view["hidden"] == 1 and view["coding"]["answers"] == 1
    assert [g["code"] for g in view["coding"]["groups"]] == [GUARD]
    assert "fuck" not in json.dumps(view) and "fuck" not in json.dumps(teacher.get("/api/projector").json())
    assert b.get("/api/state").json()["coding"]["mine"] is None
    # They can rewrite it.
    assert b.post("/api/coding/answer", json={"code": "Console.WriteLine(2);"}).status_code == 200
    view = current(teacher)
    assert view["coding"]["hidden"] == 0 and view["coding"]["answers"] == 2


def test_ai_groups_rank_and_counts_are_ours(teacher, session, join, monkeypatch):
    clients = [join() for _ in range(4)]
    coding_part(teacher, session)
    ask(teacher, session)
    for c, code in zip(clients, ["Console.WriteLine(2);", "Console.WriteLine(2);", GUARD, "Console.WriteLine(3)"]):
        c.post("/api/coding/answer", json={"code": code})
    # numbers follow the order by count: 1 = WriteLine(2) (x2), 2 = GUARD, 3 = missing semicolon
    offline_ai(monkeypatch, "Sure: " + json.dumps({"groups": [
        {"suggestions": [3], "label": "Missing semicolon", "why": "Forgot the end of the statement.", "works": "no", "bug": "; expected", "rank": 1, "rank_reason": "Common slip"},
        {"suggestions": [1, 2], "label": "Print directly", "why": "Both just print.", "works": "yes", "bug": "ignored", "rank": 5, "rank_reason": "Fine"},
        {"suggestions": [9], "label": "Bogus", "why": "x", "works": "yes", "rank": 2, "rank_reason": "x"},
        {"suggestions": [1], "label": "Dup", "why": "x", "works": "maybe", "rank": 3, "rank_reason": "x"},
    ]}))
    view = teacher.post(f"{base(session)}/group").json()
    assert view["ai_groups"] == [
        {"label": "Missing semicolon", "why": "Forgot the end of the statement.", "works": "no", "bug": "; expected", "rank": 1, "rank_reason": "Common slip", "students": 1, "example": "Console.WriteLine(3)", "checked": "ai"},
        {"label": "Print directly", "why": "Both just print.", "works": "yes", "bug": None, "rank": 2, "rank_reason": "Fine", "students": 3, "example": "Console.WriteLine(2);", "checked": "ai"},
    ]
    # Stored: the next read returns them, and a new ask clears them.
    assert current(teacher)["coding"]["ai_groups"] == view["ai_groups"]
    assert ask(teacher, session).json()["ai_groups"] is None


@pytest.mark.parametrize("reply", ["no json here at all", "[]", '{"groups": "nope"}', '{"groups": [{"suggestions": [99]}]}', '{"groups": [3, null]}'])
def test_ai_junk_falls_back_to_offline_groups(teacher, session, join, monkeypatch, reply):
    a, b, c = join(), join(), join()
    coding_part(teacher, session)
    ask(teacher, session)
    for cl, code in ((a, GUARD), (b, GUARD), (c, "Console.WriteLine(3);")):
        cl.post("/api/coding/answer", json={"code": code})
    no_runner(monkeypatch)
    offline_ai(monkeypatch, reply)
    r = teacher.post(f"{base(session)}/group")
    assert r.status_code == 200
    groups = r.json()["ai_groups"]
    assert [(g["example"], g["students"], g["works"], g["rank"], g["why"]) for g in groups] == [
        (GUARD, 2, "maybe", 1, livecoding.NOT_CHECKED),  # nothing could compile it: checked "none"
        ("Console.WriteLine(3);", 1, "maybe", 2, livecoding.NOT_CHECKED),
    ]


def test_ai_errors_fall_back_too(teacher, session, join, monkeypatch):
    a = join()
    coding_part(teacher, session)
    ask(teacher, session)
    a.post("/api/coding/answer", json={"code": GUARD})
    no_runner(monkeypatch)
    monkeypatch.setattr(ai, "available", lambda: True)

    def boom(*a, **k):
        raise ai.SummaryError("down")

    monkeypatch.setattr(ai, "complete", boom)
    assert teacher.post(f"{base(session)}/group").json()["ai_groups"][0]["students"] == 1


def test_offline_without_a_runner_caps_at_four_groups(teacher, session, join, monkeypatch):
    clients = [join() for _ in range(6)]
    coding_part(teacher, session)
    ask(teacher, session)
    for i, c in enumerate(clients):
        c.post("/api/coding/answer", json={"code": f"Console.WriteLine({i});"})
    no_runner(monkeypatch)
    groups = teacher.post(f"{base(session)}/group").json()["ai_groups"]
    assert len(groups) == 5 and [g["rank"] for g in groups] == [1, 2, 3, 4, 5]
    assert groups[-1]["label"] == "Other answers" and groups[-1]["students"] == 2 and groups[-1]["works"] == "maybe"


def test_offline_with_a_runner_compiles_each_answer_in_place(teacher, session, join, monkeypatch):
    a, b, c = join(), join(), join()
    coding_part(teacher, session)
    ask(teacher, session)
    a.post("/api/coding/answer", json={"code": "Console.WriteLine(1);"})
    b.post("/api/coding/answer", json={"code": "Console.WriteLine(1);"})
    c.post("/api/coding/answer", json={"code": "Console.WriteLine(1)"})
    seen = []

    def fake(source):
        seen.append(source)
        if "WriteLine(1)\n" in source:
            return {"compiled": False, "compile_error": "Program.cs(5,28): error CS1002: ; expected\nother", "output": "", "timed_out": False}
        return {"compiled": True, "compile_error": None, "output": "", "timed_out": False}

    monkeypatch.setattr(runner, "backend", lambda: "local")
    monkeypatch.setattr(runner, "run_program", fake)
    groups = teacher.post(f"{base(session)}/group").json()["ai_groups"]
    assert [(g["students"], g["works"], g["bug"]) for g in groups] == [(2, "yes", None), (1, "no", "line 5: error CS1002: ; expected")]
    assert [g["checked"] for g in groups] == ["compiled", "compiled"]  # only compiled: "yes" means it compiles
    assert [g["why"] for g in groups] == [f"Compiles after line {AFTER}.", f"Doesn't compile after line {AFTER}."]
    # Inserted right after the chosen line, one level deeper than the loop's "{" (which has none).
    lines = CODE.split("\n")
    assert all(s.split("\n")[AFTER] in ("    Console.WriteLine(1);", "    Console.WriteLine(1)") for s in seen)
    assert seen[0].split("\n")[:AFTER] == lines[:AFTER] and len(seen) == 2


def test_offline_runner_is_capped_at_eight_compiles(teacher, session, join, monkeypatch):
    clients = [join() for _ in range(10)]
    coding_part(teacher, session)
    ask(teacher, session)
    for i, c in enumerate(clients):
        c.post("/api/coding/answer", json={"code": f"Console.WriteLine({i});"})
    calls = []
    monkeypatch.setattr(runner, "backend", lambda: "local")
    monkeypatch.setattr(runner, "run_program", lambda s: calls.append(s) or {"compiled": True, "compile_error": None, "output": "", "timed_out": False})
    groups = teacher.post(f"{base(session)}/group").json()["ai_groups"]
    assert len(calls) == 8
    assert groups[-1]["label"] == "Other answers" and groups[-1]["students"] == 2 and groups[-1]["works"] == "maybe"


def test_grouping_with_no_answers_says_so(teacher, session):
    coding_part(teacher, session)
    ask(teacher, session)
    assert teacher.post(f"{base(session)}/group").status_code == 409


def test_ai_payload_has_code_prompt_and_numbered_answers_but_no_names(teacher, session, join, monkeypatch):
    a = join()
    coding_part(teacher, session)
    ask(teacher, session, "Pick one")
    a.post("/api/coding/answer", json={"code": GUARD})
    sent = []
    monkeypatch.setattr(ai, "available", lambda: True)
    monkeypatch.setattr(ai, "complete", lambda system, user, *_, **__: sent.append(user) or "{}")
    no_runner(monkeypatch)
    teacher.post(f"{base(session)}/group")
    payload = json.loads(sent[0])
    assert payload["teacher_code"] == CODE and payload["prompt"] == "Pick one" and payload["after_line"] == AFTER
    assert payload["answers"] == [{"number": 1, "code": GUARD}]
    assert a.get("/api/me").json()["name"] not in sent[0]


def test_teacher_code_edits_are_saved_and_seen(teacher, session, join):
    s = join()
    assert teacher.put(f"{base(session)}/code", json={"code": "Console.WriteLine(1);"}).json() == {"ok": True}
    assert s.get("/api/state").json()["coding"]["code"] == "Console.WriteLine(1);"
    assert current(teacher)["coding"]["code"] == "Console.WriteLine(1);"


def test_sharing_off_students_can_still_answer(teacher, session, join):
    s = join()
    s.put("/api/me/sharing", json={"sharing": False})
    coding_part(teacher, session)
    ask(teacher, session)
    assert s.post("/api/coding/answer", json={"code": GUARD}).status_code == 200
    assert current(teacher)["coding"]["answers"] == 1


def test_run_reports_unavailable_runner(teacher, session, monkeypatch):
    def nope(source):
        raise runner.RunnerUnavailable("No C# here.")

    monkeypatch.setattr(runner, "run_program", nope)
    r = teacher.post(f"{base(session)}/run", json={"code": "Console.WriteLine(1);"})
    assert r.status_code == 503 and r.json()["detail"] == "No C# here."
    assert current(teacher)["coding"]["code"] == "Console.WriteLine(1);"  # still saved


def test_insert_after_indents_one_level_deeper_after_an_opening_brace():
    code = "class A\n{\n    void M()\n    {\n        Run();\n    }\n}"
    # After "    {" (line 4): one level deeper than that line.
    assert livecoding.insert_after(code, 4, "x++;\ny++;").split("\n")[4:6] == ["        x++;", "        y++;"]
    # After a statement (line 5): the same indentation as that line.
    assert livecoding.insert_after(code, 5, "x++;").split("\n")[5] == "        x++;"
    # After "{" with trailing spaces at column 0 (line 2): four spaces.
    assert livecoding.insert_after(code.replace("\n{\n", "\n{  \n", 1), 2, "int n;").split("\n")[2] == "    int n;"
    # Blank answer lines stay blank.
    assert livecoding.insert_after(code, 4, "a();\n\nb();").split("\n")[4:7] == ["        a();", "", "        b();"]


@pytest.mark.parametrize("a, b", [
    ("  a  =\n b ", "a = b"),
    ("Console.WriteLine(shape.Name);", "Console.WriteLine( shape.Name );"),
    ("Console.WriteLine(shape.Name);", "Console . WriteLine ( shape . Name ) ;"),
    ("int  total=0;", "int total = 0;"),
    ("x+=1;", "x += 1 ;"),
    ('Console.WriteLine("a b");', 'Console.WriteLine( "a b" );'),
    ("char c = ' ';", "char c=' ';"),
])
def test_normalise_ignores_spacing(a, b):
    assert livecoding.normalise(a) == livecoding.normalise(b)


@pytest.mark.parametrize("a, b", [
    ("int x;", "intx;"),  # a space between two words matters
    ('Console.WriteLine("a b");', 'Console.WriteLine("a  b");'),  # inside a string it is kept
    ('Console.WriteLine("a b");', 'Console.WriteLine("ab");'),
    ("char c = ' ';", "char c = '';"),
])
def test_normalise_keeps_spacing_that_matters(a, b):
    assert livecoding.normalise(a) != livecoding.normalise(b)


def test_answers_differing_only_in_spacing_count_together(teacher, session, join):
    a, b = join(), join()
    coding_part(teacher, session)
    ask(teacher, session)
    a.post("/api/coding/answer", json={"code": "Console.WriteLine(shape.Name);"})
    b.post("/api/coding/answer", json={"code": "Console.WriteLine( shape.Name );"})
    groups = current(teacher)["coding"]["groups"]
    assert [(g["code"], g["count"]) for g in groups] == [("Console.WriteLine(shape.Name);", 2)]


@pytest.mark.skipif(os.environ.get("RUN_CODE_TESTS") != "1", reason="set RUN_CODE_TESTS=1 with Docker or the .NET SDK")
def test_the_teacher_runs_the_code_and_grouping_checks_real_compiles(teacher, session, join):
    s1, s2 = join(), join()
    ran = teacher.post(f"{base(session)}/run", json={"code": CODE}).json()["output"]
    assert ran["compile_error"] is None and "Circle: 12.57" in ran["stdout"]
    broken = teacher.post(f"{base(session)}/run", json={"code": CODE.replace("shapes)", "shapes")}).json()["output"]
    assert broken["compile_error"] and "line" in broken["compile_error"]
    assert s1.get("/api/state").json()["coding"]["output"] == broken
    teacher.put(f"{base(session)}/code", json={"code": CODE})
    coding_part(teacher, session)
    ask(teacher, session)
    s1.post("/api/coding/answer", json={"code": "var total = 1;"})
    s2.post("/api/coding/answer", json={"code": "var total = ;"})
    groups = teacher.post(f"{base(session)}/group").json()["ai_groups"]
    assert [(g["example"], g["works"]) for g in groups] == [("var total = 1;", "yes"), ("var total = ;", "no")]
    assert "error" in groups[1]["bug"]


# ---- the anchor follows the teacher's edits; lines belong to their ask -------------------------


def test_saving_code_moves_the_current_asks_anchor(teacher, session, join, monkeypatch):
    a = join()
    coding_part(teacher, session)
    ask(teacher, session)
    moved = "// a comment the teacher added above\n" + CODE
    r = teacher.put(f"{base(session)}/code", json={"code": moved, "after_line": AFTER + 1})
    assert r.status_code == 200
    assert current(teacher)["coding"]["ask"]["after_line"] == AFTER + 1
    assert a.get("/api/state").json()["coding"]["ask"]["after_line"] == AFTER + 1  # the students' gap moves with it
    for bad in (0, len(moved.splitlines()) + 1):
        assert teacher.put(f"{base(session)}/code", json={"code": moved, "after_line": bad}).status_code == 422
    # The offline check compiles the answer after the moved line, not the old number.
    a.post("/api/coding/answer", json={"code": "Console.WriteLine(1);"})
    teacher.post(f"{base(session)}/close")
    seen = []
    monkeypatch.setattr(runner, "backend", lambda: "local")
    monkeypatch.setattr(runner, "run_program", lambda source: seen.append(source) or {"compiled": True, "compile_error": None, "output": "", "timed_out": False})
    groups = teacher.post(f"{base(session)}/group").json()["ai_groups"]
    assert seen[0].split("\n")[AFTER + 1] == "    Console.WriteLine(1);"
    assert groups[0]["why"] == f"Compiles after line {AFTER + 1}."
    # Still followed after the answers closed (Use comes later), and saving without it keeps it.
    teacher.put(f"{base(session)}/code", json={"code": CODE, "after_line": AFTER})
    teacher.put(f"{base(session)}/code", json={"code": CODE})
    assert current(teacher)["coding"]["ask"]["after_line"] == AFTER


def test_an_anchor_without_an_ask_is_ignored(teacher, session):
    coding_part(teacher, session)
    assert teacher.put(f"{base(session)}/code", json={"code": CODE, "after_line": 999}).status_code == 200
    assert current(teacher)["coding"]["ask"] is None


def test_a_line_written_for_an_earlier_ask_is_refused(teacher, session, join):
    a = join()
    coding_part(teacher, session)
    ask(teacher, session)
    ask(teacher, session, prompt="And now?")
    r = a.post("/api/coding/answer", json={"code": "Console.WriteLine(1);", "ask_no": 1})
    assert r.status_code == 409
    ok = a.post("/api/coding/answer", json={"code": "Console.WriteLine(1);", "ask_no": 2})
    assert ok.status_code == 200 and ok.json()["mine"] == "Console.WriteLine(1);" and ok.json()["ask"]["no"] == 2


def test_groups_without_a_runner_claim_no_check(teacher, session, join, monkeypatch):
    a = join()
    coding_part(teacher, session)
    ask(teacher, session)
    a.post("/api/coding/answer", json={"code": GUARD})
    no_runner(monkeypatch)
    groups = teacher.post(f"{base(session)}/group").json()["ai_groups"]
    assert [g["checked"] for g in groups] == ["none"]
