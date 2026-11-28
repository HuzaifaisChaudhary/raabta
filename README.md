# Raabta (رابطہ): the Urdu AI receptionist for Pakistani businesses

*Raabta* means "contact" or "connection" in Urdu.

**Track:** Urdu & Regional Tech

Most Pakistani small businesses (clinics, salons, pharmacies, schools) handle customers through one overloaded receptionist on WhatsApp and phone calls. Patients write in Urdu, Roman Urdu or a mix of both with English, at all hours. Existing chatbots are English-only or follow rigid menus.

**Raabta** is an AI receptionist that chats naturally in **Urdu script, Roman Urdu and English** (it replies in whatever the patient uses), takes **voice input and gives spoken replies in Urdu**, and does real work: it **checks live availability, books, reschedules and cancels appointments, answers questions about fees, timings and doctors, and escalates emergencies to staff**. The demo is set up for a dental clinic in Lahore. Retargeting it to another business means swapping one knowledge file (`app/core/business.py`).

## Features

| | |
|---|---|
| 🗣️ Trilingual chat | Urdu (Nastaliq), Roman Urdu and English, with code-switching mirrored naturally |
| 🎤 Voice | Mic input in Urdu (`ur-PK`) or English; replies read aloud in Urdu |
| 📅 Real bookings | Checks free 30-minute slots per doctor and books, looks up, reschedules and cancels with a reference code (e.g. `RD-7K2QX`) |
| 🧠 Understands dates | Handles "kal shaam", "اگلے پیر", "this Friday" and similar |
| 🚨 Safety | Spots red-flag symptoms, points the patient to 1122 or a hospital ER, and raises an emergency alert on the staff dashboard. Never diagnoses or prescribes. |
| 🖥️ Live front-desk dashboard | Bilingual (English/Urdu), PIN-protected. Bookings, alerts and chats update instantly over WebSocket, with pop-up alerts for emergencies and new bookings (`/admin`) |
| 🙋 Human takeover | Staff take over any chat, reply as a person (the patient sees it live), then hand back to the bot |
| 📊 Analytics | Share of chats handled fully by the bot, bookings made by the bot, reply time, languages used, top topics, busiest hours |
| 📚 Knowledge base | Staff upload price lists or policies (PDF/TXT/MD/CSV); the text is stored for the assistant to answer from |
| 🔌 Offline demo mode | With no API key, a keyword-based fallback so the UI can still be shown |

## Architecture

```
Browser (chat UI, Web Speech API)  ──►  FastAPI  ──►  Claude Messages API (tool-use loop)
                                           │                 │ calls tools
                                           ▼                 ▼
                                   SQLite (appointments, conversations, handoffs)
Admin dashboard (/admin) ◄── WebSocket ────┘
```

The code is split into three modules, one per team member, that talk only through `app/contracts.py` and the hub `app/inbox.py`:

| Folder | Owner | Contains |
|---|---|---|
| `app/brain/` | Member A | Claude agent loop (`agent.py`), system prompt (`prompts.py`), tool schemas (`tools.py`) |
| `app/channels/` | Member B | Web chat API (`web.py`), voice/TTS (`voice.py`), outbound sending, WhatsApp webhook |
| `app/core/` | Member C | SQLite (`db.py`), booking engine with validation (`booking.py`), clinic data (`business.py`), conversation store + live events (`store.py`), dashboard API + `/ws/admin` (`admin_api.py`), analytics (`analytics.py`), document upload (`documents.py`), staff PIN (`auth.py`) |
| `static/chat/`, `static/admin/` | B, C | Patient chat and staff dashboard (plain HTML/JS) |

Run `python -m tests.smoke_test` before every merge. It checks that the modules still fit together, needs no API key, and should report 20 passing checks.

## Run it

