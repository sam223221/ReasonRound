"""SQLite storage. One connection per request; WAL so telemetry writes don't block reads."""

import json
import sqlite3
import time
from contextlib import contextmanager

from . import config

# A session's row: `part` is where the room is, `slide` the 0-based slide the presentation part shows.
# Kept apart from SCHEMA because the migration below builds the same table again.
LECTURE_SESSIONS = """(
  id INTEGER PRIMARY KEY, lesson_id TEXT NOT NULL, lesson TEXT NOT NULL, title TEXT NOT NULL,
  join_code TEXT NOT NULL, part TEXT NOT NULL CHECK (part IN ('lobby','presentation','coding','tasks','survey','closed')),
  created_at REAL NOT NULL, closed_at REAL, slide INTEGER NOT NULL DEFAULT 0, archived_at REAL)"""

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS teacher_tokens (token TEXT PRIMARY KEY, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS lessons (id TEXT PRIMARY KEY, data TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL, archived_at REAL);
CREATE TABLE IF NOT EXISTS lecture_sessions {LECTURE_SESSIONS};
CREATE TABLE IF NOT EXISTS participants (
  id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES lecture_sessions(id),
  name TEXT NOT NULL, join_index INTEGER NOT NULL, token TEXT NOT NULL UNIQUE,
  sharing INTEGER NOT NULL DEFAULT 1, sharing_changes INTEGER NOT NULL DEFAULT 0,
  position INTEGER NOT NULL DEFAULT 0, joined_at REAL NOT NULL, last_seen REAL NOT NULL,
  UNIQUE (session_id, name));
CREATE TABLE IF NOT EXISTS assignments (
  participant_id INTEGER NOT NULL REFERENCES participants(id), position INTEGER NOT NULL,
  type TEXT NOT NULL, condition TEXT NOT NULL, variant INTEGER NOT NULL,
  PRIMARY KEY (participant_id, position));
CREATE TABLE IF NOT EXISTS progress (
  participant_id INTEGER NOT NULL REFERENCES participants(id), position INTEGER NOT NULL,
  started_at REAL, done_at REAL, draft TEXT, PRIMARY KEY (participant_id, position));
CREATE TABLE IF NOT EXISTS submissions (
  id INTEGER PRIMARY KEY, participant_id INTEGER NOT NULL REFERENCES participants(id), position INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('check','answer','run','submit')),
  answer TEXT, reason TEXT, correct INTEGER, result TEXT, flagged INTEGER NOT NULL DEFAULT 0,
  feedback_group INTEGER, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS hints_given (
  id INTEGER PRIMARY KEY, participant_id INTEGER NOT NULL, position INTEGER NOT NULL,
  text TEXT NOT NULL, source TEXT NOT NULL CHECK (source IN ('teacher','ai')), created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, participant_id INTEGER NOT NULL, position INTEGER,
  kind TEXT NOT NULL CHECK (kind IN ('feedback','help_reply','on_my_way')),
  text TEXT NOT NULL, source TEXT NOT NULL CHECK (source IN ('ai','notes','teacher','ai_approved')),
  created_at REAL NOT NULL, read_at REAL);
CREATE TABLE IF NOT EXISTS help_requests (
  id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL, participant_id INTEGER NOT NULL, position INTEGER NOT NULL,
  message TEXT, code TEXT, status TEXT NOT NULL CHECK (status IN ('open','answered')),
  created_at REAL NOT NULL, answered_at REAL, draft TEXT, draft_source TEXT);
CREATE TABLE IF NOT EXISTS feedback_groups (
  id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL, type TEXT NOT NULL, variant INTEGER NOT NULL,
  label TEXT NOT NULL, reason TEXT NOT NULL, draft TEXT NOT NULL, members TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('draft','sent','skipped')), source TEXT NOT NULL,
  created_at REAL NOT NULL, sent_at REAL);
