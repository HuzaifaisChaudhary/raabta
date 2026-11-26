"""End-to-end smoke test of the shared contracts (runs in demo mode, no API key, no network).

    python -m tests.smoke_test

Every member runs this before merging. If it passes, the three modules still fit together.
"""

import os
import tempfile
from pathlib import Path

os.environ["DEMO_MODE"] = "1"

from app.core import db  # noqa: E402

db.DB_PATH = Path(tempfile.mkdtemp()) / "test.db"

from app import brain, channels, core, inbox  # noqa: E402
from app.contracts import AgentReply, IncomingMessage  # noqa: E402
from app.core import booking, store  # noqa: E402
from app.core.business import now_pkt  # noqa: E402

core.init()
ok = 0


def check(name, cond):
    global ok
    assert cond, name
    ok += 1
    print("  ✓", name)


print("brain contract")
r = brain.handle_message(IncomingMessage(conversation_id="test:1", text="fees kitni hai"))
check("returns AgentReply", isinstance(r, AgentReply) and r.text)

print("inbox flow")
cid = "web:smoke"
r = inbox.receive(IncomingMessage(conversation_id=cid, channel="web", text="salam"))
check("bot replied", r is not None and r.handled_by == "demo")
check("patient + bot stored", [m["role"] for m in store.get_messages(cid)] == ["patient", "bot"])

r = inbox.receive(IncomingMessage(conversation_id=cid, channel="web", text="meri gaal sooj gayi hai"))
check("emergency creates handoff event", any(e.type == "handoff" for e in r.events))

print("human takeover")
store.set_human_active(cid, True)
check("bot silent during takeover", inbox.receive(IncomingMessage(conversation_id=cid, text="hello?")) is None)
check("staff reply delivered (web)", inbox.staff_reply(cid, "Ji main Sara hoon, front desk se") is True)
check("staff msg stored", store.get_messages(cid)[-1]["role"] == "staff")
store.set_human_active(cid, False)
check("bot back after release", inbox.receive(IncomingMessage(conversation_id=cid, text="salam")) is not None)

print("booking service")
day = now_pkt()
while True:
    day = day.replace(tzinfo=None) + __import__("datetime").timedelta(days=1)
    if booking.free_slots("dr-ayesha", day):
        break
ds = day.strftime("%Y-%m-%d")
res = booking.book_appointment("Smoke Test", "03001234567", "checkup", ds, booking.free_slots("dr-ayesha", day)[0], "dr-ayesha")
check("booking succeeds", res["success"] and res["event"]["type"] == "booked")
check("lookup finds it", len(booking.find_appointments("03001234567")["upcoming"]) == 1)
try:
    booking.book_appointment("X", "123", "checkup", ds, "10:00")
    check("bad phone rejected", False)
except booking.BookingError:
    check("bad phone rejected", True)

print("confirm + reminders (core functions for A and B)")
ref = res["appointment"]["ref"]
due = booking.appointments_needing_reminder(for_date=ds)
check("appointment needs a reminder", any(a["ref"] == ref for a in due))
check("reminder gives WhatsApp conversation id",
      next(a for a in due if a["ref"] == ref)["whatsapp_conversation_id"] == "wa:+923001234567")
check("first mark_reminder_sent claims it", booking.mark_reminder_sent(ref) is True)
check("second mark is refused (no double send)", booking.mark_reminder_sent(ref) is False)
check("no longer due after sending", all(a["ref"] != ref for a in booking.appointments_needing_reminder(for_date=ds)))
conf = booking.confirm_appointment(ref, "03001234567")
check("confirm works + emits confirmed event", conf["appointment"]["confirmed"] and conf["event"]["type"] == "confirmed")
try:
    booking.confirm_appointment(ref, "03009999999")
    check("confirm with wrong phone refused", False)
except booking.BookingError:
    check("confirm with wrong phone refused", True)
other = next(s for s in booking.free_slots("dr-ayesha", day) if s != res["appointment"]["time"])
moved = booking.reschedule_appointment(ref, "03001234567", ds, other)["appointment"]
check("reschedule resets confirmation and reminder", not moved["confirmed"] and moved["reminder_sent_at"] is None)

print("channels contract")
check("send_outbound web ok", channels.send_outbound("web:x", "hi") is True)
check("routers mount", len(channels.get_routers()) >= 2)

print("analytics (core)")
from app.core import analytics, auth, documents  # noqa: E402
a = analytics.summary(7)
check("analytics counts conversations", a["conversations"] >= 1 and len(a["hours"]) == 24)
check("latency recorded for bot replies", a["avg_latency_ms"] is not None)

print("documents (core -> brain)")
d = documents.add_document("prices.txt", "Braces Rs 150,000\nبریسز".encode())
check("text document stored", d["chars"] > 0)
check("brain can list document text", "Braces" in documents.list_documents()[0]["text"])
try:
    documents.add_document("virus.exe", b"MZ")
    check("bad file type rejected", False)
except documents.DocumentError:
    check("bad file type rejected", True)

print("staff PIN")
os.environ["ADMIN_PIN"] = "4321"
token = auth.check_pin("4321")
check("right PIN gives token", bool(token))
try:
    auth.check_pin("0000")
    check("wrong PIN refused", False)
except Exception:
    check("wrong PIN refused", True)
os.environ.pop("ADMIN_PIN")

print(f"\nALL {ok} CHECKS PASSED")
