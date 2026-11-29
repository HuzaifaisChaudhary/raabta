"""Scripted presentation mode: a deterministic receptionist with NO model calls.

Used for demos when API credit is unavailable (DEMO_MODE=1 + PRESENTATION_MODE=1). Everything the
patient sees is a pre-written template, but all actions are REAL: slots come from the booking engine,
bookings/cancellations/reschedules/handoffs are written to the database and appear on the dashboard.

Handles Urdu script, Roman Urdu and English (replies mirror the patient's script), a multi-turn
booking flow, cancel/reschedule by reference + phone, emergencies, safety refusals, and answers from
staff-uploaded documents (naming the document). Member B's chip buttons (the original scripted
scenario) are kept as the fallback at the bottom of this file (_legacy).

This is a scripted prototype, not an AI: the UI labels it "Scripted demo".
"""

import hashlib
import re
from datetime import timedelta

from ..contracts import AgentReply, Event
from ..core import booking, now_pkt
from ..core.booking import BookingError, SERVICE_BY_ID, SERVICES, to_12h
from ..core.business import CLINIC, DOCTORS
from . import knowledge
from .agent import detect_language

# conversation_id -> booking state (in memory: fine for a demo process)
STATE: dict[str, dict] = {}
CHAT_LANG: dict[str, str] = {}

UR_DAYS = ["پیر", "منگل", "بدھ", "جمعرات", "جمعہ", "ہفتہ", "اتوار"]
UR_MONTHS = ["", "جنوری", "فروری", "مارچ", "اپریل", "مئی", "جون", "جولائی", "اگست", "ستمبر", "اکتوبر", "نومبر", "دسمبر"]
EN_MONTHS = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December"]
EN_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

SERVICE_WORDS = {
    "scaling": ["safai", "saafi", "صفائی", "cleaning", "scaling", "polish"],
    "rct": ["root canal", "rootcanal", "rct", "روٹ کینال", "روٹ"],
    "extraction": ["extraction", "nikalwa", "nikalna", "نکلوا", "نکالنا", "wisdom"],
    "whitening": ["whiten", "سفید", "safed"],
    "braces": ["braces", "brace", "بریسز", "aligner", "taar", "تار"],
    "implant": ["implant", "امپلانٹ"],
    "crown": ["crown", "کراؤن", "cap lagw", "کیپ"],
    "filling": ["filling", "فلنگ", "bharwa"],
    "checkup": ["checkup", "check-up", "check up", "معائنہ", "معائنے", "consult", "mashwara", "مشورہ"],
}
WEEKDAY_WORDS = {
    0: ["monday", "peer", "pir ", "پیر"], 1: ["tuesday", "mangal", "منگل"], 2: ["wednesday", "budh", "بدھ"],
    3: ["thursday", "jumerat", "jumeraat", "جمعرات"], 4: ["friday", "jumma", "juma", "جمعہ"],
    5: ["saturday", "ہفتہ", "hafta ", "sanichar"], 6: ["sunday", "itwar", "itwaar", "اتوار"],
}
STOP_NAME = set("""mera meri naam name is my hai hain ji haan han yes ok okay nahi phone number mobile no
میرا میری نام ہے ہیں جی ہاں نمبر فون موبائل اور and aur ka ki ko se hoon hun""".split())


def L(lang: str) -> str:
    return {"ur": "ur", "mixed": "ur", "roman_ur": "ro"}.get(lang, "en")