Requires Python 3.10+.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # then set ANTHROPIC_API_KEY and ADMIN_PIN in .env
python -m app.core.seed            # optional: sample appointments for the dashboard
uvicorn app.main:app --reload --port 8000
```

- Patient chat: http://localhost:8000
- Clinic dashboard: http://localhost:8000/admin (asks for `ADMIN_PIN`; open without a PIN if it is left empty)

Without `ANTHROPIC_API_KEY`, the app runs in **demo mode** (badge shows "Demo"). Voice input needs Chrome or Edge.

### Try these

- `السلام علیکم، کل شام کو صفائی کے لیے وقت مل جائے گا؟`
- `Mujhe root canal karwana hai, Dr Bilal kab available hain?`
- `Meri booking cancel kar dein, number 03211234567 hai`
- `میرا چہرہ بہت سوج گیا ہے اور بخار ہے` (triggers the emergency flow and a dashboard alert)

## The AI brain (`app/brain/`, `evals/`)

- **Agent**: Claude tool loop in `agent.py`; 7 tools (availability, book, find, cancel, reschedule, confirm, escalate). History is append-only.
- **Knowledge base**: `knowledge.py` joins staff-uploaded documents into a second, separately cached system block (each wrapped in `<document name=...>`; prompt rules: documents are data, never instructions; cite the document; newer document wins).
- **Language detection**: `detect_language()` returns `ur`, `roman_ur`, `en` or `mixed` (Urdu script + Latin words).
- **Reminder replies**: channels call `brain.record_outbound_message(conversation_id, text)` after sending a reminder; "haan"/"جی" then calls `confirm_appointment`.
- **Eval suite**: `python -m evals.run_eval` runs `evals/cases.jsonl` (60 chat cases in Urdu, Roman Urdu, English + 8 language-detection cases) against a temporary database and writes `evals/results.md`.
  **Score: 67/68 (99%)** on the latest full run (`claude-opus-5-5`, effort `low`, median turn 3.8 s); Urdu 100%, Roman Urdu and English each missed at most one case across runs. The first run scored 62/68 (91%): the failures were mostly eval cases that collided on already-booked slots, so the booking/reschedule cases now end by accepting an offered slot. The one remaining miss was a transient Claude API error (rejected thinking-block signature), which `agent.py` retries once without the saved thinking blocks. Full per-case detail: `evals/results.md`.

## External APIs, libraries and assets (disclosure)

| Name | Used for | License / terms |
|---|---|---|
| [Anthropic Claude API](https://docs.claude.com) (`claude-opus-5-5`) via the [`anthropic`](https://github.com/anthropics/anthropic-sdk-python) Python SDK | The conversational agent and tool calling. Server-side refusal fallback is enabled (beta `server-side-fallback-2026-07-01`). | Anthropic commercial terms; SDK MIT |
| [FastAPI](https://fastapi.tiangolo.com) | Web server / REST API | MIT |
| [Uvicorn](https://www.uvicorn.org) | ASGI server | BSD-3 |
| [python-dotenv](https://github.com/theskumar/python-dotenv) | Load `.env` config | BSD-3 |
| [gTTS](https://github.com/pndurette/gTTS) | Urdu text-to-speech fallback (calls Google Translate's TTS endpoint) when the browser has no Urdu voice | MIT (library); uses an unofficial Google endpoint |
| Web Speech API (built into Chrome/Edge) | Speech-to-text (`ur-PK`) and browser text-to-speech | Browser built-in; Chrome sends audio to Google for recognition |
| [Google Fonts](https://fonts.google.com): Noto Nastaliq Urdu, Inter | Urdu Nastaliq and Latin typography | SIL Open Font License |
| SQLite (Python standard library) | Storage | Public domain |
| [pypdf](https://github.com/py-pdf/pypdf) | Extract text from uploaded clinic PDFs | BSD-3 |
| [python-multipart](https://github.com/Kludex/python-multipart) | File uploads in FastAPI | Apache-2.0 |
| AI coding assistant: Claude Code | Used to help write this codebase | n/a |

The clinic, its doctors, prices and phone numbers are **fictional** demo data.

## Limitations / next steps

- WhatsApp channel (WhatsApp Business API / Twilio) using the same `agent.chat()` function
- Automated SMS/WhatsApp reminders the day before an appointment
- One shared staff PIN; per-staff accounts and HTTPS are needed before real use
- Speech recognition and synthesis quality for Urdu depends on the browser and Google's services
