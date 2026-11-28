"""Bounded Twilio audio downloads and one-day media files with unguessable names."""
import os
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import state

MEDIA = Path(__file__).resolve().parents[2] / 'static' / 'media'
MAX_AUDIO_BYTES = 16 * 1024 * 1024
EXTENSIONS = {'audio/ogg': '.ogg', 'audio/mpeg': '.mp3', 'audio/mp3': '.mp3',
              'audio/mp4': '.m4a', 'audio/x-m4a': '.m4a', 'audio/wav': '.wav',
              'audio/x-wav': '.wav', 'audio/webm': '.webm', 'audio/amr': '.amr',
              'audio/aac': '.aac', 'audio/3gpp': '.3gp'}


def public_base_url() -> str:
    value = os.getenv('PUBLIC_BASE_URL', '').strip().rstrip('/')
    parsed = urlsplit(value)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
        raise RuntimeError('Set PUBLIC_BASE_URL to your public HTTPS origin (no path).')
    return value


def cleanup() -> None:
    if not MEDIA.exists():
        return
    cutoff = time.time() - 86400
    for path in MEDIA.iterdir():
        if path.is_file() and path.suffix in set(EXTENSIONS.values()) and path.stat().st_mtime < cutoff:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass


def save_audio(data: bytes, mime: str, cid: str) -> str:
    if not data or len(data) > MAX_AUDIO_BYTES:
        raise ValueError('Empty or oversized audio')
    ext = EXTENSIONS.get(mime.split(';')[0].lower().strip())
    if not ext:
        raise ValueError('Unsupported audio format')
    MEDIA.mkdir(parents=True, exist_ok=True)
    filename = uuid.uuid4().hex + ext
    (MEDIA / filename).write_bytes(data)
    state.save_media(filename, cid)
    return '/static/media/' + filename


def download_audio(url: str) -> bytes:
    """Only send Twilio credentials to Twilio. Never forward them to CDN redirects."""
    parsed = urlsplit(url)
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or not (host == 'api.twilio.com' or host.endswith('.api.twilio.com')) or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError('Unexpected Twilio media URL')
    auth = (os.environ['TWILIO_ACCOUNT_SID'], os.environ['TWILIO_AUTH_TOKEN'])
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        with client.stream('GET', url, auth=auth) as response:
            # Twilio may return a presigned media CDN URL. Fetch without credentials.
            if response.is_redirect:
                target = response.headers.get('location', '')
            else:
                response.raise_for_status()
                return _read_bounded(response)
        parsed = urlsplit(target)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise ValueError('Unexpected media redirect')
        # Trust the URL supplied by Twilio's authenticated HTTPS endpoint, not a webhook-supplied CDN.
        with client.stream('GET', target) as response:
            response.raise_for_status()
            return _read_bounded(response)


def _read_bounded(response) -> bytes:
    data = bytearray()
    for chunk in response.iter_bytes():
        data.extend(chunk)
        if len(data) > MAX_AUDIO_BYTES:
            raise ValueError('Audio exceeds 16 MB')
    if not data:
        raise ValueError('Empty audio')
    return bytes(data)
