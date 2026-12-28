// A patient's visit on the staff screens: reception, the doctor on duty and the pharmacy.
import { h, toast } from "/kit.js";
import { section, item, date, sure, chime } from "/records.js";

const STATUS = { waiting: "Waiting for the doctor", seen: "With the doctor", sent: "With the pharmacy", ready: "Medicines ready", done: "Finished" };
const NOTICE = { patient: "New patient for you", nobody: "No doctor is on duty for this patient", prescription: "New prescription to prepare", withdrawn: "The doctor took this prescription back. Don't give these medicines", message: "New message" };
let current = null; // the visit that is open
let finished = false; // which list is showing
let unsaved = null; // saves the doctor's typing before the screen changes
export const closeVisit = () => { current = null; };

const pairs = (rows) => h("dl", { class: "pairs" }, rows.filter(([, v]) => v).map(([k, v]) => h("div", {}, h("dt", {}, k), h("dd", {}, v))));
const who = (p) => [p.name, p.age != null && `${p.age} years`, p.gender].filter(Boolean).join(", ");
const allergies = (p) => p.allergies || "Not asked";
const medicines = (list) => h("table", {}, h("thead", {}, h("tr", {}, ["Medicine", "How to take it", "For how long"].map((t) => h("th", { scope: "col" }, t)))), h("tbody", {}, list.map((m) => h("tr", {}, h("td", {}, m.name), h("td", {}, m.use), h("td", {}, m.days)))));

export async function visitsView(body, kit) {
  await unsaved?.(); unsaved = null;
  return current ? visit(body, kit) : list(body, kit);
}

async function list(body, kit) {
  const { api, act } = kit; let data;
  try { data = await api("GET", "/visits"); } catch (err) { return toast(err.message); }
  if (!kit.current() || current) return;
  const { me, doctors } = data; const again = () => visitsView(body, kit);
  const rows = data.visits.filter((v) => (v.status === "done") === finished); if (finished) rows.reverse();
  const line = (v) => [STATUS[v.status], v.status !== "done" && (v.mine ? "yours" : v.doctor || "no doctor yet"), v.reference, date(v.created_at)].filter(Boolean).join(", ");
  const duty = doctors.filter((d) => d.on_duty);
  const top = body.scrollTop;
  body.replaceChildren(h("div", {},
    h("div", { class: "row between" }, h("h1", {}, "Visits"), h("button", { onclick: act(again) }, "Refresh")),
    me.doctor && h("div", { class: "ask" }, h("div", { class: "row between" }, h("div", {}, h("h2", {}, me.doctor.on_duty ? "You are on duty" : "You are off duty"), h("p", { class: "note" }, me.doctor.on_duty ? "New patients come to you by themselves." : "New patients don't come to you.")),
      h("button", { class: me.doctor.on_duty ? "" : "main", onclick: act(async () => { await api("PUT", "/duty/me", { on: !me.doctor.on_duty }); await again(); }) }, me.doctor.on_duty ? "Go off duty" : "Go on duty"))),
    (me.reception || me.manager) && h("p", { class: "note" }, duty.length ? `On duty: ${duty.map((d) => `${d.name} (${d.waiting} waiting)`).join(", ")}.` : doctors.length ? "No doctor is on duty now. New patients wait until one is." : "No doctors yet. An owner or admin adds them under Organisation."),
    h("div", { class: "stack" }, h("div", { class: "areas flat", role: "group", "aria-label": "Which visits" }, [[false, "Now"], [true, "Finished"]].map(([v, name]) => h("button", { "aria-pressed": String(finished === v), onclick: act(() => { finished = v; return again(); }) }, name))),
      rows.length ? h("ul", { class: "list" }, rows.map((v) => item(v.name, [v.urgent && h("strong", { class: "warn" }, "Urgent: mentions a possible emergency. "), line(v)].filter(Boolean), h("button", { "aria-label": `Open ${v.name}, ${v.reference}`, onclick: act(() => { current = v.id; return again(); }) }, "Open"))))
        : h("p", { class: "empty" }, finished ? "No finished visits yet." : "Nobody is waiting. A visit starts when a patient registers at the reception device."))));
  body.scrollTop = top;
}

