"""Conversation store, takeover flag and event bus (Member C)."""

import asyncio
import json
import logging
from datetime import datetime

from ..contracts import Event, StoredMessage
from . import db

log = logging.getLogger("core.store")

# Live listeners (dashboard WebSockets register an asyncio.Queue here).
_listeners: set[asyncio.Queue] = set()
_loop: asyncio.AbstractEventLoop | None = None


def ensure_conversation(conversation_id: str, channel: str, user_phone: str | None = None,
                        business_id: str = "muskaan-dental") -> None:
    with db.connect() as c:
        c.execute(
            """INSERT INTO conversations(conversation_id, business_id, channel, user_phone) VALUES (?,?,?,?)
               ON CONFLICT(conversation_id) DO UPDATE SET updated_at=datetime('now'),
               user_phone=COALESCE(excluded.user_phone, conversations.user_phone)""",
            (conversation_id, business_id, channel, user_phone),
        )


def store_message(m: StoredMessage) -> int:
    with db.connect() as c:
        cur = c.execute(
            """INSERT INTO messages(conversation_id, role, text, channel, language, intent, is_voice, events,
                                   latency_ms, at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (m.conversation_id, m.role, m.text, m.channel, m.language, m.intent, int(m.is_voice),
             json.dumps([e.model_dump(mode="json") for e in m.events], ensure_ascii=False), m.latency_ms,
             m.at.isoformat()),
        )
        c.execute("UPDATE conversations SET updated_at=datetime('now') WHERE conversation_id=?", (m.conversation_id,))
        mid = cur.lastrowid
    publish(Event(type="message", conversation_id=m.conversation_id,
                  data={"id": mid, **m.model_dump(mode="json", exclude={"events"})}))
    return mid


def get_messages(conversation_id: str, after_id: int = 0) -> list[dict]:
    with db.connect() as c:
        rows = c.execute(
            "SELECT * FROM messages WHERE conversation_id=? AND id>? ORDER BY id", (conversation_id, after_id)
        ).fetchall()
    return [dict(r) | {"events": json.loads(r["events"])} for r in rows]


def is_human_active(conversation_id: str) -> bool:
    with db.connect() as c:
        r = c.execute("SELECT human_active FROM conversations WHERE conversation_id=?", (conversation_id,)).fetchone()
    return bool(r and r["human_active"])


def set_human_active(conversation_id: str, active: bool) -> None:
    with db.connect() as c:
        c.execute("UPDATE conversations SET human_active=? WHERE conversation_id=?", (int(active), conversation_id))
    publish(Event(type="human_takeover" if active else "human_release", conversation_id=conversation_id))


def publish(event: Event) -> None:
    """Persist an event and push it to live dashboard listeners. Safe to call from any thread."""
    with db.connect() as c:
        c.execute("INSERT INTO events(business_id, type, conversation_id, data, at) VALUES (?,?,?,?,?)",
                  (event.business_id, event.type, event.conversation_id,
                   json.dumps(event.data, ensure_ascii=False, default=str), event.at.isoformat()))
    if _loop and _listeners:
        payload = event.model_dump(mode="json")
        for q in list(_listeners):
            _loop.call_soon_threadsafe(q.put_nowait, payload)


def subscribe() -> asyncio.Queue:
    """Called from an async route (e.g. a WebSocket) to receive live events."""
    global _loop
    _loop = asyncio.get_running_loop()
    q: asyncio.Queue = asyncio.Queue()
    _listeners.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    _listeners.discard(q)


def now_iso() -> str:
    return datetime.utcnow().isoformat()
