"""Who is asking: the teacher (one shared password) or a participant (a cookie from joining).

There are no accounts. A participant is a random name and a token inside one session, and the
app never stores anything that identifies a student.
"""

import hmac
import secrets

from fastapi import HTTPException, Request, Response

from . import config, db

TEACHER_COOKIE = "aita_teacher"
PARTICIPANT_COOKIE = "aita_participant"
TEACHER_HOURS = 12
PARTICIPANT_DAYS = 2
LAST_SEEN_EVERY = 10  # seconds; the teacher's idle test is 120 s, so a coarser clock is plenty


def _set_cookie(response: Response, name: str, token: str, max_age: int) -> None:
    response.set_cookie(name, token, max_age=max_age, httponly=True, samesite="lax", secure=config.COOKIE_SECURE, path="/")


def teacher_login(conn, password: str, response: Response) -> None:
    if not config.TEACHER_PASSWORD.strip() or not hmac.compare_digest(password.encode(), config.TEACHER_PASSWORD.encode()):
        raise HTTPException(401, "Wrong password.")
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM teacher_tokens WHERE expires_at < ?", (db.now(),))
    conn.execute("INSERT INTO teacher_tokens (token, expires_at) VALUES (?, ?)", (token, db.now() + TEACHER_HOURS * 3600))
    _set_cookie(response, TEACHER_COOKIE, token, TEACHER_HOURS * 3600)


def teacher_logout(conn, request: Request, response: Response) -> None:
    token = request.cookies.get(TEACHER_COOKIE)
    if token:
        conn.execute("DELETE FROM teacher_tokens WHERE token = ?", (token,))
    response.delete_cookie(TEACHER_COOKIE, path="/")


def teacher(request: Request) -> dict:
    token = request.cookies.get(TEACHER_COOKIE)
    if token:
        with db.transaction() as conn:
            row = conn.execute("SELECT 1 FROM teacher_tokens WHERE token = ? AND expires_at > ?", (token, db.now())).fetchone()
        if row:
            return {"role": "teacher"}
    raise HTTPException(401, "Log in as the teacher.")


def set_participant_cookie(response: Response, token: str) -> None:
    _set_cookie(response, PARTICIPANT_COOKIE, token, PARTICIPANT_DAYS * 86400)


def participant(request: Request) -> dict:
    """The participant row plus its session. Tokens outlive a closed session, but stop working."""
    token = request.cookies.get(PARTICIPANT_COOKIE)
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM participants WHERE token = ?", (token or "",)).fetchone()
        if not row:
            raise HTTPException(401, "Join with the code on the screen.")
        session = conn.execute("SELECT * FROM lecture_sessions WHERE id = ?", (row["session_id"],)).fetchone()
        if session["part"] == "closed":
            raise HTTPException(401, "This session has ended.")
        if db.now() - row["last_seen"] >= LAST_SEEN_EVERY:
            conn.execute("UPDATE participants SET last_seen = ? WHERE id = ?", (db.now(), row["id"]))
        return {**dict(row), "session": dict(session)}
