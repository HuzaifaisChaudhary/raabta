// Staff dashboard (Member C): PIN login, live WebSocket updates, takeover, analytics, knowledge base.
const $ = (s) => document.querySelector(s);
const URDU_RE = /[؀-ۿ]/;

const INTENTS = {
  booking: ["Booking", "بکنگ"], lookup: ["Find booking", "بکنگ تلاش"], cancel: ["Cancel", "منسوخی"],
  reschedule: ["Reschedule", "وقت تبدیل"], price: ["Fees", "فیس"], hours: ["Timings", "اوقات"],
  location: ["Location", "پتہ"], doctor: ["Doctors", "ڈاکٹرز"], greeting: ["Greeting", "سلام"],
  emergency: ["Emergency", "ایمرجنسی"], handoff: ["Staff needed", "عملہ"], faq: ["General question", "عام سوال"],
  refused: ["Declined", "انکار"], error: ["Error", "خرابی"], unknown: ["Not understood", "نامعلوم"],
};
const LANGS = { ur: ["Urdu script", "اردو"], roman_ur: ["Roman Urdu", "رومن اردو"], en: ["English", "انگریزی"], mixed: ["Mixed", "ملی جلی"] };
const CHANNELS = { web: "Web", whatsapp: "WhatsApp", voice_call: "Call", test: "Test" };

let summary = null, openCid = null, activeTab = "desk", seenRows = null;

