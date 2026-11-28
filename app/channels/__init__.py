"""CHANNELS — Member B (web chat widget, WhatsApp, voice notes STT/TTS, reminders, outbound).

Public API:
    send_outbound(conversation_id, text, as_voice=False) -> bool
    transcribe(audio_bytes, mime_type) -> str
    synthesize(text, lang) -> bytes (mp3)
    routers                                  list of FastAPI routers to mount
"""

from .outbound import send_outbound
from .voice import synthesize, transcribe


def get_routers():
    from . import reminders, voice, web, whatsapp  # lazy to avoid import cycles with inbox
    return [web.router, voice.router, whatsapp.router, reminders.router]


__all__ = ["send_outbound", "transcribe", "synthesize", "get_routers"]