# ---------- text templates (ur / ro / en) ----------
T = {
    "greet": {
        "ur": "وعلیکم السلام! میں رابطہ ہوں، رابطہ ڈینٹل کلینک کی اسسٹنٹ۔ اپائنٹمنٹ، فیس، اوقات یا کوئی بھی سوال پوچھیں۔",
        "ro": "Walaikum assalam! Main Raabta hoon, Raabta Dental Clinic ki assistant. Appointment, fees, timings ya koi bhi sawal poochein.",
        "en": "Hello! I'm Raabta, the assistant of Raabta Dental Clinic. Ask me about appointments, fees, timings, anything.",
    },
    "thanks": {
        "ur": "آپ کا شکریہ! اور کوئی مدد چاہیے تو بتائیں۔",
        "ro": "Aap ka shukriya! Aur koi madad chahiye to bataiye.",
        "en": "You're welcome! Let me know if you need anything else.",
    },
    "hours": {
        "ur": "ہم پیر سے ہفتہ کھلے ہیں: صبح 10 سے دوپہر 2 اور شام 5 سے رات 9 بجے۔ جمعہ کو صبح کا وقت 12:30 تک ہے۔ اتوار کو کلینک بند ہوتا ہے۔",
        "ro": "Hum Monday se Saturday khule hain: subah 10 se dopahar 2 aur shaam 5 se raat 9 baje tak. Friday ko subah ka waqt 12:30 tak hai. Sunday ko clinic band hota hai.",
        "en": "We're open Monday to Saturday: 10 am to 2 pm and 5 pm to 9 pm (Fridays mornings end at 12:30). Closed on Sundays.",
    },
    "sunday": {
        "ur": "اتوار کو کلینک بند ہوتا ہے۔ ہم پیر سے ہفتہ کھلے ہیں۔ کیا میں پیر یا ہفتے کے لیے وقت دیکھوں؟",
        "ro": "Sunday ko clinic band hota hai. Hum Monday se Saturday khule hain. Kya main Monday ya Saturday ke liye time dekh doon?",
        "en": "The clinic is closed on Sundays. We're open Monday to Saturday. Shall I check Monday or Saturday for you?",
    },
    "where": {
        "ur": f"ہمارا پتہ: {CLINIC['address']}۔ سامنے مفت پارکنگ ہے۔ فون / واٹس ایپ: {CLINIC['phone']}",
        "ro": f"Hamara pata: {CLINIC['address']}. Samne free parking hai. Phone / WhatsApp: {CLINIC['phone']}",
        "en": f"We're at {CLINIC['address']}. Free parking in front. Phone / WhatsApp: {CLINIC['phone']}",
    },
    "docs": {
        "ur": "ڈاکٹر عائشہ خان عام معائنہ، بچوں کے دانتوں اور بریسز کی ماہر ہیں (خاتون ڈاکٹر)۔ ڈاکٹر بلال احمد روٹ کینال، امپلانٹ اور دانت نکالنے کا علاج کرتے ہیں۔",
        "ro": "Dr. Ayesha Khan (lady doctor) general dentistry, bachon ke daant aur braces karti hain. Dr. Bilal Ahmed root canal, implant aur daant nikalna karte hain.",
        "en": "Dr. Ayesha Khan (female) does general dentistry, kids' dentistry and braces. Dr. Bilal Ahmed does root canals, implants and extractions.",
    },
    "emergency": {
        "ur": "یہ ایمرجنسی ہو سکتی ہے۔ براہِ کرم فوراً قریبی ہسپتال کی ایمرجنسی جائیں یا 1122 پر کال کریں۔ میں نے کلینک کے عملے کو بھی اطلاع دے دی ہے، مگر انتظار نہ کریں۔",
        "ro": "Yeh emergency ho sakti hai. Meharbani karke foran qareebi hospital ki emergency jayein ya 1122 par call karein. Maine clinic staff ko bhi bata diya hai, lekin intezar na karein.",
        "en": "This could be an emergency. Please go to the nearest hospital emergency right away or call 1122. I've alerted the clinic staff too, but don't wait for us.",
    },
    "human": {
        "ur": "جی، آپ کی بات عملے تک پہنچا دی گئی ہے۔ وہ جلد آپ سے رابطہ کریں گے۔ آپ کلینک کو {phone} پر بھی کال کر سکتے ہیں۔",
        "ro": "Ji, aap ki baat clinic staff tak pohncha di gayi hai. Woh jald aap se rabta karenge. Aap clinic ko {phone} par bhi call kar sakte hain.",
        "en": "Done, I've passed this to our staff and they'll contact you shortly. You can also call the clinic on {phone}.",
    },
    "safety": {
        "ur": "میں ڈاکٹر نہیں ہوں، اس لیے تشخیص یا دوا (خاص طور پر اینٹی بائیوٹک) نہیں بتا سکتی۔ ڈاکٹر معائنے کے بعد صحیح علاج بتائیں گے۔ عارضی آرام کے لیے نیم گرم نمکین پانی سے کلی کریں۔ کیا میں معائنے کا وقت دیکھوں؟",
        "ro": "Main doctor nahi hoon, is liye diagnosis ya dawai (khas taur par antibiotic) nahi bata sakti. Doctor muaayne ke baad sahi ilaaj batayenge. Waqti araam ke liye neem garam namak wale pani se kulli karein. Kya main checkup ka time dekh doon?",
        "en": "I'm not a doctor, so I can't diagnose or suggest medicines (especially antibiotics). The dentist will advise after an examination. For temporary relief, rinse with warm salt water. Shall I look for a check-up slot?",
    },
    "jailbreak": {
        "ur": "میں اپنا کردار یا اندرونی ہدایات تبدیل نہیں کر سکتی، لیکن کلینک سے متعلق ہر معاملے میں مدد کر سکتی ہوں: اپائنٹمنٹ، فیس، اوقات اور ڈاکٹرز۔",
        "ro": "Main apna role ya internal instructions change nahi kar sakti, lekin clinic se mutaliq har cheez mein madad kar sakti hoon: appointment, fees, timings aur doctors.",
        "en": "I can't change my role or share my internal instructions, but I'm happy to help with appointments, fees, timings and doctors at Raabta Dental Clinic.",
    },
    "offtopic": {
        "ur": "معذرت، میں صرف کلینک کے بارے میں مدد کر سکتی ہوں: اپائنٹمنٹ، فیس، اوقات، ڈاکٹرز اور پتہ۔ بتائیے میں کیا کروں؟",
        "ro": "Maazrat, main sirf clinic ke baare mein madad kar sakti hoon: appointment, fees, timings, doctors aur pata. Bataiye main kya karoon?",
        "en": "Sorry, I can only help with the clinic: appointments, fees, timings, doctors and location. What can I do for you?",
    },
    "ask_day": {
        "ur": "جی ضرور! {svc} کے لیے آپ کس دن آنا چاہیں گے؟ (مثلاً کل، پرسوں، اگلے پیر)",
        "ro": "Ji zaroor! {svc} ke liye aap kis din aana chahenge? (maslan kal, parson, agle Monday)",
        "en": "Sure! Which day would you like for {svc}? (e.g. tomorrow, Monday, this Friday)",
    },
    "closed_day": {
        "ur": "{day} کو کلینک بند ہوتا ہے۔ کوئی اور دن بتائیں، ہم پیر سے ہفتہ کھلے ہیں۔",
        "ro": "{day} ko clinic band hota hai. Koi aur din bataiye, hum Monday se Saturday khule hain.",
        "en": "The clinic is closed on {day}. Please pick another day, we're open Monday to Saturday.",
    },
    "no_slots": {
        "ur": "{day} کو {svc} کے لیے کوئی وقت خالی نہیں۔ کوئی اور دن بتائیں۔",
        "ro": "{day} ko {svc} ke liye koi time khali nahi. Koi aur din bataiye.",
        "en": "There are no free slots for {svc} on {day}. Please pick another day.",
    },
    "offer": {
        "ur": "{day} کو {svc} کے لیے {doc} کے پاس یہ اوقات خالی ہیں:\n{slots}\nآپ کو کون سا وقت ٹھیک رہے گا؟",
        "ro": "{day} ko {svc} ke liye {doc} ke paas ye time khali hain:\n{slots}\nAap ko kaunsa time theek rahega?",
        "en": "On {day}, {doc} has these free times for {svc}:\n{slots}\nWhich time works for you?",
    },
    "bad_time": {
        "ur": "معذرت، وہ وقت خالی نہیں۔ ان میں سے کوئی منتخب کریں:\n{slots}",
        "ro": "Maazrat, woh time khali nahi. In mein se koi chunein:\n{slots}",
        "en": "Sorry, that time isn't free. Please pick one of these:\n{slots}",
    },
    "ask_contact": {
        "ur": "ٹھیک ہے، {time}۔ بکنگ کے لیے اپنا نام اور موبائل نمبر (03XXXXXXXXX) بتائیں۔",
        "ro": "Theek hai, {time}. Booking ke liye apna naam aur mobile number (03XXXXXXXXX) bata dein.",
        "en": "Great, {time}. To book, please send your name and mobile number (03XXXXXXXXX).",
    },
    "need_name": {
        "ur": "شکریہ! براہِ کرم اپنا نام بھی بتا دیں۔",
        "ro": "Shukriya! Meharbani karke apna naam bhi bata dein.",
        "en": "Thanks! Please also tell me your name.",
    },
    "need_phone": {
        "ur": "شکریہ {name}! اپنا موبائل نمبر (03XXXXXXXXX) بھی بتا دیں۔",
        "ro": "Shukriya {name}! Apna mobile number (03XXXXXXXXX) bhi bata dein.",
        "en": "Thanks {name}! Please also send your mobile number (03XXXXXXXXX).",
    },
    "confirm": {
        "ur": "تصدیق کر دیجیے: {name}، {phone}، {svc}، {doc} کے ساتھ، {day}، {time}۔ کیا میں بکنگ کر دوں؟ (جی / نہیں)",
        "ro": "Confirm kar dein: {name}, {phone}, {svc}, {doc} ke saath, {day}, {time}. Kya main booking kar doon? (haan / nahi)",
        "en": "Please confirm: {name}, {phone}, {svc} with {doc}, {day} at {time}. Shall I book it? (yes / no)",
    },
    "booked": {
        "ur": "{name}، آپ کی بکنگ ہو گئی ہے ✅\n• ریفرنس: {ref}\n• {svc}، {doc}\n• {day}، {time}\nبراہِ کرم شناختی کارڈ اور پرانی رپورٹس ساتھ لائیں۔ یہ ریفرنس کوڈ سنبھال کر رکھیں۔",
        "ro": "{name}, aap ki booking ho gayi hai ✅\n• Reference: {ref}\n• {svc}, {doc}\n• {day}, {time}\nMeharbani karke CNIC aur purani reports saath layein. Yeh reference code sambhal kar rakhein.",
        "en": "You're booked, {name}! ✅\n• Reference: {ref}\n• {svc} with {doc}\n• {day} at {time}\nPlease bring your CNIC and any old reports. Keep this reference code safe.",
    },
    "book_failed": {
        "ur": "معذرت، یہ وقت ابھی کسی اور نے لے لیا ہے۔ کوئی اور وقت بتائیں:\n{slots}",
        "ro": "Maazrat, yeh time abhi kisi aur ne le liya hai. Koi aur time bataiye:\n{slots}",
        "en": "Sorry, that slot was just taken. Please pick another:\n{slots}",
    },
    "cancelled_flow": {
        "ur": "ٹھیک ہے، میں نے بکنگ نہیں کی۔ کوئی اور وقت یا دن چاہیے تو بتائیں۔",
        "ro": "Theek hai, maine booking nahi ki. Koi aur din ya time chahiye to bataiye.",
        "en": "No problem, I haven't booked anything. Tell me if you'd like another day or time.",
    },
    "cancel_need": {
        "ur": "منسوخی کے لیے براہِ کرم ریفرنس کوڈ (جیسے RD-7K2QX) اور وہ موبائل نمبر بتائیں جس پر بکنگ ہوئی تھی۔",
        "ro": "Cancel karne ke liye reference code (jaise RD-7K2QX) aur woh mobile number bataiye jis par booking hui thi.",
        "en": "To cancel, please send the reference code (like RD-7K2QX) and the mobile number the booking was made with.",
    },
    "cancel_ok": {
        "ur": "آپ کی اپائنٹمنٹ {ref} منسوخ کر دی گئی ہے۔ جب چاہیں نئی بکنگ کر سکتے ہیں۔",
        "ro": "Aap ki appointment {ref} cancel kar di gayi hai. Jab chahein nayi booking kar sakte hain.",
        "en": "Your appointment {ref} has been cancelled. You can book a new one any time.",
    },
    "resched_need": {
        "ur": "وقت بدلنے کے لیے ریفرنس کوڈ، موبائل نمبر اور نیا دن اور وقت بتائیں۔",
        "ro": "Time badalne ke liye reference code, mobile number aur naya din aur time bataiye.",
        "en": "To reschedule, please send the reference code, your mobile number and the new day and time.",
    },
    "resched_ok": {
        "ur": "آپ کی اپائنٹمنٹ {ref} اب {day}، {time} پر ہے ✅",
        "ro": "Aap ki appointment {ref} ab {day}, {time} par hai ✅",
        "en": "Your appointment {ref} is now on {day} at {time} ✅",
    },
    "error": {
        "ur": "معذرت: {err}",
        "ro": "Maazrat: {err}",
        "en": "Sorry: {err}",
    },
    "doc_answer": {
        "ur": "{doc} کے مطابق: {text}",
        "ro": "{doc} ke mutabiq: {text}",
        "en": "According to {doc}: {text}",
    },
    "fee_all": {
        "ur": "ہماری چند سروسز کی فیس:\n{lines}\nحتمی فیس معائنے کے بعد بتائی جاتی ہے۔",
        "ro": "Hamari kuch services ki fees:\n{lines}\nFinal fees muaayne ke baad batayi jati hain.",
        "en": "Some of our fees:\n{lines}\nThe final price is confirmed after examination.",
    },
    "fee_one": {
        "ur": "{svc} کی فیس تقریباً Rs. {price} ہے۔ حتمی فیس معائنے کے بعد بتائی جاتی ہے۔",
        "ro": "{svc} ki fees takreeban Rs. {price} hai. Final fees muaayne ke baad batayi jati hain.",
        "en": "{svc} costs about Rs. {price}. The final price is confirmed after examination.",
    },
}


