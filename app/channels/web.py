"""Web chat channel (Member B)."""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .. import inbox
from ..contracts import IncomingMessage
from ..core import store

router = APIRouter()


class ChatIn(BaseModel):
    session_id: str | None = None
    message: str = Field(min_length=1, max_length=2000)
    is_voice: bool = False


@router.post("/api/chat")
def chat(body: ChatIn):
    sid = body.session_id or "web:" + uuid.uuid4().hex
    reply = inbox.receive(IncomingMessage(channel="web", conversation_id=sid, text=body.message.strip(),
                                          is_voice=body.is_voice))
    if reply is None:  # staff has taken over; their answer arrives via polling below
        return {"session_id": sid, "reply": None, "events": [], "mode": "human"}
    return {"session_id": sid, "reply": reply.text, "events": [e.model_dump(mode="json") for e in reply.events],
            "mode": reply.handled_by, "language": reply.language}


@router.get("/api/chat/{sid}/messages")
def poll(sid: str, after: int = 0):
    """Web client polls this to receive staff replies during a human takeover."""
    return {"messages": [m for m in store.get_messages(sid, after) if m["role"] == "staff"],
            "human_active": store.is_human_active(sid)}


@router.get('/api/presentation-status')
def demo_status():
    import os
    return {'presentation': os.getenv('PRESENTATION_MODE', '').lower() in ('1', 'true', 'yes') and os.getenv('DEMO_MODE', '').lower() in ('1', 'true', 'yes')}
