import { el } from "./dom.js";
import { formatAge } from "./older.js";

export function agentList(session) {
  const count = session.agents?.length ?? 0;
  if (!count) return null;
  const label = `${count} background agent${count === 1 ? "" : "s"} of ${session.name}`;
  return el("ul", { className: "agents", attrs: { "aria-label": label } }, session.agents.map(agentItem));
}

// A parked agent stopped to wait for its own background command (tests, a build) and wakes when it ends.
function agentItem(agent) {
  const age = formatAge(agent.started);
  const name = agent.description || agent.type;
  const kind = agent.parked ? "waiting" : agent.description ? agent.type : "";
  const props = { className: agent.parked ? "agent parked" : "agent", title: agentTitle(agent, name) };
  return el("li", props, [
    el("span", { className: "agent-mark", textContent: "↳", attrs: { "aria-hidden": "true" } }),
    el("span", { className: "agent-name", textContent: name }),
    el("span", { className: "agent-type", textContent: kind }),
    el("span", { className: "age", textContent: age.short, attrs: { "aria-hidden": "true" } }),
    el("span", { className: "sr-only", textContent: `, started ${age.spoken}` }),
  ]);
}

function agentTitle(agent, name) {
  const waiting = agent.parked ? "waiting on a background command" : "";
  return [name, agent.description ? agent.type : "", waiting].filter(Boolean).join(" · ");
}
