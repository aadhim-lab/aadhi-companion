// The screen of an Aadhi device that has a role. Inside the Aadhi app, window.AadhiDevice
// supplies the token and speech. In a plain browser it asks for a setup code instead.
import { h, icon, face, toast, setToast, testBanner } from "/kit.js";
import { word, question } from "/i18n.js";

const app = document.getElementById("app");
setToast(document.getElementById("toast"));
const bridge = window.AadhiDevice;
const VERSION = "role-page-1";
let token = null, config = null, role = null, stage = "home", stopExam = null, lang = "en-IN";

const w = (text) => word(text, lang); // Aadhi's own words
const t = (text) => role?.translations?.[lang]?.[text] ?? text; // the business's words
const sayOwn = (text, then) => say(w(text), w(text) === text ? "en-IN" : lang, then);
const sayText = (text, then) => say(t(text), t(text) === text ? config.language : lang, then);
function choose(code) { lang = code; document.documentElement.lang = code; }

async function api(method, path, body) {
  let r;
  try {
    r = await fetch("/v1" + path, { method, headers: { ...(body && { "Content-Type": "application/json" }), ...(token && { Authorization: "Bearer " + token }) }, body: body && JSON.stringify(body) });
  } catch { throw Object.assign(new Error(w("No connection. Please wait a moment and try again.")), { offline: true }); }
  const data = r.status === 204 ? null : await r.json().catch(() => ({}));
  if (r.ok) return data;
  if (r.status === 401 && token) { token = null; if (!bridge) sessionStorage.removeItem("aadhi.device"); connect("This device was disconnected."); }
  throw Object.assign(new Error(w(typeof data.detail === "string" ? data.detail : "Please check that and try again.")), { status: r.status, offline: r.status >= 500 });
}
const act = (fn) => async (e) => {
  e?.preventDefault?.();
  const b = e?.submitter || (e?.currentTarget?.tagName === "BUTTON" ? e.currentTarget : null);
  if (b) b.disabled = true;
  try { await fn(e); } catch (err) { toast(err.message); } finally { if (b) b.disabled = false; }
};

// ---------- voice ----------
let quiet = false, hearing = null, talkTimer;
const canListen = () => !!(bridge?.listen ? !bridge.micOff?.() : window.SpeechRecognition || window.webkitSpeechRecognition);
function mood(name, text = "") {
  const side = document.querySelector(".side"); if (!side) return;
  side.className = "side" + (name ? " is-" + name : ""); side.querySelector(".state").textContent = text;
}
function hush() {
  over = null; clearTimeout(talkTimer);
  bridge?.stopSpeaking ? bridge.stopSpeaking() : window.speechSynthesis?.cancel();
  hearing?.cancel(); mood();
}
// then() runs when the words are over, so that Aadhi does not listen to itself. hush() forgets it.
let over = null;
function say(text, language = lang, then = null) {
  over = then; const done = () => { const next = over; over = null; mood(); next?.(); };
  if (quiet) return done();
  if (bridge?.speak) {
    bridge.speak(text, language); mood("speaking");
    clearTimeout(talkTimer); talkTimer = setTimeout(done, Math.min(25000, 900 + text.length * (then ? 90 : 65))); window.aadhiSpoken = () => { clearTimeout(talkTimer); done(); }; return;
  }
  const synth = window.speechSynthesis; if (!synth) return done();
  synth.cancel();
  const voice = synth.getVoices().find((v) => v.lang.replace("_", "-") === language) || synth.getVoices().find((v) => v.lang.startsWith(language.slice(0, 2)));
  if (!voice) return done();
  const u = new SpeechSynthesisUtterance(text); u.lang = language; u.voice = voice;
  u.onstart = () => mood("speaking"); u.onend = done; u.onerror = () => mood(); synth.speak(u);
}
function listen() {
  hush();
  if (bridge?.micOff?.()) { toast(w("The microphone is switched off.")); return Promise.resolve(""); }
  return new Promise((resolve) => {
    let over = false;
    const end = (text) => { if (over) return; over = true; hearing = null; mood(); resolve((text || "").trim()); };
    if (bridge?.listen) {
      window.aadhiHeard = end; hearing = { cancel: () => { bridge.stopListening?.(); end(""); } }; mood("listening", w("Listening")); bridge.listen(lang); return;
    }
    const R = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!R) { toast(w("This browser can't listen. Please type.")); return end(""); }
    const r = new R(); let heard = ""; r.lang = lang;
    r.onstart = () => mood("listening", w("Listening")); r.onresult = (e) => { heard = e.results[0][0].transcript; };
    r.onend = () => end(heard); r.onerror = (e) => { if (e.error !== "aborted" && e.error !== "no-speech") toast(w("I didn't catch that. Please try again.")); };
    hearing = { cancel: () => { r.abort(); end(""); } }; r.start();
  });
}
function micButton(use) {
  const b = h("button", { type: "button", class: "mic", "aria-label": w("Speak"), onclick: async () => {
    if (hearing) { hearing.cancel(); return; }
    b.classList.add("live"); const text = await listen(); b.classList.remove("live"); if (text) use(text);
  } }, icon("mic"));
  return b;
}

