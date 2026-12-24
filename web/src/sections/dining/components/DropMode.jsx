import React, { useEffect, useRef, useState } from "react";
import StatusPill from "../../../shared/StatusPill.jsx";
import { now as clockNow, useNow } from "../../../shared/store/clock.js";
import { announcement, countdown, goneAt, STATUS_LOOK, targetLine } from "../board.js";
import { armAudio, beep, LATE_LIMIT_S, openPage, useWakeLock } from "./Launchpad.jsx";

/**
 * Drop mode (docs/specs/date-night.md, "Phone"): full screen, a display-size
 * countdown, the target, one primary button that opens the booking page with
 * the night and party filled in, the backups for the same minute; then, after
 * T0, two large buttons, Booked (asks the time) and Missed.
 *
 * It is the Launch pad's last stretch, reused (Launchpad.jsx): the screen kept
 * on, the beep armed on a tap, and at the release second this tab goes to the
 * booking page by itself, once (remembered for the tab, so coming Back to
 * Drop mode after the drop asks how it went instead of leaving again).
 * Nothing here signs in, fills a form or reserves anything.
 */

const FIRED = "dn-drop-fired:";
// The longest a browser timer waits (about 24.8 days).
const LONGEST_WAIT_MS = 2 ** 31 - 1;

function firedBefore(key) {
  try {
    return globalThis.sessionStorage?.getItem(FIRED + key) === "1";
  } catch {
    return false;
  }
}

function markFired(key) {
  try {
    globalThis.sessionStorage?.setItem(FIRED + key, "1");
  } catch {
    // Private mode: it may open again on a reload after the drop, no worse.
  }
}

