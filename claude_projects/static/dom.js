export function el(tag, props = {}, children = []) {
  const { attrs = {}, data = {}, on = {}, ...fields } = props;
  const node = Object.assign(document.createElement(tag), fields);
  Object.assign(node.dataset, data);
  Object.entries(attrs).forEach(([name, value]) => node.setAttribute(name, value));
  Object.entries(on).forEach(([type, listener]) => node.addEventListener(type, listener));
  node.append(...children);
  return node;
}

export async function post(path, params) {
  const response = await fetch(`${path}?${new URLSearchParams(params)}`, { method: "POST" });
  const isJson = (response.headers.get("Content-Type") || "").includes("json");
  return { ok: response.ok, body: isJson ? await response.json() : {} };
}

export function focusByKey(focusKey) {
  if (!focusKey) return;
  document.querySelector(`[data-focus-key="${CSS.escape(focusKey)}"]`)?.focus();
}

export function arrowKeyFocus(selector) {
  document.addEventListener("keydown", (event) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!step) return;
    const buttons = [...document.querySelectorAll(selector)].filter((button) => button.offsetParent !== null);
    const next = buttons.indexOf(document.activeElement) + step;
    buttons[Math.max(0, Math.min(buttons.length - 1, next))]?.focus();
    event.preventDefault();
  });
}

export function loadSet(key) {
  try { return new Set(JSON.parse(localStorage.getItem(key) || "[]")); }
  catch (_) { return new Set(); }
}

export function saveSet(key, set) {
  try { localStorage.setItem(key, JSON.stringify([...set])); }
  catch (_) { /* still works until the panel reloads */ }
}