// ---------- helpers ----------
function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}
function bi(en, ur) { // "English · اردو"
  const s = el("span", "", en);
  if (ur) s.append(" ", el("span", "ur", "· " + ur));
  return s;
}
function setDir(n, text) {
  const ur = URDU_RE.test(text || "");
  n.dir = ur ? "rtl" : "ltr";
  if (ur) n.classList.add("is-ur");
}
function ago(utc) {
  if (!utc) return "";
  const t = Date.parse(utc.replace(" ", "T") + (utc.endsWith("Z") || utc.includes("+") ? "" : "Z"));
  const m = Math.round((Date.now() - t) / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m} min ago`;
  if (m < 1440) return `${Math.round(m / 60)} h ago`;
  return `${Math.round(m / 1440)} d ago`;
}
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  if (r.status === 401) { showLogin(); throw new Error("auth"); }
  if (!r.ok) {
    let msg = r.statusText;
    try { msg = (await r.json()).detail || msg; } catch (_) {}
    throw new Error(msg);
  }
  return r.json();
}
function toast(title, body, kind = "info", onClick) {
  const t = el("div", `toast ${kind}`);
  t.append(el("strong", "", title));
  if (body) t.append(el("div", "", body));
  if (onClick) { t.style.cursor = "pointer"; t.onclick = () => { onClick(); t.remove(); }; }
  $("#toasts").append(t);
  setTimeout(() => t.remove(), kind === "emergency" ? 20000 : 6000);
}

// ---------- login ----------
function showLogin() {
  $("#app").hidden = true; $("#login").hidden = false; $("#pin").focus();
}
$("#loginForm").onsubmit = async (e) => {
  e.preventDefault();
  $("#loginErr").textContent = "";
  try {
    const r = await fetch("/api/admin/login", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ pin: $("#pin").value }),
    });
    if (!r.ok) { $("#loginErr").textContent = (await r.json()).detail || "Wrong PIN"; return; }
    $("#pin").value = "";
    start();
  } catch (_) { $("#loginErr").textContent = "Could not reach the server."; }
};
$("#logout").onclick = async () => { await fetch("/api/admin/logout", { method: "POST" }); location.reload(); };

// ---------- tabs ----------
document.querySelectorAll(".tab").forEach((b) => b.onclick = () => selectTab(b.dataset.tab));
function selectTab(name) {
  activeTab = name;
  document.querySelectorAll(".tab").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name));
  document.querySelectorAll(".tabpanel").forEach((p) => p.hidden = p.id !== "tab-" + name);
  try { localStorage.setItem("raabta_tab", name); } catch (_) {}
  refresh();
}

// ---------- front desk ----------
function renderStats(s) {
  const items = [
    ["Appointments today", "آج کی اپائنٹمنٹس", s.today],
    ["Upcoming bookings", "آنے والی بکنگ", s.upcoming],
    ["Booked by assistant", "اسسٹنٹ کی بکنگ", s.by_bot],
    ["Open alerts", "الرٹس", s.open_handoffs, s.open_handoffs > 0 ? "alert" : ""],
    ["Staff chatting now", "عملہ گفتگو میں", s.live_takeovers, s.live_takeovers > 0 ? "warn" : ""],
  ];
  const box = $("#stats"); box.replaceChildren();
  for (const [en, ur, v, cls] of items) {
    const d = el("div", "stat " + (cls || ""));
    const l = el("div", "l"); l.append(bi(en, ur));
    d.append(el("div", "v", v), l);
    box.append(d);
  }
}

function renderAppts(list) {
  const tb = $("#appts"); tb.replaceChildren();
  $("#apptsEmpty").hidden = list.length > 0;
  const keys = new Set(list.map((a) => a.ref + a.status + a.date + a.time));
  for (const a of list) {
    const tr = el("tr");
    if (seenRows && !seenRows.has(a.ref + a.status + a.date + a.time)) tr.className = "new";
    [a.ref, `${a.day.slice(0, 3)} ${a.date}`, a.time_12h, a.patient_name, a.phone, a.service, a.doctor]
      .forEach((v) => tr.append(el("td", "", v)));
    tr.append(el("td", "", a.source === "chatbot" ? "🤖 Bot" : "Desk"));
    const td = el("td");
    const st = a.status === "booked" && a.confirmed ? "confirmed" : a.status;
    td.append(el("span", `status ${st}`, st === "confirmed" ? "✓ confirmed" : st));
    if (a.reminder_sent_at && a.status === "booked") {
      const r = el("span", "reminded", "🔔"); r.title = "Reminder sent"; td.append(r);
    }
    tr.append(td);
    tb.append(tr);
  }
  seenRows = keys;
}

function renderHandoffs(list) {
  const box = $("#handoffs"); box.replaceChildren();
  if (!list.length) { box.append(el("div", "empty", "No alerts. The assistant flags emergencies and complaints here.")); return; }
  for (const h of list) {
    const d = el("div", `handoff ${h.urgency}${h.resolved ? " resolved" : ""}`);
    const b = el("div", "b");
    b.append(el("div", "u", h.urgency === "emergency" ? "🚨 emergency · ایمرجنسی" : h.urgency), el("div", "", h.reason));
    if (h.summary) { const s = el("div", "", h.summary); setDir(s, h.summary); b.append(s); }
    b.append(el("div", "meta", `${h.patient_phone || "no phone"} · ${ago(h.created_at)}`));
    d.append(b);
    const acts = el("div", "acts");
    if (h.conversation_id) {
      const v = el("button", "btn", "Open chat");
      v.onclick = () => openConv(h.conversation_id);
      acts.append(v);
    }
    if (!h.resolved) {
      const btn = el("button", "btn", "Resolve");
      btn.onclick = async () => { await api(`/api/admin/handoffs/${h.id}/resolve`, { method: "POST" }); refresh(); };
      acts.append(btn);
    }
    d.append(acts);
    box.append(d);
  }
}

function renderConvs(list) {
  const box = $("#convs"); box.replaceChildren();
  if (!list.length) { box.append(el("div", "empty", "No conversations yet.")); return; }
  for (const c of list.slice(0, 20)) {
    const d = el("button", "conv" + (c.human_active ? " staff" : ""));
    const top = el("div", "conv-top");
    top.append(el("span", "chan", CHANNELS[c.channel] || c.channel));
    if (c.human_active) top.append(el("span", "mode-pill staff", "Staff · عملہ"));
    top.append(el("span", "meta", `${c.turns} msgs · ${ago(c.updated_at)}`));
    const fm = el("div", "fm", c.last_message || c.first_message || "(empty)");
    setDir(fm, fm.textContent);
    d.append(top, fm);
    d.onclick = () => openConv(c.conversation_id);
    box.append(d);
  }
}

async function loadDesk() {
  summary = await api("/api/admin/summary");
  renderStats(summary.stats);
  renderAppts(summary.appointments);
  renderHandoffs(summary.handoffs);
  renderConvs(summary.conversations);
}

// ---------- conversation + takeover ----------
const dlg = $("#dlg");
$("#dlgClose").onclick = () => dlg.close();
dlg.addEventListener("close", () => { openCid = null; });

async function openConv(cid) {
  openCid = cid;
  await loadConv();
  if (!dlg.open) dlg.showModal();
}

async function loadConv() {
  if (!openCid) return;
  const c = await api(`/api/admin/conversations/${encodeURIComponent(openCid)}`);
  $("#dlgTitle").textContent = `${CHANNELS[c.channel] || c.channel} conversation`;
  $("#dlgMeta").textContent = [c.user_phone, `started ${ago(c.created_at)}`].filter(Boolean).join(" · ");
  const mode = $("#dlgMode");
  mode.className = "mode-pill " + (c.human_active ? "staff" : "bot");
  mode.textContent = c.human_active ? "Staff replying · عملہ" : "Bot replying · بوٹ";
  const tog = $("#dlgToggle");
  tog.textContent = c.human_active ? "Hand back to bot · بوٹ کو واپس" : "Take over · گفتگو سنبھالیں";
  tog.className = "btn " + (c.human_active ? "" : "primary");
  tog.onclick = async () => {
    tog.disabled = true;
    await api(`/api/admin/conversations/${encodeURIComponent(openCid)}/${c.human_active ? "release" : "takeover"}`, { method: "POST" });
    tog.disabled = false;
    await loadConv();
    if (!c.human_active) $("#staffText").focus();
  };
  $("#composerNote").textContent = c.human_active
    ? "The bot is paused. Your replies go straight to the patient."
    : "Sending a reply takes over the chat and pauses the bot.";

  const box = $("#dlgMsgs");
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  box.replaceChildren();
  for (const m of c.messages) {
    const n = el("div", `msg ${m.role === "patient" ? "user" : m.role === "staff" ? "bot staff-msg" : "bot"}`);
    if (m.role === "staff") n.append(el("div", "who", "Staff · عملہ"));
    if (m.is_voice && m.role === "patient") n.append(el("div", "who", "🎤 voice note"));
    n.append(document.createTextNode(m.text));
    setDir(n, m.text);
    box.append(n);
    for (const e of m.events || []) {
      const ev = { type: e.type, ...(e.data || {}) };
      const label = ev.appointment
        ? `${ev.type}: ${ev.appointment.ref} · ${ev.appointment.date} ${ev.appointment.time_12h}`
        : `${ev.type}${ev.urgency ? ` (${ev.urgency})` : ""}`;
      box.append(el("div", `card ${ev.type}`, label));
    }
  }
  if (atBottom || !dlg.open) box.scrollTop = box.scrollHeight;
}

$("#staffForm").onsubmit = async (e) => {
  e.preventDefault();
  const text = $("#staffText").value.trim();
  if (!text || !openCid) return;
  $("#staffText").value = "";
  try {
    const r = await api(`/api/admin/conversations/${encodeURIComponent(openCid)}/reply`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }),
    });
    if (!r.delivered) toast("Saved, not delivered", "This channel can't send messages yet.", "warn");
  } catch (err) { toast("Reply failed", err.message, "warn"); $("#staffText").value = text; }
  await loadConv();
};
$("#staffText").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#staffForm").requestSubmit(); }
});

// ---------- analytics ----------
function hbar(container, rows, labelOf, caption) {
  // Horizontal bars, one series. Sorted rows in; hover tooltip + table view.
  container.replaceChildren();
  const max = Math.max(1, ...rows.map((r) => r.n));
  const total = rows.reduce((s, r) => s + r.n, 0);
  if (!total) { container.append(el("div", "empty", "No data for this period yet.")); return; }
  const list = el("div", "hbars");
  for (const r of rows) {
    const [en, ur] = labelOf(r.key);
    const row = el("div", "hbar-row");
    const lab = el("div", "hbar-label"); lab.append(bi(en, ur));
    const track = el("div", "hbar-track");
    const bar = el("div", "hbar");
    bar.style.width = `${(r.n / max) * 100}%`;
    const pct = Math.round((100 * r.n) / total);
    bar.tabIndex = 0;
    bar.setAttribute("aria-label", `${en}: ${r.n} (${pct}%)`);
    tip(bar, `${en}`, `${r.n} · ${pct}%`);
    track.append(bar);
    row.append(lab, track, el("div", "hbar-val", r.n));
    list.append(row);
  }
  container.append(list, tableView(caption, ["Item", "Count", "Share"],
    rows.map((r) => [labelOf(r.key)[0], r.n, `${Math.round((100 * r.n) / total)}%`])));
}

function hoursChart(container, rows) {
  container.replaceChildren();
  const max = Math.max(1, ...rows.map((r) => r.n));
  if (!rows.some((r) => r.n)) { container.append(el("div", "empty", "No data for this period yet.")); return; }
  const W = 720, H = 200, padL = 32, padB = 26, padT = 10, plotW = W - padL - 8, plotH = H - padB - padT;
  const step = plotW / 24, bw = Math.min(20, step - 6);
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", "Patient messages by hour of day");
  svg.classList.add("vchart");
  const mk = (tag, attrs) => { const n = document.createElementNS(ns, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); return n; };
  const ticks = niceTicks(max);
  const top = ticks.at(-1);
  for (const t of ticks) {
    const y = padT + plotH - (t / top) * plotH;
    svg.append(mk("line", { x1: padL, x2: W - 8, y1: y, y2: y, class: "grid" }));
    const tx = mk("text", { x: padL - 6, y: y + 4, "text-anchor": "end", class: "axis" }); tx.textContent = t; svg.append(tx);
  }
  rows.forEach((r) => {
    const x = padL + r.hour * step + (step - bw) / 2;
    const h = (r.n / top) * plotH;
    if (r.n) {
      // 4px rounded top, square base on the axis
      const y = padT + plotH - h, rr = Math.min(4, h);
      const p = mk("path", { d: `M${x} ${padT + plotH}V${y + rr}Q${x} ${y} ${x + rr} ${y}H${x + bw - rr}Q${x + bw} ${y} ${x + bw} ${y + rr}V${padT + plotH}Z`, class: "vbar", tabindex: 0 });
      p.setAttribute("aria-label", `${hourLabel(r.hour)}: ${r.n} messages`);
      tip(p, hourLabel(r.hour), `${r.n} messages`);
      svg.append(p);
    }
    // invisible, bigger hit target
    const hit = mk("rect", { x: padL + r.hour * step, y: padT, width: step, height: plotH, fill: "transparent" });
    tip(hit, hourLabel(r.hour), `${r.n} messages`);
    svg.append(hit);
    if (r.hour % 3 === 0) {
      const tx = mk("text", { x: x + bw / 2, y: H - 8, "text-anchor": "middle", class: "axis" });
      tx.textContent = hourLabel(r.hour, true); svg.append(tx);
    }
  });
  svg.append(mk("line", { x1: padL, x2: W - 8, y1: padT + plotH, y2: padT + plotH, class: "baseline" }));
  container.append(svg, tableView("Messages by hour", ["Hour", "Messages"], rows.map((r) => [hourLabel(r.hour), r.n])));
}
function hourLabel(h, short) {
  const ap = h < 12 ? "am" : "pm", hh = h % 12 || 12;
  return short ? `${hh}${ap}` : `${hh}:00 ${ap} – ${hh}:59 ${ap}`;
}
function niceTicks(max) {
  const raw = max / 4, mag = 10 ** Math.floor(Math.log10(raw || 1));
  const step = Math.max(1, [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw) || mag);
  const out = []; for (let v = 0; v < max + step; v += step) out.push(Math.round(v));
  return out.length > 1 ? out : [0, 1];
}
function tableView(caption, head, rows) {
  const d = el("details", "tableview");
  d.append(el("summary", "", "View as table"));
  const t = el("table");
  t.append(el("caption", "sr-only", caption));
  const tr = el("tr"); head.forEach((h) => tr.append(el("th", "", h)));
  const thead = el("thead"); thead.append(tr); t.append(thead);
  const tb = el("tbody");
  rows.forEach((r) => { const row = el("tr"); r.forEach((v) => row.append(el("td", "", v))); tb.append(row); });
  t.append(tb); d.append(t);
  return d;
}
const tipEl = el("div", "tooltip"); tipEl.hidden = true; document.body.append(tipEl);
function tip(node, title, value) {
  const show = (e) => {
    tipEl.replaceChildren(el("div", "tt-t", title), el("div", "tt-v", value));
    tipEl.hidden = false;
    const r = node.getBoundingClientRect();
    const x = e && e.clientX ? e.clientX : r.left + r.width / 2;
    const y = e && e.clientY ? e.clientY : r.top;
    tipEl.style.left = Math.min(window.innerWidth - 180, x + 12) + "px";
    tipEl.style.top = Math.max(8, y - 48) + "px";
  };
  node.addEventListener("mousemove", show);
  node.addEventListener("focus", () => show());
  node.addEventListener("mouseleave", () => tipEl.hidden = true);
  node.addEventListener("blur", () => tipEl.hidden = true);
}

function renderKpis(a) {
  const ms = (v) => v == null ? "–" : v < 1000 ? `${v} ms` : `${(v / 1000).toFixed(1)} s`;
  const items = [
    ["Handled fully by the assistant", "بغیر عملے کے حل", a.automation_rate == null ? "–" : `${a.automation_rate}%`,
      `${a.resolved_by_bot} of ${a.conversations} conversations`, "hero"],
    ["Bookings made by the assistant", "اسسٹنٹ کی بکنگ", a.bookings_by_bot, `of ${a.bookings_total} total bookings`],
    ["Average reply time", "جواب کا اوسط وقت", ms(a.avg_latency_ms), `90% within ${ms(a.p90_latency_ms)}`],
    ["Emergencies flagged", "ایمرجنسی الرٹس", a.handoffs.emergency || 0, `${(a.handoffs.normal || 0) + (a.handoffs.urgent || 0)} other staff requests`],
  ];
  const box = $("#kpis"); box.replaceChildren();
  for (const [en, ur, v, sub, cls] of items) {
    const d = el("div", "stat " + (cls || ""));
    const l = el("div", "l"); l.append(bi(en, ur));
    d.append(el("div", "v", v), l, el("div", "sub", sub));
    box.append(d);
  }
}

async function loadAnalytics() {
  const a = await api(`/api/admin/analytics?days=${$("#range").value}`);
  renderKpis(a);
  hbar($("#chLang"), [...a.languages].sort((x, y) => y.n - x.n), (k) => LANGS[k] || [k], "Languages");
  hbar($("#chIntent"), a.intents.slice(0, 8), (k) => INTENTS[k] || [k], "Topics");
  hoursChart($("#chHours"), a.hours);
}
$("#range").onchange = () => loadAnalytics();

// ---------- knowledge base ----------
async function loadDocs() {
  const { documents } = await api("/api/admin/documents");
  const box = $("#docs"); box.replaceChildren();
  if (!documents.length) { box.append(el("div", "empty", "No documents yet. Upload the clinic's price list to start.")); return; }
  for (const d of documents) {
    const row = el("div", "doc");
    const b = el("div", "b");
    b.append(el("div", "doc-name", `📄 ${d.filename}`),
      el("div", "meta", `${d.pages ? d.pages + " pages · " : ""}${d.chars.toLocaleString()} characters · ${ago(d.uploaded_at)}`));
    const pv = el("div", "doc-preview", d.preview); setDir(pv, d.preview); b.append(pv);
    const del = el("button", "btn", "Delete");
    del.onclick = async () => {
      if (!confirm(`Delete "${d.filename}"? The assistant will stop using it.`)) return;
      await api(`/api/admin/documents/${d.id}`, { method: "DELETE" });
      loadDocs();
    };
    row.append(b, del);
    box.append(row);
  }
}
async function upload(file) {
  const msg = $("#uploadMsg");
  msg.className = "upload-msg"; msg.textContent = `Uploading ${file.name}…`;
  const fd = new FormData(); fd.append("file", file);
  try {
    const r = await api("/api/admin/documents", { method: "POST", body: fd });
    msg.className = "upload-msg ok"; msg.textContent = `Added ${r.document.filename} (${r.document.chars.toLocaleString()} characters).`;
    loadDocs();
  } catch (e) { msg.className = "upload-msg err"; msg.textContent = e.message; }
}
$("#file").onchange = (e) => { if (e.target.files[0]) upload(e.target.files[0]); e.target.value = ""; };
const drop = $("#drop");
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); if (e.dataTransfer.files[0]) upload(e.dataTransfer.files[0]); });

// ---------- live updates ----------
let ws = null, wsRetry = 1000, pollTimer = null, refreshTimer = null;
function setLive(ok) {
  $("#live").classList.toggle("on", ok);
  $("#liveText").textContent = ok ? "Live · لائیو" : "Reconnecting…";
}
function refresh() { // debounced: many events can arrive at once
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(() => {
    const p = activeTab === "desk" ? loadDesk() : activeTab === "analytics" ? loadAnalytics() : loadDocs();
    p.catch(() => {});
  }, 250);
}
function onEvent(ev) {
  if (ev.type === "handoff" && ev.data && ev.data.urgency === "emergency") {
    toast("🚨 Emergency · ایمرجنسی", ev.data.reason || "A patient may need urgent care.", "emergency",
      () => ev.conversation_id && openConv(ev.conversation_id));
    document.title = "🚨 Emergency · Clinic Dashboard";
    setTimeout(() => document.title = "Clinic Dashboard", 15000);
  } else if (ev.type === "confirmed" && ev.data && ev.data.appointment) {
    const a = ev.data.appointment;
    toast("Confirmed · تصدیق", `${a.patient_name} will come ${a.day} ${a.time_12h}`, "ok");
  } else if (ev.type === "booked" && ev.data && ev.data.appointment) {
    const a = ev.data.appointment;
    toast("New booking · نئی بکنگ", `${a.patient_name}, ${a.day} ${a.time_12h} with ${a.doctor}`, "ok");
  }
  if (openCid && ev.conversation_id === openCid) loadConv().catch(() => {});
  refresh();
}
function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/admin`);
  ws.onopen = () => { setLive(true); wsRetry = 1000; refresh(); };
  ws.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch (_) {} };
  ws.onclose = (e) => {
    setLive(false);
    if (e.code === 4401) { ws = null; showLogin(); return; }
    setTimeout(connect, wsRetry); wsRetry = Math.min(wsRetry * 2, 15000);
  };
}

// ---------- boot ----------
async function start() {
  try { await loadDesk(); } catch (_) { return; } // 401 shows the login screen
  $("#login").hidden = true; $("#app").hidden = false;
  let saved = "desk";
  try { saved = localStorage.getItem("raabta_tab") || "desk"; } catch (_) {}
  selectTab(saved);
  if (!ws) connect();
  clearInterval(pollTimer);
  pollTimer = setInterval(() => { if (!ws || ws.readyState !== 1) refresh(); }, 20000); // fallback if WS drops
}
fetch("/api/admin/session").then((r) => r.json()).then((s) => { $("#logout").hidden = !s.auth_required; }).catch(() => {});
start();
