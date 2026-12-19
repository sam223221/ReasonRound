import json

import pytest

from backend import ai, feedback

Q = {
    "prompt": "Explain how the loop works.",
    "model_answer": "Each shape implements IShape, so the loop can call Area. Every object runs its own version.",
    "key_ideas": ["interface", "own version"],
}


@pytest.fixture()
def reply(monkeypatch):
    box = {}
    monkeypatch.setattr(ai, "available", lambda: True)

    def complete(*a, **k):
        if isinstance(box["r"], Exception):
            raise box["r"]
        return box["r"] if isinstance(box["r"], str) else json.dumps(box["r"])

    monkeypatch.setattr(ai, "complete", complete)
    return box


def test_offline_hits_the_first_key_idea_it_finds(app):
    assert feedback.open_feedback(Q, "It works through the Interface.") == {
        "verdict": "solid", "feedback": "You named the key idea: “interface”.", "source": "notes",
    }


def test_offline_points_at_the_first_idea_when_none_is_named(app):
    assert feedback.open_feedback(Q, "It just works.") == {
        "verdict": "partly", "feedback": "Your answer doesn't mention “interface” yet. How does it apply here?", "source": "notes",
    }


NO_IDEAS = {**Q, "key_ideas": []}
RIGHT = "Each shape implements the interface, and every object runs its own version of Area."


def test_offline_without_key_ideas_claims_nothing_about_the_answer(app):
    # With nothing to compare against, a right answer must not be told it leaves something out.
    out = feedback.open_feedback(NO_IDEAS, RIGHT)
    assert "verdict" not in out
    assert "leave out" not in out["feedback"] and out["source"] == "notes"


def test_offline_groups_without_key_ideas_are_one_unsorted_group():
    answers = [{"id": 1, "answer": RIGHT}, {"id": 2, "answer": "I do not know."}]
    groups = feedback._offline_groups(NO_IDEAS, "open", answers)
    assert [g["label"] for g in groups] == ["Not sorted"]
    assert [a["id"] for a in groups[0]["answers"]] == [1, 2]
    assert "key ideas" in groups[0]["reason"]
    assert "leave out" not in groups[0]["draft"]


def test_ai_feedback_is_used(reply):
    reply["r"] = {"verdict": "partly", "feedback": "You mention shapes; what do they share?"}
    assert feedback.open_feedback(Q, "shapes") == {"verdict": "partly", "feedback": "You mention shapes; what do they share?", "source": "ai"}


@pytest.mark.parametrize("junk", [
    "not json", "[1]", "{}", '{"verdict": "great", "feedback": "x"}', '{"verdict": "solid"}', '{"verdict": "solid", "feedback": ""}',
    '{"verdict": "solid", "feedback": 5}', ai.SummaryError("down"),
])
def test_unreadable_ai_output_falls_back_offline(reply, junk):
    reply["r"] = junk
    assert feedback.open_feedback(Q, "It just works.")["source"] == "notes"


def test_solid_open_feedback_asks_for_nothing_more(reply):
    reply["r"] = {"verdict": "solid", "feedback": "You explain it well: each shape brings its own Area. To go further, think about adding a Triangle. What changes?"}
    out = feedback.open_feedback(Q, "Each shape has its own Area and the loop just calls it.")
    assert out == {"verdict": "solid", "feedback": "You explain it well: each shape brings its own Area.", "source": "ai"}


def test_partly_open_feedback_keeps_its_pointer(reply):
    reply["r"] = {"verdict": "partly", "feedback": "You say what an interface holds. Why would you pick one over a class?"}
    assert feedback.open_feedback(Q, "It holds methods.")["feedback"] == "You say what an interface holds. Why would you pick one over a class?"


def test_ai_text_quoting_the_model_answer_is_dropped(reply):
    reply["r"] = {"verdict": "solid", "feedback": "Remember: every object runs its own version."}
    assert feedback.open_feedback(Q, "It just works.")["source"] == "notes"


