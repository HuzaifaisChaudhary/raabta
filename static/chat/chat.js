const $ = (s) => document.querySelector(s);
const msgs = $("#msgs"), input = $("#input"), form = $("#form"), mic = $("#mic"), sendBtn = $("#send");
const URDU_RE = /[؀-ۿ]/;

let sessionId = null;
try { sessionId = sessionStorage.getItem("raabta_sid"); } catch (_) {}
let speakReplies = false;
let presentationMode = false;
let micLang = "ur-PK";
let busy = false;

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function addMsg(role, text) {
  const m = el("div", `msg ${role}`, text);
  const isUr = URDU_RE.test(text);
  m.dir = isUr ? "rtl" : "ltr";
  if (isUr) m.classList.add("is-ur");
  if (role === "bot") {
    const b = el("button", "speak", "🔊");
    b.title = "Listen";
    b.onclick = () => speak(text);
    m.append(b);
  }
  msgs.append(m);
  msgs.scrollTop = msgs.scrollHeight;
  return m;
}

const CARD_TITLES = {
  booked: "✅ اپائنٹمنٹ کنفرم · Booked",
  rescheduled: "🔁 وقت تبدیل · Rescheduled",
  cancelled: "❌ منسوخ · Cancelled",
  confirmed: "✅ حاضری کی تصدیق · Attendance confirmed",
};

function addCard(e) {
  const ev = { type: e.type, ...(e.data || {}) };  // contracts.Event -> flat
  if (ev.type === "handoff") {
    const c = el("div", "card handoff");
    c.append(el("div", "h", ev.urgency === "emergency" ? "🚨 عملے کو فوری اطلاع دے دی گئی · Staff alerted" : "👩‍⚕️ عملہ آپ سے رابطہ کرے گا · Staff notified"));
    msgs.append(c);
  } else if (ev.appointment) {
    const a = ev.appointment;
    const c = el("div", `card ${ev.type}`);
    const h = el("div", "h");
    h.append(el("span", "", CARD_TITLES[ev.type] || ev.type), el("span", "ref", a.ref));
    const dl = el("dl");
    [["Patient", a.patient_name], ["Service", `${a.service}`], ["Doctor", a.doctor], ["Date", `${a.day}, ${a.date}`], ["Time", a.time_12h]]
      .forEach(([k, v]) => dl.append(el("dt", "", k), el("dd", "", v)));
    c.append(h, dl);
    msgs.append(c);
  }
  msgs.scrollTop = msgs.scrollHeight;
}

function showTyping() {
  const t = el("div", "typing");
  t.innerHTML = "<i></i><i></i><i></i>";
  msgs.append(t);
  msgs.scrollTop = msgs.scrollHeight;
  return t;
}

async function send(text, isVoice = false) {
  text = text.trim();
  if (!text || busy) return;
  busy = true; sendBtn.disabled = true;
  addMsg("user", text);
  input.value = ""; autosize();
  const typing = showTyping();
  try {
    const r = await fetch("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: sessionId, message: text, is_voice: isVoice }),
      signal: AbortSignal.timeout(60000),
    });
    if (!r.ok) throw new Error(r.status);
    const data = await r.json();
    sessionId = data.session_id;
    try { sessionStorage.setItem("raabta_sid", sessionId); } catch (_) {}
    typing.remove();
    if (data.reply == null) {
      // A staff member has taken over; their answer arrives through pollStaff().
      if (!staffNoticeShown) { addMsg("bot", "آپ کا پیغام کلینک کے عملے تک پہنچ گیا ہے، وہ ابھی جواب دیں گے۔"); staffNoticeShown = true; }
    } else {
      addMsg("bot", data.reply);
      (data.events || []).forEach(addCard);
      if (speakReplies) speak(data.reply);
    }
    await pollStaff();
  } catch (e) {
    typing.remove();
    addMsg("bot", "سرور سے رابطہ نہیں ہو سکا۔ اپنا انٹرنیٹ چیک کریں اور دوبارہ کوشش کریں۔ / Could not reach the server. Check your connection and try again.");
    input.value = text; autosize();
  } finally {
    busy = false; sendBtn.disabled = false; input.focus();
  }
}

form.addEventListener("submit", (e) => { e.preventDefault(); send(input.value); });
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(input.value); }
});
function autosize() {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 120) + "px";
  input.style.overflowY = input.scrollHeight > 120 ? "auto" : "hidden";
}
input.addEventListener("input", autosize);
document.querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => send(c.textContent)));

// ---------- staff replies (human takeover from the clinic dashboard) ----------
let lastStaffId = 0, staffNoticeShown = false, polling = false;
try { lastStaffId = Number(sessionStorage.getItem(`${sessionId}:staff`)) || 0; } catch (_) {}
async function pollStaff() {
  if (!sessionId || polling) return;
  polling = true;
  try {
    const r = await fetch(`/api/chat/${encodeURIComponent(sessionId)}/messages?after=${lastStaffId}`, {signal: AbortSignal.timeout(10000)});
    if (!r.ok) return;
    const { messages, human_active } = await r.json();
    for (const m of messages) {
      const b = addMsg("bot", m.text);
      b.classList.add("staff-msg");
      const who = document.createElement("div");
      who.className = "who"; who.textContent = "👩‍⚕️ Clinic staff · عملہ";
      b.prepend(who);
      lastStaffId = m.id;
      try { sessionStorage.setItem(`${sessionId}:staff`, String(lastStaffId)); } catch (_) {}
      if (speakReplies) speak(m.text);
    }
    if (!human_active) staffNoticeShown = false;
  } catch (_) {} finally { polling = false; }
}
setInterval(pollStaff, 3000);
pollStaff();

