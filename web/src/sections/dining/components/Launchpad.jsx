import React, { useCallback, useEffect, useRef, useState } from "react";
import api from "../api.js";
import { noteServerTime, now, useNow } from "../../../shared/store/clock.js";

/**
 * Countdown to the next starred drop, and the last stretch of automation this
 * app will ever do: at zero, this tab navigates itself to the booking page.
 *
 * That's the whole trick. Nothing here logs in, fills a form, or submits a
 * reservation — it gets a human to a normally-loaded page at the right
 * instant and stops. The rest is still you, same as it always was.
 *
 * Timing is server-authoritative: every response carries the server's own
 * clock (`server_now`) alongside each drop's `drop_at_utc`, so a countdown here
 * is correct regardless of how wrong this device's own clock is. Both are UTC
 * instants: `server_time` and `drop_at` are New York times with no zone, which
 * a phone elsewhere reads as its own (2026-11-15: an hour off in Mexico City,
 * for this countdown and, through the shared clock, the board's and Drop mode's).
 */

// One audio context, made on a tap. iOS Safari keeps a context made without a
// user gesture suspended, so the beep a timer asked for was silent there.
let audio = null;

export function armAudio() {
  try {
    const Ctx = window.AudioContext || window.webkitAudioContext;
    if (!Ctx) return;
    audio = audio || new Ctx();
    if (audio.state === "suspended") audio.resume?.();
  } catch {
    // No Web Audio: the navigation is the part that has to work.
  }
}

export function beep() {
  try {
    if (!audio) armAudio();
    const ctx = audio;
    if (!ctx) return;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.frequency.value = 880;
    gain.gain.setValueAtTime(0.001, ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.3, ctx.currentTime + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.5);
    osc.start();
    osc.stop(ctx.currentTime + 0.5);
  } catch {
    // Web Audio is unavailable (older browser, autoplay policy). Silent
    // failure is fine — the navigation is the part that has to work.
  }
}

/**
 * "Books open now", best effort and never in the way. `new Notification()`
 * throws on a phone ("Illegal constructor" on Android, and iOS has it only in
 * an installed web app): the service worker's showNotification is the
 * supported path, and the constructor is the desktop fallback.
 */
export function announce(title, body, nav = globalThis.navigator) {
  try {
    if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
    if (nav?.serviceWorker?.ready) {
      nav.serviceWorker.ready.then((reg) => reg.showNotification(title, { body })).catch(() => {});
      return;
    }
    new Notification(title, { body });
  } catch {
    // The page is already on its way to the booking site.
  }
}

/**
 * Keep the screen on while the countdown runs (Screen Wake Lock), taken again
 * when the tab comes back (the browser lets it go when the tab is hidden) and
 * let go on leaving. Where the browser has none, nothing happens.
 */
export function useWakeLock(active, nav = globalThis.navigator, doc = globalThis.document) {
  const lock = useRef(null);
  const [held, setHeld] = useState(false);
  useEffect(() => {
    if (!active || !nav?.wakeLock?.request) return undefined;
    let live = true;
    const take = async () => {
      try {
        const got = await nav.wakeLock.request("screen");
        if (!live) {
          got?.release?.();
          return;
        }
        lock.current = got;
        setHeld(true);
        got?.addEventListener?.("release", () => { if (live) setHeld(false); });
      } catch {
        if (live) setHeld(false);
      }
    };
    const onVisible = () => { if (doc?.visibilityState === "visible") take(); };
    take();
    doc?.addEventListener?.("visibilitychange", onVisible);
    return () => {
      live = false;
      doc?.removeEventListener?.("visibilitychange", onVisible);
      lock.current?.release?.();
      lock.current = null;
    };
  }, [active, nav, doc]);
  return held;
}

/**
 * Same-tab navigation to the booking page (Drop mode uses it too). Only to a web
 * page: the address comes from the server, which takes it from Notion and from
 * quick capture's reading of a message, and a `javascript:` one assigned here ran
 * in the app with the owner's session at the drop second (review, 2026-11-15).
 * React refuses it in an `href`; this is not an `href`. True when it went.
 */
export function openPage(url) {
  let target;
  try {
    // A whole address: a booking page is always another site's.
    target = new URL(url);
  } catch {
    return false;
  }
  if (target.protocol !== "https:" && target.protocol !== "http:") return false;
  window.location.href = target.href;
  return true;
}

/**
 * How late, in seconds, the jump to the booking page may still happen. A tab hidden
 * or a phone locked at the drop runs no timers, and on coming back it jumped to the
 * page however late it was: 90 minutes, once (review, 2026-11-15). Past this, it says
 * so instead, and makes no sound.
 */
