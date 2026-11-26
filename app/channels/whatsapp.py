"""WhatsApp channel (Member B). TODO: implement.

Plan (Twilio WhatsApp Sandbox is the fastest path; Meta Cloud API also works):
  1. POST /webhooks/whatsapp receives From="whatsapp:+923001234567", Body, NumMedia, MediaUrl0, MediaContentType0
  2. If NumMedia>0 and audio: download MediaUrl0 (with Twilio auth) -> voice.transcribe() -> text, is_voice=True
  3. inbox.receive(IncomingMessage(channel="whatsapp", conversation_id="wa:+923001234567",
                                   user_phone="03001234567", text=..., is_voice=...))
  4. Reply: text via TwiML / REST; if is_voice also send voice.synthesize() audio (needs a public URL to the mp3)
  5. Expose the local server with `cloudflared tunnel --url http://localhost:8000` or ngrok for the webhook.
"""

from fastapi import APIRouter

router = APIRouter()


@router.post("/webhooks/whatsapp")
def whatsapp_webhook():
    return {"todo": "Member B implements WhatsApp here"}