// ---------- frame and idle ----------
function screen(title, ...work) {
  const voice = h("button", { onclick: () => { quiet = !quiet; hush(); voice.textContent = w(quiet ? "Voice off" : "Voice on"); } }, w(quiet ? "Voice off" : "Voice on"));
  app.replaceChildren(h("div", { class: "desk" },
    h("aside", { class: "side" }, h("div", { class: "who" }, face(), h("h1", {}, title), h("p", { class: "state", "aria-live": "polite" })),
      h("div", { class: "row" }, voice, stage !== "home" && h("button", { onclick: home }, w("Start over")), stage === "home" && bridge?.leave && h("button", { onclick: () => bridge.leave() }, w("Staff")))),
    h("main", { class: "work" }, work)));
}
let lastTouch = Date.now(), warning = null;
for (const type of ["pointerdown", "keydown", "input"]) addEventListener(type, () => { lastTouch = Date.now(); }, true);
setInterval(() => {
  if (role && stage === "home" && lang !== config.language && Date.now() - lastTouch > role.idle_seconds * 1000) return home(); // the next person starts in the usual language
  if (!role || stage === "home" || stage === "exam" || hearing) { if (stage === "exam" || hearing) lastTouch = Date.now(); warning?.remove(); warning = null; return; }
  const idle = (Date.now() - lastTouch) / 1000;
  if (idle > role.idle_seconds) { warning?.remove(); warning = null; home(); }
  else if (idle > role.idle_seconds - 15 && !warning) {
    warning = h("div", { class: "still", role: "alertdialog", "aria-label": w("Are you still there?") }, h("div", {}, h("h2", {}, w("Are you still there?")), h("p", { class: "soft" }, w("I'll clear this screen in a moment to protect your details.")), h("button", { class: "main", onclick: () => { warning.remove(); warning = null; } }, w("I'm here"))));
    document.body.append(warning); warning.querySelector("button").focus();
  } else if (idle < 1 && warning) { warning.remove(); warning = null; }
}, 1000);
setInterval(async () => {
  if (!token || !config) return;
  try {
    const r = await api("POST", "/devices/me/heartbeat", { app_version: VERSION, config_version: config.config_version });
    if (r.config_changed && stage === "home" && lang === config.language) { await load(); home(); }
  } catch { /* tried again next time */ }
}, 30000);