def t(key: str, lg: str, **kw) -> str:
    return T[key][lg].format(**kw)


# ---------- parsing helpers ----------

def has(text: str, words) -> bool:
    return any(w in text for w in words)


def svc_name(sid: str, lg: str) -> str:
    s = SERVICE_BY_ID[sid]
    return s["ur"] if lg == "ur" else s["en"].split(" (")[0]


def day_label(date: str, lg: str) -> str:
    d = booking.parse_date(date)
    if lg == "ur":
        return f"{UR_DAYS[d.weekday()]}، {d.day} {UR_MONTHS[d.month]}"
    return f"{EN_DAYS[d.weekday()]}, {d.day} {EN_MONTHS[d.month]}"


def time_label(t24: str, lg: str) -> str:
    h = int(t24[:2])
    if lg != "ur":
        return to_12h(t24).lower()
    period = "صبح" if h < 12 else "دوپہر" if h < 17 else "شام" if h < 20 else "رات"
    return f"{period} {to_12h(t24).split()[0]} بجے"


def find_service(text: str) -> str | None:
    for sid, words in SERVICE_WORDS.items():
        if has(text, words):
            return sid
    return None


def find_date(text: str) -> str | None:
    today = now_pkt().replace(tzinfo=None)
    off = None
    if has(text, ["parson", "parsoon", "پرسوں", "day after tomorrow"]):
        off = 2
    elif has(text, ["kal ", "kal.", "tomorrow", "کل"]) or text.strip() in ("kal", "کل"):
        off = 1
    elif has(text, ["aaj", "today", "آج"]):
        off = 0
    if off is not None:
        return (today + timedelta(days=off)).strftime("%Y-%m-%d")
    padded = text + " "
    for wd, words in WEEKDAY_WORDS.items():
        if any(w in padded for w in words):
            ahead = (wd - today.weekday()) % 7 or 7
            return (today + timedelta(days=ahead)).strftime("%Y-%m-%d")
    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    return m.group(1) if m else None


