import { h, icon, face, toast, setToast, testBanner } from "/kit.js";
import { rolesView } from "/roles.js";
import { desksView, teamSection, watchAlerts } from "/records.js";
import { visitsView, doctorsSection, hospitalSection, watchNotices, closeVisit, endTalk } from "/visits.js";

const app = document.getElementById("app");
setToast(document.getElementById("toast"));
const KEY = "aadhi.companion.token";
const s = { token: localStorage.getItem(KEY), me: null, desks: [], view: "talk", domain: null, session: null, log: [], reminders: [], visits: false, voice: localStorage.getItem("aadhi.voice") !== "off" };

// ---------- small helpers ----------
async function api(method, path, body) {
  let r;
  try {
    r = await fetch("/v1" + path, { method, headers: { ...(body && { "Content-Type": "application/json" }), ...(s.token && { Authorization: "Bearer " + s.token }) }, body: body && JSON.stringify(body) });
  } catch { throw new Error("You're offline, or Aadhi can't be reached. Try again in a moment."); }
  const data = r.status === 204 ? null : await r.json().catch(() => ({}));
  if (r.ok) return data;
  if (r.status === 401 && s.token) { leave(); throw new Error("Please sign in again."); }
  throw new Error(typeof data.detail === "string" ? data.detail : data.detail?.[0]?.msg?.replace("Value error, ", "") || "Something went wrong. Please try again.");
}
// Runs an action from a button or form, shows errors, and blocks double taps.
const act = (fn) => async (e) => {
  e?.preventDefault?.();
  const target = e?.currentTarget; const button = e?.submitter || (target?.tagName === "BUTTON" ? target : null);
  if (button) button.disabled = true;
  try { await fn(target?.tagName === "FORM" ? Object.fromEntries(new FormData(target)) : undefined, target); }
  catch (err) { toast(err.message); }
  finally { if (button) button.disabled = false; }
};
const when = (iso, daily) => {
  const d = new Date(iso); const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return daily ? `Every day at ${time}` : `${d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })}, ${time}`;
};
const fieldName = (k) => ({ details: "Details", preferred_time: "Preferred time" }[k] || k[0].toUpperCase() + k.slice(1).replaceAll("_", " "));

