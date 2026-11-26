"""App entry point. Each member only adds their router here (one line each)."""

import logging
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from . import brain, channels, core  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

STATIC = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="Muskaan - Urdu AI receptionist")
core.init()

for r in core.routers:                          # Member C: dashboard API, login, /ws/admin
    app.include_router(r)
for r in channels.get_routers():                # Member B: /api/chat, /api/tts, /webhooks/whatsapp
    app.include_router(r)
# Member A: brain has no HTTP routes; it is called through app/inbox.py


@app.get("/api/health")
def health():
    return {"ok": True, "mode": "claude" if brain.claude_available() else "demo", "model": brain.MODEL}


@app.get("/")
def chat_page():
    return FileResponse(STATIC / "chat" / "index.html")


@app.get("/admin")
def admin_page():
    return FileResponse(STATIC / "admin" / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
