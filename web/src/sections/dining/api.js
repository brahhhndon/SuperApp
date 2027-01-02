// Thin fetch wrappers over the FastAPI backend.
//
// Availability reaches this app two ways: a scan a person typed in after
// looking (POST /api/scans), or Check now (POST /api/scans/live), where the
// server asks the platform itself — read-only, anonymous, one click at a
// time; it never books or signs in. See core/availability.py.

// The section prefix lives here and nowhere else -- see the note in
// sections/kitchen/api.js. Every call below still says "/api/restaurants".
import { apiFetch } from "../../shared/api.js";
import { noteNotShown } from "../../shared/store/status.js";

const BASE = "/api/dining";

async function request(path, { method = "GET", body, params, signal, keep = true } = {}) {
  let url = path.replace(/^\/api/, BASE);
  if (params) {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") {
        query.append(key, value);
      }
    });
    const queryString = query.toString();
    if (queryString) url += `?${queryString}`;
  }

  const response = await apiFetch(url, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    signal,
  }, { keep });

  if (response.status === 204) return null;

  const text = await response.text();
  let payload;
  try {
    payload = text ? JSON.parse(text) : null;
  } catch {
    payload = text;
  }

  if (!response.ok) {
    let detail =
      (payload && payload.detail) ||
      (typeof payload === "string" && payload) ||
      `${response.status} ${response.statusText}`;
    if (typeof detail !== "string") detail = JSON.stringify(detail);
    // A gateway error body is a full HTML page (Cloudflare's 502, a proxy's
    // maintenance page). Showing it raw is worse than useless.
    if (/<!doctype html|<html/i.test(detail)) {
      detail = `The server returned ${response.status} — it may be restarting. Try again in a moment.`;
    }
    throw Object.assign(new Error(detail), { status: response.status });
  }
  return payload;
}

/**
 * The URL for a path that is *not* fetched — an <a href>, a form action, an
 * <img src>. Same `/api` -> BASE rewrite `request` does.
 *
 * This exists because the .ics download link did not use it. It was written
 * `href="/api/planned-nights/export.ics"`, which was correct when dining was
 * its own container on its own hostname and became a 404 the moment the app
 * moved behind `/api/dining` — with no test touching it, because a plain
 * anchor goes nowhere near `request`. If the prefix lives in one place, that is
 * this line, and everything that builds a URL has to come through it.
 */
export function url(path) {
  return path.replace(/^\/api/, BASE);
}

let nightShown = null;

/** The night being asked for. One is on screen at a time, so a saved copy of the last says nothing (store/status.js). */
function showing(date) {
  if (nightShown && nightShown !== date) noteNotShown(url(`/api/nights/${nightShown}`));
  nightShown = date;
  return date;
}

