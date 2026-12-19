WHO_SPEAKS = {
    "prompt": "What does this print?",
    "code": (
        "Animal visitor = new Fox();\n"
        "Console.WriteLine(visitor.Speak());\n\n"
        "class Animal\n{\n    public virtual string Speak() { return \"Hello\"; }\n}\n\n"
        "class Fox : Animal\n{\n    public override string Speak() { return \"Ring-ding!\"; }\n}"
    ),
    "options": ["Hello", "Ring-ding!", "Animal", "Compilation error"],
    "answer": "Ring-ding!",
    "misconceptions": {
        "Hello": "Thinks the variable's declared type decides which method runs.",
        "Animal": "Confuses the method's result with the name of the class.",
        "Compilation error": "Thinks an Animal variable can't hold a Fox.",
    },
    "key_ideas": ["override", "virtual", "object", "runtime", "actual type", "fox"],
    "explanation": "The variable's type is Animal, but the object is a Fox. `Speak` is `virtual` and Fox `override`s it, so C# runs the Fox version.",
}


import json

import pytest


@pytest.fixture()
def reply(monkeypatch):
    """The model's next answer: a dict (sent as JSON), a raw string, or an exception to raise."""
    from backend import ai, config

    box = {}
    monkeypatch.setattr(config, "AI_PROVIDER", "local")

    def complete(*a, **k):
        if isinstance(box["r"], Exception):
            raise box["r"]
        return box["r"] if isinstance(box["r"], str) else json.dumps(box["r"])

    monkeypatch.setattr(ai, "complete", complete)
    return box


def test_a_wrong_pick_is_never_praised(reply):
    from backend import reasoning

    # A model that praises everything, like a small model sometimes does.
    reply["r"] = {"verdict": "solid", "feedback": "Great thinking!"}
    wrong = reasoning.feedback(WHO_SPEAKS, "Hello", "the declared type wins")
    assert wrong["source"] == "notes" and wrong["verdict"] == "off"


def test_a_right_pick_keeps_the_ai_verdict_without_a_key_idea_word(reply):
    from backend import reasoning

    # Right in the student's own words, with none of the teacher's key-idea words in it.
    reply["r"] = {"assessment": "Sees that the made object decides.", "verdict": "solid", "feedback": "Right: what you made with new decides which version runs."}
    out = reasoning.feedback(WHO_SPEAKS, "Ring-ding!", "it runs the one from what you made with new")
    assert out == {"verdict": "solid", "feedback": "Right: what you made with new decides which version runs.", "source": "ai"}


def test_a_wrong_pick_keeps_the_ai_text_as_off_when_the_model_says_partly(reply):
    from backend import reasoning

    # No teacher note for this option, so before, the student got no feedback at all.
    bare = {**WHO_SPEAKS, "misconceptions": {}}
    reply["r"] = {"verdict": "partly", "feedback": "The variable says Animal, but look at what new created."}
    out = reasoning.feedback(bare, "Hello", "it is an Animal variable")
    assert out == {"verdict": "off", "feedback": "The variable says Animal, but look at what new created.", "source": "ai"}


def test_solid_feedback_asks_for_nothing_more(reply):
    from backend import reasoning

    reply["r"] = {"verdict": "solid", "feedback": "Nice: the object decides which version runs. Think about why the variable's type doesn't matter here. Can you say what override does?"}
    out = reasoning.feedback(WHO_SPEAKS, "Ring-ding!", "the object is a Fox so the Fox one runs")
    assert out["feedback"] == "Nice: the object decides which version runs."


def test_solid_feedback_that_is_only_a_nudge_becomes_a_plain_confirmation(reply):
    from backend import reasoning

    reply["r"] = {"verdict": "solid", "feedback": "Consider what override adds here."}
    out = reasoning.feedback(WHO_SPEAKS, "Ring-ding!", "the object is a Fox so the Fox one runs")
    assert out["verdict"] == "solid" and out["source"] == "ai"
    assert "?" not in out["feedback"] and not out["feedback"].startswith("Consider")


