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
