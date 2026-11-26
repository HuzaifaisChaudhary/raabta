"""Staff dashboard API (Member C). Mounted under /api/admin and /ws/admin."""

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from . import db, store
from .booking import appt_public
from .business import now_pkt

router = APIRouter()


@router.get("/api/admin/summary")
def admin_summary():
    today = now_pkt().strftime("%Y-%m-%d")
    with db.connect() as c:
        upcoming = c.execute("SELECT * FROM appointments WHERE date>=? ORDER BY date, time", (today,)).fetchall()
        handoffs = c.execute("SELECT * FROM handoffs ORDER BY resolved, id DESC LIMIT 50").fetchall()
        convs = c.execute(
            """SELECT cv.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id=cv.conversation_id) AS turns,
                      (SELECT text FROM messages m WHERE m.conversation_id=cv.conversation_id AND role='patient'
                       ORDER BY id LIMIT 1) AS first_message
               FROM conversations cv ORDER BY updated_at DESC LIMIT 50"""
        ).fetchall()
        stats = c.execute(
            """SELECT
                 (SELECT COUNT(*) FROM appointments WHERE status='booked' AND date=?) AS today,
                 (SELECT COUNT(*) FROM appointments WHERE status='booked' AND date>=?) AS upcoming,
                 (SELECT COUNT(*) FROM appointments WHERE source='chatbot') AS by_bot,
                 (SELECT COUNT(*) FROM handoffs WHERE resolved=0) AS open_handoffs,
                 (SELECT COUNT(*) FROM conversations) AS conversations""",
            (today, today),
        ).fetchone()
    return {
        "stats": dict(stats),
        "appointments": [appt_public(r) | {"notes": r["notes"], "created_at": r["created_at"]} for r in upcoming],
        "handoffs": [dict(h) for h in handoffs],
        "conversations": [dict(r) for r in convs],
    }


@router.get("/api/admin/conversations/{cid}")
def conversation(cid: str):
    return {"conversation_id": cid, "human_active": store.is_human_active(cid), "messages": store.get_messages(cid)}


@router.post("/api/admin/handoffs/{hid}/resolve")
def resolve_handoff(hid: int):
    with db.connect() as c:
        c.execute("UPDATE handoffs SET resolved=1 WHERE id=?", (hid,))
    return {"ok": True}


@router.post("/api/admin/conversations/{cid}/takeover")
def takeover(cid: str):
    store.set_human_active(cid, True)
    return {"ok": True}


@router.post("/api/admin/conversations/{cid}/release")
def release(cid: str):
    store.set_human_active(cid, False)
    return {"ok": True}


class StaffReply(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/api/admin/conversations/{cid}/reply")
def staff_reply(cid: str, body: StaffReply):
    from .. import inbox  # lazy: inbox imports core
    delivered = inbox.staff_reply(cid, body.text)
    return {"ok": True, "delivered": delivered}


@router.websocket("/ws/admin")
async def admin_ws(ws: WebSocket):
    """Live event stream for the dashboard (replace polling with this)."""
    await ws.accept()
    q = store.subscribe()
    try:
        while True:
            await ws.send_json(await q.get())
    except WebSocketDisconnect:
        pass
    finally:
        store.unsubscribe(q)