async function visit(body, kit) {
  const { api, act } = kit; let v, doctors;
  try { [v, { doctors }] = await Promise.all([api("GET", "/visits/" + current), api("GET", "/visits")]); }
  catch (err) { toast(err.message); current = null; return kit.current() && list(body, kit); }
  if (!kit.current() || current !== v.id) return;
  const again = () => visitsView(body, kit); const post = (path, data) => api("POST", `/visits/${v.id}/${path}`, data);
  const has = (part) => v.parts.includes(part); const open = v.status === "waiting" || v.status === "seen";
  const back = h("div", {}, h("button", { class: "plain", onclick: act(() => { closeVisit(); return again(); }) }, "Back to visits"));
  const head = h("div", { class: "stack tight" }, h("h1", {}, who(v.person)), h("p", { class: "note" }, [STATUS[v.status], v.doctor || "no doctor yet", v.reference, date(v.created_at)].join(", ")),
    "allergies" in v.person && h("p", { class: v.person.allergies ? "warn" : "" }, `Allergies: ${allergies(v.person)}`));
  const others = doctors.filter((d) => d.user_id !== v.doctor_id);
  const handOver = open && others.length > 0 && (has("doctor") || has("reception") || has("manager")) && section("Give to another doctor", null, h("form", { onsubmit: act(async (f) => {
    await unsaved?.(); await api("PUT", `/visits/${v.id}/doctor`, { user_id: f.user_id }); unsaved = null; toast("Handed over"); closeVisit(); await again();
  }) }, h("label", {}, "Doctor", h("select", { name: "user_id" }, others.map((d) => h("option", { value: d.user_id }, `${d.name}${d.on_duty ? "" : " (off duty)"}`)))), h("div", {}, h("button", {}, "Hand over"))));
  const forms = v.forms && section("What the patient said", null, ...v.forms.map((f) => h("article", { class: "ask" }, h("h3", {}, f.title), pairs(f.values.map((x) => [x.label, x.value])))));

  const talking = v.messages && (v.approved && v.medicines.length > 0 || v.messages.length > 0) && section("Doctor and pharmacy", "Both sides see these messages.", h("div", { class: "stack" },
    v.messages.map((m) => h("div", { class: "word" }, h("p", { class: "note" }, `${m.name}, ${m.side === "doctor" ? "doctor" : "pharmacy"}, ${date(m.created_at)}`), h("p", {}, m.text))),
    (has("doctor") || has("pharmacy")) && h("form", { onsubmit: act(async (f, form) => { await api("POST", `/visits/${v.id}/messages?side=${f.side || ""}`, { text: f.text }); form.reset(); toast("Sent"); await again(); }) },
      has("doctor") && has("pharmacy") && h("label", {}, "Write as", h("select", { name: "side" }, h("option", { value: "doctor" }, "Doctor"), h("option", { value: "pharmacy" }, "Pharmacy"))),
      h("label", {}, "Message", h("textarea", { name: "text", class: "short", required: true, maxlength: 500 })), h("div", {}, h("button", {}, "Send message")))));

  const approved = v.approved && section(v.medicines.length ? "Prescription" : "Doctor's advice", `Approved by ${v.approved.name} on ${date(v.approved.at)}.`, h("div", { class: "stack" }, v.medicines.length > 0 && h("div", { class: "scroll" }, medicines(v.medicines)), v.advice && h("p", { class: "lines" }, v.advice),
    h("div", { class: "row" }, h("button", { onclick: () => print(v, kit.test) }, "Print"),
      has("pharmacy") && v.status === "sent" && h("button", { class: "main", onclick: act(async () => { await post("ready"); await again(); }) }, "Medicines are ready"),
      has("pharmacy") && v.status === "ready" && h("button", { class: "main", onclick: act(async () => { await post("collected"); await again(); }) }, "Patient collected them"),
      has("doctor") && v.status === "sent" && sure("Take back to change", async () => { await post("takeback"); await again(); }, act))));

  const mine = h("div", { class: "stack wide" });
  const top = body.scrollTop;
  body.replaceChildren(h("div", {}, back, head, forms, has("doctor") && open && mine, !has("doctor") && has("manager") && open && v.notes && section("Doctor's notes so far", null, h("p", { class: "lines" }, v.notes)),
    approved, v.approved && v.notes && section("Consultation notes", "The pharmacy doesn't see these.", h("p", { class: "lines" }, v.notes)),
    !v.approved && has("pharmacy") && !has("doctor") && h("p", { class: "warn" }, "The doctor is changing this prescription. Don't give these medicines until it comes back."), talking, handOver));
  body.scrollTop = top;
  if (has("doctor") && open) write(mine, v, { ...kit, again, body });
}

