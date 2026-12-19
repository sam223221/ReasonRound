"""Lessons: the content of one lecture, and the hidden harness that checks code answers.

A lesson is plain JSON (see the lecture-session spec). The built-in one teaches interfaces and
polymorphism, so the app works the moment it starts. A session keeps a snapshot of its lesson,
so editing a lesson never changes a lecture that is already running.
"""

import copy
import json
import re
import secrets
from concurrent.futures import ThreadPoolExecutor

from . import db, slides

# The feedback modes ("conditions") each kind of task can run under. The teacher picks one per question
# (its `mode`); every student gets every question in that mode.
CONDITIONS = {
    "choice": ["plain", "explain", "explain_ai"],
    "open": ["teacher_only", "ai", "teacher_ai"],
    "code": ["no_help", "ai_hints", "ask_teacher", "teacher_ai"],
}
# A new question's mode: the one with AI and no waiting for the teacher.
DEFAULT_MODE = {"choice": "explain_ai", "open": "ai", "code": "ai_hints"}
MAX_QUESTIONS = 10  # per kind of task

# The one line of a code question that the student writes.
GAP_MARK = "// ___"

# Like a .NET project with ImplicitUsings, so students don't need using lines.
GLOBAL_USINGS = """global using System;
global using System.Collections.Generic;
global using System.Globalization;
global using System.Linq;
"""

HARNESS_PRELUDE = """public static class LeagueTests
{
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;

    static void Test(string name, string expected, Func<object> body)
    {
        try
        {
            var actual = Convert.ToString(body(), CultureInfo.InvariantCulture);
            if (expected == actual) Console.WriteLine("@@MARK@@PASS\\t" + name);
            else Console.WriteLine("@@MARK@@FAIL\\t" + name + "\\tExpected " + expected + " but got " + actual);
        }
        catch (Exception e)
        {
            Console.WriteLine("@@MARK@@FAIL\\t" + name + "\\t" + e.GetType().Name + ": " + e.Message);
        }
    }

    public static void Main()
    {
"""


