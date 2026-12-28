// Records a device collected. Owners and admins manage them; staff see the desks they were given.
import { h, toast } from "/kit.js";

export const section = (title, note, ...kids) => h("section", {}, h("div", { class: "stack tight" }, h("h2", {}, title), note && h("p", { class: "note" }, note)), ...kids);
export const item = (main, sub, ...buttons) => h("li", {}, h("div", {}, h("p", {}, main), sub && h("p", { class: "note" }, sub)), h("div", { class: "row" }, buttons));
export const date = (t) => new Date(t * 1000).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
export const sure = (label, run, act) => h("button", { class: "plain danger", onclick: act(async (_, b) => { if (!b.dataset.sure) { b.dataset.sure = "1"; b.textContent = "Tap again to confirm"; return; } await run(); }) }, label);

// A leading =, +, - or @ would run as a formula when the file is opened in a spreadsheet.
const cellOf = (v) => { const s = typeof v === "number" ? String(v) : String(v ?? "").replace(/^([=+\-@\t\r])/, "'$1"); return /[",\n\r]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s; };
export function save(name, rows) {
  const url = URL.createObjectURL(new Blob(["\uFEFF" + rows.map((r) => r.map(cellOf).join(",")).join("\r\n")], { type: "text/csv" }));
  h("a", { href: url, download: name }).click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}


const pairs = (values) => h("dl", { class: "pairs" }, values.filter((v) => v.value).map((v) => h("div", {}, h("dt", {}, v.label), h("dd", {}, v.value))));

export async function recordsOf(area, kit, id, { manage, again }) {
  const { api, act } = kit;
  const [{ entries, retention_days }, { results }] = await Promise.all([api("GET", `/roles/${id}/entries`), api("GET", `/roles/${id}/results`)]);
  if (!kit.current()) return;
  const exportEntries = () => { const labels = [...new Set(entries.flatMap((e) => e.values.map((v) => v.label)))]; save("aadhi-records.csv", [["Reference", "Form", "Time", "Status", ...labels], ...entries.map((e) => [e.reference, e.title, new Date(e.created_at * 1000).toISOString(), e.status, ...labels.map((l) => e.values.find((v) => v.label === l)?.value)])]); };
  const exportResults = () => save("aadhi-results.csv", [["Name", "Roll number", "Test", "Time", "Marks", "Out of", "Correct", "Wrong", "Skipped"], ...results.map((r) => [r.candidate, r.roll_number, r.title, new Date(r.submitted_at * 1000).toISOString(), r.result.score, r.result.max, r.result.correct, r.result.wrong, r.result.skipped])]);
  const entry = (e) => h("article", { class: "ask" }, e.urgent && h("p", { class: "warn" }, "Urgent: this mentions a possible emergency."),
    h("div", { class: "row between" }, h("div", {}, h("h3", {}, e.title), h("p", { class: "note" }, `${e.reference}, ${date(e.created_at)}`)), e.status === "new" ? h("button", { onclick: act(async () => { await api("POST", `/roles/${id}/entries/${e.id}/done`); await again(); }) }, "Mark done") : h("span", { class: "note" }, "Done")),
    pairs(e.values), e.linked && h("details", {}, h("summary", {}, `${e.linked.title}, ${e.linked.reference}`), pairs(e.linked.values)),
    manage && h("div", {}, sure("Delete", async () => { await api("DELETE", `/roles/${id}/entries/${e.id}`); await again(); }, act)));
  const result = (r) => item(`${r.candidate}, ${r.roll_number}`, `${r.title}: ${r.result.score} of ${r.result.max}. ${r.result.correct} correct, ${r.result.wrong} wrong, ${r.result.skipped} skipped. ${date(r.submitted_at)}`, manage && sure("Delete", async () => { await api("DELETE", `/roles/${id}/results/${r.id}`); await again(); }, act));
  area.replaceChildren(h("p", { class: "note" }, `Records are deleted after ${retention_days} days. ${manage ? "Staff see them only if you give them access under Organisation." : "Your access is recorded."}`),
    ...(entries.length ? [section("Details collected", null, h("div", { class: "stack" }, manage && h("div", {}, h("button", { onclick: exportEntries }, "Download as CSV")), entries.map(entry)))] : []),
    ...(results.length ? [section("Test results", null, h("div", { class: "stack" }, manage && h("div", {}, h("button", { onclick: exportResults }, "Download as CSV")), h("ul", { class: "list" }, results.map(result))))] : []),
    ...(entries.length || results.length ? [] : [h("p", { class: "empty" }, "Nothing collected yet.")]));
}

// ---------- staff ----------
let desk = null;
export async function desksView(body, kit) {
  const { api, act } = kit; let desks;
  try { ({ desks } = await api("GET", "/desks")); } catch (err) { return toast(err.message); }
  if (!kit.current()) return;
  if (!desks.length) { body.replaceChildren(h("div", {}, h("h1", {}, "Records"), h("p", { class: "empty" }, "You have no access to records now. Ask an owner or admin."))); return; }
  if (!desks.some((d) => d.id === desk)) desk = desks[0].id;
  const area = h("div", { class: "stack wide" }); const again = () => desksView(body, kit);
  try { await recordsOf(area, kit, desk, { manage: false, again }); } catch (err) { return toast(err.message); }
  if (!kit.current()) return;
  const top = body.scrollTop;
  body.replaceChildren(h("div", {}, h("div", { class: "row between" }, h("h1", {}, desks.find((d) => d.id === desk).name), h("button", { onclick: act(again) }, "Refresh")),
    desks.length > 1 && h("div", { class: "areas flat", role: "group", "aria-label": "Desk" }, desks.map((d) => h("button", { "aria-pressed": String(d.id === desk), onclick: act(() => { desk = d.id; return again(); }) }, d.waiting ? `${d.name} (${d.waiting})` : d.name))), area));
  body.scrollTop = top;
}

export function teamSection({ api, act }, people, desks) {
  if (people.every((p) => p.role !== "member")) return section("Staff access", null, h("p", { class: "empty" }, "Invite someone first. Then choose which desks they may see."));
  return section("Staff access", "Staff see the records and emergency alerts of the desks you tick. Owners and admins see all of them.", h("div", { class: "stack" }, people.filter((p) => p.role === "member").map((p) => {
    const chosen = new Set(p.role_ids);
    return h("form", { class: "ask", onsubmit: act(async () => { await api("PUT", `/org/team/${p.id}/access`, { role_ids: [...chosen] }); toast("Access saved"); }) }, h("h3", {}, p.email),
      desks.length ? h("fieldset", { class: "checks" }, h("legend", {}, "Desks"), desks.map((d) => h("label", { class: "check" }, h("input", { type: "checkbox", checked: chosen.has(d.id), onchange: (e) => { chosen[e.target.checked ? "add" : "delete"](d.id); } }), d.name))) : h("p", { class: "note" }, "Add a role under Devices first."),
      h("div", { class: "row between" }, h("button", { class: "main" }, "Save access"), (() => { const b = sure("Remove from organisation", async () => { await api("DELETE", `/org/team/${p.id}`); b.closest("form").remove(); toast("Removed"); }, act); b.type = "button"; return b; })()));
  })));
}

// ---------- emergency alerts ----------
let sound = null;
addEventListener("pointerdown", () => { sound ||= new AudioContext(); sound.resume(); }, { capture: true });
export function chime(notes = [[0, 880], [0.25, 660], [0.5, 880]]) {
  if (sound?.state !== "running") return;
  for (const [at, pitch] of notes) {
    const tone = sound.createOscillator(), level = sound.createGain(); tone.frequency.value = pitch; level.gain.value = 0.2;
    tone.connect(level).connect(sound.destination); tone.start(sound.currentTime + at); tone.stop(sound.currentTime + at + 0.2);
  }
}
const KIND = { emergency: "Possible emergency", crisis: "Someone may be in crisis" };
// Checks every five seconds. Losing the connection is shown too, because silence would look like safety.
export function watchAlerts(box, { api, act, on }) {
  const told = new Set(); let shown = "", reached = Date.now();
  const check = async () => {
    if (!on()) { shown = ""; reached = Date.now(); box.replaceChildren(); return; }
    let alerts = null;
    try { ({ alerts } = await api("GET", "/alerts")); reached = Date.now(); } catch { if (Date.now() - reached < 20000) return; }
    if (!on()) return;
    const now = alerts ? alerts.map((a) => a.id).join() : "lost";
    if (alerts?.length) chime(); // repeats until someone answers
    for (const a of alerts || []) if (!told.has(a.id)) {
      told.add(a.id);
      if (window.Notification?.permission === "granted") navigator.serviceWorker?.ready.then((w) => w.showNotification(KIND[a.kind], { body: `Please go to: ${a.desk}`, icon: "/icon-192.png", tag: a.id, requireInteraction: true }));
    }
    if (now === shown) return;
    shown = now;
    box.replaceChildren(...(alerts ? alerts.map((a) => h("div", { class: "alarm" }, h("div", {}, h("strong", {}, `${KIND[a.kind]} at ${a.desk}`), h("p", {}, `${date(a.created_at)}. Please go there now.`)),
      h("button", { onclick: act(async () => { await api("POST", `/alerts/${a.id}/seen`); await check(); }) }, "I'm going"))) : [h("div", { class: "alarm" }, h("div", {}, h("strong", {}, "Alerts are not reaching this screen"), h("p", {}, "Check the internet connection.")))]));
  };
  setInterval(check, 5000); return check;
}
