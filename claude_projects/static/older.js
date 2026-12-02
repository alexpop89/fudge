import { el, focusByKey, post } from "./dom.js";
import { isMenuKey } from "./menu.js";
import { pinMenuItem } from "./pins.js";

const REFRESH_MS = 15000;
const RESUME_COOLDOWN_MS = 5000;
const MESSAGE_MS = 6000;
const COLLAPSED_KEY = "claude-projects:older-collapsed";
const OFFLINE = "Can't reach the Fudge script.";
const $ = (id) => document.getElementById(id);

export function createOlder(menu) {
  const state = { rows: [], total: 0, query: "", collapsed: loadCollapsed(), pending: new Set(), loading: false, token: null, menu };
  $("older-header").addEventListener("click", () => toggle(state));
  $("older-search").addEventListener("input", (event) => search(state, event.target.value));
  $("older-search").addEventListener("keydown", (event) => event.key === "Escape" && clearSearch(state, event));
  applyCollapsed(state);
  load(state);
  setInterval(() => load(state), REFRESH_MS);
  return { refresh: () => load(state) };
}

export function formatAge(updatedSeconds, nowMs = Date.now()) {
  const seconds = Math.max(0, nowMs / 1000 - updatedSeconds);
  const unit = [[86400, "d", "day"], [3600, "h", "hour"], [60, "m", "minute"]].find(([size]) => seconds >= size);
  if (!unit) return { short: "now", spoken: "just now" };
  const count = Math.floor(seconds / unit[0]);
  return { short: `${count}${unit[1]}`, spoken: `${count} ${unit[2]}${count === 1 ? "" : "s"} ago` };
}

export function matches(row, query) {
  const needle = query.trim().toLowerCase();
  return !needle || [row.title, row.label, row.path, row.prompt].some((field) => field.toLowerCase().includes(needle));
}

async function load(state) {
  if (state.loading) return;
  state.loading = true;
  try {
    const response = await fetch("history", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const { conversations, total } = await response.json();
    Object.assign(state, { rows: conversations, total });
    render(state);
  } catch (_) { /* the live list already reports a dead script; keep showing what we have */ }
  state.loading = false;
}

function render(state) {
  const focusKey = document.activeElement?.dataset?.focusKey;
  const shown = state.rows.filter((row) => matches(row, state.query));
  $("older-list").replaceChildren(...shown.map((row) => conversationItem(state, row)));
  $("older-count").textContent = state.query.trim() ? `${shown.length}/${state.total}` : String(state.total);
  renderNotes(state, shown.length);
  focusByKey(focusKey);
}

function renderNotes(state, shownCount) {
  const empty = $("older-empty");
  empty.textContent = state.rows.length ? "No conversations match your search." : "No older conversations.";
  empty.hidden = shownCount > 0;
  $("older-cap").textContent = `Showing ${state.rows.length} of ${state.total}`;
  $("older-cap").hidden = state.total <= state.rows.length;
}

function conversationItem(state, row) {
  const age = formatAge(row.updated);
  const props = {
    className: "session conversation", title: `${row.path}\n${row.prompt}`, data: { focusKey: `o:${row.id}` },
    attrs: { "aria-label": `${row.title}, ${row.label}, ${age.spoken}. Press Enter to resume in a new tab.`, "aria-haspopup": "menu" },
    on: { dblclick: () => resume(state, row), keydown: (event) => onRowKey(state, row, event), contextmenu: (event) => openMenu(state, row, event) },
  };
  return el("li", {}, [el("button", props, conversationParts(row, age))]);
}

function conversationParts(row, age) {
  return [
    el("span", { className: "dot", attrs: { "aria-hidden": "true" } }),
    el("span", { className: "session-name", textContent: row.title }),
    el("span", { className: "conversation-label", textContent: row.label, attrs: { "aria-hidden": "true" } }),
    el("span", { className: "age", textContent: age.short, attrs: { "aria-hidden": "true" } }),
  ];
}

function openMenu(state, row, event) {
  const items = [{ label: "Resume in a new tab", hint: "Enter", run: () => resume(state, row) },
    pinMenuItem({ conversation: row.id, pinned: false }, () => load(state))];
  state.menu.openAt(event, items, () => focusByKey(`o:${row.id}`));
}

function onRowKey(state, row, event) {
  if (isMenuKey(event)) return openMenu(state, row, event);
  if (event.key !== "Enter") return;
  event.preventDefault();
  if (!event.repeat) resume(state, row);
}

async function resume(state, row) {
  if (state.pending.has(row.id)) return;
  state.pending.add(row.id);
  const opened = await tryResume(state, row);
  if (opened) load(state);
  setTimeout(() => state.pending.delete(row.id), opened ? RESUME_COOLDOWN_MS : 0);
}

async function tryResume(state, row) {
  try {
    const { ok, body } = await post("resume", { id: row.id });
    if (!ok) say(state, body.error || "That conversation can't be resumed.");
    return ok;
  } catch (_) {
    say(state, OFFLINE);
    return false;
  }
}

function say(state, text) {
  const token = Symbol(text);
  state.token = token;
  Object.assign($("older-message"), { textContent: text, hidden: false });
  setTimeout(() => state.token === token && Object.assign($("older-message"), { textContent: "", hidden: true }), MESSAGE_MS);
}

function search(state, query) {
  state.query = query;
  render(state);
}

function clearSearch(state, event) {
  event.preventDefault();
  event.target.value = "";
  search(state, "");
}

function toggle(state) {
  state.collapsed = !state.collapsed;
  saveCollapsed(state.collapsed);
  applyCollapsed(state);
  if (!state.collapsed) load(state);
}

function applyCollapsed(state) {
  $("older-body").hidden = state.collapsed;
  $("older-header").setAttribute("aria-expanded", String(!state.collapsed));
}

function loadCollapsed() {
  try { return localStorage.getItem(COLLAPSED_KEY) === "1"; }
  catch (_) { return false; }
}

function saveCollapsed(collapsed) {
  try { collapsed ? localStorage.setItem(COLLAPSED_KEY, "1") : localStorage.removeItem(COLLAPSED_KEY); }
  catch (_) { /* collapsing still works until the panel reloads */ }
}