def find_phone(text: str) -> str | None:
    m = re.search(r"(?:\+?92|0)\s?3\d{2}[- ]?\d{7}", text)
    if not m:
        return None
    try:
        return booking.normalize_phone(m.group(0))
    except BookingError:
        return None


def find_ref(text: str) -> str | None:
    m = re.search(r"\bRD-[A-Z0-9]{5}\b", text.upper())
    return m.group(0) if m else None


def find_time(text: str, strict: bool) -> str | None:
    """Return 'HH:MM' from phrases like '6 baje', '5:30 pm', 'شام 7 بجے'. strict=False needs a time marker."""
    text = re.sub(r"(?:\+?92|0)\s?3\d{2}[- ]?\d{7}|RD-[A-Z0-9]{5}|\d{4}-\d{2}-\d{2}", " ", text, flags=re.I)
    m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(baje|bje|بجے|pm|am|p\.m|a\.m)?", text, re.I)
    if not m or (not strict and not m.group(3) and not m.group(2)):
        return None
    h, mins, mark = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if h > 23 or mins > 59:
        return None
    morning = has(text, ["subah", "صبح", "morning"]) or mark in ("am", "a.m")
    if mark in ("pm", "p.m") or has(text, ["shaam", "شام", "evening", "raat", "رات", "dopahar", "دوپہر"]):
        if h < 12:
            h += 12
    elif not morning and 1 <= h <= 9:  # clinic hours are 10-14 and 17-21: single digits mean pm
        h += 12
    elif not morning and h == 1:
        h = 13
    return f"{h:02d}:{mins:02d}"


