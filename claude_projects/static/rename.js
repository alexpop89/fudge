import { el, post } from "./dom.js";

const MAX_LENGTH = 80;
const OFFLINE = "Can't reach the Fudge script.";

export function createRenamer(onEnd) {
  const context = { onEnd, active: null };
  return {
    start: (session) => start(context, session),
    isActive: () => context.active !== null,
  };
}

function start(context, session) {
  if (context.active?.busy) return;
  end(context, null);
  const row = document.querySelector(`[data-focus-key="${CSS.escape(`s:${session.id}`)}"]`);
  if (!row) return;
  context.active = buildEditor(session);
  wire(context, context.active);
  row.replaceWith(context.active.form);
  context.active.input.focus();
  context.active.input.select();
}

function buildEditor(session) {
  const input = el("input", {
    className: "rename-input", value: session.name, maxLength: MAX_LENGTH, spellcheck: false,
    attrs: { "aria-label": `New name for ${session.name}`, autocomplete: "off" },
  });
  const dot = el("span", { className: "dot", attrs: { "aria-hidden": "true" } });
  const form = el("form", { className: `session renaming status-${session.status}` }, [dot, input]);
  return { session, form, input, busy: false };
}

function wire(context, active) {
  active.form.addEventListener("submit", (event) => { event.preventDefault(); submit(context, active); });
  active.input.addEventListener("keydown", (event) => onKey(context, active, event));
  active.input.addEventListener("blur", () => active.busy || end(context, null, active));
}

function onKey(context, active, event) {
  event.stopPropagation();
  if (event.key !== "Escape" || active.busy) return;
  event.preventDefault();
  end(context, null, active);
}

async function submit(context, active) {
  const name = active.input.value.trim();
  if (!name || name === active.session.name) return end(context, null, active);
  markBusy(active);
  end(context, await requestRename(active.session.id, name), active);
}

function markBusy(active) {
  active.busy = true;
  active.input.readOnly = true;
  active.form.setAttribute("aria-busy", "true");
  active.form.append(el("span", { className: "session-status", textContent: "renaming…" }));
}

async function requestRename(id, name) {
  try {
    const { ok, body } = await post("rename", { id, name });
    return ok ? { ok: true, name: body.name } : { ok: false, error: body.error || "Rename failed." };
  } catch (_) {
    return { ok: false, error: OFFLINE };
  }
}

function end(context, result, expected = context.active) {
  if (!expected || context.active !== expected) return;
  context.active = null;
  context.onEnd(expected.session, result);
}
