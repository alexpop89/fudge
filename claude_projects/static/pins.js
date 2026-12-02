import { el, post } from "./dom.js";
import { isMenuKey } from "./menu.js";
import { formatAge } from "./older.js";

// Pinned conversations stay under their project until unpinned; closed ones resume like Older conversations.
export function pinMenuItem(row, afterChange) {
  const pinned = Boolean(row.pinned);
  return { label: pinned ? "Unpin" : "Pin", run: () => setPinned(row.conversation, !pinned).then(afterChange) };
}

export function pinMark(row) {
  const mark = el("span", { className: "pin", title: row.pinned ? "Pinned" : "", attrs: { "aria-hidden": "true" } });
  if (row.pinned) mark.append(pinIcon());
  return mark;
}

// A flat pushpin in the text color: cap, body, needle.
function pinIcon() {
  const stroke = { fill: "none", stroke: "currentColor", "stroke-width": "1.4", "stroke-linecap": "round", "stroke-linejoin": "round" };
  const icon = svgNode("svg", { viewBox: "0 0 16 16", ...stroke });
  icon.append(svgNode("path", { d: "M5 2.5h6M6.5 2.5v4L4.5 9h7l-2-2.5v-4M8 9v4.5" }));
  return icon;
}

function svgNode(tag, attrs) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  Object.entries(attrs).forEach(([name, value]) => node.setAttribute(name, value));
  return node;
}

export async function resumePinned(row) {
  try {
    const { ok, body } = await post("resume", { id: row.conversation });
    return ok ? "" : body.error || "That conversation can't be resumed.";
  } catch (_) {
    return "Can't reach the Fudge script.";
  }
}

export function closedItem(row, actions) {
  const age = formatAge(row.updated);
  const label = `${row.name}, pinned, last active ${age.spoken}. Press Enter to resume in a new tab.`;
  const props = {
    className: "session conversation", title: row.name, data: { focusKey: `s:${row.id}` },
    attrs: { "aria-label": label, "aria-haspopup": "menu" },
    on: { dblclick: () => actions.resume(row), contextmenu: (event) => actions.openMenu(event, row), keydown: (event) => onKey(event, row, actions) },
  };
  return el("button", props, [
    pinMark(row),
    el("span", { className: "dot", attrs: { "aria-hidden": "true" } }),
    el("span", { className: "session-name", textContent: row.name }),
    el("span", { className: "age", textContent: age.short, attrs: { "aria-hidden": "true" } }),
  ]);
}

async function setPinned(conversationId, pinned) {
  try {
    return (await post("pin", { id: conversationId, on: pinned ? "1" : "0" })).ok;
  } catch (_) {
    return false;
  }
}

function onKey(event, row, actions) {
  if (isMenuKey(event)) return actions.openMenu(event, row);
  if (event.key !== "Enter" || event.repeat) return;
  event.preventDefault();
  actions.resume(row);
}
