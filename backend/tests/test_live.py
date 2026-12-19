"""Live drawing: the teacher's shapes and pointer reach the projector and the class over one WebSocket,
and finished shapes are kept per surface (a slide, or live coding)."""

import asyncio
import json
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import db, lessons, live
from backend.tests.test_presentation import lesson_with, set_part, set_slide, student, talk  # noqa: F401 (talk is a fixture)

RED, BLUE = "#c4242a", "#1d5fbf"
_waiter = ThreadPoolExecutor(8)


def recv(ws, timeout: float = 5.0) -> dict:
    """The socket's next message; fails instead of hanging when none comes."""
    return _waiter.submit(ws.receive_json).result(timeout=timeout)


def sync(ws) -> list[dict]:
    """Everything that reached this socket before the server answered a ping sent now. The server handles a
    socket's messages in order, so after this, whatever it was sent earlier has been dealt with."""
    ws.send_json({"t": "ping"})
    got = []
    while (message := recv(ws)) != {"t": "pong"}:
        got.append(message)
    return got


def connect(client: TestClient, role: str):
    return client.websocket_connect(f"/api/live?role={role}")


def shape(id: str = "a", tool: str = "rect", points=((0.1, 0.1), (0.4, 0.3)), color: str = RED) -> dict:
    return {"id": id, "tool": tool, "color": color, "points": [list(p) for p in points]}


def add(ws, surface: str, item: dict) -> None:
    ws.send_json({"t": "add", "surface": surface, "item": item})


def loaded(surface, shapes=()) -> dict:
    """The message that hands a socket every shape on a surface."""
    return {"t": "items", "surface": surface, "items": list(shapes)}


def stored(sid: int, surface: str) -> list[dict]:
    with db.transaction() as conn:
        return live.items(conn, sid, surface)


def current(teacher) -> dict:
    return teacher.get("/api/teacher/sessions/current").json()


@pytest.fixture()
def room(app, teacher, talk):
    """A session on a lesson with three slides, presenting the first, with one student: (session id, student)."""
    session = teacher.post("/api/teacher/sessions", json={"lesson_id": talk["id"]}).json()["session"]
    assert set_part(teacher, session["id"], "presentation").status_code == 200
    return session["id"], student(app, session["join_code"])


@pytest.fixture()
def two_examples(teacher, monkeypatch):
    """A session in live coding on a lesson with two prepared examples: its id."""
    monkeypatch.setattr(lessons, "verify", lambda lesson: {"ok": True})
    lesson = lesson_with(None)
    lesson["coding"] = {"code": "Console.WriteLine(1);", "examples": [
        {"id": "one", "title": "First", "code": "Console.WriteLine(1);"},
        {"id": "two", "title": "Second", "code": "Console.WriteLine(2);"},
    ]}
    r = teacher.post("/api/teacher/lessons", json=lesson)
    assert r.status_code == 201, r.text
    sid = teacher.post("/api/teacher/sessions", json={"lesson_id": r.json()["id"]}).json()["session"]["id"]
    assert set_part(teacher, sid, "coding").status_code == 200
    return sid


def test_teacher_draws_projector_and_student_see_it(teacher, room):
    sid, s = room
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p, connect(s, "student") as st:
        for ws in (t, p, st):
            assert recv(ws) == loaded("slide:0")

        add(t, "slide:0", shape())
        for ws in (p, st):
            assert recv(ws) == {"t": "add", "surface": "slide:0", "item": shape()}

        t.send_json({"t": "pointer", "surface": "slide:0", "x": 0.5, "y": 0.25})
        draft = shape("b", "arrow", ((0.2, 0.2), (0.35, 0.4)), BLUE)
        t.send_json({"t": "draft", "surface": "slide:0", "item": draft})
        t.send_json({"t": "draft", "surface": "slide:0", "item": None})
        t.send_json({"t": "pointer", "surface": None})
        for ws in (p, st):
            assert recv(ws) == {"t": "pointer", "surface": "slide:0", "x": 0.5, "y": 0.25}
            assert recv(ws) == {"t": "draft", "surface": "slide:0", "item": draft}
            assert recv(ws) == {"t": "draft", "surface": "slide:0", "item": None}
            assert recv(ws) == {"t": "pointer", "surface": None}

        assert sync(t) == []  # the teacher doesn't get its own messages back

    assert stored(sid, "slide:0") == [shape()]
    kept = {"surface": "slide:0", "items": [shape()]}
    assert s.get("/api/state").json()["drawings"] == kept
    assert current(teacher)["drawings"] == kept
    assert teacher.get("/api/projector").json()["drawings"] == kept


