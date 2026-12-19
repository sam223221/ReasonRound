"""AITA API: one lecture session, joined with a code, moved through parts by the teacher."""

import time
from collections import defaultdict
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import unquote

import json

import anyio.to_thread
from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import ai, analytics, auth, config, db, explain, feedback, lessons, live, livecoding, runner, sessions, slides, survey, summary, tasks, telemetry


# Every route is a plain `def`, so each request holds a worker thread, including while it waits for
# the AI or the C# runner. Starlette's default of 40 would let a burst of runs starve the polls.
THREADS = 200


@asynccontextmanager
async def lifespan(_app):
    db.init()
    anyio.to_thread.current_default_thread_limiter().total_tokens = THREADS
    yield


app = FastAPI(title="AITA", lifespan=lifespan)


# ---- shared ------------------------------------------------------------------


@app.get("/api/health")
def health():
    return {"ok": True, "runner": runner.backend(), "ai": config.AI_PROVIDER}


def _open_session(conn, session_id: int) -> dict:
    session = sessions.by_id(conn, session_id)
    if not session or session["part"] == "closed":
        raise HTTPException(404, "That session isn't open.")
    return session


def _session_public(session: dict) -> dict:
    return sessions.public(session)


def _help_queue(conn, session_id: int) -> list[dict]:
    """Open help requests, oldest first. Students who stopped sharing still appear: they asked."""
    rows = conn.execute(
        "SELECT h.id, h.participant_id, p.name, h.position, h.message, h.code, h.created_at, p.session_id FROM help_requests h "
        "JOIN participants p ON p.id = h.participant_id WHERE h.session_id = ? AND h.status = 'open' ORDER BY h.id",
        (session_id,),
    ).fetchall()
    session = sessions.by_id(conn, session_id)
    lesson = sessions.lesson_of(session)
    out = []
    for r in rows:
        a = conn.execute("SELECT * FROM assignments WHERE participant_id = ? AND position = ?", (r["participant_id"], r["position"])).fetchone()
        out.append({
            "id": r["id"], "participant_id": r["participant_id"], "name": r["name"], "position": r["position"],
            "title": sessions.question(lesson, dict(a))["title"], "message": r["message"], "code": r["code"], "created_at": r["created_at"],
        })
    return out


def _survey_counts(conn, session_id: int) -> dict:
    joined, submitted = conn.execute(
        "SELECT COUNT(*), COUNT(r.participant_id) FROM participants p LEFT JOIN survey_responses r ON r.participant_id = p.id "
        "WHERE p.session_id = ?",
        (session_id,),
    ).fetchone()
    return {"submitted": submitted, "joined": joined}


def _presentation_with_notes(session: dict) -> dict | None:
    """The teacher's side of the slides: what everyone gets, plus the speaker notes only the teacher sees."""
    shown = sessions.presentation(session)
    if not shown:
        return None
    return {**shown, "notes": (slides.meta(shown["deck"]) or {}).get("notes", [])}


def _session_view(conn, session: dict) -> dict:
    room = analytics.tiles(conn, session)
    hidden = conn.execute(
        "SELECT (SELECT COUNT(*) FROM submissions s JOIN participants p ON p.id = s.participant_id WHERE p.session_id = ?1 AND s.flagged = 1)"
        " + (SELECT COUNT(*) FROM coding_answers WHERE session_id = ?1 AND flagged = 1)",
        (session["id"],),
    ).fetchone()[0]
    return {
        "session": _session_public(session),
        "room": room["room"],
        "tiles": room["tiles"],
        "questions": analytics.questions(conn, session, room["tiles"]),
        "help": _help_queue(conn, session["id"]),
        "feedback": feedback.waiting(conn, session["id"]),
        "explained": explain.top_terms(conn, session["id"]),
        "hidden": hidden,
        "coding": livecoding.teacher_view(conn, session["id"]),
        "survey": _survey_counts(conn, session["id"]),
        "presentation": _presentation_with_notes(session),
        "drawings": live.drawings(conn, session),
        "ai": ai.available(),
    }


# ---- teacher -----------------------------------------------------------------


class TextBody(BaseModel):
    text: str = Field(max_length=5000)


class LoginBody(BaseModel):
    password: str = Field(max_length=200)


_failures: dict[str, list[float]] = defaultdict(list)


