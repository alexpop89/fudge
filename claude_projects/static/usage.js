import { el } from "./dom.js";
import { formatAge } from "./older.js";

const STALE_SECONDS = 15 * 60; // the status line refreshes every 5 minutes, but only while a Claude session runs
const TIME = { weekday: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" };

export function renderUsage(usage) {
  const footer = document.getElementById("usage");
  footer.hidden = !usage?.limits?.length;
  if (!footer.hidden) footer.replaceChildren(usageHeader(usage.as_of), ...usage.limits.map(limitRow));
}

function usageHeader(asOf) {
  const stale = Date.now() / 1000 - asOf > STALE_SECONDS;
  const age = el("span", { className: stale ? "usage-age stale" : "usage-age", textContent: `as of ${formatAge(asOf).short}` });
  if (stale) age.title = "No Claude session has refreshed these numbers lately";
  return el("h2", { className: "usage-header" }, [el("span", { textContent: "Usage" }), age]);
}

function limitRow(limit) {
  const percent = Math.round(limit.percent);
  const warning = limit.runs_out_at && el("p", { className: "limit-warning", textContent: `at this rate, runs out ${at(limit.runs_out_at, "~")}` });
  return el("div", { className: `limit ${level(limit, percent)}` }, [
    el("div", { className: "limit-line" }, [
      el("span", { className: "limit-label", textContent: limit.label }),
      meter(limit.label, percent),
      el("span", { className: "limit-percent", textContent: `${percent}%`, attrs: { "aria-hidden": "true" } }),
    ]),
    el("p", { className: "limit-note", textContent: resetNote(limit, percent) }),
    ...(warning ? [warning] : []),
  ]);
}

function meter(label, percent) {
  const fill = el("span", { className: "meter-fill", attrs: { style: `width: ${Math.min(percent, 100)}%` } });
  const attrs = { role: "meter", "aria-label": `${label} usage`, "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(percent) };
  return el("span", { className: "meter", attrs }, [fill]);
}

function level(limit, percent) {
  if (limit.runs_out_at || percent >= 90) return "limit-high";
  return percent >= 70 ? "limit-mid" : "limit-low";
}

function resetNote(limit, percent) {
  const reached = percent >= 100 ? "limit reached · " : "";
  return `${reached}resets ${at(limit.resets_at)} · in ${countdown(limit.resets_at - Date.now() / 1000)}`;
}

function at(epochSeconds, prefix = "") {
  const [day, time] = new Date(epochSeconds * 1000).toLocaleString([], TIME).split(/,?\s+/);
  return `${day} ${prefix}${time}`;
}

function countdown(seconds) {
  const left = Math.max(0, seconds);
  const [days, hours, minutes] = [Math.floor(left / 86400), Math.floor((left % 86400) / 3600), Math.floor((left % 3600) / 60)];
  return days ? `${days}d ${hours}h` : hours ? `${hours}h ${minutes}m` : `${minutes}m`;
}
