"""The AI brain (Member A): Claude Messages API tool loop + offline demo mode.

Public entry point: handle_message(IncomingMessage) -> AgentReply
"""

import json
import logging
import os
import re
import time
from datetime import timedelta

import anthropic

from ..contracts import AgentReply, Event, IncomingMessage, Language
from ..core import db
from ..core.booking import DOCTORS, SERVICES, free_slots, to_12h
from ..core.business import CLINIC, now_pkt
from .knowledge import documents_block
from .prompts import SYSTEM_PROMPT, dynamic_context
from .tools import run_tool, tool_defs

log = logging.getLogger("brain")

MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("CLAUDE_EFFORT", "low")  # chat is latency-sensitive; raise to "medium" if quality needs it
MAX_TOOL_ROUNDS = 8

# The brain keeps its own Claude-format history (with tool + thinking blocks). Core keeps the readable transcript.
db.register_schema("""
CREATE TABLE IF NOT EXISTS agent_history (
    conversation_id TEXT PRIMARY KEY,
    messages TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
""")

_client: anthropic.Anthropic | None = None


def claude_available() -> bool:
    if os.getenv("DEMO_MODE", "").lower() in ("1", "true", "yes"):
        return False
    return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"))


def client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic(timeout=60.0)
    return _client


# ---------- history ----------

def _load(cid: str) -> list:
    with db.connect() as c:
        r = c.execute("SELECT messages FROM agent_history WHERE conversation_id=?", (cid,)).fetchone()
    return json.loads(r["messages"]) if r else []


def _save(cid: str, messages: list) -> None:
    with db.connect() as c:
        c.execute(
            """INSERT INTO agent_history(conversation_id, messages) VALUES (?,?)
               ON CONFLICT(conversation_id) DO UPDATE SET messages=excluded.messages, updated_at=datetime('now')""",
            (cid, json.dumps(messages, ensure_ascii=False)),
        )


def record_staff_message(conversation_id: str, text: str) -> None:
    """Called by the inbox when a human replied, so the bot knows what staff said after release."""
    messages = _load(conversation_id)
    messages.append({"role": "user", "content": f"[Clinic staff replied to the patient directly]: {text}"})
    _save(conversation_id, messages)


def record_outbound_message(conversation_id: str, text: str) -> None:
    """Called by channels (Member B) after sending an automatic message, e.g. an appointment reminder,
    so the bot understands the patient's next reply ("haan", "time badal dein") in context."""
    messages = _load(conversation_id)
    messages.append({"role": "user", "content": f"[Automatic message sent to the patient by the clinic system: appointment reminder (its text is the next assistant message)]"})
    messages.append({"role": "assistant", "content": [{"type": "text", "text": text}]})
    _save(conversation_id, messages)


# ---------- helpers ----------

URDU_RE = re.compile(r"[؀-ۿ]")
LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
# Roman Urdu words that are very unlikely to be plain English.
ROMAN_STRONG = frozenset("""
hai hain hun hoon ho tha thi thay kya kyun kyon kaise kaisay kaun kitna kitni kitne kitn kab kahan kidhar
mujhe mujhay mjhe mera meri mere hamara hamari tumhara aap apka apki apko apna tum hum humein
nahi nahin nhi na haan han ji jee acha achha theek thik bilkul shukriya jazakallah
chahiye chahie chahiyay karna krna karwana karwani karwa karein karen krein dein den dena dijiye dijiy
bataiye batain btayen batao bata lena lein milega milegi milta sakta sakti sakte
kal parson aaj abhi subah dopahar shaam raat baje bajay
wala wali wale bhai baji doctor sahab dard dant masoora sooj bukhar khoon gaal
salam assalam walaikum aoa lekin magar aur ya se ko ka ki ke ne par pe mein
""".split())
ROMAN_WEAK = frozenset("main kar please plz bhi sab sirf kuch koi".split())  # also common in English


def detect_language(text: str) -> Language:
    """Heuristic script/language detection for analytics and fallback replies.

    ur       - contains Urdu/Arabic script and no Latin words
    mixed    - Urdu script AND Latin words in the same message
    roman_ur - Latin letters with Roman Urdu vocabulary
    en       - otherwise
    """
    has_urdu = bool(URDU_RE.search(text))
    words = [w.lower() for w in LATIN_WORD_RE.findall(text)]
    if has_urdu:
        return "mixed" if words else "ur"
    strong = sum(w in ROMAN_STRONG for w in words)
    weak = sum(w in ROMAN_WEAK for w in words)
    if strong >= 1 and (strong >= 2 or len(words) <= 3 or strong / len(words) >= 0.25):
        return "roman_ur"
    if strong + weak >= 2 and strong >= 1:
        return "roman_ur"
    return "en"


INTENT_BY_TOOL = {
    "book_appointment": "booking", "check_availability": "booking", "find_appointments": "lookup",
    "cancel_appointment": "cancel", "confirm_appointment": "confirm", "reschedule_appointment": "reschedule", "escalate_to_human": "handoff",
}


def _dump(content) -> list[dict]:
    return [b.model_dump(mode="json", exclude_none=True) for b in content]