export const api = {
  restaurants: () => request("/api/restaurants"),
  updateRestaurant: (id, patch) =>
    request(`/api/restaurants/${id}`, { method: "PATCH", body: patch }),
  createRestaurant: (payload) =>
    request("/api/restaurants", { method: "POST", body: payload }),
  deleteRestaurant: (id) => request(`/api/restaurants/${id}`, { method: "DELETE" }),
  // Your say on going: "yes" (Want to go), "no" (Not for me), or null to take it back.
  voteRestaurant: (id, vote) => request(`/api/restaurants/${id}/vote`, { method: "PUT", body: { vote } }),
  restaurantNights: (id, params) => request(`/api/restaurants/${id}/nights`, { params }),
  // Check our nights: which free evenings have a table, from one read of Resy's calendar. Saves nothing.
  checkNights: (id) => request(`/api/restaurants/${id}/check-nights`, { method: "POST" }),
  exportRestaurants: () => request("/api/restaurants/export"),
  importRestaurants: (payload) =>
    request("/api/restaurants/import", { method: "POST", body: payload }),
  windowPreview: (payload) =>
    request("/api/restaurants/window-preview", { method: "POST", body: payload }),
  // Measure: how far ahead the booking page books, read once from Resy's
  // calendar. Saves nothing; the form shows the number.
  measureWindow: (payload) =>
    request("/api/restaurants/measure-window", { method: "POST", body: payload }),
  // Measure all: one press starts the run on the server; the screen polls it.
  // `scope`: "to_measure" (the places still marked) or "resy" (every rolling Resy place).
  measureAll: (scope = "to_measure") =>
    request("/api/restaurants/measure-all", { method: "POST", body: { scope } }),
  measureAllProgress: () => request("/api/restaurants/measure-all"),

  // Arriving: the months, plans, sync status, alarms and drop checks in one
  // answer, which index.html may already have asked for (first_screen.py).
  firstScreen: () => request("/api/first-screen"),
  months: (start, count) => request("/api/calendar/months", { params: { start, count } }),
  night: (date) => request(`/api/nights/${showing(date)}`),

  blocks: (start, end) => request("/api/calendar/blocks", { params: { start, end } }),
  saveBlock: (block) => request("/api/calendar/blocks", { method: "POST", body: block }),
  deleteBlock: (id) => request(`/api/calendar/blocks/${id}`, { method: "DELETE" }),

  plans: () => request("/api/planned-nights"),
  // The same from the server or not at all, for a write that depends on it: the device's
  // saved copy may predate a booking.
  plansNow: () => request("/api/planned-nights", { keep: false, signal: AbortSignal.timeout(15000) }),
  plan: (payload) => request("/api/planned-nights", { method: "POST", body: payload }),
  unplanDate: (date) => request(`/api/planned-nights/by-date/${date}`, { method: "DELETE" }),
  deletePlan: (id, removeHold) =>
    request(`/api/planned-nights/${id}`, {
      method: "DELETE",
      params: { remove_hold: removeHold ? "true" : "false" },
    }),
  updatePlan: (id, payload) =>
    request(`/api/planned-nights/${id}`, { method: "PATCH", body: payload }),
  confirmPlan: (id, payload) =>
    request(`/api/planned-nights/${id}/confirm`, { method: "POST", body: payload }),
  createHold: (id, payload) =>
    request(`/api/planned-nights/${id}/hold`, { method: "POST", body: payload || {} }),
  removeHold: (id) => request(`/api/planned-nights/${id}/hold`, { method: "DELETE" }),

  scans: (params) => request("/api/scans", { params }),
  logScan: (payload) => request("/api/scans", { method: "POST", body: payload }),
  liveCheck: (payload) => request("/api/scans/live", { method: "POST", body: payload }),
  deleteScan: (id) => request(`/api/scans/${id}`, { method: "DELETE" }),
  scanQueue: (payload) => request("/api/scans/queue", { method: "POST", body: payload }),

  primeSpeedPreview: () => request("/api/prime-speed"),
  primeSpeedApply: () =>
    request("/api/prime-speed/recompute", { method: "POST", params: { apply: "true" } }),

  availableCalendars: () => request("/api/calendar/available"),

  // The airport board (services/board.py): the person's own targets, never a surprise for her.
  board: () => request("/api/board"),
  boardHistory: () => request("/api/board/history"),
  editTarget: (payload) => request("/api/board/target", { method: "PATCH", body: payload }),
  // Drop mode's Booked / Missed, or `outcome: null` to take the answer back.
  recordOutcome: (payload) => request("/api/board/outcome", { method: "POST", body: payload }),
  setNotify: (payload) => request("/api/board/notify", { method: "POST", body: payload }),

  alarms: () => request("/api/alarms"),
  launchpadUpcoming: (limit) => request("/api/launchpad/upcoming", { params: { limit } }),
  syncAlarms: () => request("/api/alarms/sync", { method: "POST" }),
  deleteAlarm: (id) => request(`/api/alarms/${id}`, { method: "DELETE" }),
  // Hers (2026-11-14): her own calendar's connection. Connect is a link to /auth/my-calendar/start.
  disconnectMyCalendar: () => request("/api/alarms/calendar/disconnect", { method: "POST" }),

  backups: () => request("/api/backups"),
  createBackup: () => request("/api/backups", { method: "POST" }),

  discoveries: () => request("/api/discoveries"),
  discovery: (id) => request(`/api/discoveries/${id}`),
  discoveryStatus: () => request("/api/discoveries/status"),
  runDiscoveries: () => request("/api/discoveries/run", { method: "POST" }),
  discoveryProgress: () => request("/api/discoveries/run/progress"),
  dismissDiscovery: (id) => request(`/api/discoveries/${id}/dismiss`, { method: "POST" }),
  restoreDiscovery: (id) => request(`/api/discoveries/${id}/restore`, { method: "POST" }),
  researchDiscovery: (id) => request(`/api/discoveries/${id}/research`, { method: "POST" }),
  snoozeDiscovery: (id) => request(`/api/discoveries/${id}/snooze`, { method: "POST" }),
  approveDiscovery: (id, restaurantId) =>
    request(`/api/discoveries/${id}/approve`, {
      method: "POST",
      body: { restaurant_id: restaurantId },
    }),

  settings: () => request("/api/settings"),
  saveSettings: (payload) => request("/api/settings", { method: "PATCH", body: payload }),
  environment: () => request("/api/settings/environment"),

  // Confirming what actually happened when a drop alarm fired. The only way a
  // flag_note conflict ever gets settled — asking the sources again is what
  // produced the conflict.
  dropChecksPending: () => request("/api/drop-checks/pending"),
  recordDropCheck: (payload) =>
    request("/api/drop-checks", { method: "POST", body: payload }),
  acceptDropCheck: (restaurantId) =>
    request(`/api/drop-checks/${restaurantId}/accept`, { method: "POST" }),

  authStatus: () => request("/api/auth/google/status"),
  syncStatus: () => request("/api/calendar/sync/status"),
  sync: () => request("/api/calendar/sync", { method: "POST" }),
};

export default api;
