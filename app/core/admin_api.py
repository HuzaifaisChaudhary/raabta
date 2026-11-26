"""Staff dashboard API (Member C). Mounted under /api/admin and /ws/admin. Every route needs the staff PIN
(see core/auth.py) except login/session."""

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from . import analytics, auth, db, documents, store
from .booking import appt_public
from .business import now_pkt

public = APIRouter()
router = APIRouter(dependencies=[Depends(auth.require_staff)])


# ---------- login ----------

class LoginIn(BaseModel):
    pin: str = Field(min_length=1, max_length=32)


@public.get("/api/admin/session")
def session():
    return {"auth_required": auth.enabled()}


@public.post("/api/admin/login")
def login(body: LoginIn, response: Response):
    token = auth.check_pin(body.pin)
    response.set_cookie(auth.COOKIE, token, httponly=True, samesite="strict", max_age=12 * 3600)
    return {"ok": True}


@public.post("/api/admin/logout")
def logout(response: Response):
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


# ---------- front desk ----------

@router.get("/api/admin/summary")
def admin_summary():
    today = now_pkt().strftime("%Y-%m-%d")
    with db.connect() as c:
        upcoming = c.execute("SELECT * FROM appointments WHERE date>=? ORDER BY date, time", (today,)).fetchall()
        handoffs = c.execute("SELECT * FROM handoffs ORDER BY resolved, id DESC LIMIT 50").fetchall()
        convs = c.execute(
            """SELECT cv.*, (SELECT COUNT(*) FROM messages m WHERE m.conversation_id=cv.conversation_id) AS turns,
                      (SELECT text FROM messages m WHERE m.conversation_id=cv.conversation_id AND role='patient'
                       ORDER BY id LIMIT 1) AS first_message,
                      (SELECT text FROM messages m WHERE m.conversation_id=cv.conversation_id
                       ORDER BY id DESC LIMIT 1) AS last_message
               FROM conversations cv ORDER BY updated_at DESC LIMIT 50"""
        ).fetchall()
        stats = c.execute(
            """SELECT
                 (SELECT COUNT(*) FROM appointments WHERE status='booked' AND date=?) AS today,
                 (SELECT COUNT(*) FROM appointments WHERE status='booked' AND date>=?) AS upcoming,
                 (SELECT COUNT(*) FROM appointments WHERE source='chatbot') AS by_bot,
                 (SELECT COUNT(*) FROM handoffs WHERE resolved=0) AS open_handoffs,
                 (SELECT COUNT(*) FROM conversations WHERE human_active=1) AS live_takeovers,
                 (SELECT COUNT(*) FROM conversations) AS conversations""",
            (today, today),
        ).fetchone()
    return {
        "stats": dict(stats),
        "appointments": [appt_public(r) | {"notes": r["notes"], "created_at": r["created_at"], "source": r["source"]}
                         for r in upcoming],
        "handoffs": [dict(h) for h in handoffs],
        "conversations": [dict(r) for r in convs],
    }


@router.get("/api/admin/conversations/{cid}")
def conversation(cid: str):
    with db.connect() as c:
        cv = c.execute("SELECT * FROM conversations WHERE conversation_id=?", (cid,)).fetchone()
    if not cv:
        raise HTTPException(404, "No such conversation")
    return {**dict(cv), "human_active": bool(cv["human_active"]), "messages": store.get_messages(cid)}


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
    if not store.is_human_active(cid):  # staff must take over first, so bot and human never both answer
        store.set_human_active(cid, True)
    delivered = inbox.staff_reply(cid, body.text.strip())
    return {"ok": True, "delivered": delivered}


# ---------- analytics ----------

@router.get("/api/admin/analytics")
def get_analytics(days: int = 7):
    return analytics.summary(days)


# ---------- knowledge documents ----------

@router.get("/api/admin/documents")
def list_docs():
    return {"documents": documents.list_documents(with_text=False)}


@router.post("/api/admin/documents")
async def upload_doc(file: UploadFile = File(...)):
    data = await file.read(documents.MAX_BYTES + 1)
    try:
        doc = documents.add_document(file.filename or "document", data, file.content_type)
    except documents.DocumentError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "document": doc}


@router.delete("/api/admin/documents/{doc_id}")
def delete_doc(doc_id: int):
    if not documents.delete_document(doc_id):
        raise HTTPException(404, "No such document")
    return {"ok": True}


# ---------- live events ----------

@public.websocket("/ws/admin")
async def admin_ws(ws: WebSocket):
    """Live event stream for the dashboard."""
    if not auth.websocket_allowed(ws):
        await ws.close(code=4401)
        return
    await ws.accept()
    q = store.subscribe()
    try:
        while True:
            await ws.send_json(await q.get())
    except WebSocketDisconnect:
        pass
    finally:
        store.unsubscribe(q)
