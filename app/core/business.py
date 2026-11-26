"""Business profile + knowledge (Member C owns the data model; Member A reads it for prompts).

Today a single hard-coded business. Phase 2: load businesses from the DB so new ones can be
onboarded from the dashboard (see get_business)."""

from datetime import datetime, timedelta, timezone

PKT = timezone(timedelta(hours=5))  # Pakistan Standard Time, no DST

CLINIC = {
    "name_en": "Muskaan Dental Clinic",
    "name_ur": "مسکان ڈینٹل کلینک",
    "address": "Plot 21, Main Boulevard, Gulberg III, Lahore (near Liberty Chowk)",
    "phone": "0300-1234567",
    "whatsapp": "0300-1234567",
    "emergency_note": "For severe swelling, uncontrolled bleeding, jaw trauma or difficulty breathing, go to the nearest hospital emergency immediately (e.g. Services Hospital / Jinnah Hospital Lahore) or call 1122.",
    # weekday(): Mon=0 .. Sun=6
    "hours": {
        0: [("10:00", "14:00"), ("17:00", "21:00")],
        1: [("10:00", "14:00"), ("17:00", "21:00")],
        2: [("10:00", "14:00"), ("17:00", "21:00")],
        3: [("10:00", "14:00"), ("17:00", "21:00")],
        4: [("10:00", "12:30"), ("17:00", "21:00")],  # Friday: short morning for Jummah
        5: [("10:00", "14:00"), ("17:00", "21:00")],
        6: [],  # Sunday closed
    },
    "slot_minutes": 30,
    "payment": "Cash, JazzCash, Easypaisa, and debit/credit cards. Installment plans for braces and implants.",
    "parking": "Free parking in front of the building.",
}

DOCTORS = [
    {
        "id": "dr-ayesha",
        "name": "Dr. Ayesha Khan",
        "name_ur": "ڈاکٹر عائشہ خان",
        "speciality": "General dentistry, orthodontics (braces, aligners), kids' dentistry",
        "days": [0, 1, 2, 3, 4, 5],
    },
    {
        "id": "dr-bilal",
        "name": "Dr. Bilal Ahmed",
        "name_ur": "ڈاکٹر بلال احمد",
        "speciality": "Root canal (endodontics), implants, wisdom tooth extraction, oral surgery",
        "days": [0, 2, 4, 5],  # Mon, Wed, Fri, Sat
    },
]

SERVICES = [
    # id, English, Urdu, price PKR (range), duration min, doctor ids
    {"id": "checkup", "en": "Check-up & consultation", "ur": "معائنہ / مشورہ", "price": "1,500", "minutes": 30, "doctors": ["dr-ayesha", "dr-bilal"]},
    {"id": "scaling", "en": "Scaling & polishing (cleaning)", "ur": "دانتوں کی صفائی", "price": "4,000 - 6,000", "minutes": 30, "doctors": ["dr-ayesha"]},
    {"id": "filling", "en": "Tooth filling (composite)", "ur": "دانت کی فلنگ", "price": "3,500 - 6,000 per tooth", "minutes": 30, "doctors": ["dr-ayesha", "dr-bilal"]},
    {"id": "rct", "en": "Root canal treatment", "ur": "روٹ کینال", "price": "12,000 - 18,000 (crown extra)", "minutes": 60, "doctors": ["dr-bilal"]},
    {"id": "extraction", "en": "Tooth extraction", "ur": "دانت نکلوانا", "price": "3,000 - 5,000 (wisdom tooth 8,000 - 15,000)", "minutes": 30, "doctors": ["dr-bilal"]},
    {"id": "whitening", "en": "Teeth whitening", "ur": "دانت سفید کروانا", "price": "20,000 - 30,000", "minutes": 60, "doctors": ["dr-ayesha"]},
    {"id": "braces", "en": "Braces consultation", "ur": "بریسز (تار) کا مشورہ", "price": "2,000 consult; treatment 120,000 - 250,000", "minutes": 30, "doctors": ["dr-ayesha"]},
    {"id": "implant", "en": "Dental implant consultation", "ur": "امپلانٹ کا مشورہ", "price": "2,000 consult; implant 90,000 - 150,000", "minutes": 30, "doctors": ["dr-bilal"]},
    {"id": "crown", "en": "Crown / cap", "ur": "کراؤن / کیپ", "price": "15,000 - 35,000", "minutes": 60, "doctors": ["dr-ayesha", "dr-bilal"]},
]

FAQS = [
    ("Do you treat children?", "Yes, Dr. Ayesha sees children from age 3. Bring the child's previous dental records if any."),
    ("Is root canal painful?", "It is done under local anaesthesia, so most patients feel only pressure. Mild soreness for 1-2 days is normal."),
    ("How long does a cleaning take?", "About 30 minutes."),
    ("Do I need to fast / avoid eating?", "No fasting needed for routine work. For extraction, eat a light meal beforehand."),
    ("What should I bring?", "CNIC or B-form for kids, any old X-rays/prescriptions, and a list of medicines you take."),
    ("Do you accept insurance?", "We provide receipts for reimbursement; direct panel billing is not available yet."),
    ("Is there a female doctor?", "Yes, Dr. Ayesha Khan."),
]


def now_pkt() -> datetime:
    return datetime.now(PKT)


def knowledge_text() -> str:
    """Stable text block (no timestamps) so it can be prompt-cached."""
    day_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    hours = []
    for d in range(7):
        spans = CLINIC["hours"][d]
        hours.append(f"- {day_names[d]}: " + (", ".join(f"{a}-{b}" for a, b in spans) if spans else "CLOSED"))
    docs = "\n".join(
        f"- {d['name']} ({d['name_ur']}), id `{d['id']}`: {d['speciality']}. Available: "
        + ", ".join(day_names[i] for i in d["days"])
        for d in DOCTORS
    )
    svcs = "\n".join(
        f"- `{s['id']}` {s['en']} / {s['ur']}: PKR {s['price']}, {s['minutes']} min, doctors: {', '.join(s['doctors'])}"
        for s in SERVICES
    )
    faqs = "\n".join(f"- Q: {q}\n  A: {a}" for q, a in FAQS)
    return f"""# Clinic facts (the only source of truth; never invent other facts)
Name: {CLINIC['name_en']} / {CLINIC['name_ur']}
Address: {CLINIC['address']}
Phone / WhatsApp: {CLINIC['phone']}
Payment: {CLINIC['payment']}
Parking: {CLINIC['parking']}
Emergency guidance: {CLINIC['emergency_note']}

## Opening hours (Pakistan time)
{chr(10).join(hours)}
Appointment slots are {CLINIC['slot_minutes']} minutes.

## Doctors
{docs}

## Services and prices (PKR, approximate; final price after examination)
{svcs}

## FAQs
{faqs}
"""


BUSINESS_ID = "muskaan-dental"


def get_business(business_id: str = BUSINESS_ID) -> dict:
    """Public: everything the brain/channels need to know about a business."""
    return {
        "id": BUSINESS_ID,
        "clinic": CLINIC,
        "doctors": DOCTORS,
        "services": SERVICES,
        "faqs": FAQS,
        "knowledge_text": knowledge_text(),
    }
