const $ = (s) => document.querySelector(s);
const URDU_RE = /[؀-ۿ]/;
let seenRefs = null;
let data = null;

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function renderStats(s) {
  const items = [
    ["Appointments today", s.today],
    ["Upcoming bookings", s.upcoming],
    ["Booked by assistant", s.by_bot],
    ["Open alerts", s.open_handoffs, s.open_handoffs > 0],
    ["Conversations", s.conversations],
  ];
  const box = $("#stats"); box.replaceChildren();
  for (const [l, v, alert] of items) {
    const d = el("div", "stat" + (alert ? " alert" : ""));
    d.append(el("div", "v", v), el("div", "l", l));
    box.append(d);
  }
}

function renderAppts(list) {
  const tb = $("#appts"); tb.replaceChildren();
  $("#apptsEmpty").hidden = list.length > 0;
  const refs = new Set(list.map((a) => a.ref + a.status + a.date + a.time));
  for (const a of list) {
    const tr = el("tr");
    if (seenRefs && !seenRefs.has(a.ref + a.status + a.date + a.time)) tr.className = "new";
    const st = el("span", `status ${a.status}`, a.status);
    [a.ref, `${a.day.slice(0, 3)} ${a.date}`, a.time_12h, a.patient_name, a.phone, a.service, a.doctor].forEach((v) => tr.append(el("td", "", v)));
    const td = el("td"); td.append(st); tr.append(td);
    tb.append(tr);
  }
  seenRefs = refs;
}

function renderHandoffs(list) {
  const box = $("#handoffs"); box.replaceChildren();
  if (!list.length) { box.append(el("div", "empty", "No alerts. The assistant flags emergencies and complaints here.")); return; }
  for (const h of list) {
    const d = el("div", `handoff ${h.urgency}${h.resolved ? " resolved" : ""}`);
    const b = el("div", "b");
    b.append(el("div", "u", h.urgency), el("div", "", h.reason));
    if (h.summary) b.append(el("div", "", h.summary));
    b.append(el("div", "meta", `${h.patient_phone || "no phone"} · ${h.created_at} UTC`));
    d.append(b);
    if (!h.resolved) {
      const btn = el("button", "btn", "Resolve");
      btn.onclick = async () => { await fetch(`/api/admin/handoffs/${h.id}/resolve`, { method: "POST" }); load(); };
      d.append(btn);
    }
    if (h.conversation_id) {
      const v = el("button", "btn", "Chat");
      v.onclick = () => openConv(h.conversation_id);
      d.append(v);
    }
    box.append(d);
  }
}

function renderConvs(list) {
  const box = $("#convs"); box.replaceChildren();
  if (!list.length) { box.append(el("div", "empty", "No conversations yet.")); return; }
  for (const c of list.slice(0, 15)) {
    const d = el("div", "conv");
    const fm = el("div", "fm", c.first_message || "(empty)");
    fm.dir = "auto";
    d.append(fm, el("div", "meta", `${c.channel} · ${c.turns} messages · ${c.updated_at} UTC${c.human_active ? " · STAFF" : ""}`));
    d.onclick = () => openConv(c.conversation_id);
    box.append(d);
  }
}

async function openConv(cid) {
  const c = await (await fetch(`/api/admin/conversations/${encodeURIComponent(cid)}`)).json();
  const box = $("#dlgMsgs"); box.replaceChildren();
  for (const m of c.messages) {
    const n = el("div", `msg ${m.role === "patient" ? "user" : "bot"}`, (m.role === "staff" ? "👩‍⚕️ " : "") + m.text);
    const ur = URDU_RE.test(m.text);
    n.dir = ur ? "rtl" : "ltr";
    if (ur) n.classList.add("is-ur");
    box.append(n);
    for (const e of m.events || []) {
      const ev = { type: e.type, ...(e.data || {}) };
      const label = ev.appointment ? `${ev.type}: ${ev.appointment.ref} · ${ev.appointment.date} ${ev.appointment.time_12h}` : `${ev.type} (${ev.urgency})`;
      box.append(el("div", `card ${ev.type}`, label));
    }
  }
  $("#dlg").showModal();
}

async function load() {
  try {
    const r = await fetch("/api/admin/summary");
    data = await r.json();
    renderStats(data.stats);
    renderAppts(data.appointments);
    renderHandoffs(data.handoffs);
    renderConvs(data.conversations);
  } catch (_) {}
}
load();
setInterval(load, 4000);