// ---------- start ----------
function connect(message) {
  config = role = null; stage = "connect";
  if (bridge) { app.replaceChildren(h("main", { class: "work" }, h("h1", {}, message || "Not connected"), h("p", {}, "Please ask staff to connect this device again."), bridge.leave && h("button", { onclick: () => bridge.leave() }, "Staff"))); return; }
  const code = h("input", { required: true, minlength: 20, autocomplete: "off", spellcheck: "false" });
  app.replaceChildren(h("main", { class: "work" }, h("h1", {}, "Connect this device"), message && h("p", {}, message),
    h("form", { class: "chat", onsubmit: act(() => pair(code.value.trim())) }, h("label", {}, "Setup code", code, h("span", { class: "soft" }, "Create it in the Aadhi app under Devices.")), h("div", {}, h("button", { class: "main" }, "Connect")))));
}
async function pair(code) {
  token = (await api("POST", "/devices/register", { provisioning_token: code, model: "Browser preview", app_version: VERSION })).device_token;
  sessionStorage.setItem("aadhi.device", token); await begin();
}
async function load() {
  config = await api("GET", "/devices/me/config"); role = config.role;
  document.documentElement.dataset.accent = role?.accent || "indigo"; choose(config.language);
}
async function begin() {
  try {
    await load();
    if (!role) return connect("This device has no role yet. Choose one in the Aadhi app under Devices.");
    const { attempt } = await api("GET", "/attempts/current");
    attempt ? exam(attempt) : home();
  } catch (err) {
    if (!token) return;
    app.replaceChildren(h("main", { class: "work" }, h("h1", {}, "Connecting to Aadhi"), h("p", { class: "soft" }, err.message))); setTimeout(begin, 5000);
  }
}
function home() { choose(config.language); menu(); }
function menu() {
  hush(); stopExam?.(); stopExam = null; stage = "home";
  const names = Object.entries(role.languages || {});
  screen(t(role.greeting), names.length > 1 && h("div", { class: "tongues", role: "group", "aria-label": "Language" }, names.map(([code, name]) => h("button", { lang: code, "aria-pressed": String(code === lang), onclick: () => { choose(code); menu(); sayText(role.greeting); } }, name))),
    h("div", { class: "tasks" }, role.tasks.map((x) => h("button", { onclick: act(() => { lastTouch = Date.now(); return { form, ask, exam: enter, practice: enter }[x.kind](x); }) }, h("strong", {}, t(x.title)), x.note && h("span", {}, t(x.note))))));
}