export const LATE_LIMIT_S = 60;
// The longest a browser timer waits (about 24.8 days); a later drop waits for a re-render.
const LONGEST_WAIT_MS = 2 ** 31 - 1;

/** The restaurant a link asked for: `#launchpad?restaurant=12` (the T−2 push). */
export function focusOf(hash) {
  const m = /[?&]restaurant=(\d+)/.exec(String(hash || ""));
  return m ? Number(m[1]) : null;
}

/** The drop to count down to: the asked-for restaurant's soonest, else the soonest. */
export function pickNext(entries, focus) {
  if (!entries || entries.length === 0) return null;
  if (focus != null) {
    const mine = entries.find((e) => e.restaurant_id === focus);
    if (mine) return mine;
  }
  return entries[0];
}

function formatCountdown(seconds) {
  if (seconds <= 0) return "now";
  const s = Math.floor(seconds);
  const days = Math.floor(s / 86400);
  const hours = Math.floor((s % 86400) / 3600);
  const minutes = Math.floor((s % 3600) / 60);
  const secs = s % 60;
  if (days > 0) return `${days}d ${hours}h`;
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m ${secs}s`;
  return `${secs}s`;
}

export default function Launchpad({ onClose, route }) {
  const [entries, setEntries] = useState(null);
  // The app's one clock, corrected by the server's (shared/store/clock.js).
  const correctedNow = useNow();
  const [error, setError] = useState(null);
  const [notifyEnabled, setNotifyEnabled] = useState(
    typeof Notification !== "undefined" && Notification.permission === "granted"
  );
  const firedRef = useRef(new Set());
  // The drop this tab came back to too late to jump for (its key), to say so.
  const [late, setLate] = useState(null);
  const focus = focusOf(route ?? (typeof window !== "undefined" ? window.location.hash : ""));

  const load = useCallback(async () => {
    try {
      const sent = Date.now();
      const body = await api.launchpadUpcoming(10);
      setEntries(body.entries);
      setError(null);
      // Correct for however wrong this device's clock is, once per fetch;
      // every countdown in the app reads the same correction.
      if (body.server_now) noteServerTime(body.server_now, sent);
    } catch (err) {
      setError(err.message || String(err));
    }
  }, []);

  useEffect(() => {
    load();
    const refresh = setInterval(load, 30000);
    return () => clearInterval(refresh);
  }, [load]);

  const next = pickNext(entries, focus);
  // Asked for one release and showing another's: said, never shown as if it were the one asked for.
  const swapped = Boolean(next) && focus != null && next.restaurant_id !== focus;
  const awake = useWakeLock(Boolean(next));

  // A rolling-window restaurant (Fausto, Chez Ma Tante...) drops every
  // morning, so the raw list is that one name repeated for as many days as
  // the horizon covers. "Also coming up" is meant to preview what's next
  // across restaurants, not enumerate one restaurant's whole calendar — so
  // keep only the first occurrence of each.
  const seenRestaurants = new Set(next ? [next.restaurant_id] : []);
  const upcomingOthers = (entries || []).filter((entry) => entry !== next).filter((entry) => {
    if (seenRestaurants.has(entry.restaurant_id)) return false;
    seenRestaurants.add(entry.restaurant_id);
    return true;
  });
  // An answer without `drop_at_utc` (an older server, the recorded demo copy) falls back to the
  // zoneless `drop_at`. A time that still doesn't parse is no countdown: NaN is not "> 0", so it
  // used to count as already open and send the page to the booking site (2026-11-15).
  const dropMs = next ? Date.parse(next.drop_at_utc ?? next.drop_at) : NaN;
  const secondsUntil = Number.isFinite(dropMs) ? (dropMs - correctedNow) / 1000 : null;

  const nextKey = next ? `${next.restaurant_id}-${next.drop_at}` : null;

  // The release second. Not left to the app's one-second tick alone: that stops
  // in a hidden tab, where the jump waited for the next poll, 30 to 60 seconds
  // late. A timer of its own for the drop itself (re-armed on every render, so a
  // poll's corrected clock moves it), and a look on coming back to the tab.
  useEffect(() => {
    if (!next || !Number.isFinite(dropMs)) return undefined;
    let timer = null;
    const check = () => {
      timer = null;
      if (firedRef.current.has(nextKey)) return;
      // Read now, not the last rendered second: a timer fires between ticks.
      const leftMs = dropMs - now();
      if (leftMs > 0) {
        if (leftMs <= LONGEST_WAIT_MS) timer = setTimeout(check, leftMs);
        return;
      }
      firedRef.current.add(nextKey);
      if (leftMs >= -LATE_LIMIT_S * 1000) {
        // Navigate first. The notification used to come first, and on a phone
        // `new Notification()` throws, so the line that opens the booking page
        // never ran. Same-tab navigation, not window.open — a JS timer can't
        // reliably pop a new tab past a popup blocker, but redirecting the
        // current tab always works. This is the entire automated step: load the
        // real page at the real second. Everything past this point is you.
        openPage(next.booking_url);
        beep();
        if (notifyEnabled) {
          announce(`${next.restaurant_name} is open`, `Books open now for ${next.target_labels.join(", ")}.`);
        }
      } else {
        setLate(nextKey);
      }
    };
    const onVisible = () => { if (document.visibilityState !== "hidden") check(); };
    check();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [next, nextKey, dropMs, correctedNow, notifyEnabled]);

  const requestNotifications = async () => {
    if (typeof Notification === "undefined") return;
    const permission = await Notification.requestPermission();
    setNotifyEnabled(permission === "granted");
  };

  return (
    <div className="dn-root" onPointerDown={armAudio}>
      <div className="dn-topbar">
        <p className="dn-eyebrow">Date Night</p>
        <button type="button" className="dn-manage" onClick={onClose} style={{ background: "none", border: "none", cursor: "pointer" }}>
          ‹ Back to the board
        </button>
      </div>
      <h1 className="dn-title">Launch pad</h1>
      <p className="dn-sub">
        Leave this tab open and awake. When a starred or planned restaurant's books open, this page
        navigates itself straight to the booking page — nothing logs in or reserves anything for
        you, it just makes sure you're standing at the right door the second it unlocks.
      </p>

      {!notifyEnabled && typeof Notification !== "undefined" && (
        <button type="button" className="btn" onClick={requestNotifications} style={{ marginBottom: 18 }}>
          Enable a browser notification too
        </button>
      )}

      {error && <p className="dn-flag">⚠ {error}</p>}

      {entries && entries.length === 0 && (
        <div className="dn-empty">
          Nothing starred or planned is coming up with a booking link. Star a fast-selling
          restaurant on its card, or plan a night there, and its next drop shows up here.
        </div>
      )}

      {swapped && (
        <p className="dn-flag" role="status">
          The release you opened has passed or is no longer followed. This is the next one.
        </p>
      )}

      {next && (
        <div className="dn-card hot" style={{ marginBottom: 22 }}>
          <div className="dn-cbody" style={{ padding: "18px 16px" }}>
            <p className="dn-cmeta" style={{ marginBottom: 4 }}>Up next</p>
            <h2 className="dn-cname" style={{ fontSize: 24 }}>{next.restaurant_name}</h2>
            <p className="dn-cwhere">
              For {next.target_labels.join(", ")} · books open {next.drop_label}
            </p>
            <p
              style={{
                fontFamily: "var(--data)",
                fontSize: 44,
                fontWeight: 700,
                color: "var(--brass)",
                margin: "14px 0 4px",
              }}
            >
              {formatCountdown(secondsUntil)}
            </p>
            {late === nextKey && (
              <p className="dn-flag" role="status">
                Books opened {next.drop_label}, while this tab was asleep. It doesn't jump to the
                page this late: open it below if you still want to look.
              </p>
            )}
            <p className="dn-tip">
              This tab will jump to {next.restaurant_name}'s booking page the instant this hits
              zero.{awake ? " The screen stays on while it counts down." : ""}
            </p>
            {/* A plain link: a tap opens it in the tap itself, which is what a
                phone's browser always allows, if the jump at zero is held up. */}
            <a className="btn" href={next.booking_url} rel="noopener noreferrer">
              Open {next.restaurant_name}'s booking page
            </a>
          </div>
        </div>
      )}

      {upcomingOthers.length > 0 && (
        <>
          <div className="dn-bhead" style={{ cursor: "default" }}>
            <span>Also coming up</span>
            <span className="rule" />
          </div>
          {upcomingOthers.map((entry) => (
            <div className="dn-alarmrow" key={`${entry.restaurant_id}-${entry.drop_at}`}>
              <span className="when">{entry.drop_label}</span>
              <span className="name">{entry.restaurant_name}</span>
              <span className="nights">{entry.target_labels.join(", ")}</span>
            </div>
          ))}
        </>
      )}
    </div>
  );
}
