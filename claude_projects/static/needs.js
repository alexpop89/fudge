import { el } from "./dom.js";
import { formatAge } from "./older.js";

// Sessions waiting on you, then sessions that finished while you were looking elsewhere; longest first.
const SECTIONS = [
  { id: "needs", status: "waiting", spoken: "began waiting" },
  { id: "finished", status: "done", spoken: "finished" },
];

export function renderNeeds(projects, focusSession) {
  SECTIONS.forEach((section) => renderSection(section, projects, focusSession));
}

function renderSection(section, projects, focusSession) {
  const rows = sessionsWith(projects, section.status);
  document.getElementById(section.id).hidden = rows.length === 0;
  document.getElementById(`${section.id}-count`).textContent = String(rows.length);
  document.getElementById(`${section.id}-list`).replaceChildren(...rows.map((row) => item(row, section, focusSession)));
}

function sessionsWith(projects, status) {
  const rows = projects.flatMap((project) => project.sessions
    .filter((session) => session.status === status)
    .map((session) => ({ ...session, project: project.label })));
  return rows.sort((a, b) => (a.since ?? Infinity) - (b.since ?? Infinity));
}

function item(row, section, focusSession) {
  const age = row.since ? formatAge(row.since) : null;
  const props = {
    className: `session needs-row status-${section.status}`, title: `${row.name} (${row.project})`,
    data: { focusKey: `${section.id}:${row.id}` }, attrs: { "aria-label": label(row, section, age) },
    on: { click: () => focusSession(row.id) },
  };
  return el("li", {}, [el("button", props, parts(row, age))]);
}

function parts(row, age) {
  return [
    el("span", { className: "dot", attrs: { "aria-hidden": "true" } }),
    el("span", { className: "session-name", textContent: row.name }),
    el("span", { className: "needs-project", textContent: row.project }),
    el("span", { className: "age", textContent: age?.short ?? "", attrs: { "aria-hidden": "true" } }),
  ];
}

function label(row, section, age) {
  const when = age ? `, ${section.spoken} ${age.spoken}` : `, ${section.status}`;
  return `${row.name} in ${row.project}${when}. Press Enter to switch to it.`;
}
