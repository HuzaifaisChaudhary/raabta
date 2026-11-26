"""Booking service (Member C). Pure business logic + validation, no AI.

Public functions are called by brain/tools.py (Member A) and by reminders (Member B).
They raise BookingError with a patient-safe English message on bad input. State-changing
functions return {"success": True, ..., "event": {...}}; the event becomes a contracts.Event.
"""

import json
import random
import re
import string
from datetime import datetime, timedelta

from . import db
from .business import CLINIC, DOCTORS, SERVICES, now_pkt

DOCTOR_BY_ID = {d["id"]: d for d in DOCTORS}
SERVICE_BY_ID = {s["id"]: s for s in SERVICES}


class BookingError(Exception):
    pass


ToolError = BookingError  # old name


# ---------- helpers ----------

def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("92") and len(digits) == 12:
        digits = "0" + digits[2:]
    if not re.fullmatch(r"03\d{9}", digits):
        raise BookingError("Invalid mobile number. Expected Pakistani format 03XXXXXXXXX (11 digits).")
    return digits


def parse_date(s: str) -> datetime:
    try:
        return datetime.strptime(s, "%Y-%m-%d")
    except (TypeError, ValueError):
        raise BookingError("Date must be YYYY-MM-DD.")


def parse_time(s: str) -> str:
    try:
        return datetime.strptime(s.strip(), "%H:%M").strftime("%H:%M")
    except (AttributeError, ValueError):
        raise BookingError("Time must be 24-hour HH:MM, e.g. 17:30.")


def all_slots(day: datetime) -> list[str]:
    step = timedelta(minutes=CLINIC["slot_minutes"])
    out = []
    for start, end in CLINIC["hours"][day.weekday()]:
        t = datetime.combine(day.date(), datetime.strptime(start, "%H:%M").time())
        stop = datetime.combine(day.date(), datetime.strptime(end, "%H:%M").time())
        while t + step <= stop:
            out.append(t.strftime("%H:%M"))
            t += step
    return out


def taken_slots(doctor_id: str, date: str) -> set[str]:
    with db.connect() as c:
        rows = c.execute(
            "SELECT time FROM appointments WHERE doctor_id=? AND date=? AND status='booked'", (doctor_id, date)
        ).fetchall()
    return {r["time"] for r in rows}


def free_slots(doctor_id: str, day: datetime) -> list[str]:
    doc = DOCTOR_BY_ID[doctor_id]
    if day.weekday() not in doc["days"]:
        return []
    date = day.strftime("%Y-%m-%d")
    slots = [s for s in all_slots(day) if s not in taken_slots(doctor_id, date)]
    now = now_pkt()
    if date == now.strftime("%Y-%m-%d"):
        cutoff = (now + timedelta(minutes=30)).strftime("%H:%M")
        slots = [s for s in slots if s > cutoff]
    return slots


def to_12h(t: str) -> str:
    return datetime.strptime(t, "%H:%M").strftime("%I:%M %p").lstrip("0")


def appt_public(row) -> dict:
    d = DOCTOR_BY_ID.get(row["doctor_id"], {})
    s = SERVICE_BY_ID.get(row["service"], {})
    return {
        "ref": row["ref"],
        "patient_name": row["patient_name"],
        "phone": row["phone"],
        "service": s.get("en", row["service"]),
        "service_ur": s.get("ur", ""),
        "doctor": d.get("name", row["doctor_id"]),
        "doctor_ur": d.get("name_ur", ""),
        "date": row["date"],
        "day": datetime.strptime(row["date"], "%Y-%m-%d").strftime("%A"),
        "time": row["time"],
        "time_12h": to_12h(row["time"]),
        "status": row["status"],
        "confirmed": bool(row["confirmed"]),
        "reminder_sent_at": row["reminder_sent_at"],
    }


def new_ref() -> str:
    return "RD-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=5))


def pick_doctor(service: str, doctor_id: str | None) -> list[str]:
    svc = SERVICE_BY_ID.get(service)
    if not svc:
        raise BookingError(f"Unknown service '{service}'. Valid: {', '.join(SERVICE_BY_ID)}")
    if doctor_id:
        if doctor_id not in svc["doctors"]:
            raise BookingError(f"{doctor_id} does not provide {service}. Doctors for it: {', '.join(svc['doctors'])}")
        return [doctor_id]
    return list(svc["doctors"])


def check_not_past(date: str, time: str | None = None) -> None:
    now = now_pkt()
    today = now.strftime("%Y-%m-%d")
    if date < today or (date == today and time and time <= now.strftime("%H:%M")):
        raise BookingError("That date/time is in the past.")


# ---------- tools ----------

def check_availability(date: str, service: str = "checkup", doctor_id: str | None = None) -> dict:
    day = parse_date(date)
    check_not_past(date)
    if (day.date() - now_pkt().date()).days > 60:
        raise BookingError("Bookings open only 60 days ahead.")
    if not CLINIC["hours"][day.weekday()]:
        return {"date": date, "day": day.strftime("%A"), "clinic_open": False, "message": "Clinic is closed on this day."}
    result = []
    for did in pick_doctor(service, doctor_id):
        slots = free_slots(did, day)
        result.append({
            "doctor_id": did,
            "doctor": DOCTOR_BY_ID[did]["name"],
            "works_this_day": day.weekday() in DOCTOR_BY_ID[did]["days"],
            "free_slots_24h": slots,
        })
    return {"date": date, "day": day.strftime("%A"), "clinic_open": True, "service": service, "doctors": result}