# ---- grouping the answers waiting for the teacher ------------------------------------

from backend import db, lessons, runner, sessions  # noqa: E402

from .test_teacher_live import BUILTIN, open_students, pid_of, slot, tasks_part  # noqa: E402


@pytest.fixture()
def grouper(reply):
    """AI on. Until a test sets reply["r"], every call (the off-topic check) answers 'fine'."""
    reply["r"] = {"related": True, "abusive": False}
    return reply


def drafted(session_id, type, variant):
    with db.transaction() as conn:
        groups = feedback.draft_groups(conn, sessions.by_id(conn, session_id), type, variant)
        stored = [dict(r) for r in conn.execute("SELECT * FROM feedback_groups ORDER BY id")]
        graded = {r["id"]: r["feedback_group"] for r in conn.execute("SELECT id, feedback_group FROM submissions")}
    return groups, stored, graded


def three_open_answers(teacher, session, join, texts):
    by_variant = open_students(teacher, session, join, 4)
    variant, group = next((v, g) for v, g in by_variant.items() if len(g) >= 2)
    for (client, pos), text in zip(group, texts):
        assert client.post(f"/api/tasks/{pos}/answer", json={"text": text}).status_code == 200
    return variant, BUILTIN["tasks"]["open"][variant]


def test_offline_open_groups_by_key_idea_and_mark_the_submissions(teacher, session, join):
    variant, q = three_open_answers(teacher, session, join, ["placeholder one", "placeholder two"])
    with db.transaction() as conn:  # first answer names a key idea, the second misses them all
        ids = [r["id"] for r in conn.execute("SELECT id FROM submissions ORDER BY id")]
        conn.execute("UPDATE submissions SET answer = ? WHERE id = ?", (f"It uses the {q['key_ideas'][0]}.", ids[0]))
        conn.execute("UPDATE submissions SET answer = ? WHERE id = ?", ("I do not know.", ids[1]))
    groups, stored, graded = drafted(session["id"], "open", variant)
    assert [g["label"] for g in groups] == ["Named a key idea", "Missed the key idea"]
    assert [json.loads(r["members"]) for r in stored] == [[ids[0]], [ids[1]]]
    assert graded == {ids[0]: stored[0]["id"], ids[1]: stored[1]["id"]}
    assert {r["source"] for r in stored} == {"offline"} and {r["status"] for r in stored} == {"draft"}
    assert q["key_ideas"][0] in groups[0]["draft"]  # the named idea, never the model answer
    assert all(q["model_answer"] not in g["draft"] for g in groups)


def test_ai_junk_falls_back_to_the_offline_groups(teacher, session, join, grouper):
    variant, q = three_open_answers(teacher, session, join, ["It prints.", "It loops."])
    grouper["r"] = "this is not json"
    groups, stored, _ = drafted(session["id"], "open", variant)
    assert groups and {r["source"] for r in stored} == {"offline"}
    assert sum(g["count"] for g in groups) == 2


def test_unplaced_answers_end_up_in_a_final_group(teacher, session, join, grouper):
    variant, q = three_open_answers(teacher, session, join, ["It prints.", "It loops."])
    grouper["r"] = {"groups": [{"answers": [1, 7, "x", 1], "label": "Vague", "reason": "Both are vague.", "feedback": "You describe what happens. Say why it works."}]}
    groups, stored, graded = drafted(session["id"], "open", variant)
    assert [(g["label"], g["count"]) for g in groups][0] == ("Vague", 1)
    assert groups[-1]["count"] == 1 and groups[-1]["label"] != "Vague"  # the second answer wasn't placed by the AI
    assert stored[0]["source"] == "ai" and all(v is not None for v in graded.values())
    assert groups[0]["draft"] == "You describe what happens. Say why it works."


