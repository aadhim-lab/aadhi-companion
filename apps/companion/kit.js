// Small helpers shared by the companion app and the device page. Text is always inserted as text, never as HTML.
export function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (k === "value" || k === "checked") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat().filter((k) => k != null && k !== false));
  return el;
}
const ICONS = { mic: "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3", stop: "M7 7h10v10H7z", send: "M5 12h14M13 6l6 6-6 6" };
export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24"); svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[name]); svg.append(path); return svg;
}
export const face = () => document.getElementById("face").content.firstElementChild.cloneNode(true);
let toastTimer;
let box;
export function setToast(el) { box = el; }
export function toast(text) {
  const t = box; t.textContent = text;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.textContent = ""; }, 5000);
}
export function testBanner() { document.body.prepend(h("p", { class: "test-site" }, "Test site. Use made-up details only.")); }

// Connect a device: six digits from its screen, or the long code. role is the job it gets; without one it is a personal companion.
export function connectDevice({ api, act, role = null, done }) {
  const area = h("div", { class: "stack" });
  const start = () => area.replaceChildren(h("form", { onsubmit: act(async (f) => {
    const code = f.digits.replace(/\D/g, ""); if (code.length !== 6) throw new Error("Type the 6 digits on the device.");
    const d = await api("POST", "/devices/claims/look", { code });
    area.replaceChildren(h("div", { class: "ask" }, h("h3", {}, `Connect this ${d.model}?`), h("p", { class: "note" }, `It shows ${code.slice(0, 3)} ${code.slice(3)}. Go on only if the device is in front of you.`),
      h("div", { class: "row" }, h("button", { class: "main", onclick: act(async () => { await api("POST", "/devices/claims/approve", { code, role_id: role }); toast("Connected. The device starts in a few seconds."); start(); setTimeout(done, 4000); }) }, "Yes, connect it"), h("button", { onclick: start }, "No"))));
  }) }, h("label", {}, "The 6 digits on the device", h("input", { name: "digits", inputmode: "numeric", autocomplete: "off", maxlength: 9, required: true, placeholder: "123 456" })), h("div", {}, h("button", { class: "main" }, "Connect"))),
    h("details", {}, h("summary", {}, "The device shows no digits"), h("div", {}, h("button", { onclick: act(async (_, b) => {
      const p = await api("POST", "/devices/pairings", role ? { role_id: role } : { mode: "personal" });
      b.parentElement.replaceChildren(h("div", { class: "stack" }, h("p", { class: "note" }, "Type this code on the device within 15 minutes. It works once."), h("p", { class: "code" }, p.provisioning_token),
        h("p", {}, h("a", { href: `aadhi://link?url=${encodeURIComponent(location.origin)}&code=${encodeURIComponent(p.provisioning_token)}` }, "Open in the Aadhi app on this device"))));
    }) }, "Use a long setup code"))));
  start(); return area;
}
