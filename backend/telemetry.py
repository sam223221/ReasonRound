"""Ingest activity events from the exercise pages and the live-coding screen.

No events are stored for a student who has turned sharing off. Their draft still is: it is what
brings their typed answer back after a reload, not a record of how they worked.
"""

import re

from fastapi import HTTPException

from . import db

MAX_EVENTS = 2000
MAX_CODE = 50_000

# type -> allowed numeric fields; strings are handled separately.
NUMERIC = {
    "visit_start": ("w", "h"),
    "visit_end": (),
    "time": ("active", "idle", "away"),
    "hidden": (),
    "visible": (),
    "idle_start": (),
    "idle_end": ("ms",),
    "dwell": ("line", "ms"),
    "caret": ("line", "ms"),
    "edit": ("line", "ins", "del"),
    "paste": ("line", "chars"),
    "choose": (),
    "move": ("from", "to"),
}


def _clean(event: dict) -> tuple[float, str, dict] | None:
    kind = event.get("type")
    if kind not in NUMERIC or not isinstance(event.get("t"), (int, float)):
        return None
    data = {}
    for key in NUMERIC[kind]:
        value = event.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            data[key] = max(0, min(int(value), 10_000_000))
    if kind == "dwell":
        region = event.get("r")
        if not isinstance(region, str) or not region:
            return None
        data["r"] = region[:40]
    if kind == "choose":
        option = event.get("option")
        if not isinstance(option, str):
            return None
        data["option"] = option[:200]
    return float(event["t"]), kind, data


_TASK_CONTEXT = re.compile(r"task:(\d{1,3})")


def context_position(context) -> int | None:
    """The position in `task:<position>`, or None for anything else."""
    m = _TASK_CONTEXT.fullmatch(context) if isinstance(context, str) else None
    return int(m.group(1)) if m else None


def ingest(conn, p: dict, payload: dict) -> int:
    """Stores a batch of events for the participant, and their draft. Returns how many events were kept
    (0 when not sharing: the draft is saved, the events are dropped)."""
    context = payload.get("context")
    position = context_position(context)
    if context != "coding":
        if position is None or not conn.execute(
            "SELECT 1 FROM assignments WHERE participant_id = ? AND position = ?", (p["id"], position)
        ).fetchone():
            raise HTTPException(422, "Unknown context.")

    draft = payload.get("draft")
    if position is not None and isinstance(draft, str) and len(draft) <= MAX_CODE:
        conn.execute(
            "INSERT INTO progress (participant_id, position, draft) VALUES (?, ?, ?) "
            "ON CONFLICT (participant_id, position) DO UPDATE SET draft = excluded.draft",
            (p["id"], position, draft),
        )
    if not p["sharing"]:
        return 0

    visit_id = str(payload.get("visit_id") or "")[:64]
    if not visit_id:
        raise HTTPException(422, "Missing visit id.")
    events = payload.get("events") or []
    if not isinstance(events, list):
        raise HTTPException(422, "Events must be a list.")
    rows = []
    for event in events[:MAX_EVENTS]:
        cleaned = _clean(event) if isinstance(event, dict) else None
        if cleaned:
            t, kind, data = cleaned
            rows.append((p["id"], context, visit_id, t, kind, db.dumps(data)))
    conn.executemany("INSERT INTO events (participant_id, context, visit_id, t, type, data) VALUES (?, ?, ?, ?, ?, ?)", rows)
    return len(rows)