// ---------- start, sign in, set up ----------
function keep(token) { s.token = token; localStorage.setItem(KEY, token); }
function leave() {
  hush(); localStorage.removeItem(KEY);
  Object.assign(s, { token: null, me: null, desks: [], view: "talk", domain: null, session: null, log: [], reminders: [], visits: false }); endTalk(); document.getElementById("paper")?.remove(); door();
}
async function open() {
  endTalk();
  s.me = await api("GET", "/me");
  s.session = null; s.log = [];
  const { profile, domains } = s.me;
  s.domain = domains.find((d) => d.id === profile.domain)?.id || domains[0].id;
  if (!profile.ready) return setup();
  await loadReminders();
  s.desks = (await api("GET", "/desks")).desks;
  s.visits = s.me.space.kind === "organisation" && (await api("GET", "/notices")).part;
  if (s.desks.length && !isManager()) s.view = "records";
  if (s.visits && !isManager()) s.view = "visits";
  draw(); checkAlerts(); checkNotices();
}
const isDemo = () => s.site?.test && s.me.spaces.find((x) => x.id === s.me.space.id)?.name === "Demo Hospital" && s.me.space.role === "owner";
// A working hospital in one tap, in a space of its own. Only on a test site.
const openDemo = act(async () => { await api("POST", "/demo"); await open(); s.view = "visits"; draw(); });
const demoCard = () => s.site?.test && !isDemo() && h("div", { class: "ask demo" }, h("h2", {}, "Try the demo hospital"), h("p", {}, "Two made-up patients are waiting. Be the doctor, then the pharmacist, and talk with Aadhi as you go."), h("div", {}, h("button", { class: "main", onclick: openDemo }, "Open the demo hospital")));
const isManager = () => s.me.space.role !== "member";
function frame(...kids) {
  app.replaceChildren(h("div", { class: "door" }, h("div", { class: "stage" }, face()), h("main", {}, h("img", { class: "logo", src: "/aadhi-wordmark.webp", alt: "Aadhi" }), ...kids)));
}
function door(create = false, org = false) {
  const submit = act(async (f) => { keep((await api("POST", create ? "/account" : "/login", { email: f.email, password: f.password, ...(create && { signup_code: f.signup_code || "" }), ...(create && org && { organisation: f.organisation }) })).token); await open(); });
  frame(
    h("div", { class: "stack tight" }, h("h1", {}, create ? "Meet your companion" : "Welcome back"),
      h("p", { class: "note" }, "One Aadhi for learning, health, work and everyday life. It asks before it remembers or sends anything.")),
    h("form", { onsubmit: submit },
      create && org && h("label", {}, "Organisation name", h("input", { name: "organisation", required: true, maxlength: 120, autocomplete: "organization" })),
      h("label", {}, "Email", h("input", { name: "email", type: "email", required: true, autocomplete: "username" })),
      h("label", {}, "Password", h("input", { name: "password", type: "password", required: true, minlength: create ? 12 : 1, autocomplete: create ? "new-password" : "current-password" }), create && h("small", {}, "At least 12 characters")),
      create && s.site?.signup_code && h("label", {}, "Access code", h("input", { name: "signup_code", required: true, maxlength: 80, autocomplete: "off" }), h("small", {}, "Ask the person who told you about Aadhi.")),
      h("button", { class: "main" }, create ? "Create account" : "Sign in")),
    h("div", { class: "stack tight" },
      h("button", { class: "plain", onclick: () => door(!create) }, create ? "I already have an account" : "Create an account"),
      create && h("button", { class: "plain", onclick: () => door(true, !org) }, org ? "Set up for myself instead" : "Set up for an organisation")));
}
function languageSelect(value) {
  const names = { "en-IN": "English", "hi-IN": "हिन्दी", "ta-IN": "தமிழ்", "te-IN": "తెలుగు", "kn-IN": "ಕನ್ನಡ", "ml-IN": "മലയാളം", "mr-IN": "मराठी", "bn-IN": "বাংলা", "gu-IN": "ગુજરાતી", "pa-IN": "ਪੰਜਾਬੀ" };
  return h("select", { name: "language" }, Object.keys(s.me.languages).map((k) => h("option", { value: k, selected: k === value }, names[k])));
}
const domainSelect = (value, name = "domain", list = s.me.domains) => h("select", { name }, list.map((d) => h("option", { value: d.id, selected: d.id === value }, d.name)));
const saveProfile = (f) => api("PUT", "/me/profile", { display_name: f.display_name, language: f.language, domain: f.domain, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata" });
const languageNote = () => !s.me.model_enabled && h("small", {}, "Aadhi replies in English until its AI model is connected.");
function setup() {
  const { profile } = s.me;
  frame(h("div", { class: "stack tight" }, h("h1", {}, `Hello, I'm ${s.me.space.companion_name}`), h("p", { class: "note" }, "Three quick things, and we can start.")),
    h("form", { onsubmit: act(async (f) => { await saveProfile(f); await open(); }) },
      h("label", {}, "What should I call you?", h("input", { name: "display_name", required: true, maxlength: 60, autocomplete: "given-name" })),
      h("label", {}, "Which language do you prefer?", languageSelect(profile.language), languageNote()),
      h("label", {}, "Where should we begin?", domainSelect(profile.domain)),
      h("button", { class: "main" }, "Start talking")), ...[demoCard()].filter(Boolean));
}

// ---------- shell ----------
function draw() {
  const tabs = [["talk", "Talk"], ["you", "You"], ...(s.visits ? [["visits", "Visits"]] : []), ...(!isManager() && s.desks.length ? [["records", "Records"]] : []), ...(isManager() ? [["roles", "Devices"], ["space", s.me.space.kind === "organisation" ? "Organisation" : "Customise"]] : [])];
  const body = h("div", { class: s.view === "talk" || s.view === "visits" ? "fill" : "page" });
  app.replaceChildren(h("div", { class: "shell" }, body,
    h("nav", { class: "tabs", "aria-label": "Main" }, tabs.map(([id, name]) => h("button", { "aria-current": s.view === id && "page", onclick: () => { hush(); closeVisit(); s.view = id; draw(); } }, name)))));
  ({ talk, you, space, visits: () => visitsView(body, { api, act, test: s.site?.test, listen, hush, language: s.me.profile.language, mood, say: (text, language, then) => { s.voice = true; say(text, language, then); }, morePatients: isDemo() && (() => api("POST", "/demo")), current: () => stillOn("visits") }), records: () => desksView(body, { api, act, current: () => stillOn("records") }), roles: () => rolesView(body, { api, act, demoCard, languages: s.me.languages, current: () => stillOn("roles") }) })[s.view](body);
}
const area = () => s.me.domains.find((d) => d.id === s.domain);

// ---------- talk ----------
let recogniser = null;
function mood(name, text) {
  const stage = document.querySelector(".talk .stage, .room .stage"); if (!stage) return;
  stage.className = "stage" + (name ? " is-" + name : "");
  stage.querySelector(".state").textContent = text || "Tap the microphone or type";
}
function hush() { window.speechSynthesis?.cancel(); recogniser?.abort(); recogniser = null; mood(); }
function say(text, language, then) {
  if (!s.voice || !window.speechSynthesis) { mood(); return then?.(); }
  speechSynthesis.cancel();
  const voice = speechSynthesis.getVoices().find((v) => v.lang.replace("_", "-") === language) || speechSynthesis.getVoices().find((v) => v.lang.startsWith(language.slice(0, 2)));
  if (!voice) { mood(); toast("This device has no voice for that language, so the answer is only on the screen."); return then?.(); } // Another voice would mispronounce it.
  const u = new SpeechSynthesisUtterance(text); u.lang = language; u.voice = voice;
  u.onstart = () => mood("speaking", "Speaking"); u.onend = () => { mood(); then?.(); }; u.onerror = () => mood();
  speechSynthesis.speak(u);
}
function listen(button, done = (text) => send(text, "voice"), silent) {
  if (recogniser) { recogniser.stop(); return; }
  const R = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!R) return toast("This browser can't listen yet. Type instead, or open Aadhi in Chrome.");
  if (!localStorage.getItem("aadhi.mic")) {
    if (button.dataset.told) localStorage.setItem("aadhi.mic", "ok");
    else { button.dataset.told = "1"; return toast("Your browser turns speech into text and may send the audio to its maker. Aadhi receives only the text. Tap the microphone again to go ahead."); }
  }
  hush();
  const r = recogniser = new R(); r.lang = s.me.profile.language; r.interimResults = true;
  let heard = "";
  const live = (on) => { button.classList.toggle("live", on); button.replaceChildren(icon(on ? "stop" : "mic")); button.setAttribute("aria-label", on ? "Stop listening" : "Speak"); };
  r.onstart = () => { live(true); mood("listening", "Listening"); };
  r.onresult = (e) => { heard = [...e.results].map((x) => x[0].transcript).join(" "); mood("listening", heard); };
  r.onerror = (e) => { if (e.error !== "aborted") toast(e.error === "not-allowed" ? "Microphone access is blocked. Allow it in your browser settings." : "I didn't catch that. Please try again."); };
  r.onend = () => { live(false); const mine = recogniser === r; if (mine) { recogniser = null; mood(); } if (mine) heard.trim() ? done(heard.trim()) : silent?.(); };
  r.start(); return true;
}
function talk(body) {
  const input = h("input", { "aria-label": "Message", placeholder: "Ask or tell Aadhi", maxlength: 2000, autocomplete: "off", enterkeyhint: "send" });
  input.placeholder = `Ask or tell ${s.me.space.companion_name}`;
  body.replaceChildren(h("div", { class: "talk" },
    h("div", { class: "stage" }, face(), h("p", { class: "state", "aria-live": "polite" }),
      h("button", { class: "plain voice", "aria-pressed": String(s.voice), onclick: () => { s.voice = !s.voice; localStorage.setItem("aadhi.voice", s.voice ? "on" : "off"); hush(); draw(); } }, s.voice ? "Voice on" : "Voice off")),
    h("div", { class: "areas", role: "group", "aria-label": "Area" }, s.me.domains.map((d) => h("button", { "aria-pressed": String(d.id === s.domain), onclick: () => { hush(); s.domain = d.id; s.session = null; s.log = []; draw(); } }, d.name))),
    h("div", { class: "log", id: "log" }),
    h("div", { class: "speak" }, h("form", { onsubmit: (e) => { e.preventDefault(); const t = input.value.trim(); if (t && !s.busy) { input.value = ""; send(t, "touch"); } } },
      h("button", { type: "button", class: "round", "aria-label": "Speak", onclick: (e) => listen(e.currentTarget) }, icon("mic")), input,
      h("button", { class: "round main", "aria-label": "Send" }, icon("send"))))));
  mood(); drawLog();
}
function drawLog() {
  const log = document.getElementById("log"); if (!log) return;
  const hour = new Date().getHours();
  const hello = `Good ${hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening"}, ${s.me.profile.display_name}. ${area().hello}`;
  log.replaceChildren(...dueNow().map(dueCard), h("div", { class: "hers" }, h("p", {}, hello)), ...[!s.log.length && demoCard()].filter(Boolean),
    ...(s.log.length ? s.log.map((m) => m.el) : [h("div", { class: "tries" }, area().suggestions.map((t) => h("button", { onclick: () => send(t, "touch") }, t)))]));
  log.scrollTop = s.log.length ? log.scrollHeight : 0;
}
async function send(text, input) {
  if (s.busy) return;
  s.busy = true; hush();
  s.log.push({ el: h("div", { class: "mine" }, h("p", {}, text)) }); drawLog(); mood("thinking", "Thinking");
  const domain = s.domain; const language = s.me.profile.language; const key = crypto.randomUUID?.() || String(Math.random()).slice(2) + Date.now();
  try {
    s.session ||= (await api("POST", "/sessions", { domain, language })).session_id;
    const session = s.session;
    const post = () => api("POST", `/sessions/${session}/turns`, { text, input, language, idempotency_key: key });
    const r = await post();
    if (session !== s.session) return;
    s.log.push({ el: h("div", { class: "hers" }, h("p", { lang: r.language }, r.reply_text), r.sources.length > 0 && h("p", { class: "source" }, "From: " + r.sources.map((x) => x.title).join(", ")), r.proposal && proposalCard(r.proposal)) });
    drawLog(); say(r.reply_text, r.language);
  } catch (err) {
    if (!s.me) return;
    mood();
    s.log.push({ el: h("div", { class: "hers" }, h("p", {}, err.message), h("div", {}, h("button", { onclick: (e) => { e.currentTarget.remove(); send(text, input); } }, "Try again"))) }); drawLog();
  } finally { s.busy = false; }
}
function proposalCard(p) {
  const card = h("div", { class: "ask" });
  const finish = (text) => card.replaceChildren(h("p", { class: "result" }, text));
  const [title, rows, yes, run] = {
    memory: () => ["Remember this?", { Memory: p.text }, "Remember", async () => { await api("POST", `/memories/${p.id}/confirm`); finish("Remembered. You can delete it under You."); }],
    reminder: () => ["Set this reminder?", { Reminder: p.text, When: when(p.at, p.daily) }, "Set reminder", async () => {
      await api("POST", "/reminders", { text: p.text, at: p.at, daily: p.daily }); await loadReminders();
      if (window.Notification?.permission === "default") await Notification.requestPermission();
      finish("Reminder set. Keep Aadhi open so it can alert you."); }],
    action: () => [p.title, Object.fromEntries(Object.entries(p.fields).map(([k, v]) => [fieldName(k), v])), "Send request", async () => {
      const r = await api("POST", `/actions/${p.id}/confirm`, { approval_token: p.approval_token });
      finish(r.status === "sent" ? `Sent to ${s.me.spaces.find((x) => x.id === s.me.space.id).name}. Reference ${r.reference}.` : `Demo only: recorded as ${r.reference}. Nobody receives requests in a personal space.`); }],
  }[p.type]();
  card.append(h("h2", {}, title), h("dl", {}, Object.entries(rows).map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v)))),
    h("div", { class: "row" }, h("button", { class: "main", onclick: act(run) }, yes), h("button", { onclick: () => finish("Okay, I left it.") }, "Not now")));
  return card;
}

