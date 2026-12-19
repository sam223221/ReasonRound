"""Live drawing: the teacher's shapes and pointer, relayed at once to the projector and the class.

Every screen opens one WebSocket, `/api/live?role=teacher|projector|student`, signed in by the usual cookies.
The teacher draws on a surface: `"slide:<n>"` (n counts from 0) or `"coding"`. Coordinates are fractions of
that surface, so a shape lands in the same place on every screen whatever its size. Finished shapes are kept
per surface (and come back with the polls); drafts and the pointer are only passed on. Live coding's shapes
stay on the teacher's and projector's screens: a student's live-coding screen is laid out differently, so
they would land in the wrong place there.

The app runs as one process, so the relay lives in memory (`hub`). Passing a message on never waits on a
socket: each connection has its own queue and writer, so one phone on bad Wi-Fi can't hold up the room. The
database is only touched from worker threads, never on the event loop.

Messages (JSON objects, `t` says which):
  teacher → server   add {surface, item}, remove {surface, id}, clear {surface}, draft {surface, item | null},
                     pointer {surface, x, y} or pointer {surface: null}
  projector → server view {w, h, scroll, size, cw?, ch?}: what it shows of live coding (cw, ch: its code area's
                     size); any change to it clears it
  teacher → server   lead {row, left, size}: where the teacher's copy of the projector's code is scrolled (rows
                     from the top, columns in from the left) and the code size picked ("default", "fit" or
                     pixels); passed on to projectors only, and kept for one that connects later
  anyone → server    ping, answered with pong to that socket only
  server → screens   items {surface, items} first on connect and when the room moves to another surface,
                     then whatever the teacher sends (to everyone but the teacher's own socket; a pen draft
                     to the teacher's and projector's screens only), clear when live coding changes under its
                     shapes, view (to teachers only) and lead (to projectors only)
Anything else, or anything malformed, is ignored.
"""

import asyncio
import json
import math
import threading
from collections import deque
from contextlib import suppress

from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from . import auth, db, sessions

TOOLS = ("rect", "ellipse", "arrow", "line", "dashed", "pen")
COLORS = ("#c4242a", "#1d5fbf", "#2e7d32", "#0e1310")  # red, blue, green, black
MAX_ID = 40
MIN_POINTS, MAX_POINTS = 2, 2000
MAX_ITEMS = 500  # shapes on one surface
LOW, HIGH = -0.1, 1.1  # a shape may run a little past the surface's edge
DIGITS = 4  # coordinates are kept to 1/10 000 of the surface: a fifth of a pixel on a 1920 px slide
MAX_MESSAGE = 256_000  # characters; a pen stroke of MAX_POINTS points is well under this
MAX_VIEW = 100_000  # pixels
MIN_CODE_PX, MAX_CODE_PX = 8, 48  # the code sizes the teacher can pick (frontend/src/lib/codeSize.ts)
SIZE_MODES = ("default", "fit")

STAFF = frozenset({"teacher", "projector"})
EVERYONE = STAFF | {"student"}
TEACHERS = frozenset({"teacher"})
PROJECTORS = frozenset({"projector"})

# Close codes. A screen reconnects after any of them; 4401 stays 4401 until it signs in again.
UNAUTHORIZED = 4401  # no cookie for the role asked for
NO_SESSION = 4404  # the teacher has no session open
TOO_SLOW = 4408  # the socket fell too far behind to keep its shapes right: reconnect to reload them
ENDED = 4410  # its session closed, or another started

BACKLOG = 1000  # messages waiting for one socket before it is let go
TRANSIENT_BACKLOG = 16  # past this many waiting, pointer and draft updates for that socket are dropped: they'd be stale
SEND_TIMEOUT = 10.0  # seconds one send may take before the socket is given up on

# What a send raises when the other end has gone away (or the send timed out).
_GONE = (TimeoutError, OSError, RuntimeError, WebSocketDisconnect)


# ---- what may be drawn ---------------------------------------------------------


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _coordinate(value) -> float | None:
    return round(float(value), DIGITS) if _number(value) and LOW <= value <= HIGH else None


