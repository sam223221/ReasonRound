import os

import pytest

from backend import lessons, runner

pytestmark = pytest.mark.skipif(os.environ.get("RUN_CODE_TESTS") != "1", reason="set RUN_CODE_TESTS=1 with Docker or the .NET SDK")

CODE_QUESTIONS = lessons.BUILTIN["tasks"]["code"]


def fill(q, line):
    """The question's code with its gap line replaced by `line` (kept at the gap's indentation)."""
    out = []
    for text in q["code"].splitlines():
        if text.strip() == lessons.GAP_MARK:
            indent = text[: len(text) - len(text.lstrip())]
            out += [indent + part for part in line.splitlines()] if line else []
        else:
            out.append(text)
    return "\n".join(out) + "\n"


@pytest.mark.parametrize("q", CODE_QUESTIONS, ids=[q["title"] for q in CODE_QUESTIONS])
def test_reference_solution_passes_and_an_empty_gap_does_not(q):
    assert runner.run(q, fill(q, q["solution"]))["status"] == "passed"
    assert runner.run(q, fill(q, ""))["status"] in ("failed", "compile_error")


def test_the_starter_program_runs_and_shows_the_bug():
    result = runner.run_program(lessons.BUILTIN["coding"]["code"])
    assert result["compiled"], result["compile_error"]
    assert result["output"].splitlines() == ["Circle: 12.57", "Square: 0.00", "Circle: 3.14"]


def test_student_output_cannot_fake_a_pass():
    q = CODE_QUESTIONS[0]
    fake = fill(q, 'public double Area() { Console.WriteLine("PASS\\t3 by 4"); return 0; }')
    assert not runner.run(q, fake)["tests"][0]["passed"]


def test_infinite_loop_times_out():
    q = CODE_QUESTIONS[0]
    looping = fill(q, "public double Area() { while (true) { } }")
    assert runner.run(q, looping)["status"] == "timeout"
