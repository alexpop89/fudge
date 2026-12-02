import { el } from "./dom.js";

// openAt(event, items, returnFocus): items are { label, hint?, run }; the event is a right-click or a menu key.
export function createMenu() {
  const menu = el("div", { className: "menu", hidden: true, attrs: { role: "menu", "aria-label": "Actions" } });
  const context = { menu, returnFocus: null };
  document.body.append(menu);
  wireDismissal(context);
  return { openAt: (event, items, returnFocus) => open(context, items, pointFor(event), returnFocus) };
}

export function isMenuKey(event) {
  return event.key === "ContextMenu" || (event.shiftKey && event.key === "F10");
}

function pointFor(event) {
  event.preventDefault();
  const rect = event.currentTarget.getBoundingClientRect();
  const fromPointer = event.type === "contextmenu" && (event.clientX || event.clientY);
  return fromPointer ? { x: event.clientX, y: event.clientY } : { x: rect.left + 30, y: rect.bottom };
}

function open(context, items, point, returnFocus) {
  context.returnFocus = returnFocus;
  context.menu.replaceChildren(...items.map((item) => menuItem(item, () => { close(context, false); item.run(); })));
  context.menu.hidden = false;
  place(context.menu, point);
  context.menu.querySelector("button").focus();
}

function menuItem(item, onClick) {
  const parts = [el("span", { textContent: item.label }), el("kbd", { className: "menu-hint", textContent: item.hint || "" })];
  return el("button", { className: "menu-item", attrs: { role: "menuitem" }, on: { click: onClick } }, parts);
}

function place(menu, point) {
  const left = Math.min(point.x, window.innerWidth - menu.offsetWidth - 4);
  const top = Math.min(point.y, window.innerHeight - menu.offsetHeight - 4);
  Object.assign(menu.style, { left: `${Math.max(4, left)}px`, top: `${Math.max(4, top)}px` });
}

function close(context, restoreFocus = true) {
  if (context.menu.hidden) return;
  context.menu.hidden = true;
  if (restoreFocus) context.returnFocus?.();
}

function wireDismissal(context) {
  const dismiss = () => close(context, false);
  document.addEventListener("pointerdown", (event) => context.menu.contains(event.target) || dismiss(), true);
  window.addEventListener("blur", dismiss);
  window.addEventListener("scroll", dismiss, true);
  context.menu.addEventListener("keydown", (event) => onMenuKey(context, event));
}

function onMenuKey(context, event) {
  event.stopPropagation();
  if (event.key === "Escape" || event.key === "Tab") {
    event.preventDefault();
    return close(context);
  }
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (!step) return;
  event.preventDefault();
  moveWithin([...context.menu.querySelectorAll("button")], step);
}

function moveWithin(buttons, step) {
  const next = (buttons.indexOf(document.activeElement) + step + buttons.length) % buttons.length;
  buttons[next].focus();
}
