import { agentList } from "./agents.js";
import { arrowKeyFocus, el, focusByKey, loadSet, post, saveSet } from "./dom.js";
import { createMenu, isMenuKey } from "./menu.js";
import { createOlder } from "./older.js";
import { createRenamer } from "./rename.js";
import { renderNeeds } from "./needs.js";
import { closedItem, pinMark, pinMenuItem, resumePinned } from "./pins.js";
import { renderUsage } from "./usage.js";

const POLL_MS = 1000;
const MESSAGE_MS = 6000;
const COLLAPSED_KEY = "claude-projects:collapsed";
const FOCUSABLE = "#needs button, #finished button, #projects button, #older-header, #older-search, #older-list button";
const OFFLINE = "Can't reach the Fudge script. Check Scripts > Manage > Console in iTerm2.";

let lastPayload = "";
let lastMinute = 0;
let lastLiveIds = "";
let lastProjects = [];
let lastUsage = null;
let loadedBuild = null;
const collapsed = loadSet(COLLAPSED_KEY);
const rowMessages = new Map();
const renamer = createRenamer(onRenameEnd);
const menu = createMenu();
const older = createOlder(menu);

async function poll() {
  try {
    const response = await fetch("state", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    applyPayload(await response.text());
  } catch (_) {
    showNotice(OFFLINE);
  } finally {
    setTimeout(poll, POLL_MS);
  }
}

function applyPayload(text) {
  showNotice("");
  const minute = Math.floor(Date.now() / 60000);
  if (text === lastPayload && minute === lastMinute) return; // re-render each minute so the ages stay current
  [lastPayload, lastMinute] = [text, minute];
  const payload = JSON.parse(text);
  loadedBuild ??= payload.build;
  if (payload.build !== loadedBuild) return location.reload(); // a restart shipped new panel files, same address
  ({ projects: lastProjects, usage: lastUsage } = payload);
  refresh();
  refreshOlderIfLiveChanged();
}

function refreshOlderIfLiveChanged() {
  const liveIds = lastProjects.flatMap((project) => project.sessions.map((session) => session.id)).sort().join();
  if (liveIds !== lastLiveIds && lastLiveIds) older.refresh();
  lastLiveIds = liveIds;
}

function refresh() {
  if (!renamer.isActive()) render(lastProjects);
}

function showNotice(message) {
  const notice = document.getElementById("notice");
  notice.textContent = message;
  notice.hidden = !message;
}

function render(projects) {
  const focusKey = document.activeElement?.dataset?.focusKey;
  document.getElementById("projects").replaceChildren(...projects.map(projectItem));
  document.getElementById("empty").hidden = projects.length > 0;
  renderNeeds(projects, focusSession);
  renderUsage(lastUsage);
  focusByKey(focusKey);
}

function projectItem(project, index) {
  const open = !collapsed.has(project.key);
  const listId = `sessions-${index}`;
  const sessions = el("ul", { className: "sessions", id: listId, hidden: !open }, project.sessions.map(sessionItem));
  return el("li", { className: "project" }, [projectHeader(project, open, listId), sessions]);
}

function projectHeader(project, open, listId) {
  const props = {
    className: "project-header", title: project.path, data: { focusKey: `p:${project.key}` },
    attrs: { "aria-expanded": String(open), "aria-controls": listId },
    on: { click: () => toggleProject(project.key) },
  };
  return el("button", props, [
    el("span", { className: "chevron", textContent: "›", attrs: { "aria-hidden": "true" } }),
    el("span", { className: "project-label", textContent: project.label }),
    el("span", { className: "project-path", textContent: project.path === project.label ? "" : project.path }),
    el("span", { className: "count", textContent: String(project.sessions.length) }),
  ]);
}

function sessionItem(session) {
  const note = rowNote(session.id);
  if (session.status === "closed") return el("li", {}, [closedItem(session, { resume: resumeClosed, openMenu: openMenuAt }), ...note]);
  const props = {
    className: `session status-${session.status}`, title: session.name, data: { focusKey: `s:${session.id}` },
    attrs: { "aria-label": sessionLabel(session), "aria-haspopup": "menu" },
    on: {
      click: () => focusSession(session.id),
      contextmenu: (event) => openMenuAt(event, session),
      keydown: (event) => onRowKey(event, session),
    },
  };
  return el("li", {}, [el("button", props, sessionParts(session)), ...note, ...[agentList(session)].filter(Boolean)]);
}

function rowNote(id) {
  const message = rowMessages.get(id);
  return message ? [el("p", { className: "row-message", textContent: message.text, attrs: { role: "status" } })] : [];
}

function sessionParts(session) {
  return [
    pinMark(session),
    el("span", { className: "dot", attrs: { "aria-hidden": "true" } }),
    el("span", { className: "session-name", textContent: session.name }),
    el("span", { className: "session-status", textContent: session.status }),
    el("span", { className: "shortcut", textContent: session.shortcut, attrs: { "aria-hidden": "true" } }),
  ];
}

function sessionLabel(session) {
  const shortcut = session.shortcut ? `, ${session.shortcut}` : "";
  return `${session.name}${session.pinned ? ", pinned" : ""}, ${session.status}${shortcut}. Press F2 to rename.`;
}

function openMenuAt(event, session) {
  menu.openAt(event, rowMenu(session), () => focusByKey(`s:${session.id}`));
}

function rowMenu(session) {
  const pin = session.conversation ? [pinMenuItem(session, () => older.refresh())] : [];
  if (session.status === "closed") return [{ label: "Resume in a new tab", hint: "Enter", run: () => resumeClosed(session) }, ...pin];
  return [{ label: "Rename…", hint: "F2", run: () => renamer.start(session) }, { label: "Go to session", run: () => focusSession(session.id) }, ...pin];
}

async function resumeClosed(row) {
  const error = await resumePinned(row);
  if (!error) return;
  flashMessage(row.id, error);
  refresh();
}

function onRowKey(event, session) {
  if (isMenuKey(event)) return openMenuAt(event, session);
  if (event.key !== "F2") return;
  event.preventDefault();
  renamer.start(session);
}

function onRenameEnd(session, result) {
  if (result?.ok) patchName(session.id, result.name);
  if (result && !result.ok) flashMessage(session.id, result.error);
  render(lastProjects);
  focusByKey(`s:${session.id}`);
}

function patchName(id, name) {
  rowMessages.delete(id);
  lastProjects.flatMap((project) => project.sessions).filter((s) => s.id === id).forEach((s) => { s.name = name; });
}

function flashMessage(id, text) {
  const token = Symbol(id);
  rowMessages.set(id, { text, token });
  setTimeout(() => rowMessages.get(id)?.token === token && rowMessages.delete(id) && refresh(), MESSAGE_MS);
}

function toggleProject(key) {
  if (!collapsed.delete(key)) collapsed.add(key);
  saveSet(COLLAPSED_KEY, collapsed);
  refresh();
}

async function focusSession(id) {
  try {
    const { ok } = await post("focus", { id });
    if (!ok) showNotice("That session is no longer open.");
  } catch (_) {
    showNotice(OFFLINE);
  }
}

arrowKeyFocus(FOCUSABLE);
poll();