@app.post("/api/teacher/login")
def teacher_login(body: LoginBody, request: Request, response: Response):
    who = request.client.host if request.client else ""
    recent = [t for t in _failures[who] if t > time.time() - 600]
    _failures[who] = recent
    if len(recent) >= 10:
        raise HTTPException(429, "Too many attempts. Wait 10 minutes and try again.")
    with db.transaction() as conn:
        try:
            auth.teacher_login(conn, body.password, response)
        except HTTPException:
            _failures[who].append(time.time())
            raise
    _failures.pop(who, None)
    return {"ok": True}


@app.post("/api/teacher/logout")
def teacher_logout(request: Request, response: Response):
    with db.transaction() as conn:
        auth.teacher_logout(conn, request, response)
    return {"ok": True}


@app.get("/api/teacher/me")
def teacher_me(_t=Depends(auth.teacher)):
    return {"ai": ai.available(), "provider": config.AI_PROVIDER}


@app.get("/api/teacher/lessons")
def teacher_lessons(archived: bool = False, _t=Depends(auth.teacher)):
    """The lessons on the front page, or with `archived` the archived ones, each with how many sessions it had."""
    with db.transaction() as conn:
        used = dict(conn.execute("SELECT lesson_id, COUNT(*) FROM lecture_sessions GROUP BY lesson_id").fetchall())
        return [
            {
                "id": l["id"], "title": l["title"], "topic": l.get("topic", ""), "builtin": l["builtin"], "archived": l["archived"],
                "counts": lessons.counts(l), "sessions": used.get(l["id"], 0),
            }
            for l in lessons.all_lessons(conn, archived=archived)
        ]


BUILTIN_LOCKED = "The built-in lesson can't be changed. Duplicate it instead."
MAX_LESSON_BYTES = 400_000


def _lesson_body(lesson: dict) -> dict:
    if len(json.dumps(lesson)) > MAX_LESSON_BYTES:
        raise HTTPException(413, "That lesson is too large.")
    return lesson