def _text_of(content: list[dict]) -> str:
    return "\n".join(b["text"] for b in content if b.get("type") == "text").strip()


def _to_event(ev: dict, msg: IncomingMessage) -> Event:
    return Event(type=ev["type"], conversation_id=msg.conversation_id, business_id=msg.business_id,
                 data={k: v for k, v in ev.items() if k != "type"})


# ---------- entry point ----------

def handle_message(msg: IncomingMessage) -> AgentReply:
    t0 = time.monotonic()
    if claude_available():
        reply = _claude_turn(msg)
    else:
        reply = _demo_turn(msg)
    reply.latency_ms = int((time.monotonic() - t0) * 1000)
    return reply


def _channel_note(msg: IncomingMessage) -> str:
    notes = [dynamic_context(), f"Channel: {msg.channel}."]
    if msg.user_phone:
        notes.append(f"Patient's mobile number (from WhatsApp, use it without asking): {msg.user_phone}.")
    if msg.is_voice:
        notes.append("The patient sent a VOICE NOTE (text below is a speech transcript and may contain errors). "
                     "Your reply will be converted to speech: write in Urdu script, 1-3 short sentences, "
                     "no bullets, no emojis, no reference codes read letter by letter unless needed.")
    return " ".join(notes)


def _create(system: list, messages: list):
    """One Claude call. If the API rejects a saved thinking block (signature bound to another
    conversation/model, e.g. after a server-side fallback), retry once with thinking blocks left out
    of the request copy. The stored history itself is never modified."""
    def call(msgs):
        return client().beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=system,
            tools=tool_defs(),
            messages=msgs,
            output_config={"effort": EFFORT},
            # On a safety-classifier decline, the API retries on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    try:
        return call(messages)
    except anthropic.BadRequestError as e:
        if "thinking" not in str(e).lower():
            raise
        log.warning("thinking block rejected, retrying without thinking blocks")
        stripped = []
        for m in messages:
            if m["role"] == "assistant" and isinstance(m["content"], list):
                kept = [b for b in m["content"] if b.get("type") not in ("thinking", "redacted_thinking")]
                if not kept:
                    continue  # thinking-only message: nothing left to send
                m = {**m, "content": kept}
            stripped.append(m)
        return call(stripped)


def _claude_turn(msg: IncomingMessage) -> AgentReply:
    messages = _load(msg.conversation_id)  # append-only (keeps earlier thinking blocks valid)
    messages.append({"role": "user", "content": msg.text})
    system = [{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}]
    docs = documents_block()
    if docs:  # own cache breakpoint: re-cached only when staff change documents
        system.append({"type": "text", "text": docs, "cache_control": {"type": "ephemeral"}})
    system.append({"type": "text", "text": _channel_note(msg)})
    events: list[Event] = []
    tools_used: list[str] = []
    reply_parts: list[str] = []
    scratch_parts: list[str] = []
    lang = detect_language(msg.text)

    for _ in range(MAX_TOOL_ROUNDS):
        try:
            resp = _create(system, messages)
        except anthropic.AuthenticationError:
            log.exception("Claude auth failed")
            return AgentReply(text="معذرت، سسٹم کی ترتیب میں مسئلہ ہے (API key)۔ براہِ کرم کلینک کو 0300-1234567 پر کال کریں۔",
                              language="ur", intent="error")
        except anthropic.RateLimitError:
            return AgentReply(text="معذرت، اس وقت رش زیادہ ہے۔ براہِ کرم چند لمحوں بعد دوبارہ لکھیں۔", language="ur", intent="error")
        except (anthropic.APIStatusError, anthropic.APIConnectionError):
            log.exception("Claude call failed")
            return AgentReply(text="معذرت، کنکشن میں مسئلہ آ گیا۔ دوبارہ کوشش کریں یا 0300-1234567 پر کال کریں۔",
                              language="ur", intent="error")

        content = _dump(resp.content)
        text = _text_of(content)
        if text:
            # Text written before a tool call is the model thinking aloud ("Today is Saturday so...").
            # Only the final response of the turn is shown to the patient.
            if resp.stop_reason == "tool_use":
                scratch_parts.append(text)
            else:
                reply_parts.append(text)

        if resp.stop_reason == "refusal":
            messages.append({"role": "assistant", "content": content or [{"type": "text", "text": "..."}]})
            _save(msg.conversation_id, messages)
            return AgentReply(text="معذرت، میں اس بارے میں مدد نہیں کر سکتی۔ کلینک سے 0300-1234567 پر رابطہ کریں۔",
                              language=lang, events=events, intent="refused")

        messages.append({"role": "assistant", "content": content})
        if resp.stop_reason == "pause_turn":
            continue
        if resp.stop_reason != "tool_use":
            break

        results = []
        for block in content:
            if block.get("type") != "tool_use":
                continue
            tools_used.append(block["name"])
            out, is_err, ev = run_tool(block["name"], block.get("input") or {}, msg.conversation_id)
            log.info("tool %s(%s) -> %s", block["name"], json.dumps(block.get("input"), ensure_ascii=False), out[:200])
            if ev:
                events.append(_to_event(ev, msg))
            results.append({"type": "tool_result", "tool_use_id": block["id"], "content": out, "is_error": is_err})
        messages.append({"role": "user", "content": results})  # all results in one message
    else:
        reply_parts.append("معذرت، یہ درخواست مکمل نہیں ہو سکی۔ ہمارا عملہ آپ سے رابطہ کرے گا۔")

    _save(msg.conversation_id, messages)
    intent = next((INTENT_BY_TOOL[t] for t in reversed(tools_used) if t in INTENT_BY_TOOL), "faq")
    if any(e.type == "handoff" and e.data.get("urgency") == "emergency" for e in events):
        intent = "emergency"
    return AgentReply(text="\n\n".join(reply_parts) or "جی؟", language=lang, events=events, intent=intent)


