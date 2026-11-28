"""Shared WhatsApp transport for bot replies, staff takeover and reminders."""
import logging
import os
import re

from twilio.http.http_client import TwilioHttpClient
from twilio.rest import Client

from . import state  # register channel schemas before core.init()

log = logging.getLogger('channels.outbound')


def whatsapp_address(to: str) -> str:
    number = to.removeprefix('wa:').removeprefix('whatsapp:').strip()
    if re.fullmatch(r'03\d{9}', number):
        number = '+92' + number[1:]
    if not re.fullmatch(r'\+[1-9]\d{7,14}', number):
        raise ValueError('Expected an international phone number or Pakistani mobile number')
    return 'whatsapp:' + number


def send_whatsapp(to: str, text: str, media_url: str | None = None) -> list[str]:
    """Return Twilio SIDs after API acceptance; raise on failure (acceptance != phone delivery)."""
    sid = os.getenv('TWILIO_ACCOUNT_SID', '').strip()
    token = os.getenv('TWILIO_AUTH_TOKEN', '').strip()
    sender = os.getenv('TWILIO_WHATSAPP_FROM', '').strip()
    if not all((sid, token, sender)):
        raise RuntimeError('Set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_WHATSAPP_FROM')
    client = Client(sid, token, http_client=TwilioHttpClient(timeout=20, max_retries=0))
    recipient = whatsapp_address(to)
    source = whatsapp_address(sender)
    chunks = [text[i:i + 1500] for i in range(0, len(text), 1500)]
    sids = []
    for chunk in chunks:
        msg = client.messages.create(from_=source, to=recipient, body=chunk)
        sids.append(msg.sid)
    if media_url:
        # Audio travels separately: WhatsApp audio does not support a text caption.
        msg = client.messages.create(from_=source, to=recipient, media_url=[media_url])
        sids.append(msg.sid)
    return sids


def send_voice_reply(to: str, text: str, cid: str) -> None:
    from .media import public_base_url, save_audio
    from .voice import synthesize
    base = public_base_url()
    audio_url = save_audio(synthesize(text, 'ur'), 'audio/mpeg', cid)
    send_whatsapp(to, '', media_url=base + audio_url)


def send_outbound(conversation_id: str, text: str, as_voice: bool = False) -> bool:
    if conversation_id.startswith('web:'):
        return True  # inbox already stored it; web client polls for staff messages
    if not conversation_id.startswith('wa:'):
        return False
    try:
        send_whatsapp(conversation_id, text)
    except Exception as exc:
        log.error('WhatsApp send failed (%s)', type(exc).__name__)
        return False
    if as_voice:
        try:
            send_voice_reply(conversation_id, text, conversation_id)
        except Exception as exc:
            log.error('Voice reply failed; text was sent (%s)', type(exc).__name__)
    return True