// ---------- reminders ----------
const seen = () => JSON.parse(localStorage.getItem("aadhi.done") || "{}");
const today = () => new Date().toLocaleDateString("en-CA");
async function loadReminders() { s.reminders = (await api("GET", "/reminders")).reminders; }
function dueNow() {
  const now = new Date(); const done = seen();
  return s.reminders.filter((r) => {
    const at = new Date(r.at); if (at > now) return false;
    if (!r.daily) return true;
    const slot = new Date(now); slot.setHours(at.getHours(), at.getMinutes(), 0, 0);
    return slot <= now && done[r.id] !== today();
  });
}
function dueCard(r) {
  return h("div", { class: "ask" }, h("h2", {}, "Reminder: " + r.text), h("p", { class: "note" }, when(r.at, r.daily)),
    h("div", {}, h("button", { class: "main", onclick: act(async () => {
      if (r.daily) localStorage.setItem("aadhi.done", JSON.stringify({ ...seen(), [r.id]: today() }));
      else { await api("DELETE", "/reminders/" + r.id); s.reminders = s.reminders.filter((x) => x.id !== r.id); }
      drawLog();
    }) }, "Done")));
}
const alerted = new Set();
setInterval(() => {
  if (!s.me?.profile.ready) return;
  const fresh = dueNow().filter((r) => !alerted.has(r.id + today()));
  if (!fresh.length) return;
  fresh.forEach((r) => {
    alerted.add(r.id + today());
    if (window.Notification?.permission === "granted") navigator.serviceWorker?.ready.then((w) => w.showNotification("Aadhi reminder", { body: r.text, icon: "/icon-192.png", tag: r.id }));
  });
  if (s.view === "talk") drawLog(); else toast("Reminder: " + fresh[0].text);
  if (!s.busy && !recogniser) say("Reminder. " + fresh[0].text, "en-IN");
}, 5000);

