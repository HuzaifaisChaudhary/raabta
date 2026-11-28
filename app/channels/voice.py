"""Speech in/out (Member B).

transcribe(): local faster-whisper, forced Urdu, with silence filtering
synthesize(): Urdu text-to-speech                           -> gTTS today
"""

import io
import os
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter()


def synthesize(text: str, lang: str = "ur") -> bytes:
    """Return MP3 bytes. Raises RuntimeError on failure."""
    from gtts import gTTS
    buf = io.BytesIO()
    gTTS(text=text, lang=lang if lang in ("ur", "en", "hi") else "ur", timeout=20).write_to_fp(buf)
    return buf.getvalue()


_model = None
_model_lock = threading.Lock()


def load_model():
    """Lazy loading keeps demo/text startup independent of a large model download."""
    global _model
    with _model_lock:
        if _model is None:
            os.environ.setdefault("HF_HOME", str(Path(__file__).resolve().parents[2] / "data" / "huggingface"))
            from faster_whisper import WhisperModel
            cache = os.getenv("WHISPER_DOWNLOAD_ROOT", "").strip() or str(
                Path(__file__).resolve().parents[2] / "data" / "whisper")
            _model = WhisperModel(os.getenv("WHISPER_MODEL", "small"),
                                  device=os.getenv("WHISPER_DEVICE", "cpu"),
                                  compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "int8"),
                                  download_root=cache)
    return _model


def transcribe(audio: bytes, mime_type: str = "audio/ogg") -> str:
    """Transcribe locally in Urdu script; silence/low-confidence audio returns empty."""
    if not audio or len(audio) > 16 * 1024 * 1024 or not mime_type.startswith("audio/"):
        raise ValueError("Expected an audio clip up to 16 MB")
    model = load_model()
    segments, info = model.transcribe(io.BytesIO(audio), language="ur", task="transcribe",
                                      beam_size=5, vad_filter=True,
                                      condition_on_previous_text=False)
    if info.duration > 180:
        raise ValueError("Voice notes must be at most three minutes")
    text = " ".join(s.text.strip() for s in segments
                    if s.no_speech_prob < 0.6 and s.avg_logprob > -1.0).strip()
    return text


class TTSIn(BaseModel):
    text: str = Field(min_length=1, max_length=1500)
    lang: str = "ur"


@router.post("/api/tts")
def tts(body: TTSIn):
    from fastapi.responses import Response
    try:
        return Response(synthesize(body.text, body.lang), media_type="audio/mpeg")
    except Exception:
        raise HTTPException(502, "Speech service unavailable. Please read the text reply.")