// The doctor writes, checks exactly what the pharmacy will get, and approves.
function write(area, v, { api, act, again, body }) {
  const plan = { notes: v.notes, advice: v.advice, medicines: v.medicines.length ? v.medicines : [{ name: "", use: "", days: "" }] };
  let version = v.version, saved = "", line = Promise.resolve(), timer;
  const content = () => ({ notes: plan.notes, advice: plan.advice, medicines: plan.medicines.filter((m) => m.name.trim() || m.use.trim() || m.days.trim()) });
  saved = JSON.stringify(content());
  const state = h("p", { class: "note", role: "status" });
  // One save at a time, so each builds on the version before it.
  const keep = () => { clearTimeout(timer); return line = line.then(async () => {
    const now = JSON.stringify(content()); if (now === saved) return;
    try { ({ version } = await api("PUT", `/visits/${v.id}/draft`, { version, ...JSON.parse(now) })); saved = now; state.textContent = "Saved. Only you can change this until you approve it."; }
    catch (err) { state.textContent = `Not saved. ${err.message}`; }
  }); };
  unsaved = keep;
  const typed = (o, k, props, tag = "input") => h(tag, { ...props, value: o[k], oninput: (e) => { o[k] = e.target.value; state.textContent = "Saving"; clearTimeout(timer); timer = setTimeout(keep, 1200); } });
  function edit() {
    const rows = h("div", { class: "stack" });
    const draw = () => rows.replaceChildren(...plan.medicines.map((m, i) => h("div", { class: "ask" }, h("div", { class: "row between" }, h("h3", {}, `Medicine ${i + 1}`), h("button", { type: "button", class: "plain danger", "aria-label": `Remove medicine ${i + 1}`, onclick: () => { plan.medicines.splice(i, 1); draw(); keep(); } }, "Remove")),
      h("label", {}, "Name and strength", typed(m, "name", { maxlength: 120, autocomplete: "off" })), h("div", { class: "two" }, h("label", {}, "How to take it", typed(m, "use", { maxlength: 160, autocomplete: "off" })), h("label", {}, "For how long", typed(m, "days", { maxlength: 40, autocomplete: "off" }))))),
      h("div", {}, h("button", { type: "button", onclick: () => { plan.medicines.push({ name: "", use: "", days: "" }); draw(); rows.querySelectorAll("label input")[(plan.medicines.length - 1) * 3].focus(); } }, "Add a medicine")));
    draw();
    area.replaceChildren(h("form", { onsubmit: act(async () => {
      if (content().medicines.some((m) => !m.name.trim() || !m.use.trim())) throw new Error("Write the name and how to take it for every medicine.");
      if (!plan.notes.trim() && !plan.advice.trim() && !content().medicines.length) throw new Error("Write notes, advice or a medicine first.");
      await keep(); if (JSON.stringify(content()) !== saved) throw new Error(state.textContent);
      check();
    }) }, section("Your notes", "What you found. The pharmacy doesn't see this.", h("label", {}, "Notes", typed(plan, "notes", { maxlength: 5000 }, "textarea"))),
      section("Medicines", "Aadhi never suggests a medicine or a dose. Leave this empty if none are needed.", rows),
      section("Advice for the patient", "Printed on the prescription.", h("label", {}, "Advice", typed(plan, "advice", { maxlength: 2000, class: "short" }, "textarea"))),
      h("div", { class: "savebar row between" }, state, h("button", { class: "main" }, "Check before approving"))));
  }
  function check() {
    const final = content(), some = final.medicines.length > 0;
    area.replaceChildren(h("div", { class: "ask check-plan" }, h("h2", { tabindex: "-1" }, "Is this right?"), h("p", {}, who(v.person)), h("p", { class: v.person.allergies ? "warn" : "" }, `Allergies: ${allergies(v.person)}`),
      some ? h("div", { class: "scroll" }, medicines(final.medicines)) : h("p", {}, "No medicines. The pharmacy won't be told."), final.advice && h("p", { class: "lines" }, final.advice),
      h("div", { class: "row" }, h("button", { class: "main", onclick: act(async () => { await api("POST", `/visits/${v.id}/approve`, { version, ...final }); unsaved = null; toast(some ? "Sent to the pharmacy" : "Visit finished"); await again(); }) }, some ? "Approve and send to pharmacy" : "Approve and finish"), h("button", { onclick: edit }, "Change something"))));
    area.querySelector("h2").focus(); area.scrollIntoView({ block: "center" });
  }
  edit();
}