// ---------- you ----------
const list = (items, empty, row) => items.length ? h("ul", { class: "list" }, items.map(row)) : h("p", { class: "empty" }, empty);
const item = (main, sub, ...buttons) => h("li", {}, h("div", {}, h("p", {}, main), sub && h("p", { class: "note" }, sub)), h("div", { class: "row" }, buttons));
const section = (title, note, ...kids) => h("section", {}, h("div", { class: "stack tight" }, h("h2", {}, title), note && h("p", { class: "note" }, note)), ...kids);
const stillOn = (view) => s.view === view && s.me;
async function you(body) {
  const { profile } = s.me;
  let data;
  try { data = await Promise.all([api("GET", "/memories"), api("GET", "/requests"), api("GET", "/devices"), loadReminders()]); }
  catch (err) { return toast(err.message); }
  if (!stillOn("you")) return;
  const [{ memories }, { requests }, { devices }] = data;
  const pairing = h("div", {});
  const redo = () => draw();
  body.replaceChildren(h("div", {},
    h("div", { class: "row between" }, h("h1", {}, profile.display_name), h("button", { onclick: act(async () => { await api("POST", "/logout"); leave(); }) }, "Sign out")),
    section("Your preferences", null, h("form", { onsubmit: act(async (f) => { s.me.profile = await saveProfile(f); toast("Saved"); }) },
      h("div", { class: "two" }, h("label", {}, "Name", h("input", { name: "display_name", required: true, maxlength: 60, value: profile.display_name })),
        h("label", {}, "Language", languageSelect(profile.language), languageNote()), h("label", {}, "Start in", domainSelect(profile.domain))),
      h("div", {}, h("button", { class: "main" }, "Save")))),
    section("Reminders", "Alerts appear while Aadhi is open on this phone or computer.", list(s.reminders, "None yet. Say \"remind me to call home at 7 pm\".", (r) => item(r.text, when(r.at, r.daily), h("button", { class: "plain danger", "aria-label": "Remove reminder: " + r.text, onclick: act(async () => { await api("DELETE", "/reminders/" + r.id); redo(); }) }, "Remove")))),
    section("What Aadhi remembers", "Only things you confirmed.", list(memories, "Nothing yet. Say \"remember that I like filter coffee\".", (m) => item(m.text, null, h("button", { class: "plain danger", "aria-label": "Forget: " + m.text, onclick: act(async () => { await api("DELETE", "/memories/" + m.id); redo(); }) }, "Forget")))),
    requests.length > 0 && section("Requests", null, list(requests, "", (r) => item(r.title, `${{ sent: "Sent", done: "Completed", demo: "Demo only" }[r.status]}, ${r.reference}. ${r.fields.details}`))),
    section("Aadhi devices", "Connect an Aadhi device as your own companion. To give a device a job in your business, use Devices.", list(devices, "No device connected.", (d) => item(d.model, `${d.online ? "Online" : "Offline"}, ${d.mode}. Camera ${d.camera_enabled ? "on" : "off"}.`,
      h("button", { class: "plain", onclick: act(async () => { await api("PATCH", "/devices/" + d.id, { camera_enabled: !d.camera_enabled, mic_enabled: !!d.mic_enabled }); redo(); }) }, d.camera_enabled ? "Turn camera off" : "Turn camera on"),
      h("button", { class: "plain danger", onclick: act(async () => { await api("DELETE", "/devices/" + d.id); redo(); }) }, "Disconnect"))),
      h("div", { class: "row" }, ["personal"].map((mode) => h("button", { onclick: act(async () => {
        const p = await api("POST", "/devices/pairings", { mode });
        pairing.replaceChildren(h("p", { class: "note" }, "Enter this code on the device within 15 minutes. It works once."), h("p", { class: "code" }, p.provisioning_token));
      }) }, "Connect a device"))), pairing),
    section("Spaces", "Join a school, clinic or workplace that offers its own companion.",
      s.me.spaces.length > 1 && h("label", {}, "Current space", h("select", { onchange: act(async () => { const id = body.querySelector("#spaces").value; await api("PUT", "/me/space", { tenant_id: id }); s.view = "talk"; await open(); }), id: "spaces" }, s.me.spaces.map((x) => h("option", { value: x.id, selected: x.id === s.me.space.id }, x.name)))),
      h("form", { onsubmit: act(async (f) => { await api("POST", "/me/join", { code: f.code.trim() }); s.view = "talk"; await open(); }) }, h("label", {}, "Invitation code", h("input", { name: "code", required: true, minlength: 20, autocomplete: "off" })), h("div", {}, h("button", {}, "Join")))),
    section("Your data", "Conversations are kept for up to 30 days. Requests you already sent stay with the organisation.", h("div", { class: "row" },
      h("button", { onclick: act(async () => {
        const url = URL.createObjectURL(new Blob([JSON.stringify(await api("GET", "/me/data"), null, 2)], { type: "application/json" }));
        h("a", { href: url, download: "aadhi-my-data.json" }).click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
      }) }, "Download my data"),
      h("button", { class: "danger", onclick: act(async (_, b) => {
        if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Tap again to erase everything"; return; }
        await api("DELETE", "/me/data"); s.log = []; s.session = null; toast("Erased"); redo();
      }) }, "Erase my conversations, memories and reminders")))));
}