def book_appointment(patient_name: str, phone: str, service: str, date: str, time: str,
                     doctor_id: str | None = None, notes: str = "") -> dict:
    name = (patient_name or "").strip()
    if len(name) < 2:
        raise BookingError("Patient name is required.")
    phone = normalize_phone(phone)
    parse_date(date)
    time = parse_time(time)
    check_not_past(date, time)
    day = parse_date(date)
    for did in pick_doctor(service, doctor_id):
        if time in free_slots(did, day):
            ref = new_ref()
            with db.connect() as c:
                c.execute(
                    "INSERT INTO appointments(ref, patient_name, phone, service, doctor_id, date, time, notes) VALUES (?,?,?,?,?,?,?,?)",
                    (ref, name, phone, service, did, date, time, notes or ""),
                )
                row = c.execute("SELECT * FROM appointments WHERE ref=?", (ref,)).fetchone()
            appt = appt_public(row)
            return {"success": True, "appointment": appt, "event": {"type": "booked", "appointment": appt}}
    raise BookingError("That slot is not available. Call check_availability and offer other times.")


def find_appointments(phone: str) -> dict:
    phone = normalize_phone(phone)
    today = now_pkt().strftime("%Y-%m-%d")
    with db.connect() as c:
        rows = c.execute(
            "SELECT * FROM appointments WHERE phone=? AND status='booked' AND date>=? ORDER BY date, time",
            (phone, today),
        ).fetchall()
    return {"phone": phone, "upcoming": [appt_public(r) for r in rows]}


def _get_owned(ref: str, phone: str):
    phone = normalize_phone(phone)
    with db.connect() as c:
        row = c.execute("SELECT * FROM appointments WHERE ref=? AND status='booked'", ((ref or "").upper().strip(),)).fetchone()
    if not row or row["phone"] != phone:
        raise BookingError("No active appointment found for that reference and mobile number.")
    return row


def cancel_appointment(ref: str, phone: str) -> dict:
    row = _get_owned(ref, phone)
    with db.connect() as c:
        c.execute("UPDATE appointments SET status='cancelled' WHERE id=?", (row["id"],))
        row = c.execute("SELECT * FROM appointments WHERE id=?", (row["id"],)).fetchone()
    appt = appt_public(row)
    return {"success": True, "appointment": appt, "event": {"type": "cancelled", "appointment": appt}}


def reschedule_appointment(ref: str, phone: str, new_date: str, new_time: str) -> dict:
    row = _get_owned(ref, phone)
    parse_date(new_date)
    new_time = parse_time(new_time)
    check_not_past(new_date, new_time)
    if new_time not in free_slots(row["doctor_id"], parse_date(new_date)):
        raise BookingError("New slot not available with the same doctor. Call check_availability first.")
    with db.connect() as c:
        # New time = needs a fresh reminder and a fresh confirmation.
        c.execute("UPDATE appointments SET date=?, time=?, confirmed=0, reminder_sent_at=NULL WHERE id=?",
                  (new_date, new_time, row["id"]))
        row = c.execute("SELECT * FROM appointments WHERE id=?", (row["id"],)).fetchone()
    appt = appt_public(row)
    return {"success": True, "appointment": appt, "event": {"type": "rescheduled", "appointment": appt}}


def confirm_appointment(ref: str, phone: str) -> dict:
    """Patient confirmed they will come (e.g. replied "جی" to a reminder). For Member A's tool."""
    row = _get_owned(ref, phone)
    with db.connect() as c:
        c.execute("UPDATE appointments SET confirmed=1 WHERE id=?", (row["id"],))
        row = c.execute("SELECT * FROM appointments WHERE id=?", (row["id"],)).fetchone()
    appt = appt_public(row)
    return {"success": True, "appointment": appt, "event": {"type": "confirmed", "appointment": appt}}


def appointments_needing_reminder(for_date: str | None = None) -> list[dict]:
    """Booked appointments on `for_date` (default: tomorrow, Pakistan time) with no reminder sent yet.
    For Member B's reminder sender. Each item also carries `whatsapp_conversation_id` ("wa:+92...")."""
    day = for_date or (now_pkt() + timedelta(days=1)).strftime("%Y-%m-%d")
    with db.connect() as c:
        rows = c.execute(
            """SELECT * FROM appointments WHERE date=? AND status='booked' AND reminder_sent_at IS NULL
               ORDER BY time""", (day,)).fetchall()
    return [appt_public(r) | {"whatsapp_conversation_id": "wa:+92" + r["phone"][1:]} for r in rows]


def mark_reminder_sent(ref: str) -> bool:
    """Record that the reminder went out. Returns False if it was already marked, so a second
    sender (or a retry) can tell and skip: no patient gets the same reminder twice."""
    with db.connect() as c:
        cur = c.execute(
            "UPDATE appointments SET reminder_sent_at=datetime('now') WHERE ref=? AND reminder_sent_at IS NULL",
            ((ref or "").upper().strip(),))
    return cur.rowcount == 1


def escalate_to_human(reason: str, urgency: str = "normal", patient_phone: str = "", summary: str = "",
                      _session_id: str = "") -> dict:
    if urgency not in ("normal", "urgent", "emergency"):
        urgency = "normal"
    phone = ""
    if patient_phone:
        try:
            phone = normalize_phone(patient_phone)
        except BookingError:
            phone = patient_phone
    with db.connect() as c:
        cur = c.execute(
            "INSERT INTO handoffs(conversation_id, reason, urgency, patient_phone, summary) VALUES (?,?,?,?,?)",
            (_session_id, reason, urgency, phone, summary),
        )
    return {
        "success": True,
        "ticket": cur.lastrowid,
        "message": "Clinic staff have been notified and will call the patient back." if urgency != "emergency"
        else "Staff alerted. Patient must still go to hospital emergency / call 1122 now.",
        "event": {"type": "handoff", "urgency": urgency},
    }


