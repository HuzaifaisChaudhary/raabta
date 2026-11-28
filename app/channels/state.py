"""Channel-owned delivery state. Core owns its tables; these are registered extensions."""
from ..core import db

# Import before core.init() (channels.__init__ imports outbound, which imports this module).
db.register_schema("""
CREATE TABLE IF NOT EXISTS channel_incoming (
    sid TEXT PRIMARY KEY,
    status TEXT NOT NULL DEFAULT 'accepted',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS channel_reminders (
    ref TEXT NOT NULL, date TEXT NOT NULL, time TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'sending',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (ref, date, time)
);
CREATE TABLE IF NOT EXISTS channel_media (
    filename TEXT PRIMARY KEY, conversation_id TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
""")


def accept_incoming(sid: str) -> bool:
    with db.connect() as c:
        c.execute("DELETE FROM channel_incoming WHERE created_at < datetime('now', '-2 days')")
        return c.execute("INSERT OR IGNORE INTO channel_incoming(sid) VALUES (?)", (sid,)).rowcount == 1


def incoming_done(sid: str, status: str) -> None:
    with db.connect() as c:
        c.execute("UPDATE channel_incoming SET status=? WHERE sid=?", (status, sid))


def claim_reminder(appt: dict) -> bool:
    """Atomic across processes. An ambiguous send remains claimed for manual investigation."""
    with db.connect() as c:
        return c.execute("INSERT OR IGNORE INTO channel_reminders(ref,date,time) VALUES (?,?,?)",
                         (appt['ref'], appt['date'], appt['time'])).rowcount == 1


def finish_reminder(appt: dict) -> None:
    with db.connect() as c:
        c.execute("UPDATE channel_reminders SET status='sent' WHERE ref=? AND date=? AND time=?",
                  (appt['ref'], appt['date'], appt['time']))


def save_media(filename: str, cid: str) -> None:
    with db.connect() as c:
        c.execute("INSERT INTO channel_media(filename,conversation_id) VALUES (?,?)", (filename, cid))


def recent_media() -> list[dict]:
    with db.connect() as c:
        c.execute("DELETE FROM channel_media WHERE created_at < datetime('now', '-1 day')")
        return [dict(r) for r in c.execute("SELECT * FROM channel_media ORDER BY created_at DESC LIMIT 50")]
