"""Speech in/out (Member B).

transcribe(): Urdu speech-to-text for WhatsApp voice notes  -> TODO (Whisper / Google STT)
synthesize(): Urdu text-to-speech                           -> gTTS today
"""

import io

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()


def synthesize(text: str, lang: str = "ur") -> bytes:
    """Return MP3 bytes. Raises RuntimeError on failure."""
    from gtts import gTTS
    buf = io.BytesIO()
    gTTS(text=text, lang=lang if lang in ("ur", "en", "hi") else "ur").write_to_fp(buf)
    return buf.getvalue()


def transcribe(audio: bytes, mime_type: str = "audio/ogg") -> str:
    """Return the Urdu transcript of a voice note. TODO(Member B): implement."""
    raise NotImplementedError("Speech-to-text not implemented yet")


class TTSIn(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    lang: str = "ur"


@router.post("/api/tts")
def tts(body: TTSIn):
    from fastapi.responses import Response
    try:
        return Response(synthesize(body.text, body.lang), media_type="audio/mpeg")
    except Exception as e:
        raise HTTPException(502, f"TTS failed: {e}")