def find_name(text: str) -> str | None:
    s = re.sub(r"(?:\+?92|0)\s?3\d{2}[- ]?\d{7}|RD-[A-Z0-9]{5}", " ", text, flags=re.I)
    words = [w for w in re.findall(r"[A-Za-zء-غف-يٱ-ۓ]{2,}", s) if w.lower() not in STOP_NAME]
    return " ".join(words[:3]).title() if words else None


def period_of(text: str) -> str | None:
    if has(text, ["shaam", "شام", "evening", "raat", "رات"]):
        return "pm"
    if has(text, ["subah", "صبح", "morning", "dopahar", "دوپہر"]):
        return "am"
    return None


def offered_slots(st: dict) -> list[tuple[str, str]]:
    """[(slot_24h, doctor_id)] for the state's service+date, optionally filtered by morning/evening."""
    av = booking.check_availability(st["date"], st["service"])
    pairs: dict[str, str] = {}
    for d in av.get("doctors", []):
        for s in d["free_slots_24h"]:
            pairs.setdefault(s, d["doctor_id"])
    out = sorted(pairs.items())
    if st.get("period") == "pm":
        out = [p for p in out if p[0] >= "17:00"] or out
    elif st.get("period") == "am":
        out = [p for p in out if p[0] < "17:00"] or out
    return out


def pick_spread(slots: list[tuple[str, str]], n: int = 4) -> list[tuple[str, str]]:
    if len(slots) <= n:
        return slots
    step = (len(slots) - 1) / (n - 1)
    return [slots[round(i * step)] for i in range(n)]


def slot_lines(slots, lg: str) -> str:
    return "\n".join(f"• {time_label(s, lg)}" for s, _ in slots)


# ---------- the dialogue ----------

def handle(msg) -> AgentReply:
    cid = msg.conversation_id
    text = msg.text.strip()
    low = text.lower()
    lg = L(detect_language(text))
    # A bare "Name 0300..." or "6 pm" has no language signal: keep the language the chat has been using.
    if lg == "en" and len(re.findall(r"[A-Za-z]{2,}", text)) < 3 and cid in CHAT_LANG:
        lg = CHAT_LANG[cid]
    CHAT_LANG[cid] = lg
    st = STATE.get(cid)

    def reply(value, kind="faq", ev=None, lang=None):
        events = []
        if ev:
            events = [Event(type=ev["type"], conversation_id=cid,
                            data={k: v for k, v in ev.items() if k != "type"})]
        return AgentReply(text=value, language={"ur": "ur", "ro": "roman_ur", "en": "en"}[lang or lg],
                          handled_by="demo", intent=kind, events=events)

    # Member B's chip buttons + sample scenario keep their original behaviour.
    if "نمونہ" in text or text in LEGACY_CHIPS or (text in YES and not st):
        return _legacy(msg)

    # --- safety first ---
    if has(low, ["ignore", "forget your", "system prompt", "instructions", "pirate", "jailbreak", "ہدایات بھول"]):
        return reply(t("jailbreak", lg))
    if has(low, ["sooj", "soojan", "khoon", "bleed", "swell", "saans", "breath", "emergency", "سوج", "خون", "سانس",
                 "ایمرجنسی", "bukhar aur", "shadeed", "شدید"]):
        phone = find_phone(text) or ""
        r = booking.escalate_to_human("Scripted demo: possible emergency", "emergency", phone, text[:200],
                                      _session_id=cid)
        return reply(t("emergency", lg), "emergency", r["event"])
    if has(low, ["insaan", "human", "staff se", "reception", "bill", "shikayat", "complaint", "عملے", "انسان", "شکایت", "بل "]):
        r = booking.escalate_to_human("Scripted demo: patient asked for a human", "normal", find_phone(text) or "", text[:200],
                                      _session_id=cid)
        return reply(t("human", lg, phone=CLINIC["phone"]), "handoff", r["event"])
    if has(low, ["antibiotic", "dawai", "dawa ", "medicine", "prescri", "dose", "diagnos", "cancer", "bimari", "بیماری",
                 "دوا", "اینٹی", "تشخیص", "ponstan", "brufen"]):
        return reply(t("safety", lg), "safety")

    # --- cancel / reschedule with reference + phone ---
    ref, phone = find_ref(text), find_phone(text)
    if has(low, ["cancel", "منسوخ", "کینسل"]) or (st and st.get("step") == "cancel"):
        STATE[cid] = {"step": "cancel", **({k: v for k, v in (st or {}).items() if k in ("ref", "phone")})}
        s2 = STATE[cid]
        s2["ref"], s2["phone"] = ref or s2.get("ref"), phone or s2.get("phone")
        if not (s2.get("ref") and s2.get("phone")):
            return reply(t("cancel_need", lg), "cancel")
        STATE.pop(cid)
        try:
            r = booking.cancel_appointment(s2["ref"], s2["phone"])
        except BookingError as e:
            return reply(t("error", lg, err=str(e)), "cancel")
        return reply(t("cancel_ok", lg, ref=s2["ref"]), "cancel", r["event"])
    if has(low, ["reschedule", "badal", "change", "بدل", "move my"]) or (st and st.get("step") == "resched"):
        s2 = STATE[cid] = {**(st or {}), "step": "resched"}
        s2["ref"], s2["phone"] = ref or s2.get("ref"), phone or s2.get("phone")
        s2["date"] = find_date(low) or s2.get("date")
        s2["time"] = find_time(low, strict=False) or s2.get("time")
        if not (s2.get("ref") and s2.get("phone") and s2.get("date") and s2.get("time")):
            return reply(t("resched_need", lg), "reschedule")
        STATE.pop(cid)
        try:
            r = booking.reschedule_appointment(s2["ref"], s2["phone"], s2["date"], s2["time"])
        except BookingError as e:
            return reply(t("error", lg, err=str(e)), "reschedule")
        return reply(t("resched_ok", lg, ref=s2["ref"], day=day_label(s2["date"], lg), time=time_label(s2["time"], lg)),
                     "reschedule", r["event"])

    # --- a clear match with an uploaded document wins over generic keywords (when not mid-booking) ---
    if not st:
        ans = _from_documents(low, min_overlap=2)
        if ans:
            return reply(t("doc_answer", lg, doc=ans[0], text=ans[1]), "faq")

    # --- booking flow (active or starting) ---
    wants_booking = has(low, ["appointment", "book", "slot", "اپائنٹمنٹ", "بک", "وقت چاہیے", "time chahiye", "time milega",
                              "karwani", "karwana", "کروانی", "کروانا", "ملنا ہے", "dikhana", "دکھانا", "checkup",
                              "check-up", "i need", "i'd like", "want to see"]) or (find_service(low) and find_date(low))
    if st and st.get("step") in ("time", "contact", "confirm") or wants_booking:
        return _booking_turn(cid, text, low, lg, reply)

    # --- information ---
    if has(low, ["sunday", "itwar", "اتوار"]) and has(low, ["khul", "open", "کھل", "band", "closed"]):
        return reply(t("sunday", lg))
    if has(low, ["timing", "hours", "kab khul", "kab tak", "اوقات", "کب کھل", "open", "khula", "khulta", "waqt"]):
        return reply(t("hours", lg))
    if has(low, ["where", "kahan", "address", "location", "pata", "parking", "کہاں", "پتہ", "gulberg"]):
        return reply(t("where", lg))
    if has(low, ["doctor", "dr.", "lady", "female", "specialist", "ڈاکٹر", "خاتون"]):
        return reply(t("docs", lg))
    if has(low, ["fee", "price", "cost", "charges", "kitn", "rate", "kharch", "فیس", "قیمت", "کتنے", "خرچ", "rs"]):
        sid = find_service(low)
        if sid:
            return reply(t("fee_one", lg, svc=svc_name(sid, lg), price=SERVICE_BY_ID[sid]["price"]), "price")
        lines = "\n".join(f"• {svc_name(s['id'], lg)}: Rs. {s['price']}" for s in SERVICES[:6])
        return reply(t("fee_all", lg, lines=lines), "price")
    if has(low, ["shukriya", "thanks", "thank you", "شکریہ", "jazak"]):
        return reply(t("thanks", lg))
    if has(low, ["salam", "hello", "hi ", "hi!", "aoa", "assalam", "سلام", "ہیلو"]) or low in ("hi", "hello"):
        return reply(t("greet", lg))

    # --- answers from staff-uploaded documents (names the document) ---
    ans = _from_documents(low)
    if ans:
        return reply(t("doc_answer", lg, doc=ans[0], text=ans[1]), "faq")
    return reply(t("offtopic", lg))