def test_pen_drafts_reach_the_projector_only(teacher, room):
    """A pen stroke is drafted many times a second; the class gets it once, finished. Other drafts reach everyone."""
    _, s = room
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p, connect(s, "student") as st:
        for ws in (t, p, st):
            recv(ws)

        pen = shape("b", "pen", ((0.2, 0.2), (0.3, 0.3), (0.35, 0.4)), BLUE)
        t.send_json({"t": "draft", "surface": "slide:0", "item": pen})
        assert recv(p) == {"t": "draft", "surface": "slide:0", "item": pen}
        assert sync(st) == []

        t.send_json({"t": "draft", "surface": "slide:0", "item": shape("c")})
        for ws in (p, st):
            assert recv(ws) == {"t": "draft", "surface": "slide:0", "item": shape("c")}


def test_student_cannot_draw(teacher, room):
    sid, s = room
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p, connect(s, "student") as st:
        for ws in (t, p, st):
            recv(ws)

        add(st, "slide:0", shape())
        st.send_json({"t": "pointer", "surface": "slide:0", "x": 0.5, "y": 0.5})
        st.send_json({"t": "draft", "surface": "slide:0", "item": shape()})
        st.send_json({"t": "view", "w": 1920, "h": 1080, "scroll": 0, "size": 1})
        assert sync(st) == []
        assert sync(p) == [] and sync(t) == []

        # The projector only reports what it shows; it can't draw either.
        add(p, "slide:0", shape())
        p.send_json({"t": "pointer", "surface": "slide:0", "x": 0.5, "y": 0.5})
        assert sync(p) == []
        assert sync(t) == [] and sync(st) == []

    assert stored(sid, "slide:0") == []
    assert s.get("/api/state").json()["drawings"] == {"surface": "slide:0", "items": []}


def test_coding_drawings_never_reach_students(teacher, room):
    sid, s = room
    assert set_part(teacher, sid, "coding").status_code == 200
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p, connect(s, "student") as st:
        assert recv(t) == recv(p) == loaded("coding")
        assert recv(st) == loaded(None)

        add(t, "coding", shape())
        t.send_json({"t": "pointer", "surface": "coding", "x": 0.5, "y": 0.5})
        t.send_json({"t": "draft", "surface": "coding", "item": shape("b")})
        t.send_json({"t": "pointer", "surface": None})
        assert recv(p) == {"t": "add", "surface": "coding", "item": shape()}
        assert recv(p) == {"t": "pointer", "surface": "coding", "x": 0.5, "y": 0.5}
        assert recv(p) == {"t": "draft", "surface": "coding", "item": shape("b")}
        assert recv(p) == {"t": "pointer", "surface": None}
        assert sync(st) == []

    assert stored(sid, "coding") == [shape()]
    assert current(teacher)["drawings"] == {"surface": "coding", "items": [shape()]}
    assert teacher.get("/api/projector").json()["drawings"] == {"surface": "coding", "items": [shape()]}
    assert s.get("/api/state").json()["drawings"] is None


def test_clear_and_remove(teacher, room):
    sid, s = room
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p, connect(s, "student") as st:
        for ws in (t, p, st):
            recv(ws)
        add(t, "slide:0", shape("a"))
        add(t, "slide:0", shape("b", "ellipse", color=BLUE))
        for ws in (p, st):
            assert [recv(ws)["item"]["id"], recv(ws)["item"]["id"]] == ["a", "b"]

        t.send_json({"t": "remove", "surface": "slide:0", "id": "a"})
        for ws in (p, st):
            assert recv(ws) == {"t": "remove", "surface": "slide:0", "id": "a"}
        assert stored(sid, "slide:0") == [shape("b", "ellipse", color=BLUE)]

        t.send_json({"t": "remove", "surface": "slide:0", "id": "gone"})  # nothing to remove: nothing sent
        t.send_json({"t": "clear", "surface": "slide:0"})
        for ws in (p, st):
            assert recv(ws) == {"t": "clear", "surface": "slide:0"}
        assert stored(sid, "slide:0") == []
        assert sync(t) == []

    assert s.get("/api/state").json()["drawings"] == {"surface": "slide:0", "items": []}