// ---------- forms ----------
// With an AI model, one free answer can fill in several questions. words is what they already said in a conversation.
function form(task, words = "") {
  stage = "form"; let talking = false; const values = {}; let alert = null, reviewing = false, filled = false;
  const after = (i) => { let n = i + 1; while (filled && n < task.fields.length && (values[task.fields[n].key] || !task.fields[n].required)) n++; return n; };
  const onward = (i) => { const n = after(i); reviewing || n >= task.fields.length ? check() : ask(n); };
  const fill = async (text) => {
    mood("thinking", w("Thinking"));
    try {
      const r = await api("POST", `/forms/${task.id}/fill`, { text, consent: true, language: lang });
      if (stage !== "form") return;
      if (r.alert) { alert = r.alert; say(alert, r.alert_language); }
      if (Object.keys(r.values).length) { Object.assign(values, r.values); filled = true; } else if (!r.alert) toast(w("I didn't get that. Let's go one question at a time."));
    } finally { mood(); }
    onward(-1);
  };
  const begin = () => {
    if (!config.assistant || task.fields.length < 3) return ask(0);
    if (words) return fill(words).catch((err) => { toast(err.message); ask(0); });
    const box = h("textarea", { maxlength: 2000, "aria-label": w("Tell me in your own words") });
    screen(t(task.title), h("h1", {}, w("Tell me in your own words")), h("p", { class: "soft" }, w("Say everything together. I'll fill in the form, and you can check it.")),
      h("form", { class: "chat", onsubmit: act(() => (box.value.trim() ? fill(box.value.trim()) : ask(0))) }, h("div", { class: "answer" }, box, micButton((heard) => { box.value = `${box.value} ${heard}`.trim(); })),
        h("div", { class: "row" }, h("button", { class: "main" }, w("Continue")), h("button", { type: "button", onclick: () => ask(0) }, w("Answer one by one")))));
    sayOwn("Tell me in your own words");
  };
  const alertBox = () => alert && h("p", { class: "alert", role: "alert" }, alert);
  const ask = (i) => {
    const f = task.fields[i]; const problem = h("p", { class: "problem", role: "alert" });
    const next = async (value, spoken = false) => {
      const r = await api("POST", `/forms/${task.id}/check`, { key: f.key, value, language: lang, spoken });
      if (stage !== "form") return;
      if (r.alert) { alert = r.alert; talking = false; say(alert, r.alert_language); }
      if (r.problem) { problem.textContent = w(r.problem); if (!r.alert) sayOwn(r.problem, spoken && talking ? () => hear() : null); return; }
      values[f.key] = r.value; onward(i);
    };
    let input;
    if (f.type === "choice") input = h("div", { class: "choices" }, f.choices.map((c) => h("button", { type: "button", "aria-pressed": String(values[f.key] === c), onclick: act(() => next(c)) }, t(c))));
    else {
      const box = f.type === "longtext" ? h("textarea", { maxlength: 1000 }) : h("input", { type: { date: "date", phone: "tel", number: "text" }[f.type] || "text", inputmode: { phone: "numeric", number: "decimal" }[f.type], maxlength: f.type === "date" ? null : 200, autocomplete: "off" });
      box.value = values[f.key] || ""; box.setAttribute("aria-label", t(f.label));
      input = h("form", { class: "chat", onsubmit: act(() => next(box.value)) }, h("div", { class: "answer" }, box, f.type !== "date" && micButton((heard) => { box.value = heard; })),
        h("div", { class: "row" }, h("button", { class: "main" }, w(reviewing ? "Update" : "Next")), !f.required && h("button", { type: "button", onclick: act(() => next("")) }, w("Skip"))));
      setTimeout(() => box.focus(), 0);
    }
    screen(t(task.title), alertBox(), h("progress", { class: "steps", max: task.fields.length, value: i + 1, "aria-label": `${i + 1} / ${task.fields.length}` }), h("h1", {}, t(f.label)), problem, input,
      (i > 0 || reviewing) && h("div", {}, h("button", { class: "plain", onclick: () => reviewing ? check() : ask(i - 1) }, w("Back"))));
    // In a conversation Aadhi asks, listens, and goes on by itself. After two silences or misses the screen takes over.
    const asking = (then) => { const natural = question(f.label, lang); natural ? say(natural, lang, then) : sayText(f.label, then); };
    let misses = 0; const here = document.querySelector(".work");
    const hear = async () => {
      if (!talking || !here.isConnected || ++misses > 3) { if (misses > 3) talking = false; return; }
      const said = await listen(); if (!here.isConnected || !talking) return;
      if (!said) return misses < 3 ? asking(hear) : undefined;
      const box = here.querySelector("input,textarea"); if (box && box.type !== "date") box.value = said;
      const skip = !f.required && [w("Skip"), "skip"].some((x) => x.toLowerCase() === said.toLowerCase().replace(/[.।]$/, ""));
      try { await next(skip ? "" : said, true); } catch (err) { toast(err.message); }
    };
    if (talking) here.append(h("p", { class: "soft" }, w("Just say your answer. You can also use the screen.")));
    asking(talking ? hear : null);
  };
  // Answers are shown, never read aloud, because others may be nearby.
  const check = () => {
    reviewing = true; hush();
    screen(w("Is this right?"), alertBox(), h("dl", { class: "review" }, task.fields.map((f) => h("div", {}, h("dt", {}, t(f.label)), h("dd", {}, f.type === "date" && values[f.key] ? new Date(values[f.key] + "T00:00").toLocaleDateString(lang, { day: "numeric", month: "long", year: "numeric" }) : f.type === "choice" && values[f.key] ? t(values[f.key]) : values[f.key] || w("Not given"))))),
      h("div", { class: "row" }, h("button", { class: "main", onclick: act(send) }, w("Yes, submit")), h("button", { onclick: change }, w("Change something"))));
    sayOwn("Please check your details on the screen.");
  };
  const change = () => screen(w("What should we change?"), h("div", { class: "choices" }, task.fields.map((f, i) => h("button", { onclick: () => ask(i) }, t(f.label)))), h("div", {}, h("button", { class: "plain", onclick: check }, w("Back"))));
  let draft = null, draftOf = "";
  const send = async () => {
    const now = JSON.stringify(values);
    if (draftOf !== now) { draft = await api("POST", `/forms/${task.id}/preview`, { values, consent: true, language: lang }); draftOf = now; }
    let done;
    try { done = await api("POST", `/entries/${draft.entry_id}/confirm`, { approval_token: draft.approval_token }); }
    catch (err) { if (err.status === 409) draftOf = ""; throw err; }
    stage = "done";
    screen(w("Thank you"), alertBox(), h("p", {}, w("Your reference number")), h("p", { class: "code" }, done.reference), done.doctor && h("p", {}, `${w("Your doctor")}: ${done.doctor}`), done.message && h("p", {}, done.message), h("div", {}, h("button", { class: "main", onclick: home }, w("Finish"))));
    done.message ? say(done.message) : sayOwn("Thank you");
  };
  if (!task.consent) return begin();
  screen(t(task.title), h("h1", {}, w("Before we start")), h("p", {}, t(task.consent)), canListen() && h("p", { class: "soft" }, w("If you talk, people nearby may hear you.")),
    h("div", { class: "row" }, canListen() && h("button", { class: "main", onclick: act(() => { talking = true; return ask(0); }) }, w("I agree, let's talk")), h("button", { class: canListen() ? "" : "main", onclick: act(begin) }, w(canListen() ? "I agree, I'll type" : "I agree")), h("button", { class: "plain", onclick: menu }, w("No, go back"))));
  sayText(task.consent);
}

