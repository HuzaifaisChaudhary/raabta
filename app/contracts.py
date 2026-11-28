"""SHARED CONTRACTS — the only coupling between the three modules.

    brain/     (Member A, AI)        implements  handle_message()
    channels/  (Member B, Channels)  implements  send_outbound(), transcribe(), synthesize()
    core/      (Member C, Platform)  implements  booking service, storage, realtime events

Rules:
  * Never import another member's internals. Import only from this file or from
    the public functions listed under each module's __init__.py.
  * Changing anything here needs a quick OK from all three (it breaks everyone).
  * Add new optional fields freely (with defaults); never rename/remove fields.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Channel = Literal["web", "whatsapp", "voice_call", "test"]
Language = Literal["ur", "roman_ur", "en", "mixed"]
EventType = Literal[
    "booked", "rescheduled", "cancelled",      # appointment changed (data.appointment)
    "confirmed",                               # patient confirmed they will come (data.appointment)
    "handoff",                                 # bot asked for a human (data.urgency, data.reason)
    "human_takeover", "human_release",         # staff took / gave back a conversation
    "message",                                 # any new message stored (data.message)
    "reminder_sent", "reminder_reply",         # reminders (Member B)
]


class IncomingMessage(BaseModel):
    """What every channel hands to the inbox. Built by Member B's adapters."""
    business_id: str = "raabta-dental"
    channel: Channel = "web"
    conversation_id: str                      # web session id, or "wa:+923001234567"
    user_phone: str | None = None             # known on WhatsApp, None on web
    text: str                                 # for voice notes: the transcript
    is_voice: bool = False                    # patient sent audio -> reply with audio too
    audio_url: str | None = None              # original voice note, for the dashboard
    received_at: datetime = Field(default_factory=datetime.utcnow)


class Event(BaseModel):
    type: EventType
    conversation_id: str | None = None
    business_id: str = "raabta-dental"
    data: dict[str, Any] = Field(default_factory=dict)
    at: datetime = Field(default_factory=datetime.utcnow)


class AgentReply(BaseModel):
    """What the brain returns. Channels render text (+ audio if is_voice)."""
    text: str
    language: Language = "ur"
    events: list[Event] = Field(default_factory=list)
    handled_by: Literal["bot", "demo", "human_pending"] = "bot"
    intent: str | None = None                 # e.g. "booking", "price", "emergency" (for analytics)
    latency_ms: int | None = None


class StoredMessage(BaseModel):
    """One line of a conversation transcript (stored by core, shown on dashboard)."""
    conversation_id: str
    role: Literal["patient", "bot", "staff"]
    text: str
    channel: Channel = "web"
    language: Language | None = None
    intent: str | None = None
    is_voice: bool = False
    events: list[Event] = Field(default_factory=list)
    latency_ms: int | None = None             # bot replies only: time to answer (analytics)
    at: datetime = Field(default_factory=datetime.utcnow)