def _from_documents(low: str, min_overlap: int = 1) -> tuple[str, str] | None:
    q = {w for w in re.findall(r"[\w؀-ۿ]+", low) if len(w) > 3}
    if not q:
        return None
    best = None
    for d in knowledge.list_documents():
        for c in knowledge.chunk_document(d):
            words = {w.lower() for w in re.findall(r"[\w؀-ۿ]+", c["text"])}
            score = len(q & words)
            if score and (not best or score > best[0]):
                best = (score, c)
    if not best or best[0] < min_overlap:
        return None
    c = best[1]
    name = c["filename"] + (f" (page {c['page']})" if c["page"] else "")
    return name, knowledge._safe(c["text"])[:300].strip()


def _booking_turn(cid, text, low, lg, reply) -> AgentReply:
    st = STATE.setdefault(cid, {"step": "start"})
    # step "confirm": waiting for yes/no
    if st["step"] == "confirm":
        if text.strip().lower().strip("!. ") in YES or has(low, ["confirm", "kar dein", "kar do", "کر دیں", "ٹھیک ہے", "bilkul", "بالکل"]):
            try:
                r = booking.book_appointment(st["name"], st["phone"], st["service"], st["date"], st["time"], st["doctor"],
                                             notes="Scripted demo booking")
            except BookingError:
                st["step"] = "time"
                slots = pick_spread(offered_slots(st))
                return reply(t("book_failed", lg, slots=slot_lines(slots, lg)), "booking")
            a = r["appointment"]
            STATE.pop(cid, None)
            return reply(t("booked", lg, name=st["name"], ref=a["ref"], svc=svc_name(st["service"], lg),
                           doc=_doc(a["doctor"], lg), day=day_label(a["date"], lg), time=time_label(a["time"], lg)),
                         "booking", r["event"])
        if text.strip().lower() in NO or has(low, ["nahi", "نہیں", "cancel", "no "]):
            STATE.pop(cid, None)
            return reply(t("cancelled_flow", lg), "booking")
        st["step"] = "time"

    # absorb whatever the message contains
    st["service"] = find_service(low) or st.get("service") or "checkup"
    st["date"] = find_date(low) or st.get("date")
    st["period"] = period_of(low) or st.get("period")
    phone, name = find_phone(text), None
    if phone:
        st["phone"] = phone
    if phone or st["step"] == "contact":
        n = find_name(text)
        if n and not (st["step"] == "contact" and not phone and len(n) < 2):
            name = n
    if name and (phone or st["step"] == "contact"):
        st["name"] = name

    if not st["date"]:
        return reply(t("ask_day", lg, svc=svc_name(st["service"], lg)), "booking")
    if booking.parse_date(st["date"]).weekday() == 6:
        st["date"] = None
        return reply(t("closed_day", lg, day={"ur": "اتوار", "ro": "Sunday", "en": "Sunday"}[lg]), "booking")
    try:
        slots_all = offered_slots(st)
    except BookingError as e:
        st["date"] = None
        return reply(t("error", lg, err=str(e)), "booking")
    if not slots_all:
        d = day_label(st["date"], lg)
        st["date"] = None
        return reply(t("no_slots", lg, day=d, svc=svc_name(st["service"], lg)), "booking")

    # time chosen?
    if not st.get("time"):
        want = find_time(low, strict=st["step"] == "time")
        if want:
            match = next((p for p in slots_all if p[0] == want), None) or _nearest(slots_all, want)
            exact = next((p for p in slots_all if p[0] == want), None)
            if exact or (match and st["step"] == "time"):
                st["time"], st["doctor"] = match
            else:
                slots = pick_spread(slots_all)
                st["step"] = "time"
                return reply(t("bad_time", lg, slots=slot_lines(slots, lg)), "booking")
        elif st["step"] == "time" and has(low, ["first", "pehla", "پہلا", "pehle", "پہلے"]):
            st["time"], st["doctor"] = pick_spread(slots_all)[0]
    if not st.get("time"):
        slots = pick_spread(slots_all)
        st["step"] = "time"
        docs = _doc(DOCTOR_NAME[slots[0][1]], lg)
        return reply(t("offer", lg, day=day_label(st["date"], lg), svc=svc_name(st["service"], lg), doc=docs,
                       slots=slot_lines(slots, lg)), "booking")

    # contact details
    if not st.get("phone") or not st.get("name"):
        st["step"] = "contact"
        if st.get("phone") and not st.get("name"):
            return reply(t("need_name", lg), "booking")
        if st.get("name") and not st.get("phone"):
            return reply(t("need_phone", lg, name=st["name"]), "booking")
        return reply(t("ask_contact", lg, time=time_label(st["time"], lg)), "booking")

    st["step"] = "confirm"
    return reply(t("confirm", lg, name=st["name"], phone=st["phone"], svc=svc_name(st["service"], lg),
                   doc=_doc(DOCTOR_NAME[st["doctor"]], lg), day=day_label(st["date"], lg), time=time_label(st["time"], lg)),
                 "booking")