// ---------- customise / organisation ----------
async function space(body) {
  const { space: sp, all_domains } = s.me; const org = sp.kind === "organisation";
  let knowledge, requests, people, desks, doctors, model, hospital;
  try { [{ knowledge }, { requests }, { people }, { desks }, { doctors }, model, hospital] = await Promise.all([api("GET", "/org/knowledge"), org ? api("GET", "/org/requests") : { requests: [] }, api("GET", "/org/team"), api("GET", "/desks"), api("GET", "/org/doctors"), api("GET", "/org/ai"), api("GET", "/org/hospital")]); }
  catch (err) { return toast(err.message); }
  if (!stillOn("space")) return;
  const invited = h("div", {}); const nameOf = (id) => all_domains.find((d) => d.id === id)?.name;
  body.replaceChildren(h("div", {},
    h("h1", {}, org ? s.me.spaces.find((x) => x.id === sp.id).name : "Customise Aadhi"),
    org && section("Requests to handle", "What people asked their companion to send you.", list(requests, "No requests yet.", (r) => item(r.title, `${r.email}, ${r.reference}. ${Object.entries(r.fields).map(([k, v]) => `${fieldName(k)}: ${v}`).join(". ")}`,
      r.status === "sent" ? h("button", { onclick: act(async () => { await api("POST", `/org/requests/${r.id}/done`); draw(); }) }, "Mark done") : h("span", { class: "note" }, "Done")))),
    org && teamSection({ api, act }, people, desks),
    org && s.visits && doctorsSection({ api, act, again: () => space(body) }, people, doctors),
    org && s.visits && hospital.available && hospitalSection({ api, act, again: () => space(body), owner: sp.role === "owner" }, hospital),
    modelSection(model, () => space(body)),
    section("Companion", null, h("form", { onsubmit: act(async (f, form) => {
      const domains = [...form.querySelectorAll("[name=domains]:checked")].map((x) => x.value);
      if (!domains.length) throw new Error("Keep at least one area on.");
      await api("PUT", "/org/settings", { companion_name: f.companion_name, domains }); await open(); toast("Saved");
    }) }, h("label", {}, "Companion's name", h("input", { name: "companion_name", required: true, maxlength: 40, value: sp.companion_name })),
      h("fieldset", { class: "checks" }, h("legend", {}, "Areas"), all_domains.map((d) => h("label", { class: "check" }, h("input", { type: "checkbox", name: "domains", value: d.id, checked: sp.domains.includes(d.id) }), d.name))),
      h("div", {}, h("button", { class: "main" }, "Save")))),
    section("Approved content", "Aadhi answers from this text and names the source. Your first document in an area replaces its sample content.", list(knowledge, "You are using sample content.", (k) => item(k.title, nameOf(k.domain), h("button", { class: "plain danger", "aria-label": "Remove " + k.title, onclick: act(async () => { await api("DELETE", "/org/knowledge/" + k.id); s.me = await api("GET", "/me"); draw(); }) }, "Remove"))),
      h("form", { onsubmit: act(async (f) => { await api("POST", "/org/knowledge", { domain: f.domain, title: f.title, text: f.text }); s.me = await api("GET", "/me"); draw(); toast("Added"); }) },
        h("div", { class: "two" }, h("label", {}, "Title", h("input", { name: "title", required: true, maxlength: 120 })), h("label", {}, "Area", domainSelect(s.domain, "domain", all_domains))),
        h("label", {}, "Text", h("textarea", { name: "text", required: true, minlength: 20, maxlength: 50000 }), h("small", {}, "Leave a blank line between topics.")),
        h("div", {}, h("button", {}, "Add content")))),
    org && sp.role === "owner" && section("Invite someone", "They create their own account with this email, then enter the code under You.", h("form", { onsubmit: act(async (f) => {
      const r = await api("POST", "/org/invitations", { email: f.email });
      invited.replaceChildren(h("p", { class: "note" }, `Send this code to ${f.email}. It lasts 24 hours.`), h("p", { class: "code" }, r.code));
    }) }, h("label", {}, "Email", h("input", { name: "email", type: "email", required: true })), h("div", {}, h("button", {}, "Create invitation"))), invited)));
}