def test_bad_items_ignored(teacher, room):
    sid, _ = room
    bad_items = [
        shape(tool="star"),
        shape(color="#ff00ff"),
        shape(id="x" * 41),
        shape(id=""),
        shape(points=[(0.1, 0.1)] * 3000),
        shape(points=[(0.1, 0.1)]),
        shape(points=[(0.1, 0.1), (1.2, 0.5)]),
        shape(points=[(0.1, 0.1), (0.5, -0.2)]),
        shape(points=[(0.1, 0.1), (float("nan"), 0.5)]),
        shape(points=[(0.1, 0.1), (True, 0.5)]),
        shape(points=[(0.1, 0.1), (0.5, 0.5, 0.5)]),
        shape(points=[(0.1, 0.1), ("0.5", 0.5)]),
        {"id": "a", "tool": "rect", "color": RED},
        "a rectangle",
        None,
    ]
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p:
        recv(t), recv(p)
        for item in bad_items:
            add(t, "slide:0", item)
        for surface in ("slide:3", "slide:-1", "slide:01x", "slides:0", "board", None, 0):
            add(t, surface, shape())
        t.send_json({"t": "pointer", "surface": "slide:0", "x": 2, "y": 0.5})
        t.send_json({"t": "pointer", "surface": "slide:9", "x": 0.5, "y": 0.5})
        t.send_json({"t": "draft", "surface": "slide:0", "item": shape(tool="star")})
        t.send_json({"t": "teleport", "surface": "slide:0"})
        t.send_json(["add", "slide:0"])
        t.send_text("not json")
        t.send_bytes(b"\x00\x01")

        add(t, "slide:0", shape("ok"))
        assert recv(p) == {"t": "add", "surface": "slide:0", "item": shape("ok")}
        add(t, "slide:0", shape("ok", "ellipse"))  # the same id again
        for n in range(live.MAX_ITEMS - 1):
            add(t, "slide:0", shape(f"s{n}", "line"))
        for n in range(live.MAX_ITEMS - 1):
            assert recv(p)["item"]["id"] == f"s{n}"

        add(t, "slide:0", shape("one-too-many", "line"))
        assert sync(t) == []
        assert sync(p) == []

    kept = stored(sid, "slide:0")
    assert len(kept) == live.MAX_ITEMS == 500
    assert kept[0] == shape("ok") and "one-too-many" not in {i["id"] for i in kept}
    assert live.MAX_POINTS == 2000


def test_code_change_clears_coding_drawings(teacher, two_examples):
    sid = two_examples
    code_url = f"/api/teacher/sessions/{sid}/coding/code"
    code = current(teacher)["coding"]["code"]
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p:
        assert recv(t) == recv(p) == loaded("coding")
        add(t, "coding", shape())
        assert recv(p)["t"] == "add"

        # Saving the code unchanged leaves the drawing where it is.
        assert teacher.put(code_url, json={"code": code}).status_code == 200
        assert sync(p) == [] and sync(t) == []
        assert stored(sid, "coding") == [shape()]

        assert teacher.put(code_url, json={"code": code + "\nConsole.WriteLine(3);"}).status_code == 200
        assert recv(p) == recv(t) == {"t": "clear", "surface": "coding"}
        assert stored(sid, "coding") == []
        assert current(teacher)["drawings"] == {"surface": "coding", "items": []}

        # Another prepared example on screen: the drawing over the old one goes too.
        add(t, "coding", shape("b"))
        assert recv(p)["t"] == "add"
        r = teacher.post(f"/api/teacher/sessions/{sid}/coding/example", json={"example_id": "two", "revision": 0})
        assert r.status_code == 200, r.text
        assert recv(p) == recv(t) == {"t": "clear", "surface": "coding"}
        assert stored(sid, "coding") == []