def _item(raw) -> dict | None:
    """A shape as it is kept and passed on, or None when `raw` isn't one. Unknown fields are dropped."""
    if not isinstance(raw, dict):
        return None
    shape_id, tool, color, points = raw.get("id"), raw.get("tool"), raw.get("color"), raw.get("points")
    if not (isinstance(shape_id, str) and 1 <= len(shape_id) <= MAX_ID and tool in TOOLS and color in COLORS):
        return None
    if not (isinstance(points, list) and MIN_POINTS <= len(points) <= MAX_POINTS):
        return None
    kept = []
    for point in points:
        if not (isinstance(point, list) and len(point) == 2):
            return None
        x, y = _coordinate(point[0]), _coordinate(point[1])
        if x is None or y is None:
            return None
        kept.append([x, y])
    return {"id": shape_id, "tool": tool, "color": color, "points": kept}


def _surface(raw, slides: int) -> str | None:
    """`raw` when it names live coding or one of the session's `slides` slides (as "slide:0", never "slide:00")."""
    if raw == "coding":
        return raw
    if isinstance(raw, str) and raw.startswith("slide:"):
        n = raw[len("slide:"):]
        if n.isascii() and n.isdigit() and str(int(n)) == n and int(n) < slides:
            return raw
    return None


def _pixels(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value <= MAX_VIEW


def _view(m: dict) -> dict | None:
    """The projector's live-coding view: its size in pixels, how far the code is scrolled and how large it is,
    and, from a projector that sends them, the size of its code area."""
    w, h, scroll, size = m.get("w"), m.get("h"), m.get("scroll"), m.get("size")
    if not (_pixels(w) and _pixels(h)):
        return None
    if not (_number(scroll) and _number(size) and size > 0):
        return None
    view = {"w": w, "h": h, "scroll": float(scroll), "size": float(size)}
    if "cw" in m or "ch" in m:
        if not (_pixels(m.get("cw")) and _pixels(m.get("ch"))):
            return None
        view |= {"cw": m["cw"], "ch": m["ch"]}
    return view


def _lead(m: dict) -> dict | None:
    """Where the teacher has the projector's code: `row` lines down, `left` columns in, at code size `size`."""
    row, left, size = m.get("row"), m.get("left"), m.get("size")
    if not (_number(row) and row >= 0 and _number(left) and left >= 0):
        return None
    if not (size in SIZE_MODES or (_number(size) and MIN_CODE_PX <= size <= MAX_CODE_PX)):
        return None
    return {"row": row, "left": left, "size": size}


def _audience(surface: str) -> frozenset:
    """Who sees a surface: a slide is the same picture everywhere; live coding only on the teacher's screens."""
    return EVERYONE if surface.startswith("slide:") else STAFF


def surface_of(session: dict) -> str | None:
    """The surface the room is looking at: the slide on screen, live coding, or none (lobby, exercises, survey)."""
    if session["part"] == "presentation":
        return f"slide:{session['slide']}"
    if session["part"] == "coding":
        return "coding"
    return None


# ---- the shapes kept -------------------------------------------------------------


def _lock(conn) -> None:
    """Takes the write lock before reading, so changes to one surface can't interleave. Shapes are also passed on
    while it is held, so every screen gets the changes in the order they were made."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")


def items(conn, session_id: int, surface: str) -> list[dict]:
    """The shapes on a surface, oldest first."""
    row = conn.execute("SELECT items FROM drawings WHERE session_id = ? AND surface = ?", (session_id, surface)).fetchone()
    return json.loads(row["items"]) if row else []


def _keep(conn, session_id: int, surface: str, shapes: list[dict]) -> None:
    if shapes:
        conn.execute(
            "INSERT INTO drawings (session_id, surface, items) VALUES (?, ?, ?) "
            "ON CONFLICT (session_id, surface) DO UPDATE SET items = excluded.items",
            (session_id, surface, db.dumps(shapes)),
        )
    else:
        conn.execute("DELETE FROM drawings WHERE session_id = ? AND surface = ?", (session_id, surface))


def clear(conn, session_id: int, surface: str, *, sender=None) -> None:
    """Takes every shape off a surface and tells every screen that sees it. With nothing on it, nothing is sent."""
    _lock(conn)
    if conn.execute("DELETE FROM drawings WHERE session_id = ? AND surface = ?", (session_id, surface)).rowcount:
        hub.broadcast(session_id, {"t": "clear", "surface": surface}, sender=sender, roles=_audience(surface))


def drawings(conn, session: dict, *, student: bool = False) -> dict | None:
    """What the polls carry: {"surface", "items"} for the surface the room is looking at, or None. A student
    only ever gets a slide's."""
    surface = surface_of(session)
    if surface is None or (student and "student" not in _audience(surface)):
        return None
    return {"surface": surface, "items": items(conn, session["id"], surface)}


def show(conn, session: dict) -> None:
    """Hands every screen the shapes of the surface the room has just moved to (another slide, or another part)."""
    surface = surface_of(session)
    if surface:
        message = {"t": "items", "surface": surface, "items": items(conn, session["id"], surface)}
        hub.broadcast(session["id"], message, roles=_audience(surface))


def reset() -> None:
    """Lets go of every connection. Called when a session starts or ends: only one is ever open, so every
    screen reconnects, to whichever session is open now."""
    hub.reset()


def _add(session_id: int, surface: str, item: dict, sender) -> None:
    with db.transaction() as conn:
        _lock(conn)
        shapes = items(conn, session_id, surface)
        if len(shapes) >= MAX_ITEMS or any(s["id"] == item["id"] for s in shapes):
            return
        _keep(conn, session_id, surface, shapes + [item])
        hub.broadcast(session_id, {"t": "add", "surface": surface, "item": item}, sender=sender, roles=_audience(surface))


def _remove(session_id: int, surface: str, shape_id: str, sender) -> None:
    with db.transaction() as conn:
        _lock(conn)
        shapes = items(conn, session_id, surface)
        left = [s for s in shapes if s["id"] != shape_id]
        if len(left) == len(shapes):
            return
        _keep(conn, session_id, surface, left)
        hub.broadcast(session_id, {"t": "remove", "surface": surface, "id": shape_id}, sender=sender, roles=_audience(surface))


def _clear(session_id: int, surface: str, sender=None) -> None:
    with db.transaction() as conn:
        clear(conn, session_id, surface, sender=sender)


# ---- the relay -----------------------------------------------------------------------


class Connection:
    """One open socket: who is on it, which session it belongs to, and what waits to be sent to it.
    `put` and `end` run on the socket's own event loop; other threads reach them through `post`."""

    def __init__(self, ws, role: str, loop: asyncio.AbstractEventLoop):
        self.ws, self.role, self.loop = ws, role, loop
        self.session_id = 0
        self.slides = 0  # how many slides its session's deck has
        self.pointer_surface: str | None = None  # where this teacher's pointer and draft are showing
        self.draft_surface: str | None = None
        self.close_code: int | None = None
        self._pending: deque[str] = deque()
        self._wake = asyncio.Event()

    def post(self, fn, *args) -> bool:
        """Runs fn(*args) on this socket's event loop, from any thread. False when that loop is gone."""
        try:
            self.loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:
            return False
        return True

    def put(self, text: str, transient: bool = False) -> None:
        """Queues a message. A pointer or draft update is dropped while the socket is behind; a socket too
        far behind to keep up with the shapes is let go, to reconnect and reload them."""
        if self.close_code is not None or (transient and len(self._pending) >= TRANSIENT_BACKLOG):
            return
        if len(self._pending) >= BACKLOG:
            self.end(TOO_SLOW)
            return
        self._pending.append(text)
        self._wake.set()

    def put_first(self, *texts: str) -> None:
        """Puts messages ahead of everything queued, in the order given."""
        for text in reversed(texts):
            self._pending.appendleft(text)
        self._wake.set()

    def end(self, code: int) -> None:
        if self.close_code is None:
            self.close_code = code
        self._pending.clear()
        self._wake.set()

    async def write(self) -> None:
        """Sends what is queued, in order, until the connection ends or a send takes too long."""
        while self.close_code is None:
            if not self._pending:
                self._wake.clear()
                await self._wake.wait()
                continue
            try:
                await asyncio.wait_for(self.ws.send_text(self._pending.popleft()), SEND_TIMEOUT)
            except _GONE:
                self.end(TOO_SLOW)


class Hub:
    """Who is connected to which session. Safe to use from any thread; never waits on a socket."""

    def __init__(self):
        self._lock = threading.Lock()
        self._rooms: dict[int, set[Connection]] = {}
        self._views: dict[int, dict] = {}  # each session's last projector view
        self._leads: dict[int, dict] = {}  # each session's last lead from the teacher

    def join(self, conn: Connection) -> None:
        with self._lock:
            self._rooms.setdefault(conn.session_id, set()).add(conn)

    def leave(self, conn: Connection) -> bool:
        """Takes a connection out of its room; False when it wasn't in one (any more)."""
        with self._lock:
            room = self._rooms.get(conn.session_id)
            if not room or conn not in room:
                return False
            room.discard(conn)
            if not room:
                del self._rooms[conn.session_id]
            return True

    def broadcast(self, session_id: int, message: dict, *, sender: Connection | None = None,
                  roles: frozenset = EVERYONE, transient: bool = False) -> None:
        """Queues `message` for every connection of the session in `roles`, except the one it came from."""
        text = db.dumps(message)
        with self._lock:
            targets = [c for c in self._rooms.get(session_id, ()) if c is not sender and c.role in roles]
        for conn in targets:
            if not conn.post(conn.put, text, transient):
                self.leave(conn)

    def swap_view(self, session_id: int, view: dict) -> dict | None:
        """Keeps the projector's new view and returns the one before it."""
        with self._lock:
            before, self._views[session_id] = self._views.get(session_id), view
        return before

    def view(self, session_id: int) -> dict | None:
        with self._lock:
            return self._views.get(session_id)

    def keep_lead(self, session_id: int, lead: dict) -> None:
        with self._lock:
            self._leads[session_id] = lead

    def lead(self, session_id: int) -> dict | None:
        with self._lock:
            return self._leads.get(session_id)

    def reset(self) -> None:
        with self._lock:
            everyone = [c for room in self._rooms.values() for c in room]
            self._rooms.clear()
            self._views.clear()
            self._leads.clear()
        for conn in everyone:
            conn.post(conn.end, ENDED)


hub = Hub()


class _Refused(Exception):
    def __init__(self, code: int):
        self.code = code


def _open(conn: Connection) -> list[str]:
    """Signs a connection in and joins it to its session. Returns what it gets first: the shapes on the surface
    the room is looking at and, for a teacher, the projector's last view, or for a projector, the teacher's last
    lead. Raises _Refused. Runs in a worker thread."""
    try:
        if conn.role in STAFF:
            auth.teacher(conn.ws)
            participant = None
        elif conn.role == "student":
            participant = auth.participant(conn.ws)
        else:
            raise _Refused(UNAUTHORIZED)
    except HTTPException:
        raise _Refused(UNAUTHORIZED) from None
    with db.transaction() as c:
        _lock(c)  # no shape can come or go between reading the shapes and joining the room
        if participant is None:
            session = sessions.current(c)
            if session is None:
                raise _Refused(NO_SESSION)
        else:
            session = sessions.by_id(c, participant["session_id"])
            if session["part"] == "closed":
                raise _Refused(UNAUTHORIZED)
        conn.session_id = session["id"]
        conn.slides = (sessions.presentation(session) or {}).get("count", 0)
        surface = surface_of(session)
        if surface is None or conn.role not in _audience(surface):
            surface = None
        first = [db.dumps({"t": "items", "surface": surface, "items": items(c, session["id"], surface) if surface else []})]
        hub.join(conn)
    view = hub.view(conn.session_id) if conn.role == "teacher" else None
    if view:
        first.append(db.dumps({"t": "view", **view}))
    lead = hub.lead(conn.session_id) if conn.role == "projector" else None
    if lead:
        first.append(db.dumps({"t": "lead", **lead}))
    return first


def _left(conn: Connection) -> None:
    """A teacher's socket went (a laptop asleep, a dropped Wi-Fi): take its half-drawn shape and pointer away."""
    if conn.draft_surface:
        message = {"t": "draft", "surface": conn.draft_surface, "item": None}
        hub.broadcast(conn.session_id, message, roles=_audience(conn.draft_surface))
    if conn.pointer_surface:
        hub.broadcast(conn.session_id, {"t": "pointer", "surface": None}, roles=_audience(conn.pointer_surface))


async def _projector_view(conn: Connection, m: dict) -> None:
    view = _view(m)
    if view is None:
        return
    before = hub.swap_view(conn.session_id, view)
    if before and before != view:  # scrolled, resized or another code size: the code moved under the shapes
        await run_in_threadpool(_clear, conn.session_id, "coding")
    hub.broadcast(conn.session_id, {"t": "view", **view}, roles=TEACHERS)


async def _teacher(conn: Connection, kind, m: dict) -> None:
    sid = conn.session_id
    if kind == "lead":
        lead = _lead(m)
        if lead:
            hub.keep_lead(sid, lead)
            # Never dropped, even from a socket that is behind: the last one is where the projector must stop.
            hub.broadcast(sid, {"t": "lead", **lead}, sender=conn, roles=PROJECTORS)
        return
    if kind == "pointer" and m.get("surface") is None:  # the pointer left the surface
        if conn.pointer_surface:
            hub.broadcast(sid, {"t": "pointer", "surface": None}, sender=conn, roles=_audience(conn.pointer_surface))
            conn.pointer_surface = None
        return
    surface = _surface(m.get("surface"), conn.slides)
    if surface is None:
        return
    if kind == "pointer":
        x, y = _coordinate(m.get("x")), _coordinate(m.get("y"))
        if x is not None and y is not None:
            conn.pointer_surface = surface
            message = {"t": "pointer", "surface": surface, "x": x, "y": y}
            hub.broadcast(sid, message, sender=conn, roles=_audience(surface), transient=True)
    elif kind == "draft":
        raw = m.get("item")
        item = None if raw is None else _item(raw)
        if raw is None or item:
            conn.draft_surface = surface if item else None
            # A pen stroke in progress goes to the teacher's and projector's screens only: it is resent many times
            # a second, and the class gets it once it's finished. A draft's end is never dropped: a screen would
            # keep showing the half-drawn shape.
            roles = STAFF if item and item["tool"] == "pen" else _audience(surface)
            message = {"t": "draft", "surface": surface, "item": item}
            hub.broadcast(sid, message, sender=conn, roles=roles, transient=item is not None)
    elif kind == "add":
        item = _item(m.get("item"))
        if item:
            await run_in_threadpool(_add, sid, surface, item, conn)
    elif kind == "remove":
        shape_id = m.get("id")
        if isinstance(shape_id, str) and 1 <= len(shape_id) <= MAX_ID:
            await run_in_threadpool(_remove, sid, surface, shape_id, conn)
    elif kind == "clear":
        await run_in_threadpool(_clear, sid, surface, conn)


async def _receive(conn: Connection) -> None:
    """Handles what the socket sends, one message at a time and in order, until it closes."""
    while True:
        message = await conn.ws.receive()
        if message["type"] == "websocket.disconnect":
            return
        text = message.get("text")
        if text is None or len(text) > MAX_MESSAGE:
            continue
        try:
            m = json.loads(text)
        except (ValueError, RecursionError):
            continue
        if not isinstance(m, dict):
            continue
        kind = m.get("t")
        if kind == "ping":
            conn.put(db.dumps({"t": "pong"}))
        elif conn.role == "projector" and kind == "view":
            await _projector_view(conn, m)
        elif conn.role == "teacher":
            await _teacher(conn, kind, m)


async def serve(ws: WebSocket, role: str) -> None:
    """One live connection, from accept to close."""
    await ws.accept()  # before closing, so the browser sees the close code rather than a failed handshake
    conn = Connection(ws, role, asyncio.get_running_loop())
    try:
        first = await run_in_threadpool(_open, conn)
    except _Refused as refused:
        await ws.close(refused.code)
        return
    # Anything passed on while joining is already queued; the shapes as they were at joining go ahead of it.
    conn.put_first(*first)
    reader = asyncio.ensure_future(_receive(conn))
    writer = asyncio.ensure_future(conn.write())
    try:
        await asyncio.wait((reader, writer), return_when=asyncio.FIRST_COMPLETED)
    finally:
        reader.cancel()
        writer.cancel()
        if hub.leave(conn):
            _left(conn)
    # Not gather: when the server is cancelling this connection, gather's CancelledError isn't the one anyio
    # expects, and it escapes the server's cancel scope.
    await asyncio.wait((reader, writer))
    if conn.close_code is not None:
        with suppress(*_GONE):
            await asyncio.wait_for(ws.close(conn.close_code), SEND_TIMEOUT)
    if not reader.cancelled() and reader.exception():
        raise reader.exception()