function modelSection(model, again) {
  const chosen = model.services.find((x) => x.id === model.chosen?.service); const owner = s.me.space.role === "owner";
  const change = async () => { s.me = await api("GET", "/me"); await again(); };
  return section("AI service", "With an AI model, Aadhi understands free speech and answers in its own words. Without one, it uses your approved content and set phrases.",
    h("p", {}, chosen ? `Connected to ${chosen.name}.` : model.built_in ? "Connected through this server." : "Not connected."),
    owner && h("form", { autocomplete: "off", onsubmit: act(async (f, form) => { await api("PUT", "/org/ai", { service: f.service, key: f.key.trim() }); form.reset(); toast("The key works. Aadhi is connected."); await change(); }) },
      h("label", {}, "Service", h("select", { name: "service" }, model.services.map((x) => h("option", { value: x.id, selected: x.id === chosen?.id }, x.name)))),
      h("label", {}, "Key", h("input", { name: "key", type: "password", required: true, minlength: 10, maxlength: 400, autocomplete: "off", spellcheck: "false" }), h("small", {}, "Paste it only here, never in a chat or email. It is stored locked on this server and is never shown again.")),
      model.services.some((x) => x.test_only) && h("p", { class: "note" }, "Google may use and read what a free key sends, so use made-up details only. Its terms don't allow clinical practice or users under 18."),
      h("div", { class: "row" }, h("button", {}, chosen ? "Replace key" : "Connect"), chosen && h("button", { type: "button", class: "plain danger", onclick: act(async () => { await api("DELETE", "/org/ai"); await change(); }) }, "Disconnect"))));
}