CREATE TABLE IF NOT EXISTS explains (
  id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL, participant_id INTEGER NOT NULL,
  context TEXT NOT NULL, selection TEXT NOT NULL, term TEXT NOT NULL, level TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS explain_cache (key TEXT PRIMARY KEY, text TEXT NOT NULL, source TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS moderation_cache (key TEXT PRIMARY KEY, flagged INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, participant_id INTEGER NOT NULL, context TEXT NOT NULL,
  visit_id TEXT NOT NULL, t REAL NOT NULL, type TEXT NOT NULL, data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_by_participant ON events (participant_id, context, t);
CREATE TABLE IF NOT EXISTS coding_state (
  session_id INTEGER PRIMARY KEY, code TEXT NOT NULL, output TEXT,
  ask_no INTEGER NOT NULL DEFAULT 0, ask_open INTEGER NOT NULL DEFAULT 0,
  prompt TEXT, after_line INTEGER, spotlight TEXT, used TEXT, ai_groups TEXT,
  active_example_id TEXT, revision INTEGER NOT NULL DEFAULT 0, max_lines INTEGER NOT NULL DEFAULT 5);
CREATE TABLE IF NOT EXISTS coding_examples (
  session_id INTEGER NOT NULL, example_id TEXT NOT NULL, code TEXT NOT NULL, output TEXT,
  PRIMARY KEY (session_id, example_id));
CREATE TABLE IF NOT EXISTS coding_answers (
  session_id INTEGER NOT NULL, ask_no INTEGER NOT NULL, participant_id INTEGER NOT NULL,
  code TEXT NOT NULL, flagged INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL,
  UNIQUE (session_id, ask_no, participant_id));
CREATE TABLE IF NOT EXISTS coding_asks (
  session_id INTEGER NOT NULL, ask_no INTEGER NOT NULL, prompt TEXT NOT NULL, after_line INTEGER NOT NULL, created_at REAL NOT NULL,
  example_id TEXT, max_lines INTEGER, PRIMARY KEY (session_id, ask_no));
CREATE TABLE IF NOT EXISTS drawings (session_id INTEGER, surface TEXT, items TEXT NOT NULL, PRIMARY KEY (session_id, surface));
CREATE TABLE IF NOT EXISTS sharing_log (
  id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL, participant_id INTEGER NOT NULL,
  part TEXT NOT NULL, sharing INTEGER NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS survey_responses (participant_id INTEGER PRIMARY KEY, data TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS summaries (id INTEGER PRIMARY KEY, scope TEXT NOT NULL, provider TEXT NOT NULL, text TEXT NOT NULL, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS summaries_by_scope ON summaries (scope, created_at);
"""


def connect() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


@contextmanager
def transaction():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


# Where a message to a student came from. `notes` is rule-based text from the teacher's prepared
# notes, key ideas or hints: no AI, and no teacher writing live.
SOURCES = ("ai", "notes", "teacher", "ai_approved")


def _migrate(conn) -> None:
    """Brings a database made by an older version up to SCHEMA. Tables are only ever created
    IF NOT EXISTS, so a changed CHECK or a new column has to be applied here."""
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'messages'").fetchone()
    if row and "'notes'" not in row["sql"]:
        # SQLite can't change a CHECK in place: rebuild the table with the new one and copy the rows.
        conn.executescript(
            """
            PRAGMA foreign_keys = OFF;
            BEGIN;
            ALTER TABLE messages RENAME TO messages_old;
            CREATE TABLE messages (
              id INTEGER PRIMARY KEY, participant_id INTEGER NOT NULL, position INTEGER,
              kind TEXT NOT NULL CHECK (kind IN ('feedback','help_reply','on_my_way')),
              text TEXT NOT NULL, source TEXT NOT NULL CHECK (source IN ('ai','notes','teacher','ai_approved')),
              created_at REAL NOT NULL, read_at REAL);
            INSERT INTO messages (id, participant_id, position, kind, text, source, created_at, read_at)
              SELECT id, participant_id, position, kind, text, source, created_at, read_at FROM messages_old;
            DROP TABLE messages_old;
            COMMIT;
            PRAGMA foreign_keys = ON;
            """
        )
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(help_requests)")}
    for name in ("draft", "draft_source"):
        if columns and name not in columns:
            conn.execute(f"ALTER TABLE help_requests ADD COLUMN {name} TEXT")
    # Prepared examples: NULL active example means "the lesson's first", and the code stays as it is.
    added = {
        "coding_state": ("active_example_id TEXT", "revision INTEGER NOT NULL DEFAULT 0", "max_lines INTEGER NOT NULL DEFAULT 5"),
        "coding_asks": ("example_id TEXT", "max_lines INTEGER"),
        "lecture_sessions": ("slide INTEGER NOT NULL DEFAULT 0", "archived_at REAL"),  # the presentation part's slide; archiving
        "lessons": ("archived_at REAL",),  # archived lessons, and their sessions, leave the teacher's front page
    }
    for table, wanted in added.items():
        columns = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for column in wanted:
            if columns and column.split()[0] not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
    row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'lecture_sessions'").fetchone()
    if row and "'presentation'" not in row["sql"]:
        # The old CHECK on `part` refuses "presentation", so rebuild the table. The new one is built under
        # another name and renamed last: renaming the old one away would drag participants' foreign key
        # along with it, to a table that is about to be dropped.
        conn.executescript(
            f"""
            PRAGMA foreign_keys = OFF;
            BEGIN;
            CREATE TABLE lecture_sessions_new {LECTURE_SESSIONS};
            INSERT INTO lecture_sessions_new (id, lesson_id, lesson, title, join_code, part, created_at, closed_at, slide)
              SELECT id, lesson_id, lesson, title, join_code, part, created_at, closed_at, slide FROM lecture_sessions;
            DROP TABLE lecture_sessions;
            ALTER TABLE lecture_sessions_new RENAME TO lecture_sessions;
            COMMIT;
            PRAGMA foreign_keys = ON;
            """
        )


def init() -> None:
    with transaction() as conn:
        _migrate(conn)
        conn.executescript(SCHEMA)


def now() -> float:
    return time.time()


def dumps(value) -> str:
    return json.dumps(value, separators=(",", ":"))


def loads(text):
    return json.loads(text) if text else None