def test_the_same_answer_cannot_sit_in_two_groups(teacher, session, join, grouper):
    variant, q = three_open_answers(teacher, session, join, ["It prints.", "It loops."])
    grouper["r"] = {"groups": [
        {"answers": [1], "label": "A", "reason": "r", "feedback": "Think about what each object does."},
        {"answers": [1, 2], "label": "B", "reason": "r", "feedback": "Think about what each object does."},
    ]}
    groups, _, _ = drafted(session["id"], "open", variant)
    assert [g["count"] for g in groups] == [1, 1] and [g["label"] for g in groups][:2] == ["A", "B"]


def test_empty_groups_from_the_ai_are_dropped(teacher, session, join, grouper):
    variant, q = three_open_answers(teacher, session, join, ["It prints.", "It loops."])
    grouper["r"] = {"groups": [{"answers": [], "label": "A", "reason": "r", "feedback": "f"}, {"answers": [1, 2], "label": "B", "reason": "r", "feedback": "Try again."}]}
    groups, _, _ = drafted(session["id"], "open", variant)
    assert [(g["label"], g["count"]) for g in groups] == [("B", 2)]


def test_ai_drafts_that_copy_the_model_answer_or_run_long_are_replaced(teacher, session, join, grouper):
    variant, q = three_open_answers(teacher, session, join, ["It prints.", "It loops."])
    grouper["r"] = {"groups": [
        {"answers": [1], "label": "A", "reason": "r", "feedback": q["model_answer"]},
        {"answers": [2], "label": "B", "reason": "r", "feedback": "word " * 80},
    ]}
    groups, _, _ = drafted(session["id"], "open", variant)
    assert all(q["model_answer"] not in g["draft"] and len(g["draft"].split()) <= 40 and g["draft"] for g in groups)
    assert [g["label"] for g in groups] == ["A", "B"]  # the AI's grouping stays, only the draft is replaced


def code_students(teacher, session, join, n=5):
    tasks_part(teacher, session)
    by_variant = {}
    for _ in range(n):
        c = join()
        pos, variant, q = slot(c, "code", "teacher_ai")
        c.get(f"/api/tasks/{pos}")
        by_variant.setdefault(variant, []).append((c, pos))
    variant, group = next((v, g) for v, g in by_variant.items() if len(g) >= 2)
    return variant, group, BUILTIN["tasks"]["code"][variant]


def fake_runner(monkeypatch, q):
    """Passes the real solution, fails to compile on BAD, fails the first test on FAIL, is unavailable otherwise."""
    def run(exercise, code):
        names = [t[0] for t in exercise["tests"]]
        if q["solution"] in code:
            return {"status": "passed", "tests": [{"name": n, "passed": True, "message": None} for n in names], "compile_error": None, "output": ""}
        if "BAD" in code:
            return {"status": "compile_error", "tests": [{"name": n, "passed": False, "message": None} for n in names],
                    "compile_error": "line 7: ; expected\nline 8: other", "output": ""}
        if "FAIL" in code:
            return {"status": "failed", "tests": [{"name": n, "passed": i > 0, "message": "no"} for i, n in enumerate(names)],
                    "compile_error": None, "output": ""}
        raise runner.RunnerUnavailable("no C#")

    monkeypatch.setattr(runner, "run", run)


def test_offline_code_groups_by_last_run_status(teacher, session, join, monkeypatch):
    variant, group, q = code_students(teacher, session, join, 13)
    assert len(group) == 13  # every student gets the question in its mode
    group = group[:4]
    fake_runner(monkeypatch, q)
    lines = [q["solution"], "return BAD;", "return FAIL;", "return nothing;"]
    for (c, pos), line in zip(group, lines):
        assert c.post(f"/api/tasks/{pos}/submit", json={"line": line}).status_code == 200
    groups, stored, graded = drafted(session["id"], "code", variant)
    first_test = q["tests"][0][0]
    assert [g["label"] for g in groups] == ["Passes every test", "Compile error: ; expected", f"Fails {first_test}", "Not run"]
    assert [g["count"] for g in groups] == [1, 1, 1, 1]
    for g in groups:
        assert g["reason"] and g["draft"] and q["solution"] not in g["draft"]
    assert len(graded) == 4 and all(v is not None for v in graded.values())
    assert groups[2]["draft"] == q["hints"][0]