def test_the_class_moving_the_projectors_code_clears_coding_drawings(app, teacher, two_examples):
    """The projector's code moves under the shapes when an ask opens (its gap line goes in) or closes, when an
    answer goes on or off the projector, when one is used, and when the asked line moves with the teacher's edits."""
    sid = two_examples
    base = f"/api/teacher/sessions/{sid}/coding"
    code = "Console.WriteLine(1);\nConsole.WriteLine(2);"
    assert teacher.put(f"{base}/code", json={"code": code}).status_code == 200
    s = student(app, current(teacher)["session"]["join_code"])
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p:
        recv(t), recv(p)

        def clears(request) -> None:
            add(t, "coding", shape())
            assert recv(p)["t"] == "add"
            r = request()
            assert r.status_code == 200, r.text
            assert recv(p) == recv(t) == {"t": "clear", "surface": "coding"}
            assert stored(sid, "coding") == []

        def keeps(request) -> None:
            add(t, "coding", shape("kept"))
            assert recv(p)["t"] == "add"
            r = request()
            assert r.status_code == 200, r.text
            assert sync(p) == [] and sync(t) == []
            assert stored(sid, "coding") == [shape("kept")]
            t.send_json({"t": "clear", "surface": "coding"})
            assert recv(p) == {"t": "clear", "surface": "coding"}

        clears(lambda: teacher.post(f"{base}/ask", json={"prompt": "Next?", "after_line": 1}))
        clears(lambda: teacher.put(f"{base}/code", json={"code": code, "after_line": 2}))
        keeps(lambda: teacher.put(f"{base}/code", json={"code": code, "after_line": 2}))  # the same line: nothing moved
        assert s.post("/api/coding/answer", json={"code": "return 1;"}).status_code == 200
        keeps(lambda: s.post("/api/coding/answer", json={"code": "return 2;"}))  # answers only count up on the projector
        clears(lambda: teacher.post(f"{base}/spotlight", json={"code": "return 2;"}))
        keeps(lambda: teacher.post(f"{base}/spotlight", json={"code": "return 2;"}))  # already on it
        clears(lambda: teacher.post(f"{base}/spotlight", json={"code": None}))
        clears(lambda: teacher.post(f"{base}/use", json={"code": "return 2;"}))
        clears(lambda: teacher.post(f"{base}/close"))
        keeps(lambda: teacher.post(f"{base}/close"))  # already closed


def test_projector_view_change_clears_coding(teacher, two_examples):
    sid = two_examples
    view = {"t": "view", "w": 1920, "h": 1080, "scroll": 0, "size": 1}
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p:
        recv(t), recv(p)
        add(t, "coding", shape())
        assert recv(p)["t"] == "add"

        p.send_json(view)
        assert recv(t) == view
        p.send_json(view)  # the same view again (a reconnect, say): the drawing still fits
        assert recv(t) == view
        assert sync(p) == []
        assert stored(sid, "coding") == [shape()]

        scrolled = {**view, "scroll": 120.5}
        p.send_json(scrolled)
        assert recv(t) == {"t": "clear", "surface": "coding"}
        assert recv(t) == scrolled
        assert recv(p) == {"t": "clear", "surface": "coding"}
        assert stored(sid, "coding") == []

        add(t, "coding", shape("b"))
        assert recv(p)["t"] == "add"
        bigger = {**scrolled, "size": 1.25}
        p.send_json(bigger)
        assert recv(t) == {"t": "clear", "surface": "coding"}
        assert recv(t) == bigger
        assert recv(p) == {"t": "clear", "surface": "coding"}

        for bad in ({**view, "w": 0}, {**view, "h": "1080"}, {**view, "scroll": float("inf")}, {**view, "size": 0}, {"t": "view"}):
            p.send_json(bad)
        assert sync(p) == [] and sync(t) == []

        # A teacher who connects later learns the projector's size and scroll at once.
        with connect(teacher, "teacher") as late:
            assert recv(late) == loaded("coding")
            assert recv(late) == bigger


def test_projector_resize_clears_coding(teacher, two_examples):
    """A projector window of another size lays the code out again, so the shapes over it would be off."""
    sid = two_examples
    view = {"t": "view", "w": 1920, "h": 1080, "scroll": 0, "size": 1}
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p:
        recv(t), recv(p)
        p.send_json(view)
        assert recv(t) == view

        for resized in ({**view, "w": 1280}, {**view, "w": 1280, "h": 720}):
            add(t, "coding", shape())
            assert recv(p)["t"] == "add"
            p.send_json(resized)
            assert recv(t) == {"t": "clear", "surface": "coding"}
            assert recv(t) == resized
            assert recv(p) == {"t": "clear", "surface": "coding"}
            assert stored(sid, "coding") == []


def test_projector_view_carries_its_code_area(teacher, two_examples):
    """The teacher's editor takes the shape of the projector's code area, so the view says how large that is."""
    view = {"t": "view", "w": 1920, "h": 1080, "scroll": 0, "size": 30, "cw": 1792, "ch": 846}
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p:
        recv(t), recv(p)
        p.send_json(view)
        assert recv(t) == view
        for bad in ({**view, "cw": 0}, {**view, "ch": "846"}, {**view, "cw": live.MAX_VIEW + 1}):
            p.send_json(bad)
        assert sync(p) == [] and sync(t) == []