def harness(exercise: dict, mark: str) -> str:
    """`mark` is a per-run token so student output can't imitate a test result."""

    def lit(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    body = "".join(
        f"        Test({lit(name)}, {lit(expected)}, () => {{ {code} }});\n"
        for name, code, expected in exercise["tests"]
    )
    return HARNESS_PRELUDE.replace("@@MARK@@", mark) + body + "    }\n}\n"


BUILTIN = {
    "id": "builtin-interfaces",
    "title": "Interfaces and polymorphism",
    "topic": "Interfaces",
    "coding": {
        "code": (
            "IShape[] shapes = { new Circle(2), new Square(3), new Circle(1) };\n"
            "\n"
            "foreach (IShape shape in shapes)\n"
            "{\n"
            "    Console.WriteLine($\"{shape.Name}: {shape.Area():F2}\");\n"
            "}\n"
            "\n"
            "interface IShape\n"
            "{\n"
            "    string Name { get; }\n"
            "    double Area();\n"
            "}\n"
            "\n"
            "class Circle : IShape\n"
            "{\n"
            "    private double radius;\n"
            "\n"
            "    public Circle(double radius)\n"
            "    {\n"
            "        this.radius = radius;\n"
            "    }\n"
            "\n"
            "    public string Name => \"Circle\";\n"
            "\n"
            "    public double Area()\n"
            "    {\n"
            "        return Math.PI * radius * radius;\n"
            "    }\n"
            "}\n"
            "\n"
            "class Square : IShape\n"
            "{\n"
            "    private double side;\n"
            "\n"
            "    public Square(double side)\n"
            "    {\n"
            "        this.side = side;\n"
            "    }\n"
            "\n"
            "    public string Name => \"Square\";\n"
            "\n"
            "    public double Area()\n"
            "    {\n"
            "        return 0;\n"
            "    }\n"
            "}\n"
        ),
    },
    "tasks": {
        "choice": [
            {
                "title": "One variable, two objects",
                "prompt": "What does this program print?",
                "code": (
                    "INoise noise = new Cat();\n"
                    "noise = new Cow();\n"
                    "Console.WriteLine(noise.Sound());\n"
                    "\n"
                    "interface INoise\n"
                    "{\n"
                    "    string Sound();\n"
                    "}\n"
                    "\n"
                    "class Cat : INoise\n"
                    "{\n"
                    "    public string Sound() { return \"Meow\"; }\n"
                    "}\n"
                    "\n"
                    "class Cow : INoise\n"
                    "{\n"
                    "    public string Sound() { return \"Moo\"; }\n"
                    "}"
                ),
                "options": ["Meow", "Moo", "MeowMoo", "Compilation error"],
                "answer": "Moo",
                "misconceptions": {
                    "Meow": "Thinks the variable keeps the first object it was given, or that the declared type decides what runs.",
                    "MeowMoo": "Thinks assigning a second object adds to the first instead of replacing which object the variable points at.",
                    "Compilation error": "Thinks a variable of an interface type may only ever hold one class.",
                },
                "key_ideas": ["interface", "variable", "points", "object", "reassign", "cow", "replace"],
                "explanation": "`noise` has the type INoise, so it can point at any object that implements INoise. The second line makes it point at a Cow, and `Sound()` runs the version in the object it points at right now.",
            },
            {
                "title": "A promise left half kept",
                "prompt": "What happens when you build and run this program?",
                "code": (
                    "Console.WriteLine(\"Starting\");\n"
                    "IGreeter greeter = new Robot();\n"
                    "Console.WriteLine(greeter.Greet());\n"
                    "\n"
                    "interface IGreeter\n"
                    "{\n"
                    "    string Greet();\n"
                    "    string Farewell();\n"
                    "}\n"
                    "\n"
                    "class Robot : IGreeter\n"
                    "{\n"
                    "    public string Greet() { return \"Beep\"; }\n"
                    "}"
                ),
                "options": [
                    "It prints Beep",
                    "It prints Starting, then Beep",
                    "It prints Starting, then crashes when Farewell is missing",
                    "It does not compile",
                ],
                "answer": "It does not compile",
                "misconceptions": {
                    "It prints Beep": "Thinks only the members the program actually calls need to exist.",
                    "It prints Starting, then Beep": "Thinks a missing interface member is only a problem if someone calls it.",
                    "It prints Starting, then crashes when Farewell is missing": "Thinks missing interface members are found while the program runs, not when it is compiled.",
                },
                "key_ideas": ["every member", "implement", "contract", "interface", "compile", "farewell", "promise"],
                "explanation": "A class that lists an interface promises to implement every member of it. Robot has no `Farewell()`, so the compiler stops before anything runs, even though the program never calls it.",
            },
            {
                "title": "Adding up through the interface",
                "prompt": "What does this program print?",
                "code": (
                    "List<IShape> shapes = new List<IShape> { new Square(2), new Square(3) };\n"
                    "\n"
                    "double total = 0;\n"
                    "foreach (IShape shape in shapes)\n"
                    "{\n"
                    "    total += shape.Area();\n"
                    "}\n"
                    "Console.WriteLine(total);\n"
                    "\n"
                    "interface IShape\n"
                    "{\n"
                    "    double Area();\n"
                    "}\n"
                    "\n"
                    "class Square : IShape\n"
                    "{\n"
                    "    private double side;\n"
                    "    public Square(double side) { this.side = side; }\n"
                    "    public double Area() { return side * side; }\n"
                    "}"
                ),
                "options": ["5", "13", "25", "Compilation error"],
                "answer": "13",
                "misconceptions": {
                    "5": "Adds up the side lengths instead of calling Area() on each shape.",
                    "25": "Adds the sides first and squares the sum, instead of squaring each side and adding the areas.",
                    "Compilation error": "Thinks a list of an interface type can't hold the classes that implement it.",
                },
                "key_ideas": ["area", "each", "loop", "square", "interface", "4", "9"],
                "explanation": "The loop calls `Area()` on every IShape. The first Square gives 2 * 2 = 4, the second 3 * 3 = 9, and the total is 13.",
            },
        ],
        "open": [
            {
                "title": "What the loop does not need to know",
                "prompt": "The loop below prints the area of every shape in the array. It never says whether a shape is a Circle or a Square. Explain in your own words how that works and why it is useful.",
                "code": (
                    "IShape[] shapes = { new Circle(2), new Square(3) };\n"
                    "\n"
                    "foreach (IShape shape in shapes)\n"
                    "{\n"
                    "    Console.WriteLine(shape.Area());\n"
                    "}\n"
                    "\n"
                    "interface IShape\n"
                    "{\n"
                    "    double Area();\n"
                    "}\n"
                    "\n"
                    "class Circle : IShape\n"
                    "{\n"
                    "    private double radius;\n"
                    "    public Circle(double radius) { this.radius = radius; }\n"
                    "    public double Area() { return Math.PI * radius * radius; }\n"
                    "}\n"
                    "\n"
                    "class Square : IShape\n"
                    "{\n"
                    "    private double side;\n"
                    "    public Square(double side) { this.side = side; }\n"
                    "    public double Area() { return side * side; }\n"
                    "}"
                ),
                "model_answer": "The array holds IShape variables, and both Circle and Square implement IShape, so each one is guaranteed to have an Area() method. The loop only calls Area() through the interface, and each object runs its own version. That means you can add a new shape later without changing the loop.",
                "key_ideas": ["interface", "area", "implements", "each object", "own version", "new shape", "without changing"],
            },
            {
                "title": "Which Area runs?",
                "prompt": "When the loop calls shape.Area(), how does the program know whether to run the Circle version or the Square version?",
                "code": (
                    "IShape[] shapes = { new Circle(1), new Square(2) };\n"
                    "\n"
                    "foreach (IShape shape in shapes)\n"
                    "{\n"
                    "    Console.WriteLine(shape.Area());\n"
                    "}\n"
                    "\n"
                    "interface IShape\n"
                    "{\n"
                    "    double Area();\n"
                    "}\n"
                    "\n"
                    "class Circle : IShape\n"
                    "{\n"
                    "    private double radius;\n"
                    "    public Circle(double radius) { this.radius = radius; }\n"
                    "    public double Area() { return Math.PI * radius * radius; }\n"
                    "}\n"
                    "\n"
                    "class Square : IShape\n"
                    "{\n"
                    "    private double side;\n"
                    "    public Square(double side) { this.side = side; }\n"
                    "    public double Area() { return side * side; }\n"
                    "}"
                ),
                "model_answer": "The variable has the type IShape, but the object it points at is a Circle or a Square. When the call runs, C# looks at the actual object and runs the Area() method of its class. This is polymorphism: one call, different behaviour depending on the object.",
                "key_ideas": ["actual object", "runtime", "polymorphism", "its own class", "type of the object", "one call"],
            },
            {
                "title": "Design an interface",
                "prompt": "A game has Player and Enemy classes, and both can take damage. Describe an interface you would add, which members it needs, and one thing it makes easier.",
                "model_answer": "For example an interface IDamageable with a method TakeDamage(int amount) and maybe a property Health. Player and Enemy both implement it. A weapon or trap can then work with any IDamageable without caring whether it hits a player or an enemy, and a list of IDamageable can hold both.",
                "key_ideas": ["interface", "takedamage", "implement", "both", "health", "list", "without caring"],
            },
        ],
        "code": [
            {
                "title": "Keep the promise",
                "prompt": "Rectangle promises to be an IShape. Write the missing member so that Area() returns width times height.",
                "code": (
                    "interface IShape\n"
                    "{\n"
                    "    double Area();\n"
                    "}\n"
                    "\n"
                    "class Rectangle : IShape\n"
                    "{\n"
                    "    private double width;\n"
                    "    private double height;\n"
                    "\n"
                    "    public Rectangle(double width, double height)\n"
                    "    {\n"
                    "        this.width = width;\n"
                    "        this.height = height;\n"
                    "    }\n"
                    "\n"
                    "    // ___\n"
                    "}\n"
                ),
                "solution": "public double Area() { return width * height; }",
                "tests": [
                    ["3 by 4", "IShape shape = new Rectangle(3, 4); return shape.Area();", "12"],
                    ["2.5 by 2", "IShape shape = new Rectangle(2.5, 2); return shape.Area();", "5"],
                    ["A flat rectangle", "IShape shape = new Rectangle(0, 5); return shape.Area();", "0"],
                ],
                "hints": [
                    "The interface lists a method called Area. Your class needs a method with that exact name and return type.",
                    "The method has to be public, and it can use the fields width and height.",
                ],
            },
            {
                "title": "Ask each speaker",
                "prompt": "Chorus goes through an array of speakers it knows only as ISpeaker. Write the line that adds what each speaker says to the result.",
                "code": (
                    "interface ISpeaker\n"
                    "{\n"
                    "    string Speak();\n"
                    "}\n"
                    "\n"
                    "class Dog : ISpeaker\n"
                    "{\n"
                    "    public string Speak() { return \"Woof\"; }\n"
                    "}\n"
                    "\n"
                    "class Duck : ISpeaker\n"
                    "{\n"
                    "    public string Speak() { return \"Quack\"; }\n"
                    "}\n"
                    "\n"
                    "class Chorus\n"
                    "{\n"
                    "    public string Sing(ISpeaker[] speakers)\n"
                    "    {\n"
                    "        string result = \"\";\n"
                    "        foreach (ISpeaker speaker in speakers)\n"
                    "        {\n"
                    "            // ___\n"
                    "        }\n"
                    "        return result;\n"
                    "    }\n"
                    "}\n"
                ),
                "solution": "result += speaker.Speak();",
                "tests": [
                    ["A dog and a duck", "return new Chorus().Sing(new ISpeaker[] { new Dog(), new Duck() });", "WoofQuack"],
                    ["Two ducks and a dog", "return new Chorus().Sing(new ISpeaker[] { new Duck(), new Duck(), new Dog() });", "QuackQuackWoof"],
                    ["Nobody to ask", "return new Chorus().Sing(new ISpeaker[] { });", ""],
                ],
                "hints": [
                    "Inside the loop, speaker is an ISpeaker. What can you call on it?",
                    "Call Speak() on speaker and add the text it returns to result.",
                ],
            },
            {
                "title": "Pay the manager more",
                "prompt": "A Manager is paid like any Employee plus a bonus. Write the line that makes Pay() on a Manager include the bonus, even when it is called through an Employee variable.",
                "code": (
                    "class Employee\n"
                    "{\n"
                    "    public virtual double Pay()\n"
                    "    {\n"
                    "        return 2000;\n"
                    "    }\n"
                    "}\n"
                    "\n"
                    "class Manager : Employee\n"
                    "{\n"
                    "    private double bonus;\n"
                    "\n"
                    "    public Manager(double bonus)\n"
                    "    {\n"
                    "        this.bonus = bonus;\n"
                    "    }\n"
                    "\n"
                    "    // ___\n"
                    "}\n"
                ),
                "solution": "public override double Pay() { return base.Pay() + bonus; }",
                "tests": [
                    ["Manager through an Employee variable", "Employee person = new Manager(500); return person.Pay();", "2500"],
                    ["Manager with another bonus", "return new Manager(250).Pay();", "2250"],
                    ["A plain Employee is unchanged", "return new Employee().Pay();", "2000"],
                ],
                "hints": [
                    "Employee.Pay is virtual, so a subclass can replace it. Which keyword does the subclass use for that?",
                    "Write public override double Pay(). To reuse the base salary, call base.Pay().",
                ],
            },
            {
                "title": "Score from a property",
                "prompt": "IScorer promises a Points property that can be read. Write the property so that a goal is worth 3 points and an assist 1.",
                "code": (
                    "interface IScorer\n"
                    "{\n"
                    "    int Points { get; }\n"
                    "}\n"
                    "\n"
                    "class Player : IScorer\n"
                    "{\n"
                    "    private int goals;\n"
                    "    private int assists;\n"
                    "\n"
                    "    public Player(int goals, int assists)\n"
                    "    {\n"
                    "        this.goals = goals;\n"
                    "        this.assists = assists;\n"
                    "    }\n"
                    "\n"
                    "    // ___\n"
                    "}\n"
                ),
                "solution": "public int Points { get { return goals * 3 + assists; } }",
                "tests": [
                    ["2 goals and 1 assist", "IScorer scorer = new Player(2, 1); return scorer.Points;", "7"],
                    ["5 goals and 2 assists", "IScorer scorer = new Player(5, 2); return scorer.Points;", "17"],
                    ["No goals, no assists", "IScorer scorer = new Player(0, 0); return scorer.Points;", "0"],
                ],
                "hints": [
                    "A property that can only be read has a get block and returns a value, like a method without parentheses.",
                    "Inside the get block, return a number built from goals and assists. A goal counts three times as much as an assist.",
                ],
            },
        ],
    },
}


# Prepared live-coding examples: the first one is also `coding.code`, for older readers.
MAX_EXAMPLES = 20
MAX_PROGRAM_CHARS = 50_000
EXAMPLE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_EXAMPLE_TITLE = 100


def normalize(lesson: dict) -> dict:
    """A copy of the lesson whose `coding` has an ordered `examples` list and whose `coding.code` is
    the first example. A lesson from before examples becomes one example, "example-1". Its `presentation`
    is {"deck", "name", "count"} for the slides it was given, and None for a lesson without any."""
    lesson = copy.deepcopy(lesson)
    _modes(lesson)
    deck = lesson.get("presentation")
    lesson["presentation"] = {k: deck.get(k) for k in ("deck", "name", "count")} if isinstance(deck, dict) else None
    coding = lesson.get("coding")
    if not isinstance(coding, dict):
        return lesson
    examples = coding.get("examples")
    if isinstance(examples, list) and examples and isinstance(examples[0], dict) and isinstance(examples[0].get("code"), str):
        coding["code"] = examples[0]["code"]
    elif "examples" not in coding:
        coding["examples"] = [{"id": "example-1", "title": "Example 1", "code": coding.get("code") if isinstance(coding.get("code"), str) else ""}]
    return lesson


def _modes(lesson: dict) -> None:
    """Gives every question a `mode`. A lesson from before modes had one question per condition, in the
    order of CONDITIONS, so its questions keep the conditions they had; any other question gets the default."""
    tasks = lesson.get("tasks")
    if not isinstance(tasks, dict):
        return
    for kind, modes in CONDITIONS.items():
        qs = tasks.get(kind)
        if not isinstance(qs, list):
            continue
        legacy = len(qs) == len(modes) and not any(isinstance(q, dict) and "mode" in q for q in qs)
        for i, q in enumerate(qs):
            if isinstance(q, dict) and "mode" not in q:
                q["mode"] = modes[i] if legacy else DEFAULT_MODE[kind]


def examples(lesson: dict) -> list[dict]:
    return normalize(lesson)["coding"]["examples"]


def counts(lesson: dict) -> dict:
    return {t: len(lesson["tasks"].get(t) or []) for t in CONDITIONS}


def _saved(conn, archived: bool = False) -> list[dict]:
    rows = conn.execute(
        f"SELECT id, data FROM lessons WHERE archived_at IS {'NOT ' if archived else ''}NULL ORDER BY created_at, id"
    ).fetchall()
    return [{**normalize(json.loads(r["data"])), "id": r["id"], "builtin": False, "archived": archived} for r in rows]


def _builtin() -> dict:
    return {**normalize(BUILTIN), "builtin": True, "archived": False}


def all_lessons(conn, archived: bool = False) -> list[dict]:
    """The built-in lesson first, then the teacher's own, each the full lesson plus `builtin` and `archived`.
    With `archived`, only the teacher's archived lessons (the built-in one is never archived)."""
    return _saved(conn, archived=True) if archived else [_builtin(), *_saved(conn)]


def get(conn, lesson_id: str) -> dict | None:
    if lesson_id == BUILTIN["id"]:
        return _builtin()
    row = conn.execute("SELECT id, data, archived_at FROM lessons WHERE id = ?", (lesson_id,)).fetchone()
    return {**normalize(json.loads(row["data"])), "id": row["id"], "builtin": False, "archived": row["archived_at"] is not None} if row else None


# ---- gap tasks ---------------------------------------------------------------


def _gap_lines(code: str) -> list[int]:
    return [i for i, line in enumerate(code.split("\n")) if line.strip() == GAP_MARK]


def split_gap(code: str) -> tuple[str, str, str]:
    """(before, indent, after) around the gap line. `before` ends with a newline (or is empty) and
    `after` starts with one (or is empty), so before + text + after is the whole file again."""
    gaps = _gap_lines(code)
    if len(gaps) != 1:
        raise ValueError(f"Expected exactly one {GAP_MARK} line, found {len(gaps)}.")
    lines = code.split("\n")
    gap = lines[gaps[0]]
    before = "".join(l + "\n" for l in lines[: gaps[0]])
    after = "".join("\n" + l for l in lines[gaps[0] + 1 :])
    return before, gap[: len(gap) - len(gap.lstrip())], after


def fill_gap(code: str, line: str) -> str:
    """Puts `line` (one or a few lines) where the gap is, indented like the gap."""
    before, indent, after = split_gap(code)
    body = "\n".join(indent + l if l.strip() else "" for l in line.strip("\n").replace("\r\n", "\n").split("\n"))
    return before + body + after


def code_exercise(q: dict, key: str) -> dict:
    """A code question in the shape `runner.run` and the hint code take."""
    return {
        "id": key,
        "kind": "code",
        "prompt": q["prompt"],
        "hints": list(q.get("hints") or []),
        "starter": fill_gap(q["code"], ""),
        "solution": fill_gap(q["code"], q["solution"]),
        "tests": list(q["tests"]),
        "concept": q.get("title", ""),
    }


# ---- validation --------------------------------------------------------------


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _questions(lesson: dict, kind: str) -> list:
    tasks = lesson.get("tasks")
    qs = tasks.get(kind) if isinstance(tasks, dict) else None
    return qs if isinstance(qs, list) else []


def problems(lesson: dict) -> dict[str, str]:
    """Field path -> what is wrong, in words a teacher can act on. Empty when the lesson is valid."""
    p: dict[str, str] = {}
    if not _text(lesson.get("title")):
        p["title"] = "Give the lesson a title."
    if lesson.get("presentation") is not None and not _has_deck(lesson["presentation"]):
        p["presentation"] = "Upload the slides again."
    coding = lesson.get("coding")
    if isinstance(coding, dict) and "examples" in coding:
        p.update(_example_problems(coding["examples"]))
    elif not _text(coding.get("code") if isinstance(coding, dict) else None):
        p["coding.code"] = "Write the program you will live-code in the lecture."
    elif len(coding["code"]) > MAX_PROGRAM_CHARS:
        p["coding.code"] = f"Keep the program to {MAX_PROGRAM_CHARS:,} characters or fewer."
    tasks = lesson.get("tasks")
    for kind, modes in CONDITIONS.items():
        raw = tasks.get(kind) if isinstance(tasks, dict) else None
        if raw is not None and not isinstance(raw, list):
            p[f"tasks.{kind}"] = f"The {kind} questions should be a list."
            continue
        qs = raw or []
        if len(qs) > MAX_QUESTIONS:
            p[f"tasks.{kind}"] = f"Keep it to {MAX_QUESTIONS} {kind} questions or fewer. There are {len(qs)}."
        for i, q in enumerate(qs):
            at = f"tasks.{kind}.{i}"
            if not isinstance(q, dict):
                p[at] = "This question is empty."
                continue
            p.update({f"{at}.{k}": v for k, v in _question_problems(kind, q).items()})
            if "mode" in q and q["mode"] not in modes:
                p[f"{at}.mode"] = "Pick how students get feedback."
    return p


def _has_deck(presentation) -> bool:
    """Whether `presentation` names a deck that was uploaded and is still on this server."""
    return (
        isinstance(presentation, dict)
        and isinstance(presentation.get("name"), str)
        and isinstance(presentation.get("deck"), str)
        and slides.meta(presentation["deck"]) is not None
    )


def _example_problems(examples) -> dict[str, str]:
    if not isinstance(examples, list) or not examples:
        return {"coding.examples": "Add at least one live coding example."}
    if len(examples) > MAX_EXAMPLES:
        return {"coding.examples": f"Keep it to {MAX_EXAMPLES} examples or fewer. There are {len(examples)}."}
    p: dict[str, str] = {}
    seen: set[str] = set()
    for i, e in enumerate(examples):
        at = f"coding.examples.{i}"
        if not isinstance(e, dict):
            p[at] = "This example is empty."
            continue
        eid = e.get("id")
        if not isinstance(eid, str) or not EXAMPLE_ID.match(eid):
            p[f"{at}.id"] = "This example needs an id of letters, digits, - or _."
        elif eid in seen:
            p[f"{at}.id"] = "Two examples have the same id."
        else:
            seen.add(eid)
        title = _text(e.get("title"))
        if not title:
            p[f"{at}.title"] = "Give the example a name."
        elif len(title) > MAX_EXAMPLE_TITLE:
            p[f"{at}.title"] = f"Keep the name to {MAX_EXAMPLE_TITLE} characters or fewer."
        code = e.get("code")
        if not _text(code):
            p[f"{at}.code"] = "Write the program you will live-code in the lecture."
        elif len(code) > MAX_PROGRAM_CHARS:
            p[f"{at}.code"] = f"Keep the program to {MAX_PROGRAM_CHARS:,} characters or fewer."
    return p


def _question_problems(kind: str, q: dict) -> dict[str, str]:
    p: dict[str, str] = {}
    if not _text(q.get("prompt")):
        p["prompt"] = "Write the question students see."
    if kind == "choice":
        options = [_text(o) for o in q.get("options") or [] if isinstance(o, str)]
        options = [o for o in options if o]
        if len(options) < 2:
            p["options"] = "Add at least two answer options."
        elif len(set(options)) != len(options):
            p["options"] = "Two options are the same. Make each one different."
        elif _text(q.get("answer")) not in options:
            p["answer"] = "Mark which option is correct."
    elif kind == "open":
        if not _text(q.get("model_answer")):
            p["model_answer"] = "Write a model answer. It is what the feedback compares students' answers with."
    else:
        code = q.get("code") if isinstance(q.get("code"), str) else ""
        gaps = len(_gap_lines(code))
        if gaps == 0:
            p["code"] = f"Mark the line students write with {GAP_MARK} on a line of its own."
        elif gaps > 1:
            p["code"] = f"Only one line can be the gap, but {GAP_MARK} appears {gaps} times."
        solution = _text(q.get("solution"))
        if not solution:
            p["solution"] = "Write the line that fills the gap. It is checked against the tests."
        elif len(solution.splitlines()) > 5:
            p["solution"] = "The gap should be one line, or five at most. Make the task smaller."
        tests = q.get("tests")
        valid = [t for t in tests if isinstance(t, (list, tuple)) and len(t) == 3 and all(isinstance(x, str) for x in t)] if isinstance(tests, list) else []
        if not valid or len(valid) != len(tests):
            p["tests"] = "Add at least one test with a name, the C# that returns the value to check, and the expected value."
        elif any(not t[0].strip() or not t[1].strip() for t in valid):
            p["tests"] = "Every test needs a name and the C# that returns the value to check."
        elif len({t[0].strip() for t in valid}) != len(valid):
            p["tests"] = "Two tests have the same name. Make each name different."
    return p


# ---- verification ------------------------------------------------------------


def _program(source: str, runner) -> dict:
    r = runner.run_program(source)
    return {"compiled": r["compiled"], "compile_error": r["compile_error"], "output": r["output"], "timed_out": r["timed_out"]}


def verify(lesson: dict) -> dict:
    """Runs the C# that can be run, and says what happened.

    `ok` means every live-coding example compiles and every code task's solution passes its tests.
    `coding` is the first example, as before; `coding_examples` has every example, in order.
    Snippets of choice and open questions are only reported: a snippet that fails to compile can
    be the point of the question.
    """
    from . import runner

    if not runner.backend():
        return {"ok": False, "unavailable": "C# isn't available on the server. Start Docker, or install the .NET SDK, then try again."}
    try:
        return _verify(lesson, runner)
    except runner.RunnerUnavailable as e:
        return {"ok": False, "unavailable": str(e)}


def _verify(lesson: dict, runner) -> dict:
    def snippet(kind: str, i: int, q: dict) -> dict:
        r = _program(q["code"], runner)
        options = q.get("options") or []
        matches = r["output"] if r["compiled"] and r["output"] in options else None
        out = {"index": i, **r}
        if kind == "choice":
            out |= {"matches_option": matches, "matches_answer": r["compiled"] and r["output"] == q.get("answer")}
        return out

    def code_task(i: int, q: dict) -> dict:
        if _question_problems("code", q):
            return {"index": i, "status": "invalid", "solution": None, "gap_empty": None}
        exercise = code_exercise(q, f"code:{i}")
        solution = runner.run(exercise, exercise["solution"])
        gap_empty = runner.run(exercise, exercise["starter"])
        return {"index": i, "status": solution["status"], "solution": solution, "gap_empty": gap_empty}

    jobs = []
    prepared = examples(lesson)[:MAX_EXAMPLES]
    with ThreadPoolExecutor(max_workers=3) as pool:
        coding = [pool.submit(_program, str(e.get("code") or ""), runner) for e in prepared]
        for kind in ("choice", "open"):
            jobs.append((kind, [pool.submit(snippet, kind, i, q) for i, q in enumerate(_questions(lesson, kind)) if _text(q.get("code"))]))
        code = [pool.submit(code_task, i, q) for i, q in enumerate(_questions(lesson, "code"))]
        compiled = [{"id": e.get("id"), "index": i, **f.result()} for i, (e, f) in enumerate(zip(prepared, coding))]
        result = {
            "coding": {k: v for k, v in compiled[0].items() if k not in ("id", "index")},
            "coding_examples": compiled,
            **{kind: [f.result() for f in futures] for kind, futures in jobs},
            "code": [f.result() for f in code],
        }
    result["ok"] = all(e["compiled"] for e in compiled) and all(c["status"] == "passed" for c in result["code"])
    return result


# ---- saving ------------------------------------------------------------------


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "lesson"


def save(conn, lesson: dict) -> str:
    """Stores the lesson and returns its id. A lesson without an id gets one made from its title."""
    lesson = {k: v for k, v in normalize(lesson).items() if k not in ("builtin", "archived")}
    lesson["title"] = lesson["title"].strip()
    lesson_id = lesson.get("id")
    if lesson_id == BUILTIN["id"]:
        raise ValueError("The built-in lesson can't be changed. Duplicate it instead.")
    if not lesson_id:
        lesson_id = f"{_slug(lesson['title'])}-{secrets.token_hex(2)}"
    lesson["id"] = lesson_id
    now = db.now()
    conn.execute(
        "INSERT INTO lessons (id, data, created_at, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(id) DO UPDATE SET data = excluded.data, updated_at = excluded.updated_at",
        (lesson_id, json.dumps(lesson), now, now),
    )
    return lesson_id


def in_use(conn, lesson_id: str) -> bool:
    return conn.execute("SELECT 1 FROM lecture_sessions WHERE lesson_id = ? LIMIT 1", (lesson_id,)).fetchone() is not None


def delete(conn, lesson_id: str) -> None:
    conn.execute("DELETE FROM lessons WHERE id = ?", (lesson_id,))


def set_archived(conn, lesson_id: str, archived: bool) -> None:
    """Archives a lesson (or brings it back). Nothing is deleted: its sessions keep their data and leave
    the front page with it, because the session list leaves out sessions of archived lessons."""
    conn.execute("UPDATE lessons SET archived_at = ? WHERE id = ?", (db.now() if archived else None, lesson_id))
