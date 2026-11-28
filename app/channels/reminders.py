"""Day-before reminder sender and staff-only demo controls (all owned by channels)."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from .. import brain
from ..contracts import Event, StoredMessage
from ..core import booking, now_pkt, store
from ..core.auth import enabled, require_staff
from . import media, outbound, state

log = logging.getLogger('channels.reminders')


def reminder_text(appt: dict) -> str:
    hour, minute = map(int, appt['time'].split(':'))
    period = 'صبح' if hour < 12 else 'دوپہر' if hour < 17 else 'شام' if hour < 20 else 'رات'
    clock = str(hour % 12 or 12) + (f':{minute:02d}' if minute else '')
    doctor = appt.get('doctor_ur') or appt['doctor']
    return (f"السلام علیکم {appt['patient_name']}! کل {appt['date']} {period} {clock} بجے "
            f"{doctor} کے ساتھ آپ کی اپائنٹمنٹ ہے ({appt['ref']})۔ "
            "تصدیق کے لیے 'جی' لکھیں یا وقت بدلنے کے لیے بتائیں۔")


def send_due_reminders() -> dict:
    """API acceptance counts as sent. Atomic channel claims stop concurrent/duplicate sends."""
    if not all(os.getenv(k, '').strip() for k in
               ('TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_WHATSAPP_FROM')):
        raise RuntimeError('Configure Twilio before sending reminders')
    sent, failed, skipped = [], [], []
    for appt in booking.appointments_needing_reminder():
        if not state.claim_reminder(appt):
            skipped.append(appt['ref'])
            continue
        cid = appt['whatsapp_conversation_id']
        text = reminder_text(appt)
        try:
            outbound.send_whatsapp(cid, text)
            # Required by Member A: persist context before the patient can answer 'haan'.
            brain.record_outbound_message(cid, text)
            booking.mark_reminder_sent(appt['ref'])
            store.ensure_conversation(cid, 'whatsapp', appt['phone'])
            store.store_message(StoredMessage(conversation_id=cid, role='bot', text=text,
                                              channel='whatsapp', language='ur', intent='reminder'))
            store.publish(Event(type='reminder_sent', conversation_id=cid,
                                data={'appointment': appt, 'ref': appt['ref']}))
            state.finish_reminder(appt)
            sent.append(appt['ref'])
        except Exception as exc:
            # A timeout may mean Twilio accepted the message. Keep the claim to avoid duplicates.
            failed.append(appt['ref'])
            log.error('Reminder failed (%s); inspect channel_reminders before retrying', type(exc).__name__)
    return {'sent': sent, 'failed': failed, 'skipped': skipped}


def in_sending_window(now: datetime) -> bool:
    return 10 <= now.hour < 20


async def reminder_loop():
    while True:
        try:
            await run_in_threadpool(media.cleanup)
            if os.getenv('REMINDERS_ENABLED', '1').lower() in ('1', 'true', 'yes'):
                # Refuse unattended sending while the dashboard is publicly open without a PIN.
                if enabled() and all(os.getenv(k, '').strip() for k in
                                     ('TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_WHATSAPP_FROM')) and in_sending_window(now_pkt()):
                    await run_in_threadpool(send_due_reminders)
        except Exception as exc:
            log.error('Reminder cycle failed (%s)', type(exc).__name__)
        await asyncio.sleep(15 * 60)


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(reminder_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


router = APIRouter(lifespan=lifespan, dependencies=[Depends(require_staff)])


def require_configured_staff():
    # Core auth deliberately leaves local dev open with no PIN. These controls can send paid messages.
    if not enabled():
        raise HTTPException(503, 'Set ADMIN_PIN and sign in at /admin before using channel controls')


@router.post('/api/admin/reminders/send', dependencies=[Depends(require_configured_staff)])
def send_reminders_now():
    """Same tomorrow-only, once-only sender; bypasses the clock window for demonstrations."""
    if not all(os.getenv(key, '').strip() for key in
               ('TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_WHATSAPP_FROM')):
        raise HTTPException(503, 'Configure Twilio credentials in .env first')
    return send_due_reminders()


@router.get('/admin/channels')
def channels_page():
    return FileResponse(Path(__file__).resolve().parents[2] / 'static/chat/channels.html')


@router.get('/api/admin/channels/status')
def channels_status():
    from .voice import _model
    return {'twilio_configured': all(os.getenv(k, '').strip() for k in
                                    ('TWILIO_ACCOUNT_SID', 'TWILIO_AUTH_TOKEN', 'TWILIO_WHATSAPP_FROM')),
            'public_url_configured': bool(os.getenv('PUBLIC_BASE_URL', '').strip()),
            'staff_pin_configured': enabled(),
            'reminders_enabled': os.getenv('REMINDERS_ENABLED', '1').lower() in ('1', 'true', 'yes'),
            'whisper_loaded': _model is not None,
            'model': os.getenv('WHISPER_MODEL', 'small'),
            'due': booking.appointments_needing_reminder(),
            'media': state.recent_media()}


@router.get('/api/admin/channels/join-qr')
def sandbox_join_qr():
    import io
    from urllib.parse import urlencode
    import qrcode
    import qrcode.image.svg
    from fastapi import Response
    code = os.getenv('TWILIO_SANDBOX_JOIN_CODE', '').strip().removeprefix('join ')
    if not code:
        raise HTTPException(503, 'Set TWILIO_SANDBOX_JOIN_CODE in .env')
    sender = outbound.whatsapp_address(os.getenv('TWILIO_WHATSAPP_FROM', 'whatsapp:+14155238886'))
    link = 'https://wa.me/' + sender.removeprefix('whatsapp:+') + '?' + urlencode({'text': 'join ' + code})
    image = qrcode.make(link, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=4)
    buf = io.BytesIO()
    image.save(buf)
    return Response(buf.getvalue(), media_type='image/svg+xml')
