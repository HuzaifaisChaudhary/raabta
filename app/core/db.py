"""SQLite storage (Member C). Each module may add its OWN tables via register_schema();
never ALTER another module's tables."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "clinic.db"

CORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id TEXT NOT NULL DEFAULT 'muskaan-dental',
    ref TEXT UNIQUE NOT NULL,
    patient_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    service TEXT NOT NULL,
    doctor_id TEXT NOT NULL,
    date TEXT NOT NULL,      -- YYYY-MM-DD (PKT)
    time TEXT NOT NULL,      -- HH:MM 24h
    notes TEXT,
    status TEXT NOT NULL DEFAULT 'booked',   -- booked | cancelled | completed | no_show
    source TEXT NOT NULL DEFAULT 'chatbot',
    conversation_id TEXT,
    reminder_sent_at TEXT,
    confirmed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_appt_slot ON appointments(doctor_id, date, time, status);
CREATE INDEX IF NOT EXISTS idx_appt_phone ON appointments(phone);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id TEXT NOT NULL DEFAULT 'muskaan-dental',
    conversation_id TEXT NOT NULL,
    role TEXT NOT NULL,          -- patient | bot | staff
    text TEXT NOT NULL,
    channel TEXT NOT NULL,
    language TEXT,
    intent TEXT,
    is_voice INTEGER NOT NULL DEFAULT 0,
    events TEXT NOT NULL DEFAULT '[]',
    latency_ms INTEGER,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_msg_conv ON messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS conversations (
    conversation_id TEXT PRIMARY KEY,
    business_id TEXT NOT NULL DEFAULT 'muskaan-dental',
    channel TEXT NOT NULL,
    user_phone TEXT,
    human_active INTEGER NOT NULL DEFAULT 0,   -- 1 = staff took over, bot stays silent
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS handoffs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id TEXT NOT NULL DEFAULT 'muskaan-dental',
    conversation_id TEXT,
    reason TEXT NOT NULL,
    urgency TEXT NOT NULL,          -- normal | urgent | emergency
    patient_phone TEXT,
    summary TEXT,
    resolved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id TEXT NOT NULL DEFAULT 'muskaan-dental',
    filename TEXT NOT NULL,
    mime TEXT,
    text TEXT NOT NULL,          -- extracted plain text; the brain indexes this
    chars INTEGER NOT NULL,
    pages INTEGER,
    uploaded_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id TEXT NOT NULL DEFAULT 'muskaan-dental',
    type TEXT NOT NULL,
    conversation_id TEXT,
    data TEXT NOT NULL DEFAULT '{}',
    at TEXT NOT NULL
);
"""

_extra_schemas: list[str] = []


def register_schema(sql: str) -> None:
    """Other modules call this at import time to add their own tables."""
    _extra_schemas.append(sql)


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with connect() as c:
        c.executescript(CORE_SCHEMA)
        for s in _extra_schemas:
            c.executescript(s)
        _migrate(c)


# Columns added after the first release. CREATE TABLE IF NOT EXISTS won't add them to old databases.
MIGRATIONS = [
    ("messages", "latency_ms", "INTEGER"),
]


def _migrate(c) -> None:
    for table, column, decl in MIGRATIONS:
        cols = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