// Staff and managers of an organisation are told about emergencies whichever screen they are on.
const checkAlerts = watchAlerts(document.getElementById("alarms"), { api, act, on: () => s.token && s.me?.space.kind === "organisation" && (isManager() || s.desks.length > 0) });
const checkNotices = watchNotices(document.getElementById("notices"), { api, act, on: () => s.token && s.me?.profile.ready && s.me.space.kind === "organisation",
  open: async () => { hush(); s.view = "visits"; draw(); },
  changed: () => { if (s.view === "visits" && !document.activeElement?.matches("input,textarea,select")) draw(); },
  part: (now) => { if (now === s.visits) return; s.visits = now; if (!now && s.view === "visits") s.view = "talk"; if (!document.activeElement?.matches("input,textarea,select")) draw(); } });
// Access and new records change while staff are signed in.
setInterval(async () => {
  if (!s.me?.profile.ready || isManager() || s.me.space.kind !== "organisation") return;
  const desks = await api("GET", "/desks").then((r) => r.desks, () => null);
  if (!desks || !s.me || JSON.stringify(desks) === JSON.stringify(s.desks)) return;
  const gained = !desks.length !== !s.desks.length; s.desks = desks;
  if (gained && !document.activeElement?.matches("input,textarea,select")) draw();
  else if (s.view === "records" && !document.querySelector("details[open]")) draw();
}, 15000);
// The browser allows this question only after a tap, and asks once.
addEventListener("click", () => { if (s.me?.space.kind === "organisation" && window.Notification?.permission === "default") Notification.requestPermission(); });

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
s.site = await fetch("/v1/site").then((r) => r.json()).catch(() => null);
if (s.site?.test) testBanner();
if (s.token) open().catch((err) => { if (s.token) { frame(h("p", {}, err.message), h("button", { class: "main", onclick: () => location.reload() }, "Try again")); } });
else door(true);