@app.get("/api/teacher/lessons/{lesson_id}")
def teacher_lesson(lesson_id: str, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        lesson = lessons.get(conn, lesson_id)
    if not lesson:
        raise HTTPException(404, "That lesson doesn't exist.")
    return lesson


@app.post("/api/teacher/lessons/check")
def check_lesson(lesson: dict = Body(...), _t=Depends(auth.teacher)):
    errors = lessons.problems(_lesson_body(lesson))
    return {"errors": errors, "verification": None if errors else lessons.verify(lesson)}


def _validated_save(lesson: dict, lesson_id: str | None, status: int):
    """Checks the lesson, proves its solutions against real C#, then stores it."""
    errors = lessons.problems(lesson)
    if errors:
        return JSONResponse({"message": "Fix the highlighted fields.", "errors": errors}, status_code=422)
    verification = lessons.verify(lesson)
    if verification.get("unavailable"):
        return JSONResponse({"message": verification["unavailable"], "verification": verification}, status_code=503)
    if not verification["ok"]:
        coding_ok = all(e["compiled"] for e in verification.get("coding_examples", []))
        message = "A code task's solution doesn't pass its tests yet." if coding_ok else "A live coding example doesn't compile yet."
        return JSONResponse({"message": message, "verification": verification}, status_code=422)
    with db.transaction() as conn:
        saved = lessons.save(conn, {**lesson, "id": lesson_id} if lesson_id else {k: v for k, v in lesson.items() if k != "id"})
    return JSONResponse({"id": saved, "verification": verification}, status_code=status)


@app.post("/api/teacher/lessons")
def create_lesson(lesson: dict = Body(...), _t=Depends(auth.teacher)):
    return _validated_save(_lesson_body(lesson), None, 201)


@app.put("/api/teacher/lessons/{lesson_id}")
def update_lesson(lesson_id: str, lesson: dict = Body(...), _t=Depends(auth.teacher)):
    if lesson_id == lessons.BUILTIN["id"]:
        raise HTTPException(403, BUILTIN_LOCKED)
    with db.transaction() as conn:
        if not lessons.get(conn, lesson_id):
            raise HTTPException(404, "That lesson doesn't exist.")
    return _validated_save(_lesson_body(lesson), lesson_id, 200)


@app.delete("/api/teacher/lessons/{lesson_id}")
def delete_lesson(lesson_id: str, _t=Depends(auth.teacher)):
    if lesson_id == lessons.BUILTIN["id"]:
        raise HTTPException(403, BUILTIN_LOCKED)
    with db.transaction() as conn:
        if not lessons.get(conn, lesson_id):
            raise HTTPException(404, "That lesson doesn't exist.")
        if lessons.in_use(conn, lesson_id):
            raise HTTPException(409, "A session used this lesson, so it can't be deleted. Duplicate it to make changes.")
        lessons.delete(conn, lesson_id)
    return {"ok": True}


def _archivable(conn, lesson_id: str) -> None:
    if lesson_id == lessons.BUILTIN["id"]:
        raise HTTPException(403, "The built-in lesson can't be archived.")
    if not lessons.get(conn, lesson_id):
        raise HTTPException(404, "That lesson doesn't exist.")


@app.post("/api/teacher/lessons/{lesson_id}/archive")
def archive_lesson(lesson_id: str, _t=Depends(auth.teacher)):
    """Takes a lesson and all its sessions off the front page. Nothing is deleted."""
    with db.transaction() as conn:
        _archivable(conn, lesson_id)
        if conn.execute("SELECT 1 FROM lecture_sessions WHERE lesson_id = ? AND part != 'closed'", (lesson_id,)).fetchone():
            raise HTTPException(409, "This lesson's session is still open. Close it first.")
        lessons.set_archived(conn, lesson_id, True)
    return {"ok": True}


@app.post("/api/teacher/lessons/{lesson_id}/restore")
def restore_lesson(lesson_id: str, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _archivable(conn, lesson_id)
        lessons.set_archived(conn, lesson_id, False)
    return {"ok": True}


class StartBody(BaseModel):
    lesson_id: str = Field(max_length=100)


@app.post("/api/teacher/sessions")
def start_session(body: StartBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        lesson = lessons.get(conn, body.lesson_id)
        if not lesson:
            raise HTTPException(404, "That lesson doesn't exist.")
        if lesson.pop("archived", False):
            raise HTTPException(409, "This lesson is archived. Restore it to start a session.")
        lesson.pop("builtin", None)
        view = _session_view(conn, sessions.create(conn, lesson))
    live.reset()  # the session before is closed: every live screen reconnects, to this one
    return view


# A session is archived on its own, or with its lesson.
_ARCHIVED = "(s.archived_at IS NOT NULL OR l.archived_at IS NOT NULL)"


@app.get("/api/teacher/sessions")
def session_history(archived: bool = False, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        return [
            {"id": r["id"], "title": r["title"], "created_at": r["created_at"], "closed_at": r["closed_at"], "participants": r["n"],
             "archived": bool(r["archived"]), "with_lesson": bool(r["with_lesson"])}
            for r in conn.execute(
                "SELECT s.id, s.title, s.created_at, s.closed_at, (SELECT COUNT(*) FROM participants p WHERE p.session_id = s.id) AS n, "
                f"{_ARCHIVED} AS archived, l.archived_at IS NOT NULL AS with_lesson "
                f"FROM lecture_sessions s LEFT JOIN lessons l ON l.id = s.lesson_id WHERE {'' if archived else 'NOT '}{_ARCHIVED} ORDER BY s.id DESC"
            )
        ]


def _set_session_archived(session_id: int, archived: bool) -> dict:
    with db.transaction() as conn:
        session = sessions.by_id(conn, session_id)
        if not session:
            raise HTTPException(404, "That session doesn't exist.")
        if archived and session["part"] != "closed":
            raise HTTPException(409, "This session is still open. Close it first.")
        if not archived and conn.execute("SELECT 1 FROM lessons WHERE id = ? AND archived_at IS NOT NULL", (session["lesson_id"],)).fetchone():
            raise HTTPException(409, "Its lesson is archived. Restore the lesson to bring its sessions back.")
        conn.execute("UPDATE lecture_sessions SET archived_at = ? WHERE id = ?", (db.now() if archived else None, session_id))
    return {"ok": True}


@app.post("/api/teacher/sessions/{session_id}/archive")
def archive_session(session_id: int, _t=Depends(auth.teacher)):
    return _set_session_archived(session_id, True)


@app.post("/api/teacher/sessions/{session_id}/restore")
def restore_session(session_id: int, _t=Depends(auth.teacher)):
    return _set_session_archived(session_id, False)


@app.get("/api/teacher/sessions/current")
def current_session(_t=Depends(auth.teacher)):
    with db.transaction() as conn:
        session = sessions.current(conn)
        return _session_view(conn, session) if session else {"session": None}


class PartBody(BaseModel):
    part: Literal["lobby", "presentation", "coding", "tasks", "survey"]


NO_SLIDES = "This lesson has no slides."


@app.post("/api/teacher/sessions/{session_id}/part")
def set_part(session_id: int, body: PartBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        session = _open_session(conn, session_id)
        if body.part == "presentation" and not sessions.presentation(session):
            raise HTTPException(409, NO_SLIDES)
        sessions.set_part(conn, session_id, body.part)
        moved = {**session, "part": body.part}
        if body.part != session["part"]:
            live.show(conn, moved)
        return _session_view(conn, moved)


class SlideBody(BaseModel):
    index: int


@app.post("/api/teacher/sessions/{session_id}/slide")
def set_slide(session_id: int, body: SlideBody, _t=Depends(auth.teacher)):
    """Shows slide `index` (the first is 0). Any part may be showing; the slide is kept for when the room comes back."""
    with db.transaction() as conn:
        session = _open_session(conn, session_id)
        if not sessions.presentation(session):
            raise HTTPException(409, NO_SLIDES)
        index = sessions.set_slide(conn, session_id, body.index)
        if session["part"] == "presentation" and index != session["slide"]:
            live.show(conn, {**session, "slide": index})
        return {"slide": index}


@app.post("/api/teacher/sessions/{session_id}/close")
def close_session(session_id: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _open_session(conn, session_id)
        sessions.close(conn, session_id)
    live.reset()
    return {"ok": True}


SESSION_ENDED = "The session has ended."


def _live_participant_session(conn, pid: int) -> dict:
    """The open session a participant is in. Per-student views exist only while the session runs."""
    row = conn.execute("SELECT session_id FROM participants WHERE id = ?", (pid,)).fetchone()
    if not row:
        raise HTTPException(404, "That student isn't in a session.")
    session = sessions.by_id(conn, row["session_id"])
    if session["part"] == "closed":
        raise HTTPException(404, SESSION_ENDED)
    return session


@app.get("/api/teacher/participants/{pid}")
def teacher_participant(pid: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        return analytics.participant_detail(conn, _live_participant_session(conn, pid), pid)


@app.post("/api/teacher/participants/{pid}/summary")
def teacher_participant_summary(pid: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        return summary.participant_summary(conn, _live_participant_session(conn, pid), pid)


@app.post("/api/teacher/help/{help_id}/draft")
def help_draft(help_id: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        return {"text": feedback.help_draft(conn, help_id)}


@app.post("/api/teacher/help/{help_id}/reply")
def help_reply(help_id: int, body: TextBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        feedback.help_reply(conn, help_id, body.text)
    return {"ok": True}


@app.post("/api/teacher/help/{help_id}/coming")
def help_coming(help_id: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        feedback.help_coming(conn, help_id)
    return {"ok": True}


class DraftBody(BaseModel):
    type: Literal["open", "code"]
    variant: int = Field(ge=0, le=20)


@app.post("/api/teacher/sessions/{session_id}/feedback/draft")
def feedback_draft(session_id: int, body: DraftBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        session = _open_session(conn, session_id)
        if body.variant >= len(sessions.lesson_of(session)["tasks"].get(body.type) or []):
            raise HTTPException(422, "That question doesn't exist.")
        feedback.draft_groups(conn, session, body.type, body.variant)
        return _session_view(conn, session)


@app.post("/api/teacher/feedback/{group_id}/send")
def feedback_send(group_id: int, body: TextBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        feedback.send_group(conn, group_id, body.text)
    return {"ok": True}


@app.post("/api/teacher/feedback/{group_id}/skip")
def feedback_skip(group_id: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        feedback.skip_group(conn, group_id)
    return {"ok": True}


# ---- live coding (teacher) ---------------------------------------------------


class CodingCodeBody(BaseModel):
    code: str = Field(max_length=50_000)
    # Where the current ask's line is now, after the teacher's edits (optional).
    after_line: int | None = None
    # The example and switch the editor was showing; a save from before a switch is refused (optional).
    example_id: str | None = Field(default=None, max_length=64)
    revision: int | None = None


class CodingExampleBody(BaseModel):
    example_id: str = Field(max_length=64)
    close_answers: bool = False  # the teacher confirmed that switching closes the students' answers
    revision: int


class CodingAskBody(BaseModel):
    prompt: str = Field(default="", max_length=300)
    after_line: int
    max_lines: int = livecoding.MAX_ANSWER_LINES


class CodingLinesBody(BaseModel):
    max_lines: int


class CodingPickBody(BaseModel):
    code: str | None = Field(default=None, max_length=4000)


@app.put("/api/teacher/sessions/{session_id}/coding/code")
def coding_code(session_id: int, body: CodingCodeBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _open_session(conn, session_id)
        livecoding.set_code(conn, session_id, body.code, body.after_line, body.example_id, body.revision)
    return {"ok": True}


@app.post("/api/teacher/sessions/{session_id}/coding/run")
def coding_run(session_id: int, body: CodingCodeBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _open_session(conn, session_id)
        ran = livecoding.set_code(conn, session_id, body.code, body.after_line, body.example_id, body.revision)
    output = livecoding.run_result(ran["code"])  # compiling takes seconds: don't hold the database meanwhile
    with db.transaction() as conn:
        livecoding.set_output(conn, session_id, output, ran)
        return livecoding.teacher_view(conn, session_id)


@app.post("/api/teacher/sessions/{session_id}/coding/example")
def coding_example(session_id: int, body: CodingExampleBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _open_session(conn, session_id)
        livecoding.select_example(conn, session_id, body.example_id, body.close_answers, body.revision)
        return livecoding.teacher_view(conn, session_id)


@app.post("/api/teacher/sessions/{session_id}/coding/ask")
def coding_ask(session_id: int, body: CodingAskBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _open_session(conn, session_id)
        livecoding.ask(conn, session_id, body.prompt, body.after_line, body.max_lines)
        return livecoding.teacher_view(conn, session_id)


@app.post("/api/teacher/sessions/{session_id}/coding/lines")
def coding_lines(session_id: int, body: CodingLinesBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _open_session(conn, session_id)
        livecoding.set_lines(conn, session_id, body.max_lines)
        return livecoding.teacher_view(conn, session_id)


@app.post("/api/teacher/sessions/{session_id}/coding/close")
def coding_close(session_id: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _open_session(conn, session_id)
        livecoding.close_ask(conn, session_id)
        return livecoding.teacher_view(conn, session_id)


@app.post("/api/teacher/sessions/{session_id}/coding/group")
def coding_group(session_id: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _open_session(conn, session_id)
        livecoding.group_ai(conn, session_id)
        return livecoding.teacher_view(conn, session_id)


@app.post("/api/teacher/sessions/{session_id}/coding/spotlight")
def coding_spotlight(session_id: int, body: CodingPickBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _open_session(conn, session_id)
        livecoding.spotlight(conn, session_id, body.code)
        return livecoding.teacher_view(conn, session_id)


@app.post("/api/teacher/sessions/{session_id}/coding/use")
def coding_use(session_id: int, body: CodingPickBody, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        _open_session(conn, session_id)
        livecoding.use(conn, session_id, body.code)
        return livecoding.teacher_view(conn, session_id)


# ---- end summary and export ----------------------------------------------------


def _any_session(conn, session_id: int) -> dict:
    session = sessions.by_id(conn, session_id)
    if not session:
        raise HTTPException(404, "That session doesn't exist.")
    return session


@app.get("/api/teacher/sessions/{session_id}/summary")
def session_summary(session_id: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        session = _any_session(conn, session_id)
        return {**summary.numbers(conn, session), "note": ai.latest(conn, f"session:{session_id}")}


@app.post("/api/teacher/sessions/{session_id}/summary/note")
def session_note(session_id: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        return summary.note(conn, _any_session(conn, session_id))


def _download(session: dict, extension: str, content: str, media_type: str) -> Response:
    day = time.strftime("%Y-%m-%d", time.localtime(session["created_at"]))
    return Response(
        content, media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="aita-{session["id"]}-{day}.{extension}"'},
    )


@app.get("/api/teacher/sessions/{session_id}/export.csv")
def export_csv(session_id: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        session = _any_session(conn, session_id)
        return _download(session, "csv", summary.export_csv(conn, session), "text/csv; charset=utf-8")


@app.get("/api/teacher/sessions/{session_id}/export.json")
def export_json(session_id: int, _t=Depends(auth.teacher)):
    with db.transaction() as conn:
        session = _any_session(conn, session_id)
        return _download(session, "json", json.dumps(summary.export_json(conn, session), indent=1, ensure_ascii=False), "application/json")


# ---- projector ---------------------------------------------------------------


@app.get("/api/projector")
def projector(_t=Depends(auth.teacher)):
    with db.transaction() as conn:
        session = sessions.current(conn)
        if not session:
            return {"session": None}
        joined = conn.execute("SELECT COUNT(*) FROM participants WHERE session_id = ?", (session["id"],)).fetchone()[0]
        public = _session_public(session)
        done_all = conn.execute(
            "SELECT COUNT(*) FROM participants p WHERE p.session_id = ?1 AND EXISTS (SELECT 1 FROM assignments a WHERE a.participant_id = p.id) "
            "AND NOT EXISTS (SELECT 1 FROM assignments a LEFT JOIN progress g ON g.participant_id = a.participant_id AND g.position = a.position "
            "WHERE a.participant_id = p.id AND g.done_at IS NULL)",
            (session["id"],),
        ).fetchone()[0]
        return {"session": {k: public[k] for k in ("title", "join_code", "part", "join_url")}, "joined": joined,
                "coding": livecoding.projector_view(conn, session["id"]),
                "presentation": sessions.presentation_for_class(session), "drawings": live.drawings(conn, session),
                "tasks": {"done_all": done_all, "joined": joined}, "survey": _survey_counts(conn, session["id"])}


# ---- live drawing ------------------------------------------------------------


@app.websocket("/api/live")
async def live_socket(websocket: WebSocket, role: str = ""):
    """Shapes and the pointer, live: `?role=teacher|projector|student`, signed in by the usual cookies.
    The messages are described in live.py."""
    await live.serve(websocket, role)


# ---- slides ------------------------------------------------------------------


@app.post("/api/teacher/slides", status_code=201)
async def upload_slides(request: Request, _t=Depends(auth.teacher)):
    """The raw file as the body, its name URL-encoded in X-Filename (a header can only carry Latin-1).
    Becomes one picture per slide, once."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > slides.MAX_BYTES:
        raise HTTPException(413, slides.TOO_LARGE)
    data = await request.body()
    try:
        # Rendering takes seconds; keep it off the event loop so the polls and sockets stay quick.
        return await anyio.to_thread.run_sync(slides.ingest, data, unquote(request.headers.get("x-filename", "")))
    except slides.SlideError as e:
        raise HTTPException(e.status, e.message) from None


def _may_see_slide(request: Request, deck: str, n: int) -> bool:
    """The teacher, or a student whose session's lesson (as it was when the session began) has this deck, for
    slides up to two past the one on screen (the student's page fetches the next one early), not the rest ahead."""
    try:
        auth.teacher(request)
        return True
    except HTTPException:
        pass
    try:
        p = auth.participant(request)
    except HTTPException:
        return False
    session = p["session"]
    shown = (sessions.lesson_of(session).get("presentation") or {}).get("deck") == deck
    return shown and n <= session["slide"] + 3  # n counts from 1, the session's slide from 0


@app.get("/api/slides/{deck}/{n}.png")
def slide_picture(deck: str, n: int, request: Request):
    path = slides.image(deck, n) if _may_see_slide(request, deck, n) else None
    if not path:
        raise HTTPException(404, "That slide doesn't exist.")
    # A deck never changes, so a browser can keep each picture for good.
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "private, max-age=31536000, immutable"})


# ---- student -----------------------------------------------------------------


def _me(p: dict) -> dict:
    s = p["session"]
    return {"name": p["name"], "sharing": bool(p["sharing"]), "session": {"id": s["id"], "title": s["title"], "part": s["part"]}}


class JoinBody(BaseModel):
    code: str = Field(max_length=40)


@app.post("/api/join")
def join(body: JoinBody, request: Request, response: Response):
    with db.transaction() as conn:
        session = sessions.by_code(conn, body.code)
        if not session:
            raise HTTPException(404, "No session with that code.")
        # A retry or double-click from a browser that already joined this session is the same participant.
        token = request.cookies.get(auth.PARTICIPANT_COOKIE)
        row = conn.execute(
            "SELECT * FROM participants WHERE token = ? AND session_id = ?", (token or "", session["id"])
        ).fetchone()
        p = dict(row) if row else sessions.join(conn, session)
    auth.set_participant_cookie(response, p["token"])
    return _me({**p, "session": session})


@app.get("/api/me")
def me(p=Depends(auth.participant)):
    return _me(p)


class SharingBody(BaseModel):
    sharing: bool


@app.put("/api/me/sharing")
def set_sharing(body: SharingBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        if body.sharing != bool(p["sharing"]):
            conn.execute(
                "UPDATE participants SET sharing = ?, sharing_changes = sharing_changes + 1 WHERE id = ?",
                (int(body.sharing), p["id"]),
            )
            # Which part of the lecture the switch was flipped in: when the room stops sharing matters.
            conn.execute(
                "INSERT INTO sharing_log (session_id, participant_id, part, sharing, created_at) VALUES (?, ?, ?, ?, ?)",
                (p["session"]["id"], p["id"], p["session"]["part"], int(body.sharing), db.now()),
            )
    return _me({**p, "sharing": int(body.sharing)})


@app.get("/api/state")
def state(p=Depends(auth.participant)):
    with db.transaction() as conn:
        return tasks.state(conn, p)


class CheckBody(BaseModel):
    answer: str = Field(max_length=2000)
    reason: str | None = Field(default=None, max_length=5000)


class LineBody(BaseModel):
    line: str | None = Field(default=None, max_length=5000)


class HelpBody(BaseModel):
    message: str = Field(default="", max_length=5000)
    line: str | None = Field(default=None, max_length=5000)


class ReadBody(BaseModel):
    ids: list[int] = Field(max_length=200)


@app.get("/api/tasks/{position}")
def task_view(position: int, p=Depends(auth.participant)):
    with db.transaction() as conn:
        return tasks.view(conn, p, position)


@app.post("/api/tasks/{position}/check")
def task_check(position: int, body: CheckBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        return tasks.check_choice(conn, p, position, body.answer, body.reason)


@app.post("/api/tasks/{position}/answer")
def task_answer(position: int, body: TextBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        return tasks.answer_open(conn, p, position, body.text)


@app.post("/api/tasks/{position}/run")
def task_run(position: int, body: LineBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        return tasks.run_code(conn, p, position, body.line or "")


@app.post("/api/tasks/{position}/submit")
def task_submit(position: int, body: LineBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        return tasks.submit_code(conn, p, position, body.line or "")


@app.post("/api/tasks/{position}/hint")
def task_hint(position: int, body: LineBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        return tasks.hint(conn, p, position, body.line)


@app.post("/api/tasks/{position}/help")
def task_help(position: int, body: HelpBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        return tasks.ask_help(conn, p, position, body.message, body.line)


@app.post("/api/messages/read")
def messages_read(body: ReadBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        tasks.mark_read(conn, p, body.ids)
    return {"ok": True}


class ExplainBody(BaseModel):
    context: str = Field(max_length=40)
    selection: str = Field(max_length=2000)
    level: str = Field(max_length=20)


class CodingAnswerBody(BaseModel):
    code: str = Field(max_length=5000)
    # The ask the line was written for; a line for an earlier ask is refused.
    ask_no: int | None = None


class SurveyBody(BaseModel):
    answers: dict


@app.get("/api/survey")
def survey_questions(p=Depends(auth.participant)):
    with db.transaction() as conn:
        return survey.questions(conn, p)


@app.post("/api/survey")
def survey_submit(body: SurveyBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        survey.submit(conn, p, body.answers)
    return {"ok": True}


@app.post("/api/coding/answer")
def coding_answer(body: CodingAnswerBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        return livecoding.answer(conn, p["session"]["id"], p["id"], body.code, body.ask_no)


@app.post("/api/explain")
def explain_selection(body: ExplainBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        return explain.explain(conn, p, body.context, body.selection, body.level)


class TelemetryBody(BaseModel):
    context: str = Field(max_length=40)
    visit_id: str = Field(default="", max_length=100)
    events: list[dict] = Field(default_factory=list, max_length=2000)
    draft: str | None = Field(default=None, max_length=telemetry.MAX_CODE)


@app.post("/api/telemetry")
def post_telemetry(body: TelemetryBody, p=Depends(auth.participant)):
    with db.transaction() as conn:
        return {"stored": telemetry.ingest(conn, p, body.model_dump())}
