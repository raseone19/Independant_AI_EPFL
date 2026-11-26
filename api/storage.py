"""SQLite storage for the test API. One file, created on first start. Fake data only."""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import rules

SCHEMA = """
CREATE TABLE IF NOT EXISTS clients (
  code        TEXT PRIMARY KEY,          -- pseudonymous code, never a name
  spitex_org  TEXT NOT NULL,
  age_band    TEXT NOT NULL,
  sex         TEXT NOT NULL CHECK (sex IN ('F', 'M')),
  created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
  id                   INTEGER PRIMARY KEY AUTOINCREMENT,
  client_code          TEXT NOT NULL REFERENCES clients(code) ON DELETE CASCADE,
  test                 TEXT NOT NULL DEFAULT 'chair_stand_30s',
  measured_at          TEXT NOT NULL,
  stands               INTEGER NOT NULL,
  reliable             INTEGER NOT NULL,
  quality              REAL,
  arms_used_suspected  INTEGER NOT NULL DEFAULT 0,
  arms_used            INTEGER NOT NULL DEFAULT 0,
  hand_count           INTEGER,
  needed_help          INTEGER,
  notes                TEXT,
  source               TEXT NOT NULL,
  reference            INTEGER,
  suggested_level      INTEGER,
  created_at           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_by_client ON sessions (client_code, measured_at);
CREATE TABLE IF NOT EXISTS webhooks (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  url         TEXT NOT NULL,
  event       TEXT NOT NULL,
  secret      TEXT,
  created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deliveries (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  webhook_id   INTEGER NOT NULL,
  event        TEXT NOT NULL,
  url          TEXT NOT NULL,
  status_code  INTEGER,
  error        TEXT,
  sent_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mock_inbox (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  received_at   TEXT NOT NULL,
  event         TEXT,
  signature_ok  INTEGER,
  body          TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: str) -> sqlite3.Connection:
    con = sqlite3.connect(db_path, check_same_thread=False, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


@contextmanager
def db(db_path: str):
    """A connection that commits on success and is always closed."""
    con = connect(db_path)
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with db(db_path) as con:
        con.executescript(SCHEMA)


def insert_session(con: sqlite3.Connection, client: sqlite3.Row, s: dict) -> int:
    ref = rules.reference(client["age_band"], client["sex"])
    level = rules.suggested_level(s["stands"], s["reliable"], client["age_band"], client["sex"], s.get("arms_used", False))
    cur = con.execute(
        """INSERT INTO sessions (client_code, measured_at, stands, reliable, quality, arms_used_suspected, arms_used,
                                 hand_count, needed_help, notes, source, reference, suggested_level, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (client["code"], s["measured_at"], s["stands"], int(s["reliable"]), s.get("quality"),
         int(s.get("arms_used_suspected", False)), int(s.get("arms_used", False)), s.get("hand_count"),
         None if s.get("needed_help") is None else int(s["needed_help"]), s.get("notes"), s["source"],
         ref, level, now()),
    )
    return cur.lastrowid


def seed_demo(db_path: str, inbox_url: str, inbox_secret: str) -> bool:
    """Three made-up clients with a few weeks of results, and a webhook to the mock Spitex inbox.

    Runs only when the database is empty. Returns True if it seeded.
    """
    with db(db_path) as con:
        if con.execute("SELECT COUNT(*) FROM clients").fetchone()[0]:
            return False
        today = datetime.now(timezone.utc).replace(hour=10, minute=0, second=0, microsecond=0)
        demo = [
            ("C-001", "Spitex Demo Lausanne", "75-79", "F", [6, 8, 9, 11]),
            ("C-002", "Spitex Demo Lausanne", "85-89", "M", [0, 3, 4]),
            ("C-003", "Spitex Demo Vevey", "70-74", "F", [12, 13, 13]),
        ]
        for code, org, age, sex, counts in demo:
            con.execute("INSERT INTO clients VALUES (?, ?, ?, ?, ?)", (code, org, age, sex, now()))
            client = con.execute("SELECT * FROM clients WHERE code = ?", (code,)).fetchone()
            for i, stands in enumerate(counts):
                weeks_ago = 3 * (len(counts) - 1 - i)
                insert_session(con, client, {
                    "measured_at": (today - timedelta(weeks=weeks_ago)).isoformat(timespec="seconds"),
                    "stands": stands, "reliable": True, "quality": 0.9, "source": "manual",
                    "notes": "Demo data, not a real person",
                })
        con.execute("INSERT INTO webhooks (url, event, secret, created_at) VALUES (?, ?, ?, ?)",
                    (inbox_url, "session.created", inbox_secret, now()))
    return True