def test_identical_outcomes_share_a_group(teacher, session, join, monkeypatch):
    variant, group, q = code_students(teacher, session, join, 13)
    fake_runner(monkeypatch, q)
    for (c, pos), line in zip(group, ["return FAIL;", "return FAIL2;", q["solution"], "return FAIL;"]):
        c.post(f"/api/tasks/{pos}/submit", json={"line": line})
    groups, _, _ = drafted(session["id"], "code", variant)
    assert sorted((g["label"], g["count"]) for g in groups) == sorted([("Passes every test", 1), (f"Fails {q['tests'][0][0]}", 3)])


def test_ai_draft_with_the_solution_line_is_replaced(teacher, session, join, grouper, monkeypatch):
    variant, group, q = code_students(teacher, session, join, 5)
    fake_runner(monkeypatch, q)
    (c, pos) = group[0]
    c.post(f"/api/tasks/{pos}/submit", json={"line": "return FAIL;"})
    grouper["r"] = {"groups": [{"answers": [1], "label": "Close", "reason": "r", "feedback": f"Try this instead: {q['solution']}"}]}
    groups, stored, _ = drafted(session["id"], "code", variant)
    assert groups[0]["label"] == "Close" and q["solution"] not in groups[0]["draft"] and groups[0]["draft"]
    assert q["hints"][0] == groups[0]["draft"]  # the offline draft for a failing line is the task's first hint


# ---- concurrent drafts, the 40-word limit -----------------------------------------------


def test_a_draft_that_races_another_leaves_each_answer_in_exactly_one_group(teacher, session, join, monkeypatch):
    variant, q = three_open_answers(teacher, session, join, ["It prints.", "It loops."])
    real = feedback._offline_groups
    inner = {}

    def racing(q_, type_, answers):
        groups = real(q_, type_, answers)
        if not inner:  # while this request is still grouping, a second one runs to the end
            inner["started"] = True
            inner["groups"], _, _ = drafted(session["id"], "open", variant)
        return groups

    monkeypatch.setattr(feedback, "_offline_groups", racing)
    outer, stored, graded = drafted(session["id"], "open", variant)
    assert sum(g["count"] for g in inner["groups"]) == 2
    assert outer == []  # everything it grouped had been taken
    members = [m for r in stored for m in json.loads(r["members"])]
    assert sorted(members) == sorted(graded) and len(members) == len(set(members)) == 2
    assert set(graded.values()) == {r["id"] for r in stored}


def test_a_race_that_takes_only_some_answers_keeps_the_rest(teacher, session, join, monkeypatch):
    variant, q = three_open_answers(teacher, session, join, ["It prints.", "It loops."])
    with db.transaction() as conn:
        first = conn.execute("SELECT MIN(id) FROM submissions").fetchone()[0]
        cur = conn.execute(
            "INSERT INTO feedback_groups (session_id, type, variant, label, reason, draft, members, status, source, created_at) "
            "VALUES (?, 'open', ?, 'Taken', 'r', 'd', ?, 'draft', 'offline', 0)", (session["id"], variant, json.dumps([first])),
        )
        real = feedback._offline_groups

    def racing(q_, type_, answers):
        groups = real(q_, type_, answers)
        with db.transaction() as c2:  # another request claims the first answer while this one groups
            c2.execute("UPDATE submissions SET feedback_group = ? WHERE id = ?", (cur.lastrowid, first))
        return groups

    monkeypatch.setattr(feedback, "_offline_groups", racing)
    groups, stored, graded = drafted(session["id"], "open", variant)
    assert sum(g["count"] for g in groups) == 1
    assert graded[first] == cur.lastrowid and all(v is not None for v in graded.values())