export function MissedFlow({ target, steps, onNotify, busy }) {
  const shown = (steps || []).slice(0, 3);
  return (
    <div className="dn-missed" role="group" aria-labelledby={`dn-missed-${target.key}`}>
      <p id={`dn-missed-${target.key}`} className="dn-missed-fact">
        {target.gone_at ? `Gone at ${target.gone_at}.` : "Gone after the drop."}{" "}
        Everything you entered stays.
      </p>
      {shown.length > 0 && (
        <ol className="dn-missed-steps">
          {shown.map((step) => (
            <li key={step.kind}>
              {step.kind === "notify" ? (
                <>
                  <a className="btn" href={step.url} target="_blank" rel="noopener noreferrer">{step.label} ↗</a>
                  <span className="dn-missed-detail">{step.detail}</span>
                  {target.notify_on ? (
                    <button type="button" className="btn btn-ghost" onClick={() => onNotify(false)} disabled={busy}
                      aria-pressed="true">
                      Notify is on · turn off
                    </button>
                  ) : (
                    <button type="button" className="btn btn-ghost" onClick={() => onNotify(true)} disabled={busy}
                      aria-pressed="false">
                      I turned Notify on
                    </button>
                  )}
                </>
              ) : (
                <span>{step.label}</span>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export default function DropMode({ target, backups = [], onClose, onOutcome, onNotify, onSwitch }) {
  const now = useNow();
  const drop = Date.parse(target.drop_at_utc);
  const left = (drop - now) / 1000;
  const after = left <= 0;
  const [asking, setAsking] = useState(null);          // null | "booked"
  const [night, setNight] = useState(target.night || target.nights?.[0]?.date || "");
  const [time, setTime] = useState(target.booked_time || "");
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  // The steps the answer to Missed sent, for this target; else the board's.
  const [answered, setAnswered] = useState({ key: null, steps: null });
  const steps = (answered.key === target.key && answered.steps) || target.next_steps || [];
  const prevLeft = useRef(null);
  // The drop this screen has counted down to, and the one it came back too late for.
  const counting = useRef(null);
  const [late, setLate] = useState(null);
  const heading = useRef(null);
  const closeRef = useRef(null);
  const awake = useWakeLock(!target.answered && left > -600);
  const link = target.links?.find((l) => l.date === night) || target.link;
  const missed = target.outcome === "missed";
  const tick = countdown(drop, now);
  const look = STATUS_LOOK[target.status] || STATUS_LOOK.planned;

  useEffect(() => { heading.current?.focus(); }, [target.key]);

  useEffect(() => {
    const words = announcement(prevLeft.current, left, target.restaurant_name);
    prevLeft.current = left;
    if (words) setSaid(words);
  }, [left, target.restaurant_name]);

  // The release second: open the filled-in page, once. As on the Launch pad,
  // not left to the clock's tick, which stops in a hidden tab: a timer of its
  // own, and a look on coming back to the tab. A tab that was counting down
  // still goes up to LATE_LIMIT_S late, and past that says so; Drop mode opened
  // after the drop never leaves by itself.
  useEffect(() => {
    if (!link?.url || target.answered) return undefined;
    let timer = null;
    const check = () => {
      timer = null;
      if (firedBefore(target.key)) return;
      const leftMs = drop - clockNow();
      if (leftMs > 0) {
        counting.current = target.key;
        if (leftMs <= LONGEST_WAIT_MS) timer = setTimeout(check, leftMs);
        return;
      }
      const watched = counting.current === target.key;
      if (leftMs >= -(watched ? LATE_LIMIT_S : 5) * 1000) {
        markFired(target.key);
        openPage(link.url);
        beep();
      } else if (watched) {
        markFired(target.key);
        setLate(target.key);
      }
    };
    const onVisible = () => { if (document.visibilityState !== "hidden") check(); };
    check();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      if (timer) clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [now, drop, link?.url, target.answered, target.key]);

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    globalThis.addEventListener("keydown", onKey);
    return () => globalThis.removeEventListener("keydown", onKey);
  }, [onClose]);

  const answer = async (payload) => {
    setBusy(true);
    try {
      const out = await onOutcome(target, payload);
      if (out?.next_steps) setAnswered({ key: target.key, steps: out.next_steps });
      setAsking(null);
    } finally {
      setBusy(false);
    }
  };

  const notify = async (on) => {
    setBusy(true);
    try {
      await onNotify(target, on);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="dn-dropmode" role="dialog" aria-modal="true" aria-labelledby="dn-dropmode-title"
      onPointerDown={armAudio}>
      <div className="dn-dropmode-bar">
        <StatusPill tone={look.tone} look={look.look} icon={look.icon}>{look.label}</StatusPill>
        <button ref={closeRef} type="button" className="btn btn-ghost" onClick={onClose}>Close</button>
      </div>

      <h1 id="dn-dropmode-title" className="dn-dropmode-name" tabIndex={-1} ref={heading}>{target.restaurant_name}</h1>
      <p className="dn-dropmode-for">For {targetLine(target)}</p>
      {target.nights?.length > 1 && !target.answered && (
        <label className="dn-dropmode-night">
          <span>Night</span>
          <select value={night} onChange={(e) => setNight(e.target.value)}>
            {target.nights.map((n) => <option key={n.date} value={n.date}>{n.label}</option>)}
          </select>
        </label>
      )}

      {!target.answered && (
        <div className="dn-dropmode-clock" role="timer" aria-live="off" aria-label={tick.label}>
          <span className="dn-dropmode-count">{tick.main}</span>
          {tick.sub && <span className="dn-dropmode-at">{tick.sub}</span>}
        </div>
      )}
      <p className="visually-hidden" role="status">{said}</p>

      {target.rule_problem && !target.answered && <p className="dn-flag">⚠ {target.rule_problem}</p>}

      {late === target.key && !target.answered && (
        <p className="dn-flag" role="status">
          Tables opened while this tab was asleep. It doesn&apos;t jump to the page this late: open it below
          if you still want to look.
        </p>
      )}

      {!target.answered && link?.url && (
        <a className="btn dn-dropmode-open" href={link.url} rel="noopener noreferrer">
          {target.open_label}
        </a>
      )}
      {!target.answered && !link?.url && <p className="dn-tip">There is no booking link on file for this place.</p>}
      {!target.answered && link?.url && (
        <p className="dn-tip">
          {link.filled ? `The night and a party of ${target.party} are filled in. ` : "The page opens as saved: pick the night there. "}
          {after ? "" : "At the release second this tab opens it by itself."}
          {awake ? " The screen stays on." : ""}
        </p>
      )}

      {after && !target.answered && asking === null && (
        <div className="dn-dropmode-answer">
          <button type="button" className="btn dn-dropmode-big" disabled={busy} onClick={() => setAsking("booked")}>Booked</button>
          <button type="button" className="btn dn-dropmode-big is-missed" disabled={busy}
            onClick={() => answer({ outcome: "missed", night, gone_at: goneAt(now) })}>
            Missed
          </button>
        </div>
      )}

      {asking === "booked" && (
        <form className="dn-dropmode-booked" onSubmit={(e) => { e.preventDefault(); answer({ outcome: "booked", night, booked_time: time || null }); }}>
          <label>
            <span>What time is the table?</span>
            <input type="time" value={time} onChange={(e) => setTime(e.target.value)} required />
          </label>
          <div className="dn-dropmode-answer">
            <button type="submit" className="btn dn-dropmode-big" disabled={busy || !time}>Save as booked</button>
            <button type="button" className="btn btn-ghost" onClick={() => setAsking(null)}>Back</button>
          </div>
        </form>
      )}

      {target.outcome === "booked" && (
        <p className="dn-dropmode-done">
          Booked{target.booked_time ? ` for ${target.booked_time}` : ""}. The night is marked booked.
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => answer({ outcome: null })}>Undo</button>
        </p>
      )}

      {missed && (
        <>
          <MissedFlow target={target} steps={steps} onNotify={notify} busy={busy} />
          <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => answer({ outcome: null })}>
            Undo: it wasn&apos;t missed
          </button>
        </>
      )}

      {backups.length > 0 && !target.answered && (
        <div className="dn-dropmode-backups">
          <h2>Same minute</h2>
          <ul>
            {backups.map((b) => (
              <li key={b.key}>
                <button type="button" className="btn btn-ghost" onClick={() => onSwitch(b)}>
                  {b.restaurant_name} · {targetLine(b)}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