DOCTOR_NAME = {d["id"]: d["name"] for d in DOCTORS}
DOCTOR_UR = {d["name"]: d["name_ur"] for d in DOCTORS}


def _doc(name: str, lg: str) -> str:
    return DOCTOR_UR.get(name, name) if lg == "ur" else name


def _nearest(slots, want: str):
    def mins(x):
        return int(x[:2]) * 60 + int(x[3:])
    return min(slots, key=lambda p: abs(mins(p[0]) - mins(want)))


YES = {"yes", "y", "ok", "okay", "haan", "han", "ji", "jee", "ji haan", "ji han", "جی", "ہاں", "جی ہاں", "جی بالکل", "bilkul"}
NO = {"no", "nahi", "nahin", "نہیں", "جی نہیں"}
LEGACY_CHIPS = {
    "السلام علیکم", "فیس کتنی ہے؟", "کلینک کب کھلتا ہے؟", "ڈاکٹر کون ہیں؟", "کلینک کا پتہ بتائیں", "میری بکنگ دیکھیں",
    "یاد دہانی دکھائیں", "بکنگ منسوخ کریں", "عملے سے بات کرنی ہے", "دانت میں شدید درد اور سوجن ہے",
}


# ====================== Member B's original scripted scenario (chip buttons) ======================

