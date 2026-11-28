"""Twilio WhatsApp webhook: authenticate, acknowledge immediately, then call the inbox."""
import logging
import os
import re

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
from twilio.request_validator import RequestValidator

from .. import inbox
from ..contracts import IncomingMessage
from . import media, outbound, state, voice

router = APIRouter()
log = logging.getLogger('channels.whatsapp')
VOICE_FALLBACK = 'معذرت، آواز واضح نہیں تھی، براہِ کرم لکھ کر بھیجیں۔'
UNSUPPORTED = 'براہِ کرم لکھ کر یا آڈیو پیغام بھیجیں۔'


def _sender(value: str) -> tuple[str, str]:
    if not re.fullmatch(r'whatsapp:\+[1-9]\d{7,14}', value):
        raise ValueError('Invalid WhatsApp sender')
    number = value.removeprefix('whatsapp:')
    local = '0' + number[3:] if re.fullmatch(r'\+923\d{9}', number) else number
    return 'wa:' + number, local


@router.post('/webhooks/whatsapp')
async def whatsapp_webhook(request: Request, background: BackgroundTasks):
    token = os.getenv('TWILIO_AUTH_TOKEN', '').strip()
    try:
        url = media.public_base_url() + '/webhooks/whatsapp'
    except RuntimeError:
        raise HTTPException(503, 'WhatsApp public URL is not configured')
    form = await request.form()
    if not token or not RequestValidator(token).validate(url, form, request.headers.get('X-Twilio-Signature', '')):
        raise HTTPException(403, 'Invalid Twilio signature')
    fields = {k: str(v) for k, v in form.items()}
    sid = fields.get('MessageSid', '')
    try:
        _sender(fields.get('From', ''))
        if not re.fullmatch(r'(SM|MM)[0-9a-fA-F]{32}', sid):
            raise ValueError('Invalid message SID')
        if int(fields.get('NumMedia', '0')) < 0:
            raise ValueError('Invalid media count')
    except ValueError:
        raise HTTPException(400, 'Invalid WhatsApp message')
    # SQLite work runs off the event loop. Unique SID also protects against concurrent retries.
    from starlette.concurrency import run_in_threadpool
    if await run_in_threadpool(state.accept_incoming, sid):
        background.add_task(process_message, fields)
    return Response('<Response></Response>', media_type='application/xml')


def process_message(fields: dict[str, str]) -> None:
    sid = fields['MessageSid']
    cid, phone = _sender(fields['From'])
    body = fields.get('Body', '').strip()
    is_voice, audio_url = False, None
    try:
        media.cleanup()
        count = int(fields.get('NumMedia', '0'))
        mime = fields.get('MediaContentType0', '').split(';')[0].strip().lower()
        if count and mime.startswith('audio/'):
            try:
                audio = media.download_audio(fields.get('MediaUrl0', ''))
                audio_url = media.save_audio(audio, mime, cid)
                body = voice.transcribe(audio, mime).strip()
                if not body:
                    raise ValueError('Empty transcript')
                is_voice = True
            except Exception as exc:
                log.warning('Voice transcription failed (%s)', type(exc).__name__)
                # This is a channel-level delivery error; no invented patient text goes to the brain.
                outbound.send_whatsapp(cid, VOICE_FALLBACK)
                state.incoming_done(sid, 'voice_failed')
                return
        elif count and not body:
            outbound.send_whatsapp(cid, UNSUPPORTED)
            state.incoming_done(sid, 'unsupported')
            return
        if not body:
            state.incoming_done(sid, 'empty')
            return
        reply = inbox.receive(IncomingMessage(channel='whatsapp', conversation_id=cid,
                                              user_phone=phone, text=body,
                                              is_voice=is_voice, audio_url=audio_url))
        if reply is not None:
            outbound.send_whatsapp(cid, reply.text)
            if is_voice:
                try:
                    outbound.send_voice_reply(cid, reply.text, cid)
                except Exception as exc:
                    log.warning('Speech reply failed; text was sent (%s)', type(exc).__name__)
        state.incoming_done(sid, 'done')
    except Exception as exc:
        # Do not automatically replay an inbox call: it may already have booked an appointment.
        log.error('WhatsApp background processing failed (%s); inspect channel_incoming', type(exc).__name__)
        state.incoming_done(sid, 'failed')
