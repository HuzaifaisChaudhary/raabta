"""Staff PIN login for the dashboard (Member C).

Set ADMIN_PIN in .env. If it is not set, the dashboard stays open (local development only).
A correct PIN sets an HttpOnly cookie holding an HMAC token; the token changes on every server restart.
"""

import hashlib
import hmac
import os
import secrets
import time

from fastapi import HTTPException, Request, WebSocket

COOKIE = "muskaan_staff"
_SALT = secrets.token_bytes(32)
_failures: list[float] = []
MAX_FAILURES, WINDOW_S = 5, 300


def pin() -> str:
    return os.getenv("ADMIN_PIN", "").strip()


def enabled() -> bool:
    return bool(pin())


def _token() -> str:
    return hmac.new(_SALT, ("staff:" + pin()).encode(), hashlib.sha256).hexdigest()


def check_pin(candidate: str) -> str:
    """Return a session token for a correct PIN. Raises 401/429."""
    now = time.monotonic()
    _failures[:] = [t for t in _failures if now - t < WINDOW_S]
    if len(_failures) >= MAX_FAILURES:
        raise HTTPException(429, "Too many wrong PINs. Wait 5 minutes.")
    if not enabled() or not hmac.compare_digest((candidate or "").strip().encode(), pin().encode()):
        _failures.append(now)
        raise HTTPException(401, "Wrong PIN")
    return _token()


def _valid(token: str | None) -> bool:
    return not enabled() or (bool(token) and hmac.compare_digest(token, _token()))


def require_staff(request: Request) -> None:
    """FastAPI dependency for every /api/admin route."""
    if not _valid(request.cookies.get(COOKIE)):
        raise HTTPException(401, "Staff login required")


def websocket_allowed(ws: WebSocket) -> bool:
    return _valid(ws.cookies.get(COOKIE))