def test_partly_feedback_keeps_its_question(reply):
    from backend import reasoning

    reply["r"] = {"verdict": "partly", "feedback": "You picked right. What decides which Speak runs?"}
    out = reasoning.feedback(WHO_SPEAKS, "Ring-ding!", "it just does")
    assert out["feedback"] == "You picked right. What decides which Speak runs?"


def test_the_teacher_note_answers_when_the_model_is_down(reply):
    from backend import ai, reasoning

    reply["r"] = ai.SummaryError("down")
    assert reasoning.feedback(WHO_SPEAKS, "Hello", "x")["source"] == "notes"


@pytest.mark.parametrize("text", [
    "Right: Fox's own Speak runs. One small slip: Speak is virtual, not abstract.",
    "What you describe is exactly it: the object decides.",
    "Right. But note that the variable's type is still Animal.",
])
def test_solid_feedback_keeps_a_slip_and_plain_statements(reply, text):
    from backend import reasoning

    reply["r"] = {"verdict": "solid", "feedback": text}
    assert reasoning.feedback(WHO_SPEAKS, "Ring-ding!", "the object is a Fox so the Fox one runs")["feedback"] == text


# ---- a new attempt: the model sees what it said last time ------------------------------


@pytest.fixture()
def replies(monkeypatch):
    """The model's answers in order (dicts sent as JSON), and the user messages it was sent."""
    from backend import ai, config

    box = {"r": [], "sent": []}
    monkeypatch.setattr(config, "AI_PROVIDER", "local")

    def complete(system, user, *a, **k):
        box["sent"].append(json.loads(user))
        return json.dumps(box["r"].pop(0))

    monkeypatch.setattr(ai, "complete", complete)
    return box


EARLIER = {"pick": "Ring-ding!", "reason": "it is the fox", "feedback": "Right pick. What decides which Speak runs: the variable or the object?"}


def test_the_model_sees_its_earlier_comment_and_the_earlier_reason(replies):
    from backend import reasoning

    replies["r"] = [{"verdict": "solid", "feedback": "Now you've said it: the object made with new decides."}]
    reasoning.feedback(WHO_SPEAKS, "Ring-ding!", "the object made with new decides", previous=EARLIER)
    earlier = replies["sent"][0]["previous_attempt"]
    assert earlier == {"student_pick": "Ring-ding!", "student_reason": "it is the fox", "your_feedback": EARLIER["feedback"]}


def test_a_first_attempt_sends_no_earlier_attempt(replies):
    from backend import reasoning

    replies["r"] = [{"verdict": "solid", "feedback": "Right: the object decides."}]
    reasoning.feedback(WHO_SPEAKS, "Ring-ding!", "the object made with new decides")
    assert "previous_attempt" not in replies["sent"][0]


def test_a_comment_that_repeats_the_earlier_one_is_asked_for_again(replies):
    from backend import reasoning

    replies["r"] = [
        {"verdict": "partly", "feedback": "Right pick. What decides which Speak runs: the variable or the object?"},
        {"verdict": "partly", "feedback": "You still name the fox. Look at the line with new: which type is made there?"},
    ]
    out = reasoning.feedback(WHO_SPEAKS, "Ring-ding!", "because it's a fox", previous=EARLIER)
    assert out["feedback"] == "You still name the fox. Look at the line with new: which type is made there?"
    assert replies["sent"][1]["your_draft_repeated_your_earlier_feedback"] is True


def test_a_second_repeat_is_kept_rather_than_leaving_the_student_with_nothing(replies):
    from backend import reasoning

    same = {"verdict": "partly", "feedback": "Right pick. What decides which Speak runs: the variable or the object?"}
    replies["r"] = [same, same]
    out = reasoning.feedback(WHO_SPEAKS, "Ring-ding!", "fox", previous=EARLIER)
    assert out["feedback"] == same["feedback"] and len(replies["sent"]) == 2