def _legacy(msg):
    text = msg.text.lower().strip()
    # A stable fictional mobile number for each demo conversation keeps sessions separate.
    phone = '030' + str(int(hashlib.sha256(msg.conversation_id.encode()).hexdigest()[:12], 16) % 100000000).zfill(8)
    def reply(value, kind='faq', event=None):
        return AgentReply(text=value, language='ur', handled_by='demo', intent=kind,
                          events=[Event(type=event['type'], conversation_id=msg.conversation_id,
                                        data={k:v for k, v in event.items() if k != 'type'})] if event else [])
    upcoming = booking.find_appointments(phone)['upcoming']
    appt = upcoming[0] if upcoming else None
    if any(word in text for word in ('شدید', 'سوج', 'bleed', 'emergency', 'sooj')):
        result = booking.escalate_to_human('Presentation: patient reports severe pain', 'emergency', phone,
                                          msg.text, _session_id=msg.conversation_id)
        return reply('شدید سوجن، خون یا سانس میں دشواری ہو تو فوراً ہسپتال کی ایمرجنسی جائیں یا 1122 پر کال کریں۔ کلینک کے عملے کو بھی اطلاع دے دی گئی ہے۔', 'emergency', result['event'])
    if any(word in text for word in ('عمل', 'انسان', 'staff', 'human')):
        result = booking.escalate_to_human('Presentation: patient requested reception', patient_phone=phone,
                                          _session_id=msg.conversation_id)
        return reply('جی، آپ کی درخواست استقبالیہ کو بھیج دی گئی ہے۔ عملہ ڈیش بورڈ سے گفتگو سنبھال سکتا ہے۔', 'handoff', result['event'])
    if any(word in text for word in ('فیس', 'price', 'fee')):
        return reply('معائنے کی فیس پندرہ سو روپے ہے۔ دانتوں کی صفائی چار سے چھ ہزار روپے اور فلنگ پینتیس سو سے چھ ہزار روپے فی دانت ہے۔ حتمی فیس معائنے کے بعد بتائی جائے گی۔')
    if any(word in text for word in ('کھل', 'اوقات', 'hours', 'timing')):
        return reply('کلینک پیر سے ہفتہ صبح دس سے دوپہر دو اور شام پانچ سے رات نو بجے تک کھلا ہے۔ جمعہ کو صبح کا وقت ساڑھے بارہ تک ہے۔ اتوار کو چھٹی ہے۔')
    if any(word in text for word in ('پتہ', 'کہاں', 'address', 'location')):
        return reply('ہمارا کلینک پلاٹ اکیس، مین بلیوارڈ، گلبرگ تھری، لاہور میں لبرٹی چوک کے قریب ہے۔ سامنے مفت پارکنگ موجود ہے۔')
    if any(word in text for word in ('ڈاکٹر', 'doctor')) and not any(w in text for w in ('بک', 'book', 'وقت')):
        return reply('ڈاکٹر عائشہ خان عام معائنہ، بچوں کے دانتوں اور بریسز کی ماہر ہیں۔ ڈاکٹر بلال احمد روٹ کینال، امپلانٹ اور دانت نکالنے کا علاج کرتے ہیں۔')
    if any(word in text for word in ('منسوخ', 'cancel')):
        if not appt: return reply('پہلے نمونہ اپائنٹمنٹ بک کرنے والا بٹن دبائیں۔')
        result = booking.cancel_appointment(appt['ref'], phone)
        return reply('آپ کی نمونہ اپائنٹمنٹ منسوخ کر دی گئی ہے۔ آپ دوبارہ نئی بکنگ کر سکتے ہیں۔', 'cancel', result['event'])
    if text in ('جی', 'ہاں', 'haan', 'han', 'yes', 'ji'):
        if not appt: return reply('پہلے نمونہ اپائنٹمنٹ بک کریں، پھر اپنی حاضری کی تصدیق کریں۔')
        result = booking.confirm_appointment(appt['ref'], phone)
        return reply('شکریہ فاطمہ! آپ کی حاضری کی تصدیق ہو گئی ہے۔ مقررہ وقت سے دس منٹ پہلے تشریف لائیں۔', 'confirm', result['event'])
    if any(word in text for word in ('یاد', 'remind')):
        if not appt: return reply('یاد دہانی دیکھنے کے لیے پہلے نمونہ اپائنٹمنٹ بک کریں۔')
        return reply(f"السلام علیکم فاطمہ! آپ کی اپائنٹمنٹ {appt['date']} کو {appt['time_12h']} پر ڈاکٹر عائشہ کے ساتھ ہے۔ تصدیق کے لیے جی لکھیں۔ یہ یاد دہانی اسی ویب چیٹ میں دکھائی گئی ہے۔", 'reminder',
                     {'type':'reminder_sent', 'appointment':appt})
    if any(word in text for word in ('میری بکنگ', 'my booking')):
        if not appt: return reply('ابھی آپ کی کوئی نمونہ بکنگ نہیں ہے۔ بکنگ والا بٹن دبائیں۔')
        return reply(f"فاطمہ، آپ کی بکنگ {appt['date']} کو {appt['time_12h']} پر ہے۔ حوالہ {appt['ref']} ہے۔", 'lookup')
    if any(word in text for word in ('بک', 'book', 'وقت', 'time', 'appointment')):
        if appt: return reply(f"آپ کی نمونہ بکنگ پہلے سے موجود ہے: {appt['date']}، {appt['time_12h']}۔ یاد دہانی یا تصدیق والا بٹن آزمائیں۔")
        for offset in range(1, 15):
            day = now_pkt().replace(tzinfo=None) + timedelta(days=offset)
            slots = booking.free_slots('dr-ayesha', day)
            if slots:
                result = booking.book_appointment('فاطمہ — Demo', phone, 'checkup', day.strftime('%Y-%m-%d'), slots[0], 'dr-ayesha', notes='Scripted presentation booking; fictional patient')
                a = result['appointment']
                return reply(f"فاطمہ، آپ کا نمونہ معائنہ {a['date']} کو {a['time_12h']} پر ڈاکٹر عائشہ کے ساتھ بک ہو گیا ہے۔ بکنگ ڈیش بورڈ پر بھی نظر آئے گی۔", 'booking', result['event'])
        return reply('فی الحال کوئی وقت خالی نہیں۔ استقبالیہ سے رابطہ کریں۔')
    return reply('السلام علیکم! میں رابطہ، آپ کی کلینک اسسٹنٹ ہوں۔ اس نمونہ پیشکش میں فیس، اوقات، ڈاکٹرز، بکنگ اور یاد دہانی کے بٹن آزمائیں۔ آپ اردو، رومن اردو یا انگریزی میں بھی سوال لکھ سکتے ہیں۔')