def test_teacher_leads_the_projectors_code(app, teacher, two_examples):
    """The teacher's scroll and code size reach the projector only: never a student, never back to the teacher."""
    s = student(app, current(teacher)["session"]["join_code"])
    lead = {"t": "lead", "row": 12.5, "left": 0, "size": "fit"}
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p, connect(s, "student") as st:
        for ws in (t, p, st):
            recv(ws)
        t.send_json(lead)
        assert recv(p) == lead
        assert sync(st) == [] and sync(t) == []

        for size in ("default", 8, 48, 17.5):
            t.send_json({**lead, "size": size})
            assert recv(p) == {**lead, "size": size}

        # A student can't lead, and a projector doesn't lead itself.
        st.send_json(lead)
        p.send_json(lead)
        assert sync(p) == [] and sync(st) == []


def test_bad_leads_ignored(teacher, two_examples):
    lead = {"t": "lead", "row": 3, "left": 1.5, "size": 24}
    bad = (
        {**lead, "row": -1}, {**lead, "row": float("inf")}, {**lead, "row": "3"}, {**lead, "row": True},
        {**lead, "left": -0.5}, {**lead, "size": 7}, {**lead, "size": 49}, {**lead, "size": "huge"}, {**lead, "size": None},
        {"t": "lead"},
    )
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p:
        recv(t), recv(p)
        for message in bad:
            t.send_json(message)
        assert sync(t) == [] and sync(p) == []


def test_a_projector_that_connects_late_gets_the_last_lead(teacher, two_examples):
    """A projector window opened (or reconnected) mid-lecture starts where the teacher is, not at the top."""
    first = {"t": "lead", "row": 4, "left": 0, "size": "default"}
    last = {"t": "lead", "row": 20.25, "left": 2, "size": 18}
    with connect(teacher, "teacher") as t:
        recv(t)
        t.send_json(first)
        t.send_json(last)
        sync(t)
        with connect(teacher, "projector") as p:
            assert recv(p) == loaded("coding")
            assert recv(p) == last
        # Another teacher's socket never gets the lead.
        with connect(teacher, "teacher") as other:
            assert recv(other) == loaded("coding")
            assert sync(other) == []


def test_a_new_session_forgets_the_lead(app, teacher, two_examples):
    with connect(teacher, "teacher") as t:
        recv(t)
        t.send_json({"t": "lead", "row": 9, "left": 0, "size": 20})
        sync(t)
    teacher.post(f"/api/teacher/sessions/{two_examples}/close")
    lesson = current(teacher)
    assert lesson["session"] is None
    lessons_list = teacher.get("/api/teacher/lessons").json()
    sid = teacher.post("/api/teacher/sessions", json={"lesson_id": lessons_list[-1]["id"]}).json()["session"]["id"]
    assert set_part(teacher, sid, "coding").status_code == 200
    with connect(teacher, "projector") as p:
        assert recv(p) == loaded("coding")
        assert sync(p) == []


def test_reconnect_gets_items(teacher, room):
    sid, s = room
    with connect(teacher, "teacher") as t:
        recv(t)
        with connect(teacher, "projector") as p:
            recv(p)
            add(t, "slide:0", shape("a"))
            add(t, "slide:0", shape("b", "arrow"))
            assert recv(p)["item"]["id"] == "a" and recv(p)["item"]["id"] == "b"
        # The projector's connection dropped; when it comes back it gets every shape on the slide first.
        with connect(teacher, "projector") as p:
            assert recv(p) == loaded("slide:0", [shape("a"), shape("b", "arrow")])
        with connect(s, "student") as st:
            assert recv(st) == loaded("slide:0", [shape("a"), shape("b", "arrow")])


def test_slide_change_brings_that_slides_drawings(teacher, room):
    sid, s = room
    with connect(teacher, "teacher") as t, connect(teacher, "projector") as p, connect(s, "student") as st:
        for ws in (t, p, st):
            recv(ws)
        add(t, "slide:0", shape())
        recv(p), recv(st)

        assert set_slide(teacher, sid, 1).json() == {"slide": 1}
        for ws in (t, p, st):
            assert recv(ws) == loaded("slide:1")
        assert current(teacher)["drawings"] == {"surface": "slide:1", "items": []}

        set_slide(teacher, sid, 0)
        for ws in (t, p, st):
            assert recv(ws) == loaded("slide:0", [shape()])

        set_slide(teacher, sid, 0)  # no change, nothing to send
        set_part(teacher, sid, "coding")
        assert recv(t) == recv(p) == loaded("coding")
        set_part(teacher, sid, "lobby")
        assert sync(st) == [] and sync(p) == [] and sync(t) == []


