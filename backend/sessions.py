"""A lecture session: its join code, who has joined, which part the room is in, and who gets what.

Every participant gets every question once, in the lesson's order (multiple choice, open, code) and
under the feedback mode the teacher picked for it, so "Task 4" is the same question for the whole room.
"""

import json
import secrets
import sqlite3

from . import config, db, lessons, names, slides

JOIN_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0 O 1 I L
PARTS = ("lobby", "presentation", "coding", "tasks", "survey", "closed")


def normalise_code(text: str) -> str:
    return "".join(c for c in text.upper() if not c.isspace() and c != "-")


def _row(row) -> dict | None:
    return dict(row) if row else None


def create(conn, lesson: dict) -> dict:
    """Opens a session on a snapshot of `lesson`. Any session still open is closed first.
    Live coding starts on the first prepared example, a fresh copy of its program."""
    lesson = lessons.normalize(lesson)
    now = db.now()
    conn.execute("UPDATE lecture_sessions SET part = 'closed', closed_at = ? WHERE part != 'closed'", (now,))
    while True:
        code = "".join(secrets.choice(JOIN_ALPHABET) for _ in range(6))
        if not by_code(conn, code):
            break
    cur = conn.execute(
        "INSERT INTO lecture_sessions (lesson_id, lesson, title, join_code, part, created_at) VALUES (?, ?, ?, ?, 'lobby', ?)",
        (lesson["id"], json.dumps(lesson), lesson["title"], code, now),
    )
    first = lesson["coding"]["examples"][0]
    conn.execute("INSERT INTO coding_state (session_id, code, active_example_id) VALUES (?, ?, ?)", (cur.lastrowid, first["code"], first["id"]))
    return by_id(conn, cur.lastrowid)


def public(session: dict) -> dict:
    """The parts of a session row that are safe and useful to show: what the teacher's screens carry."""
    return {
        "id": session["id"],
        "title": session["title"],
        "join_code": session["join_code"],
        "part": session["part"],
        "created_at": session["created_at"],
        "join_url": f"{config.PUBLIC_URL}/?code={session['join_code']}",
    }


def by_id(conn, session_id: int) -> dict | None:
    return _row(conn.execute("SELECT * FROM lecture_sessions WHERE id = ?", (session_id,)).fetchone())


def current(conn) -> dict | None:
    return _row(conn.execute("SELECT * FROM lecture_sessions WHERE part != 'closed' ORDER BY id DESC LIMIT 1").fetchone())


def by_code(conn, code: str) -> dict | None:
    """The open session with this code. Typing it sloppily is fine; a closed session's code is dead."""
    return _row(conn.execute(
        "SELECT * FROM lecture_sessions WHERE join_code = ? AND part != 'closed' ORDER BY id DESC LIMIT 1", (normalise_code(code),)
    ).fetchone())


def join(conn, session: dict) -> dict:
    """A new participant with a random name, a token, and their assignment."""
    lesson = lesson_of(session)
    while True:
        taken = {r["name"] for r in conn.execute("SELECT name FROM participants WHERE session_id = ?", (session["id"],))}
        token = secrets.token_urlsafe(32)
        try:
            conn.execute(
                "INSERT INTO participants (session_id, name, join_index, token, joined_at, last_seen) "
                "SELECT ?, ?, COALESCE(MAX(join_index) + 1, 0), ?, ?, ? FROM participants WHERE session_id = ?",
                (session["id"], names.random_name(taken), token, db.now(), db.now(), session["id"]),
            )
            break
        except sqlite3.IntegrityError:  # someone else just took that name
            continue
    p = dict(conn.execute("SELECT * FROM participants WHERE token = ?", (token,)).fetchone())
    for a in assignment(lesson):
        conn.execute(
            "INSERT INTO assignments (participant_id, position, type, condition, variant) VALUES (?, ?, ?, ?, ?)",
            (p["id"], a["position"], a["type"], a["condition"], a["variant"]),
        )
    return p


def assignment(lesson: dict) -> list[dict]:
    """The tasks every participant gets: each question of the (normalized) lesson under its mode."""
    slots = [
        {"type": t, "condition": q["mode"], "variant": v}
        for t in lessons.CONDITIONS for v, q in enumerate(lesson["tasks"].get(t) or [])
    ]
    return [{"position": i, **s} for i, s in enumerate(slots)]


def set_part(conn, session_id: int, part: str) -> None:
    """Moves the room. A closed session stays closed."""
    if part not in PARTS:
        raise ValueError(f"Unknown part: {part}")
    if part == "closed":
        return close(conn, session_id)
    conn.execute("UPDATE lecture_sessions SET part = ? WHERE id = ? AND part != 'closed'", (part, session_id))


def presentation(session: dict) -> dict | None:
    """The slides this session shows: {"deck", "name", "count", "slide"} (`slide` counts from 0), or None when
    its lesson had none. The deck is the one the lesson had when the session began, so replacing the lesson's
    deck later changes nothing here."""
    given = lesson_of(session).get("presentation") or {}
    meta = slides.meta(given["deck"]) if isinstance(given.get("deck"), str) else None
    if not meta:
        return None
    return {"deck": meta["deck"], "name": given["name"], "count": meta["count"], "slide": session["slide"]}


def presentation_for_class(session: dict) -> dict | None:
    """What the projector and the students get of the slides: {"deck", "count", "slide"}. Never the file's
    name, which can give a lesson away ("week5-with-solutions.pptx")."""
    shown = presentation(session)
    return {k: shown[k] for k in ("deck", "count", "slide")} if shown else None


def set_slide(conn, session_id: int, index: int) -> int:
    """Moves the presentation to slide `index` and returns the slide it is on. An index past either end
    (a screen that hasn't caught up) lands on the first or last slide."""
    shown = presentation(by_id(conn, session_id))
    index = max(0, min(index, shown["count"] - 1)) if shown else 0
    conn.execute("UPDATE lecture_sessions SET slide = ? WHERE id = ? AND part != 'closed'", (index, session_id))
    return index


def close(conn, session_id: int) -> None:
    conn.execute("UPDATE lecture_sessions SET part = 'closed', closed_at = ? WHERE id = ? AND part != 'closed'", (db.now(), session_id))


def lesson_of(session: dict) -> dict:
    """The session's lesson snapshot; one from before prepared examples reads as a single example."""
    return lessons.normalize(json.loads(session["lesson"]))


def question(lesson: dict, a: dict) -> dict:
    return lesson["tasks"][a["type"]][a["variant"]]
