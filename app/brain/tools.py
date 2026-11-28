"""Tool schemas the agent sees + dispatcher (Member A). The logic lives in core.booking."""

import json

from ..core import booking
from . import knowledge
from ..core.booking import DOCTOR_BY_ID, SERVICE_BY_ID, BookingError

TOOL_DEFS = [
    {
        "name": "check_availability",
        "description": "List free 30-minute appointment slots on one date for a service, per doctor who provides it. Use before proposing or booking any time.",
        "input_schema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "service": {"type": "string", "enum": list(SERVICE_BY_ID), "description": "Service id; use 'checkup' if unsure."},
                "doctor_id": {"type": "string", "enum": list(DOCTOR_BY_ID), "description": "Optional preferred doctor."},
            },
            "required": ["date"],
        },
    },
    {
        "name": "book_appointment",
        "description": "Book an appointment after the patient confirmed the details. Returns a reference code (e.g. RD-7K2QX) to share with the patient.",
        "input_schema": {
            "type": "object",
            "properties": {
                "patient_name": {"type": "string"},
                "phone": {"type": "string", "description": "Pakistani mobile, 03XXXXXXXXX"},
                "service": {"type": "string", "enum": list(SERVICE_BY_ID)},
                "date": {"type": "string", "description": "YYYY-MM-DD"},
                "time": {"type": "string", "description": "24-hour HH:MM, must be a free slot"},
                "doctor_id": {"type": "string", "enum": list(DOCTOR_BY_ID)},
                "notes": {"type": "string", "description": "Short symptom note in English, optional"},
            },
            "required": ["patient_name", "phone", "service", "date", "time"],
        },
    },
    {
        "name": "find_appointments",
        "description": "Look up a patient's upcoming booked appointments by mobile number.",
        "input_schema": {
            "type": "object",
            "properties": {"phone": {"type": "string"}},
            "required": ["phone"],
        },
    },
    {
        "name": "cancel_appointment",
        "description": "Cancel an appointment. Requires the reference code and the mobile number it was booked with.",
        "input_schema": {
            "type": "object",
            "properties": {"ref": {"type": "string"}, "phone": {"type": "string"}},
            "required": ["ref", "phone"],
        },
    },
    {
        "name": "reschedule_appointment",
        "description": "Move an appointment to a new free slot with the same doctor.",
        "input_schema": {
            "type": "object",
            "properties": {
                "ref": {"type": "string"},
                "phone": {"type": "string"},
                "new_date": {"type": "string", "description": "YYYY-MM-DD"},
                "new_time": {"type": "string", "description": "24-hour HH:MM"},
            },
            "required": ["ref", "phone", "new_date", "new_time"],
        },
    },
    {
        "name": "confirm_appointment",
        "description": "Mark an appointment as confirmed when the patient agrees to come (e.g. replies yes to a reminder). Requires the reference code and the mobile number it was booked with. If the reference is not in the conversation, use find_appointments first.",
        "input_schema": {
            "type": "object",
            "properties": {"ref": {"type": "string"}, "phone": {"type": "string"}},
            "required": ["ref", "phone"],
        },
    },
    {
        "name": "escalate_to_human",
        "description": "Alert clinic staff on the dashboard: emergencies/red-flag symptoms, complaints, billing issues, unanswerable questions, or patient asks for a human.",
        "input_schema": {
            "type": "object",
            "properties": {
                "reason": {"type": "string", "description": "Short English reason"},
                "urgency": {"type": "string", "enum": ["normal", "urgent", "emergency"]},
                "patient_phone": {"type": "string"},
                "summary": {"type": "string", "description": "1-2 sentence English summary for staff"},
            },
            "required": ["reason", "urgency"],
        },
    },
]

SEARCH_TOOL = {
    "name": "search_clinic_documents",
    "description": "Search the clinic's uploaded documents (price lists, policies, offers) by keywords. Send keywords in BOTH Urdu script and Roman Urdu/English, e.g. 'فیس fee price کراؤن crown'. Returns the best 5 passages with document name and page.",
    "input_schema": {"type": "object", "properties": {"query": {"type": "string", "description": "Keywords, Urdu + Roman/English"}}, "required": ["query"]},
}


def tool_defs() -> list[dict]:
    """The search tool is only offered when documents are too big to include in the prompt."""
    return TOOL_DEFS + [SEARCH_TOOL] if knowledge.use_search() else TOOL_DEFS


TOOL_FUNCS = {
    "check_availability": booking.check_availability,
    "book_appointment": booking.book_appointment,
    "find_appointments": booking.find_appointments,
    "cancel_appointment": booking.cancel_appointment,
    "reschedule_appointment": booking.reschedule_appointment,
    "escalate_to_human": booking.escalate_to_human,
    # booking.confirm_appointment is added by core (Member C); stay importable until it lands.
    "confirm_appointment": getattr(booking, "confirm_appointment", None),
    "search_clinic_documents": lambda query="": knowledge.search_documents(query),
}

ALLOWED_ARGS = {t["name"]: set(t["input_schema"]["properties"]) for t in TOOL_DEFS + [SEARCH_TOOL]}


def run_tool(name: str, args: dict, session_id: str = "") -> tuple[str, bool, dict | None]:
    """Execute a tool. Returns (json_result, is_error, ui_event)."""
    fn = TOOL_FUNCS.get(name)
    if not fn:
        return json.dumps({"error": f"tool {name} is not available"}), True, None
    if not isinstance(args, dict):
        return json.dumps({"error": "tool input must be an object"}), True, None
    clean = {k: v for k, v in args.items() if k in ALLOWED_ARGS[name]}
    if name == "escalate_to_human":
        clean["_session_id"] = session_id
    try:
        result = fn(**clean)
    except BookingError as e:
        return json.dumps({"error": str(e)}), True, None
    except TypeError as e:
        return json.dumps({"error": f"bad arguments: {e}"}), True, None
    event = result.pop("event", None)
    return json.dumps(result, ensure_ascii=False), False, event
