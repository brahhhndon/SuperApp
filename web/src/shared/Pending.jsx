import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import './pending.css';

/**
 * A wait, as DESIGN.md §6 describes it: nothing for the first 200ms (most
 * reads come back sooner, and a flash of "Loading" is worse than a blank
 * moment), then a quiet line that stays at least 400ms once it shows, so it
 * never blinks in and straight out. For Claude's work (`variant="ai"`):
 * nothing for the first second, then the step it is on ("Reading menu…").
 *
 * `usePending(busy)` is the timing on its own: true while the wait should
 * show. A screen keeps drawing `<Pending>` while it is true, even if its data
 * arrived inside the 400ms, and draws the data after.
 *
 *   const waiting = usePending(!data);
 *   if (waiting || !data) return waiting ? <Pending label="Reading Money" /> : null;
 */

export const SHOW_AFTER_MS = 200;
export const AI_SHOW_AFTER_MS = 1000;
export const STAY_AT_LEAST_MS = 400;

export function usePending(busy, { ai = false } = {}) {
  const [shown, setShown] = useState(false);
  const since = useRef(0);
  // Whether the screen is still waiting, as of the last commit. The show timer's cleanup runs with
  // the passive effects, after the commit: when drawing the data took past SHOW_AFTER_MS the timer
  // fired in between and swapped fresh data for the wait, taking the screen's buttons with it for
  // STAY_AT_LEAST_MS (Nov 19, a lost tap in money/periods.test.jsx under load). A layout effect
  // runs inside the commit, so the timer sees the data has drawn and stays quiet.
  const stillBusy = useRef(busy);
  useLayoutEffect(() => { stillBusy.current = busy; }, [busy]);
  useEffect(() => {
    if (busy) {
      const t = setTimeout(() => {
        if (!stillBusy.current) return;
        since.current = Date.now();
        setShown(true);
      }, ai ? AI_SHOW_AFTER_MS : SHOW_AFTER_MS);
      return () => clearTimeout(t);
    }
    if (!shown) return undefined;
    const left = Math.max(0, since.current + STAY_AT_LEAST_MS - Date.now());
    const t = setTimeout(() => setShown(false), left);
    return () => clearTimeout(t);
  }, [busy, ai, shown]);
  return shown;
}

export default function Pending({ label = 'Loading', steps, variant }) {
  const step = variant === 'ai' && steps?.length ? steps.at(-1) : null;
  return (
    <p className={`pending${variant === 'ai' ? ' is-ai' : ''}`} role="status" aria-live="polite">
      <span className="pending-bar" aria-hidden="true" />
      <span className="pending-label">{step || label}…</span>
    </p>
  );
}