# ---------------- Demo mode (no API key) ----------------
# Keyword intents so the UI can be shown offline. Not the real product.

INTENTS = [
    ("emergency", r"سوج|خون|bleed|swell|sooj|khoon|emergency|ایمرجنسی|saans|سانس"),
    ("price", r"قیمت|فیس|پیسے|خرچ|کتنے|price|fee|cost|kitn|kitne|charges|rate"),
    ("hours", r"وقت|اوقات|ٹائم|کب|کھل|timing|time|hours|open|khul|kab"),
    ("location", r"کہاں|پتہ|ایڈریس|location|address|kahan|where"),
    ("doctor", r"ڈاکٹر|doctor|dr\b|female|لیڈی"),
    ("booking", r"بک|اپائنٹمنٹ|وقت لینا|appointment|book|slot"),
    ("greeting", r"سلام|ہیلو|salam|hello|hi\b|aoa|assalam"),
]


def _detect_intent(text: str) -> str:
    t = text.lower()
    for name, pat in INTENTS:
        if re.search(pat, t):
            return name
    return "unknown"


def _demo_turn(msg: IncomingMessage) -> AgentReply:
    if os.getenv("PRESENTATION_MODE", "").lower() in ("1", "true", "yes"):
        from .presentation import handle
        return handle(msg)
    intent = _detect_intent(msg.text)
    tag = "\n\n(ڈیمو موڈ: مکمل AI ایجنٹ کے لیے API key درکار ہے)"

    lang = detect_language(msg.text)

    def r(text: str, events: list[Event] | None = None) -> AgentReply:
        return AgentReply(text=text + tag, language=lang, events=events or [], handled_by="demo", intent=intent)

    if intent == "emergency":
        _, _, ev = run_tool("escalate_to_human", {"reason": "Possible emergency (demo mode keyword)", "urgency": "emergency",
                                                  "summary": msg.text[:200], "patient_phone": msg.user_phone or ""},
                            msg.conversation_id)
        return r("یہ ایمرجنسی ہو سکتی ہے۔ براہِ کرم فوراً قریبی ہسپتال کی ایمرجنسی جائیں یا 1122 پر کال کریں۔ "
                 "ہمارے عملے کو بھی اطلاع دے دی گئی ہے۔", [_to_event(ev, msg)] if ev else [])
    if intent == "price":
        lines = "\n".join(f"• {s['ur']}: Rs. {s['price']}" for s in SERVICES[:6])
        return r(f"ہماری چند سروسز کی فیس:\n{lines}\nحتمی فیس معائنے کے بعد بتائی جاتی ہے۔")
    if intent == "hours":
        return r("ہم پیر سے ہفتہ کھلے ہیں:\n• صبح 10 سے دوپہر 2 بجے\n• شام 5 سے رات 9 بجے\nجمعہ کو صبح 12:30 تک، اتوار چھٹی۔")
    if intent == "location":
        return r(f"ہمارا پتہ: {CLINIC['address']}\nفون / واٹس ایپ: {CLINIC['phone']}")
    if intent == "doctor":
        return r("ہمارے ڈاکٹرز:\n" + "\n".join(f"• {d['name_ur']}: {d['speciality']}" for d in DOCTORS))
    if intent == "booking":
        day = now_pkt()
        for _ in range(7):
            day = day + timedelta(days=1)
            slots = free_slots("dr-ayesha", day.replace(tzinfo=None))
            if slots:
                opts = "، ".join(to_12h(s) for s in slots[:4])
                return r(f"{day.strftime('%A %d %B')} کو ڈاکٹر عائشہ کے پاس یہ اوقات خالی ہیں: {opts}\n"
                         "بکنگ کے لیے اپنا نام اور موبائل نمبر بتائیں۔")
        return r("اس ہفتے کوئی وقت خالی نہیں۔")
    if intent == "greeting":
        return r(f"وعلیکم السلام! {CLINIC['name_ur']} میں خوش آمدید۔ میں رابطہ ہوں، آپ کی کیا مدد کر سکتی ہوں؟ "
                 "اپائنٹمنٹ، فیس، اوقات یا کسی بھی سوال کے لیے لکھیں۔")
    return r("معذرت، ڈیمو موڈ میں میں صرف بنیادی سوالات (فیس، اوقات، پتہ، ڈاکٹرز، اپائنٹمنٹ) سمجھ سکتی ہوں۔")