def test_a_member_in_two_groups_is_messaged_once(teacher, session, join):
    variant, q = three_open_answers(teacher, session, join, ["It prints.", "It loops."])
    groups, stored, graded = drafted(session["id"], "open", variant)
    with db.transaction() as conn:  # a duplicate group from before the fix: same member, claimed by the first group
        member = json.loads(stored[0]["members"])[0]
        dup = conn.execute(
            "INSERT INTO feedback_groups (session_id, type, variant, label, reason, draft, members, status, source, created_at) "
            "VALUES (?, 'open', ?, 'Dup', 'r', 'd', ?, 'draft', 'offline', 0)", (session["id"], variant, json.dumps([member])),
        ).lastrowid
        feedback.send_group(conn, stored[0]["id"], "Once.")
        feedback.send_group(conn, dup, "Twice.")
        n = conn.execute("SELECT COUNT(*) FROM messages WHERE kind = 'feedback'").fetchone()[0]
        total = len(json.loads(stored[0]["members"]))
    assert n == total


def test_drafts_are_at_most_forty_words(teacher, session, join, grouper):
    variant, q = three_open_answers(teacher, session, join, ["It prints.", "It loops."])
    forty, forty_one = " ".join(["word"] * 40), " ".join(["word"] * 41)
    grouper["r"] = {"groups": [
        {"answers": [1], "label": "A", "reason": "r", "feedback": forty},
        {"answers": [2], "label": "B", "reason": "r", "feedback": forty_one},
    ]}
    groups, stored, _ = drafted(session["id"], "open", variant)
    assert groups[0]["draft"] == forty and stored[0]["source"] == "ai"
    assert groups[1]["draft"] != forty_one and len(groups[1]["draft"].split()) <= 40 and stored[1]["source"] == "offline"


def test_a_help_draft_over_forty_words_falls_back_to_the_hint(teacher, session, join, monkeypatch):
    tasks_part(teacher, session)
    s = join()
    pos, _, q = slot(s, "code", "ask_teacher")
    s.post(f"/api/tasks/{pos}/help", json={"message": "stuck"})
    with db.transaction() as conn:
        hid = conn.execute("SELECT id FROM help_requests").fetchone()["id"]
        monkeypatch.setattr(ai, "available", lambda: True)
        monkeypatch.setattr(ai, "complete", lambda *a, **k: " ".join(["word"] * 41))
        assert feedback.help_draft(conn, hid) == q["hints"][0]
        monkeypatch.setattr(ai, "complete", lambda *a, **k: " ".join(["word"] * 40))
        assert feedback.help_draft(conn, hid) == " ".join(["word"] * 40)


# ---- a new attempt: the model sees what it said last time ------------------------------


@pytest.fixture()
def replies(monkeypatch):
    box = {"r": [], "sent": []}
    monkeypatch.setattr(ai, "available", lambda: True)

    def complete(system, user, *a, **k):
        box["sent"].append(json.loads(user))
        return json.dumps(box["r"].pop(0))

    monkeypatch.setattr(ai, "complete", complete)
    return box


EARLIER = {"answer": "It holds methods.", "feedback": "You say what an interface holds. Why would you pick one over a class?"}


def test_open_feedback_sends_the_earlier_answer_and_comment(replies):
    replies["r"] = [{"verdict": "solid", "feedback": "Better: you now say why, so many classes can share one contract."}]
    feedback.open_feedback(Q, "It is a contract many classes can share.", previous=EARLIER)
    assert replies["sent"][0]["previous_attempt"] == {"student_answer": "It holds methods.", "your_feedback": EARLIER["feedback"]}


def test_open_feedback_that_repeats_itself_is_asked_for_again(replies):
    replies["r"] = [
        {"verdict": "partly", "feedback": "You say what an interface holds. Why would you pick one over a class?"},
        {"verdict": "partly", "feedback": "You added that it has no code. What does a class get from promising an interface?"},
    ]
    out = feedback.open_feedback(Q, "It holds methods with no code.", previous=EARLIER)
    assert out["feedback"].startswith("You added that it has no code.")
    assert replies["sent"][1]["your_draft_repeated_your_earlier_feedback"] is True
