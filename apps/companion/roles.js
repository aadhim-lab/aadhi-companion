// Setup screens: a business defines what its Aadhi device does, without code.
import { h, toast } from "/kit.js";

const LANGUAGES = { "en-IN": "English", "hi-IN": "हिन्दी", "ta-IN": "தமிழ்", "te-IN": "తెలుగు", "kn-IN": "ಕನ್ನಡ", "ml-IN": "മലയാളം", "mr-IN": "मराठी", "bn-IN": "বাংলা", "gu-IN": "ગુજરાતી", "pa-IN": "ਪੰਜਾਬੀ" };
const TYPES = { text: "Short answer", longtext: "Long answer", choice: "Choose from a list", phone: "Mobile number", number: "Number", date: "Date", reference: "Reference number from another device" };
const KINDS = { form: "Collect details", ask: "Answer questions", practice: "Practice questions", exam: "Timed exam" };
const ACCENTS = { indigo: "Indigo", ocean: "Ocean", forest: "Forest", rose: "Rose", slate: "Slate" };
const uid = (p) => p + Math.random().toString(36).slice(2, 9);
const fresh = {
  form: () => ({ kind: "form", title: "New form", note: "", consent: "I agree that my details may be used to handle this request.", done_message: "Thank you. Our team will help you.", fields: [{ key: uid("q"), label: "Your name", type: "text", required: true, past: false, choices: [] }] }),
  ask: () => ({ kind: "ask", title: "Ask a question", note: "" }),
  practice: () => ({ kind: "practice", title: "Practise questions", note: "", subjects: ["General"], question_count: 10 }),
  exam: () => ({ kind: "exam", title: "Take a test", note: "", subjects: ["General"], question_count: 10, minutes: 10, correct_marks: 1, wrong_marks: 0 }),
};
const field = (label, input, hint) => h("label", {}, label, input, hint && h("small", {}, hint));
const bind = (obj, key, props = {}, tag = "input") => h(tag, { value: String(obj[key] ?? ""), ...props, oninput: (e) => { obj[key] = props.type === "number" ? Number(e.target.value) : e.target.value; } });
const pick = (obj, key, options, after) => h("select", { onchange: (e) => { obj[key] = e.target.value; after?.(); } }, Object.entries(options).map(([v, name]) => h("option", { value: v, selected: v === obj[key] }, name)));
const tick = (obj, key, label) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: !!obj[key], onchange: (e) => { obj[key] = e.target.checked; } }), label);
const section = (title, note, ...kids) => h("section", {}, h("div", { class: "stack tight" }, h("h2", {}, title), note && h("p", { class: "note" }, note)), ...kids);
const item = (main, sub, ...buttons) => h("li", {}, h("div", {}, h("p", {}, main), sub && h("p", { class: "note" }, sub)), h("div", { class: "row" }, buttons));
const date = (t) => new Date(t * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const sure = (label, run, act) => h("button", { class: "plain danger", onclick: act(async (_, b) => { if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Tap again to confirm"; return; } await run(); }) }, label);

// ---------- spreadsheet files ----------
export function readCsv(text) {
  const rows = []; let row = [], cell = "", quoted = false; text = text.replace(/^\uFEFF/, "");
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) { if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else quoted = false; } else cell += c; }
    else if (c === '"') quoted = true;
    else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\n") { row.push(cell); rows.push(row); row = []; cell = ""; }
    else if (c !== "\r") cell += c;
  }
  row.push(cell); rows.push(row);
  return rows.map((r) => r.map((x) => x.trim())).filter((r) => r.some(Boolean));
}
export function toQuestions(text) {
  const [head, ...rows] = readCsv(text); const names = (head || []).map((x) => x.toLowerCase()); const col = (n) => names.indexOf(n);
  for (const n of ["subject", "question", "a", "b", "answer"]) if (col(n) < 0) throw new Error(`The first row needs a column called "${n}".`);
  if (!rows.length) throw new Error("There are no questions in this file.");
  return rows.map((r, i) => {
    const get = (n) => (col(n) < 0 ? "" : r[col(n)] || ""); const all = ["a", "b", "c", "d", "e", "f"].map(get); const count = all.findLastIndex(Boolean) + 1; const options = all.slice(0, count);
    const answer = "abcdef".indexOf(get("answer").toLowerCase()); const bad = (why) => { throw new Error(`Row ${i + 2}: ${why}`); };
    if (!get("subject") || !get("question")) bad("subject or question is missing."); if (count < 2 || options.includes("")) bad("fill at least options A and B, without gaps.");
    if (get("answer").length !== 1 || answer < 0 || answer >= count) bad("the answer must be the letter of one option.");
    return { subject: get("subject"), text: get("question"), options, answer, explanation: get("explanation") };
  });
}
// A leading =, +, - or @ would run as a formula when the file is opened in a spreadsheet.
const cellOf = (v) => { const s = typeof v === "number" ? String(v) : String(v ?? "").replace(/^([=+\-@\t\r])/, "'$1"); return /[",\n\r]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s; };
function save(name, rows) {
  const url = URL.createObjectURL(new Blob(["\uFEFF" + rows.map((r) => r.map(cellOf).join(",")).join("\r\n")], { type: "text/csv" }));
  h("a", { href: url, download: name }).click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ---------- list of roles ----------
export async function rolesView(body, kit) {
  const { api, act } = kit; let data;
  try { data = await api("GET", "/roles"); } catch (err) { return toast(err.message); }
  if (!kit.current()) return;
  body.replaceChildren(h("div", {},
    h("div", { class: "stack tight" }, h("h1", {}, "What should your device do?"), h("p", { class: "note" }, "Give each Aadhi device one job. It does only that job, and you can change it at any time.")),
    data.roles.length > 0 && section("Your roles", null, h("ul", { class: "list" }, data.roles.map((r) => item(r.name, `${r.tasks.join(", ")}. ${r.devices} device${r.devices === 1 ? "" : "s"}`, h("button", { onclick: act(() => edit(body, kit, r.id)) }, "Open"))))),
    section(data.roles.length ? "Add another role" : "Choose a starting point", "Each one comes with sample content. Change anything you like.", h("div", { class: "starts" }, data.templates.map((t) => h("button", { onclick: act(async () => { const { id } = await api("POST", "/roles", { template: t.id }); await edit(body, kit, id); }) }, h("strong", {}, t.label), h("span", {}, t.summary)))))));
  body.scrollTop = 0;
}

// ---------- one role ----------
async function edit(body, kit, id, tab = "setup") {
  const { api, act } = kit; const data = await api("GET", "/roles/" + id);
  if (!kit.current()) return;
  const { id: _, version, ...role } = data.role; const saved = JSON.stringify(role); const back = () => rolesView(body, kit); const again = (t = tab) => edit(body, kit, id, t);
  const tabs = [["setup", "Setup"], ["content", "Content"], ["devices", "Devices"], ["records", "Records"]]; const area = h("div", { class: "stack wide" });
  const dirty = () => JSON.stringify(role) !== saved;
  const go = (t) => { if (dirty()) return toast("Save your changes first."); return again(t); };
  body.replaceChildren(h("div", {}, h("div", { class: "stack tight" }, h("div", {}, h("button", { class: "plain", onclick: act(() => { if (dirty() && !area.dataset.warned) { area.dataset.warned = "1"; return toast("You have unsaved changes. Tap again to leave without saving."); } return back(); }) }, "All roles")), h("h1", {}, role.name)),
    h("div", { class: "areas flat", role: "group", "aria-label": "Role" }, tabs.map(([t, name]) => h("button", { "aria-pressed": String(t === tab), onclick: act(() => go(t)) }, name))), area));
  body.scrollTop = 0;
  await { setup, content, devices, records }[tab]();

  function setup() {
    const tasks = h("div", { class: "stack" });
    const draw = () => tasks.replaceChildren(...role.tasks.map(taskCard));
    const move = (list, i, by) => { const [x] = list.splice(i, 1); list.splice(i + by, 0, x); draw(); };
    const order = (list, i, name) => [i > 0 && h("button", { type: "button", class: "plain", "aria-label": `Move ${name} up`, onclick: () => move(list, i, -1) }, "Up"), i + 1 < list.length && h("button", { type: "button", class: "plain", "aria-label": `Move ${name} down`, onclick: () => move(list, i, 1) }, "Down"), list.length > 1 && h("button", { type: "button", class: "plain danger", "aria-label": `Remove ${name}`, onclick: () => { list.splice(i, 1); draw(); } }, "Remove")];
    const lines = (obj, key, props) => h("textarea", { class: "short", value: obj[key].join("\n"), ...props, oninput: (e) => { obj[key] = e.target.value.split("\n").map((x) => x.trim()).filter(Boolean); } });
    const num = (obj, key, min, max, step = 1) => bind(obj, key, { type: "number", min, max, step, required: true });
    function taskCard(t, i) {
      const more = {
        ask: () => [h("p", { class: "note" }, "Answers come from the text under Content.")],
        form: () => [field("Permission text", bind(t, "consent", { class: "short", maxlength: 600 }, "textarea"), "People must agree before they start. Leave empty if you collect no personal details."),
          h("div", { class: "stack" }, h("h3", {}, "Questions"), t.fields.map((f, n) => h("div", { class: "field" }, h("div", { class: "two" }, field(`Question ${n + 1}`, bind(f, "label", { required: true, maxlength: 120 })), field("Answer type", pick(f, "type", TYPES, draw))),
            f.type === "choice" && field("Choices, one on each line", lines(f, "choices", { required: true })), h("div", { class: "row between" }, h("div", { class: "row" }, tick(f, "required", "Must be answered"), f.type === "date" && tick(f, "past", "Past dates only")), h("div", { class: "row" }, order(t.fields, n, `question ${n + 1}`))))),
            h("div", {}, h("button", { type: "button", onclick: () => { t.fields.push({ key: uid("q"), label: "", type: "text", required: true, past: false, choices: [] }); draw(); } }, "Add a question"))),
          field("Message at the end", bind(t, "done_message", { maxlength: 300 }))],
        practice: () => [h("div", { class: "two" }, field("Subjects, one on each line", lines(t, "subjects", { required: true })), field("Questions each time", num(t, "question_count", 1, 200))), h("p", { class: "note" }, "Questions come from the question bank under Content.")],
        exam: () => [h("div", { class: "two" }, field("Subjects, one on each line", lines(t, "subjects", { required: true })), h("div", { class: "stack" }, field("Number of questions", num(t, "question_count", 1, 200)), field("Minutes", num(t, "minutes", 1, 360)))),
          h("div", { class: "two" }, field("Marks for a correct answer", num(t, "correct_marks", 0.25, 100, 0.25)), field("Marks for a wrong answer", num(t, "wrong_marks", -100, 0, 0.25), "Use 0 for no negative marking.")), h("p", { class: "note" }, "Questions are shared evenly between subjects. Aadhi can't answer questions while a test is running.")],
      }[t.kind]();
      return h("div", { class: "ask" }, h("div", { class: "row between" }, h("h3", {}, KINDS[t.kind]), h("div", { class: "row" }, order(role.tasks, i, t.title))),
        h("div", { class: "two" }, field("Button text", bind(t, "title", { required: true, maxlength: 120 })), field("Small text below it", bind(t, "note", { maxlength: 160 }))), more);
    }
    draw();
    area.append(h("form", { onsubmit: act(async () => { await api("PUT", "/roles/" + id, role); toast("Saved. Connected devices update within a minute."); await again(); }) },
      section("Look and voice", null, h("div", { class: "two" }, field("Role name", bind(role, "name", { required: true, maxlength: 60 })), field("Language", pick(role, "language", LANGUAGES), "Write your own text in this language. Fixed buttons are in English for now.")),
        field("Greeting", bind(role, "greeting", { required: true, maxlength: 160 })),
        h("fieldset", { class: "checks" }, h("legend", {}, "Colour"), Object.entries(ACCENTS).map(([v, name]) => h("label", { class: "check" }, h("input", { type: "radio", name: "accent", value: v, checked: v === role.accent, onchange: () => { role.accent = v; } }), h("span", { class: "dot " + v }), name)))),
      section("What it does", "These become the buttons on the device, in this order.", tasks, h("div", { class: "row" }, Object.keys(KINDS).map((k) => h("button", { type: "button", onclick: () => { if (role.tasks.length >= 8) return toast("A device can have up to 8 tasks."); role.tasks.push({ id: uid("t"), ...fresh[k]() }); draw(); } }, "Add: " + KINDS[k].toLowerCase())))),
      section("Rules", null, field("How should it behave?", bind(role, "guidance", { maxlength: 2000 }, "textarea"), "What it should help with, and what it must refuse. Used once an AI model is connected."),
        h("div", { class: "two" }, field("Clear the screen after (seconds without touch)", num(role, "idle_seconds", 20, 900)), field("Delete records after (days)", num(role, "retention_days", 1, 3650)))),
      h("div", { class: "savebar" }, h("button", { class: "main" }, "Save role"))),
      section("Remove", null, h("div", {}, sure("Delete this role", async () => { await api("DELETE", "/roles/" + id); toast("Deleted"); await back(); }, act))));
  }

  function content() {
    const counts = Object.entries(data.questions); const total = counts.reduce((n, [, c]) => n + c, 0); const file = h("input", { type: "file", accept: ".csv,text/csv", required: true });
    const uses = role.tasks.some((t) => t.kind === "exam" || t.kind === "practice"); const missing = [...new Set(role.tasks.flatMap((t) => t.subjects || []))].filter((x) => !data.questions[x]);
    area.append(section("What it can answer from", "The device names the text it used. If something isn't here, it says so.", data.content.length ? h("ul", { class: "list" }, data.content.map((k) => item(k.title, null, sure("Remove", async () => { await api("DELETE", "/org/knowledge/" + k.id); await again(); }, act)))) : h("p", { class: "empty" }, "Nothing yet."),
      h("form", { onsubmit: act(async (f) => { await api("POST", `/roles/${id}/content`, f); toast("Added"); await again(); }) }, field("Title", h("input", { name: "title", required: true, maxlength: 120 })), field("Text", h("textarea", { name: "text", required: true, minlength: 20, maxlength: 50000 }), "Leave a blank line between topics."), h("div", {}, h("button", {}, "Add text")))),
    (uses || total > 0) && section("Question bank", total ? `${total} questions: ${counts.map(([k, n]) => `${k} ${n}`).join(", ")}.` : "No questions yet.", missing.length > 0 && h("p", { class: "warn" }, `No questions for: ${missing.join(", ")}. Subject names must match exactly.`),
      h("form", { onsubmit: act(async () => { const q = toQuestions(await file.files[0].text()); await api("PUT", `/roles/${id}/questions`, { questions: q }); toast(q.length === 1 ? "1 question saved" : `${q.length} questions saved`); await again(); }) }, field("Upload your questions (CSV)", file, "This replaces the questions above. Excel and Google Sheets can save as CSV."),
        h("div", { class: "row" }, h("button", {}, "Upload"), h("button", { type: "button", class: "plain", onclick: () => save("aadhi-questions.csv", [["subject", "question", "a", "b", "c", "d", "answer", "explanation"], ["Physics", "Which is the SI unit of force?", "Joule", "Newton", "Watt", "Pascal", "B", "Force = mass × acceleration, measured in newtons."]]) }, "Download an example file")))));
  }

  function devices() {
    const code = h("div", {}); const pairing = () => api("POST", "/devices/pairings", { role_id: id });
    area.append(section("Try it here", "Opens the device screen in a new tab. Records you make there are real, so use made-up details.", h("div", {}, h("button", { class: "main", onclick: act(async () => { const win = window.open("", "_blank"); const p = await pairing(); localStorage.setItem("aadhi.setup", p.provisioning_token); if (win) win.location = "/device.html"; else location.href = "/device.html"; }) }, "Open device screen"))),
      section("Connect an Aadhi device", "Enter the code on the device. It works once, for 15 minutes.", h("div", {}, h("button", { onclick: act(async () => { code.replaceChildren(h("p", { class: "code" }, (await pairing()).provisioning_token)); }) }, "Create a setup code")), code),
      section("Connected", null, data.devices.length ? h("ul", { class: "list" }, data.devices.map((d) => item(d.model, `${d.online ? "Online" : "Last seen " + date(d.last_seen)}`, sure("Disconnect", async () => { await api("DELETE", `/roles/${id}/devices/${d.id}`); await again(); }, act)))) : h("p", { class: "empty" }, "No device has this role yet.")));
  }

  async function records() {
    const forms = role.tasks.some((t) => t.kind === "form"), exams = role.tasks.some((t) => t.kind === "exam");
    const [{ entries }, { results }] = await Promise.all([api("GET", `/roles/${id}/entries`), api("GET", `/roles/${id}/results`)]);
    if (!kit.current()) return;
    const exportEntries = () => { const labels = [...new Set(entries.flatMap((e) => e.values.map((v) => v.label)))]; save("aadhi-records.csv", [["Reference", "Form", "Time", "Status", ...labels], ...entries.map((e) => [e.reference, e.title, new Date(e.created_at * 1000).toISOString(), e.status, ...labels.map((l) => e.values.find((v) => v.label === l)?.value)])]); };
    const exportResults = () => save("aadhi-results.csv", [["Name", "Roll number", "Test", "Time", "Marks", "Out of", "Correct", "Wrong", "Skipped"], ...results.map((r) => [r.candidate, r.roll_number, r.title, new Date(r.submitted_at * 1000).toISOString(), r.result.score, r.result.max, r.result.correct, r.result.wrong, r.result.skipped])]);
    area.append(h("p", { class: "note" }, `Records are deleted after ${role.retention_days} days. Only owners and admins can see them.`));
    if (forms || entries.length) area.append(section("Details collected", null, entries.length ? h("div", { class: "stack" }, h("div", {}, h("button", { onclick: exportEntries }, "Download as CSV")), entries.map((e) => h("article", { class: "ask" }, e.urgent && h("p", { class: "warn" }, "Urgent: this mentions a possible emergency."), h("div", { class: "row between" }, h("div", {}, h("h3", {}, e.title), h("p", { class: "note" }, `${e.reference}, ${date(e.created_at)}`)), e.status === "new" ? h("button", { onclick: act(async () => { await api("POST", `/roles/${id}/entries/${e.id}/done`); await again(); }) }, "Mark done") : h("span", { class: "note" }, "Done")),
      h("dl", { class: "pairs" }, e.values.filter((v) => v.value).map((v) => h("div", {}, h("dt", {}, v.label), h("dd", {}, v.value)))), e.linked && h("details", {}, h("summary", {}, `${e.linked.title}, ${e.linked.reference}`), h("dl", { class: "pairs" }, e.linked.values.filter((v) => v.value).map((v) => h("div", {}, h("dt", {}, v.label), h("dd", {}, v.value))))), h("div", {}, sure("Delete", async () => { await api("DELETE", `/roles/${id}/entries/${e.id}`); await again(); }, act))))) : h("p", { class: "empty" }, "Nothing collected yet.")));
    if (exams || results.length) area.append(section("Test results", null, results.length ? h("div", { class: "stack" }, h("div", {}, h("button", { onclick: exportResults }, "Download as CSV")), h("ul", { class: "list" }, results.map((r) => item(`${r.candidate}, ${r.roll_number}`, `${r.title}: ${r.result.score} of ${r.result.max}. ${r.result.correct} correct, ${r.result.wrong} wrong, ${r.result.skipped} skipped. ${date(r.submitted_at)}`, sure("Delete", async () => { await api("DELETE", `/roles/${id}/results/${r.id}`); await again(); }, act))))) : h("p", { class: "empty" }, "No tests taken yet.")));
    if (!forms && !exams && !entries.length && !results.length) area.append(h("p", { class: "empty" }, "This role doesn't collect records."));
  }
}