// ---------- voice output ----------
let audio = null;
function cleanForSpeech(t) { return t.replace(/[•*#_`]/g, " ").replace(/\(ڈیمو موڈ[^)]*\)/g, ""); }

function speak(text) {
  text = cleanForSpeech(text);
  const isUr = URDU_RE.test(text);
  if ("speechSynthesis" in window) {
    speechSynthesis.cancel();
    const voices = speechSynthesis.getVoices();
    const v = isUr ? voices.find((x) => x.lang.toLowerCase().startsWith("ur")) : voices.find((x) => x.lang.startsWith("en"));
    if (v) {
      const u = new SpeechSynthesisUtterance(text);
      u.voice = v; u.lang = v.lang; u.rate = 0.95;
      speechSynthesis.speak(u);
      return;
    }
  }
  // No local Urdu voice: use server-side TTS.
  if (audio) audio.pause();
  fetch("/api/tts", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text, lang: isUr ? "ur" : "en" }),
  }).then((r) => (r.ok ? r.blob() : Promise.reject(r.status)))
    .then((b) => { const url = URL.createObjectURL(b); audio = new Audio(url); audio.onended = audio.onerror = () => URL.revokeObjectURL(url); audio.play().catch(() => URL.revokeObjectURL(url)); })
    .catch(() => {});
}
if ("speechSynthesis" in window) speechSynthesis.getVoices();

const voiceToggle = $("#voiceToggle");
voiceToggle.onclick = () => {
  speakReplies = !speakReplies;
  voiceToggle.setAttribute("aria-pressed", speakReplies);
  voiceToggle.textContent = speakReplies ? "🔊 آواز" : "🔈 آواز";
};

// ---------- voice input ----------
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
let rec = null, recording = false;
const langToggle = $("#langToggle");
langToggle.onclick = () => {
  micLang = micLang === "ur-PK" ? "en-US" : "ur-PK";
  langToggle.textContent = micLang === "ur-PK" ? "اردو" : "EN";
};

if (!SR) {
  mic.disabled = true;
  mic.title = "Voice input needs Chrome or Edge";
} else {
  mic.onclick = () => {
    if (recording) { rec.stop(); return; }
    rec = new SR();
    rec.lang = micLang;
    rec.interimResults = true;
    rec.continuous = false;
    let finalText = "";
    rec.onstart = () => { recording = true; mic.classList.add("rec"); speakReplies = true; voiceToggle.setAttribute("aria-pressed", true); voiceToggle.textContent = "🔊 آواز"; };
    rec.onresult = (e) => {
      let interim = "";
      finalText = "";
      for (const r of e.results) (r.isFinal ? (finalText += r[0].transcript + " ") : (interim += r[0].transcript));
      input.value = finalText || interim; autosize();
    };
    rec.onerror = (event) => {
      finalText = ""; input.value = ""; autosize();
      addMsg("bot", event.error === "not-allowed" ? "مائیک کی اجازت دیں یا لکھ کر بھیجیں۔ / Allow microphone access or type your message." : "آواز واضح نہیں تھی، براہِ کرم دوبارہ بولیں یا لکھ کر بھیجیں۔");
    };
    rec.onend = () => { recording = false; mic.classList.remove("rec"); if (finalText.trim()) send(finalText, true); };
    try { rec.start(); } catch (_) { addMsg("bot", "مائیک دستیاب نہیں، براہِ کرم لکھ کر بھیجیں۔"); }
  };
}

// ---------- boot ----------
fetch("/api/health").then((r) => r.json()).then((h) => {
  $("#mode").textContent = presentationMode ? "Scripted demo" : h.mode === "claude" ? "AI" : "Demo";
}).catch(() => { $("#mode").textContent = "Offline"; });

// visualViewport follows the on-screen keyboard on mobile browsers.
function fitViewport() {
  document.documentElement.style.setProperty("--chat-viewport", `${window.visualViewport?.height || window.innerHeight}px`);
  msgs.scrollTop = msgs.scrollHeight;
}
window.visualViewport?.addEventListener("resize", fitViewport);
window.addEventListener("resize", fitViewport);
if (new URLSearchParams(location.search).get("embed") === "1") document.body.classList.add("embedded");
fitViewport(); autosize();

addMsg("bot", "السلام علیکم! میں رابطہ ہوں، رابطہ ڈینٹل کلینک کی اسسٹنٹ۔\nاپائنٹمنٹ بک کروانی ہو، فیس یا اوقات پوچھنے ہوں، یا دانت کا کوئی مسئلہ ہو، اردو، رومن اردو یا انگریزی میں لکھیں یا 🎤 دبا کر بولیں۔");

fetch('/api/presentation-status').then(r => r.json()).then(data => {
  if (data.presentation) {
    presentationMode = true;
    $('#demoNote').hidden = false;
    $('#mode').textContent = 'Scripted demo';
    speakReplies = true;
    voiceToggle.setAttribute('aria-pressed', 'true');
    voiceToggle.textContent = '🔊 آواز';
  }
}).catch(() => {});