function print(v, test) {
  document.getElementById("paper")?.remove();
  document.body.append(h("article", { id: "paper" }, test && h("p", { class: "sample" }, "Sample from a test site. Not a real prescription."),
    h("header", {}, h("h1", {}, v.place), h("div", {}, h("p", {}, h("strong", {}, v.approved.name)), v.approved.department && h("p", {}, v.approved.department), h("p", {}, `Registration number ${v.approved.registration}`))),
    pairs([["Patient", who(v.person)], ["Reference", v.reference], ["Date", new Date(v.approved.at * 1000).toLocaleDateString([], { day: "numeric", month: "long", year: "numeric" })], ["Allergies", allergies(v.person)]]),
    v.medicines.length > 0 && medicines(v.medicines), v.advice && h("div", {}, h("h2", {}, "Advice"), h("p", { class: "lines" }, v.advice)),
    h("p", { class: "sign" }, "Doctor's signature")));
  window.print();
}

// ---------- owners and admins choose the doctors ----------
export function doctorsSection({ api, act, again }, people, doctors) {
  const form = (person, d) => h("form", { class: "ask", onsubmit: act(async (f) => { await api("PUT", "/org/doctors/" + (person || f.user_id), { name: f.name, registration: f.registration, department: f.department }); toast("Doctor saved"); await again(); }) },
    h("h3", {}, d ? d.name : "Add a doctor"), d ? h("p", { class: "note" }, `${people.find((p) => p.id === person)?.email || ""}. ${d.on_duty ? "On duty" : "Off duty"}.`) : h("label", {}, "Who", h("select", { name: "user_id" }, people.filter((p) => !doctors.some((x) => x.user_id === p.id)).map((p) => h("option", { value: p.id }, p.email)))),
    h("div", { class: "two" }, h("label", {}, "Name on the prescription", h("input", { name: "name", required: true, maxlength: 80, value: d?.name || "" })), h("label", {}, "Medical registration number", h("input", { name: "registration", required: true, minlength: 2, maxlength: 60, value: d?.registration || "" }))),
    h("label", {}, "Department", h("input", { name: "department", maxlength: 80, value: d?.department || "" }), h("small", {}, "Write it as it appears on your reception form. Leave it empty to receive every kind of patient.")),
    h("div", { class: "row between" }, h("button", { class: d ? "" : "main" }, d ? "Save" : "Add doctor"), d && (() => { const b = sure("Remove as doctor", async () => { await api("DELETE", "/org/doctors/" + person); await again(); }, act); b.type = "button"; return b; })()));
  return section("Doctors", "New patients go to the doctor on duty. Only a doctor listed here can approve a prescription. Check each registration number yourself. Aadhi does not check it.", h("div", { class: "stack" }, doctors.map((d) => form(d.user_id, d)), people.length > doctors.length && form()));
}

// ---------- notices ----------
// Calmer than an emergency: one soft tone, and it stays until someone opens it.
export function watchNotices(box, { api, act, on, open, part, changed }) {
  const told = new Set(); let shown = "", stamp = null;
  const check = async () => {
    if (!on()) { shown = ""; stamp = null; box.replaceChildren(); return; }
    const data = await api("GET", "/notices").catch(() => null);
    if (!data || !on()) return;
    part(data.part);
    if (stamp !== null && stamp !== data.stamp && !unsaved) changed();
    stamp = data.stamp;
    const fresh = data.notices.filter((n) => !told.has(n.id)); fresh.forEach((n) => told.add(n.id));
    if (fresh.length) {
      chime([[0, 520]]);
      if (document.hidden && window.Notification?.permission === "granted") navigator.serviceWorker?.ready.then((w) => fresh.slice(-3).forEach((n) => w.showNotification(NOTICE[n.kind], { body: n.reference, icon: "/icon-192.png", tag: n.id })));
    }
    const now = data.notices.map((n) => n.id).join(); if (now === shown) return;
    shown = now; const more = data.notices.length - 3;
    box.replaceChildren(...data.notices.slice(0, 3).map((n) => h("div", { class: "notice" }, h("p", {}, h("strong", {}, NOTICE[n.kind]), ` ${n.reference}`), h("button", { onclick: act(async () => { current = n.visit_id; await open(); await api("POST", `/notices/${n.id}/seen`).catch(() => {}); await check(); }) }, "Open"))),
      ...(more > 0 ? [h("p", { class: "notice" }, `${more} more under Visits`)] : []));
  };
  setInterval(check, 5000); return check;
}