def test_teacher_leaving_takes_its_pointer_and_draft_away(teacher, room):
    _, s = room
    with connect(teacher, "projector") as p, connect(s, "student") as st:
        recv(p), recv(st)
        with connect(teacher, "teacher") as t:
            recv(t)
            t.send_json({"t": "pointer", "surface": "slide:0", "x": 0.5, "y": 0.5})
            t.send_json({"t": "draft", "surface": "slide:0", "item": shape()})
            for ws in (p, st):
                assert recv(ws)["t"] == "pointer" and recv(ws)["t"] == "draft"
        # The teacher's laptop went to sleep mid-stroke: nobody is left looking at a half-drawn shape.
        for ws in (p, st):
            assert recv(ws) == {"t": "draft", "surface": "slide:0", "item": None}
            assert recv(ws) == {"t": "pointer", "surface": None}


def test_a_new_session_closes_the_old_sockets(app, teacher, room):
    sid, s = room
    with connect(teacher, "teacher") as t, connect(s, "student") as st:
        recv(t), recv(st)
        assert teacher.post("/api/teacher/sessions", json={"lesson_id": "builtin-interfaces"}).status_code == 200
        for ws in (t, st):
            with pytest.raises(WebSocketDisconnect) as closed:
                recv(ws)
            assert closed.value.code == live.ENDED == 4410

    # Reconnecting puts the teacher in the new session; the old session's students are out.
    with connect(teacher, "teacher") as t:
        assert recv(t) == loaded(None)
        new = current(teacher)["session"]["id"]
        assert teacher.post(f"/api/teacher/sessions/{new}/close").status_code == 200
        with pytest.raises(WebSocketDisconnect) as closed:
            recv(t)
        assert closed.value.code == live.ENDED
    with connect(s, "student") as st, pytest.raises(WebSocketDisconnect) as closed:
        recv(st)
    assert closed.value.code == 4401


def test_no_cookie_closes_4401(app, teacher, room):
    _, s = room
    anon = TestClient(app)
    anon.__enter__()
    tries = [(anon, role) for role in ("teacher", "projector", "student", "nobody", "")]
    tries += [(s, "teacher"), (s, "projector"), (teacher, "student")]
    for client, role in tries:
        with connect(client, role) as ws, pytest.raises(WebSocketDisconnect) as closed:
            recv(ws)
        assert closed.value.code == live.UNAUTHORIZED == 4401, (role, closed.value.code)


def test_a_stuck_socket_does_not_hold_up_the_others(monkeypatch):
    """A phone that stops reading must not slow the room: sending never waits on one socket, a pointer that
    can't be sent in time is dropped, and a socket too far behind to keep its shapes right is let go."""
    monkeypatch.setattr(live, "SEND_TIMEOUT", 0.2)

    class Socket:
        def __init__(self, stuck: bool = False):
            self.stuck, self.got = stuck, []

        async def send_text(self, text: str) -> None:
            if self.stuck:
                await asyncio.Event().wait()  # never returns
            self.got.append(json.loads(text))

    async def scenario():
        loop = asyncio.get_running_loop()
        hub = live.Hub()
        fast, slow = live.Connection(Socket(), "student", loop), live.Connection(Socket(stuck=True), "student", loop)
        for c in (fast, slow):
            c.session_id = 1
            hub.join(c)
        writers = [asyncio.create_task(c.write()) for c in (fast, slow)]

        sent = [({"t": "pointer", "surface": "slide:0", "x": n / 100, "y": 0.5}, True) for n in range(60)]
        sent += [({"t": "add", "surface": "slide:0", "item": {"id": str(n)}}, False) for n in range(live.BACKLOG + 5)]
        slowest = 0.0
        for message, transient in sent:
            started = time.perf_counter()
            hub.broadcast(1, message, transient=transient)
            slowest = max(slowest, time.perf_counter() - started)
            for _ in range(3):  # messages come one by one: let the writers run in between
                await asyncio.sleep(0)
        assert slowest < 0.05  # handing a message to the room never waits on a socket

        await asyncio.sleep(0.05)
        assert fast.ws.got == [m for m, _ in sent]  # the socket that keeps up missed nothing
        assert slow.close_code == live.TOO_SLOW  # the stuck one would miss shapes: it reconnects and reloads them
        await asyncio.wait_for(writers[1], 1)  # and its writer gives up on the stuck send
        assert not writers[0].done()
        writers[0].cancel()

    asyncio.run(scenario())
