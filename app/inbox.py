"""SHARED HUB — the only place where brain, core and channels meet.

  channel adapter ──IncomingMessage──► receive() ──► store patient msg (core)
                                                 ├─ staff has taken over? → stop, staff answers from dashboard
                                                 └─ brain.handle_message() → store bot msg, publish events → AgentReply
  dashboard ──► staff_reply() ──► store staff msg (core) → tell brain → channels.send_outbound()

Keep this file small. Change it only with all three members agreeing.
"""

import logging

from .contracts import AgentReply, IncomingMessage, StoredMessage

log = logging.getLogger("inbox")


def receive(msg: IncomingMessage) -> AgentReply | None:
    from . import brain
    from .core import store

    store.ensure_conversation(msg.conversation_id, msg.channel, msg.user_phone, msg.business_id)
    store.store_message(StoredMessage(conversation_id=msg.conversation_id, role="patient", text=msg.text,
                                      channel=msg.channel, is_voice=msg.is_voice, at=msg.received_at))

    if store.is_human_active(msg.conversation_id):
        return None

    reply = brain.handle_message(msg)
    store.store_message(StoredMessage(conversation_id=msg.conversation_id, role="bot", text=reply.text,
                                      channel=msg.channel, language=reply.language, intent=reply.intent,
                                      is_voice=msg.is_voice, events=reply.events, latency_ms=reply.latency_ms))
    for ev in reply.events:
        store.publish(ev)
    log.info("%s [%s/%s] %sms", msg.conversation_id, reply.intent, reply.language, reply.latency_ms)
    return reply


def staff_reply(conversation_id: str, text: str) -> bool:
    from . import brain, channels
    from .core import store

    with_channel = "whatsapp" if conversation_id.startswith("wa:") else "web"
    store.store_message(StoredMessage(conversation_id=conversation_id, role="staff", text=text, channel=with_channel))
    brain.record_staff_message(conversation_id, text)
    return channels.send_outbound(conversation_id, text)