// ---------- questions ----------
function ask(task) {
  stage = "ask"; let session = null, busy = false;
  const log = h("div", { class: "chat", "aria-live": "polite" }); const box = h("input", { "aria-label": w("Your question"), maxlength: 2000, autocomplete: "off", placeholder: w("Type or tap the microphone") });
  const send = async (text, spoken = false) => {
    if (busy || !text.trim()) return; busy = true; box.value = ""; hush(); mood("thinking", w("Thinking"));
    log.append(h("p", { class: "mine" }, text)); log.scrollTop = log.scrollHeight; const key = crypto.randomUUID?.() || String(Math.random()).slice(2) + Date.now();
    try {
      session ||= (await api("POST", "/sessions", { language: lang })).session_id;
      const r = await api("POST", `/sessions/${session}/turns`, { text, input: "touch", language: lang, idempotency_key: key });
      log.append(h("div", { class: "hers" }, r.reply_text, r.sources.length > 0 && h("small", {}, w("From") + ": " + r.sources.map((x) => x.title).join(", ")))); mood();
      const next = r.proposal?.type === "form" && role.tasks.find((x) => x.id === r.proposal.task_id);
      if (next) log.append(h("div", {}, h("button", { class: "main", onclick: () => { hush(); form(next, config.assistant ? text : ""); } }, t(next.title)))); if (stage === "ask") say(r.reply_text, r.language, spoken && !next ? () => mic.click() : null);
    } catch (err) { mood(); log.append(h("div", { class: "hers" }, err.message)); if (stage === "ask") box.value = text; }
    busy = false; log.scrollTop = log.scrollHeight; lastTouch = Date.now();
  };
  const mic = micButton((text) => send(text, true)); // after a spoken answer Aadhi listens for the next question
  screen(t(task.title), log, h("form", { class: "answer", onsubmit: (e) => { e.preventDefault(); send(box.value); } }, box, mic, h("button", { class: "main" }, w("Ask"))));
  document.querySelector(".work").classList.add("talking"); log.before(h("p", { class: "soft" }, task.note ? t(task.note) : w("Ask me anything about this place.")));
}

