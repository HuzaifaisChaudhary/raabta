"""Send a message TO a patient outside a request/response cycle (Member B).
Used for staff replies during takeover and for reminders."""

import logging

log = logging.getLogger("channels.outbound")


def send_outbound(conversation_id: str, text: str, as_voice: bool = False) -> bool:
    """Deliver text to the patient on whatever channel the conversation lives on. Returns True if sent."""
    if conversation_id.startswith("web:"):
        return True  # already stored by the inbox; the web client picks it up by polling
    if conversation_id.startswith("wa:"):
        # TODO(Member B): send via WhatsApp API (Twilio / Meta Cloud API).
        log.warning("WhatsApp outbound not implemented; message to %s not sent", conversation_id)
        return False
    log.warning("Unknown channel for %s", conversation_id)
    return False