// ---------- exams and practice ----------
function enter(task) {
  if (task.kind === "practice") {
    stage = "form";
    const go = (subject) => act(async () => practice(await api("POST", `/exams/${task.id}/start`, subject ? { subject } : {})));
    return screen(task.title, h("h1", {}, "Which subject?"), h("div", { class: "choices" }, task.subjects.map((x) => h("button", { onclick: go(x) }, x)), task.subjects.length > 1 && h("button", { onclick: go() }, "All subjects")));
  }
  stage = "form"; const name = h("input", { required: true, maxlength: 80, autocomplete: "off" }), roll = h("input", { required: true, maxlength: 40, autocomplete: "off" });
  screen(task.title, h("h1", {}, `Up to ${task.question_count} questions in ${task.minutes} minutes`), h("p", {}, `${task.correct_marks} marks for a correct answer, ${task.wrong_marks ? `${task.wrong_marks} for a wrong one` : "none lost for a wrong one"}. The time keeps running if you leave, and I can't answer questions until you finish.`),
    h("form", { class: "chat", onsubmit: act(async () => exam(await api("POST", `/exams/${task.id}/start`, { name: name.value, roll_number: roll.value }))) }, h("label", {}, "Your name", name), h("label", {}, "Roll number", roll), h("div", {}, h("button", { class: "main" }, "Start the test"))));
}
const letter = (i) => String.fromCharCode(65 + i);
function exam(paper) {
  hush(); stage = "exam"; lastTouch = Date.now();
  const answers = { ...paper.answers }, changed = {}; let at = 0, over = false, saving = false, sending = false; const ends = performance.now() + paper.seconds_left * 1000;
  const clock = h("span", { class: "clock", role: "timer" }), status = h("span", { class: "soft", role: "status" }, "Answers saved"), body = h("div", { class: "paper" });
  const sync = async () => {
    if (saving || sending || over || !Object.keys(changed).length) return;
    saving = true; const batch = { ...changed };
    try {
      const r = await api("PUT", `/attempts/${paper.attempt_id}/answers`, { answers: batch });
      for (const k in batch) if (changed[k] === batch[k]) delete changed[k];
      status.textContent = Object.keys(changed).length ? "Saving" : "Answers saved"; if (r.submitted) submit();
    } catch (err) { status.textContent = err.offline ? "No connection. Your answers are kept here and will be sent." : err.message; }
    saving = false;
  };
  const submit = async () => {
    if (over || sending) return; sending = true;
    try { const done = await api("POST", `/attempts/${paper.attempt_id}/submit`, { answers: changed }); over = true; stop(); result(done); }
    catch (err) { sending = false; status.textContent = err.message; body.replaceChildren(h("div", { class: "question" }, h("h1", {}, "Sending your answers"), h("p", {}, "Please keep this screen open. I'll keep trying."), h("button", { onclick: act(submit) }, "Try now"))); foot.replaceChildren(); finishing = true; }
  };
  let finishing = false;
  const timer = setInterval(() => {
    const left = Math.max(0, Math.round((ends - performance.now()) / 1000)); clock.textContent = `${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`; clock.classList.toggle("short", left <= 60);
    if (left === 0 && !finishing) { finishing = true; submit(); }
  }, 250);
  const retry = setInterval(() => (finishing ? submit() : sync()), 5000);
  const stop = () => { clearInterval(timer); clearInterval(retry); }; stopExam = stop;
  const foot = h("footer");
  const show = (i) => {
    at = i; const q = paper.questions[i];
    body.className = "paper";
    body.replaceChildren(h("section", { class: "question" }, h("p", { class: "soft" }, `${q.subject}, question ${i + 1} of ${paper.questions.length}`), h("p", { class: "ask" }, q.text),
      h("div", { class: "options" }, q.options.map((o, n) => h("button", { "aria-pressed": String(answers[q.id] === n), onclick: () => { answers[q.id] = n; changed[q.id] = n; status.textContent = "Saving"; show(i); sync(); } }, h("b", {}, letter(n)), h("span", {}, o)))),
      answers[q.id] != null && h("div", {}, h("button", { class: "plain", onclick: () => { delete answers[q.id]; changed[q.id] = null; show(i); sync(); } }, "Clear answer"))),
      h("nav", { class: "map", "aria-label": "Questions" }, paper.questions.map((x, n) => h("button", { class: answers[x.id] != null ? "done" : "", "aria-current": n === i && "true", "aria-label": `Question ${n + 1}, ${answers[x.id] != null ? "answered" : "not answered"}`, onclick: () => show(n) }, String(n + 1)))));
    foot.replaceChildren(h("button", { disabled: i === 0, onclick: () => show(i - 1) }, "Previous"), i + 1 < paper.questions.length && h("button", { class: "main", onclick: () => show(i + 1) }, "Next"), h("button", { class: i + 1 === paper.questions.length ? "main" : "", onclick: confirmEnd }, "Finish test"));
  };
  const confirmEnd = () => {
    const missing = paper.questions.filter((q) => answers[q.id] == null).length;
    body.className = "paper solo"; body.replaceChildren(h("section", { class: "question" }, h("h1", {}, "Finish the test?"), h("p", {}, missing ? `${missing} question${missing > 1 ? "s are" : " is"} not answered.` : "You answered every question."), h("p", { class: "soft" }, "You can't change your answers after this.")));
    foot.replaceChildren(h("button", { onclick: () => show(at) }, "Keep working"), h("button", { class: "main", onclick: act(submit) }, "Finish and see marks"));
  };
  app.replaceChildren(h("div", { class: "exam" }, h("header", {}, h("div", {}, h("h2", {}, paper.title), h("p", { class: "soft" }, paper.candidate)), status, clock), body, foot)); show(0);
}
function result(done) {
  stopExam = null; stage = "result"; lastTouch = Date.now(); const r = done.result;
  app.replaceChildren(h("div", { class: "exam" }, h("header", {}, h("div", {}, h("h2", {}, done.title), h("p", { class: "soft" }, done.candidate)), h("button", { class: "main", onclick: home }, "Finish")),
    h("div", { class: "paper solo" }, h("section", { class: "question" }, h("p", { class: "score" }, `${r.score} / ${r.max}`),
      h("table", { class: "marks" }, h("thead", {}, h("tr", {}, ["Subject", "Correct", "Wrong", "Skipped", "Marks"].map((x) => h("th", { scope: "col" }, x)))), h("tbody", {}, Object.entries(r.subjects).map(([name, x]) => h("tr", {}, [name, x.correct, x.wrong, x.skipped, x.score].map((v) => h("td", {}, String(v))))))),
      h("h2", {}, "Your answers"), h("div", {}, done.questions.map((q, i) => h("div", { class: "explain" }, h("p", {}, `${i + 1}. ${q.text}`), h("p", { class: "soft" }, done.answers[q.id] == null ? "Not answered" : `You chose ${q.options[done.answers[q.id]]}${done.answers[q.id] === q.answer ? ", correct" : ""}`), done.answers[q.id] !== q.answer && h("p", {}, `Correct answer: ${q.options[q.answer]}`), q.explanation && h("p", { class: "soft" }, q.explanation)))))), h("footer")));
}
function practice(paper) {
  stage = "practice"; let right = 0; const foot = h("footer"), body = h("div", { class: "paper solo" });
  const show = (i) => {
    const q = paper.questions[i]; const why = h("div", { role: "status" }); let answered = false;
    const options = q.options.map((o, n) => h("button", { onclick: act(async () => {
      if (answered) return; const r = await api("POST", `/attempts/${paper.attempt_id}/check`, { question_id: q.id, choice: n }); if (answered) return; answered = true; if (r.correct) right++;
      options[r.answer].classList.add("right"); if (!r.correct) options[n].classList.add("wrong");
      why.replaceChildren(h("h2", {}, r.correct ? "Correct" : `The answer is ${q.options[r.answer]}`), r.explanation && h("p", {}, r.explanation)); say(`${r.correct ? "Correct." : "Not quite."} ${r.explanation}`, "en-IN");
      foot.replaceChildren(h("button", { class: "main", onclick: () => { hush(); i + 1 < paper.questions.length ? show(i + 1) : end(); } }, i + 1 < paper.questions.length ? "Next question" : "See how you did"));
    }) }, h("b", {}, letter(n)), h("span", {}, o)));
    foot.replaceChildren(); body.replaceChildren(h("section", { class: "question" }, h("p", { class: "soft" }, `${q.subject}, question ${i + 1} of ${paper.questions.length}`), h("p", { class: "ask" }, q.text), h("div", { class: "options" }, options), why)); body.scrollTop = 0;
  };
  const end = () => { body.replaceChildren(h("section", { class: "question" }, h("p", { class: "score" }, `${right} / ${paper.questions.length}`), h("p", {}, "correct answers"))); foot.replaceChildren(h("button", { class: "main", onclick: home }, "Finish")); };
  app.replaceChildren(h("div", { class: "exam" }, h("header", {}, h("h2", {}, paper.title), h("button", { onclick: home }, "Stop")), body, foot)); show(0);
}

fetch("/v1/site").then((r) => r.json()).then((x) => { if (x.test) testBanner(); }).catch(() => {});
const setup = bridge ? null : localStorage.getItem("aadhi.setup"); if (setup) localStorage.removeItem("aadhi.setup");
token = bridge ? bridge.token() : sessionStorage.getItem("aadhi.device");
if (!bridge && setup) { token = null; pair(setup).catch((err) => connect(err.message)); }
else if (token) begin(); else connect();
