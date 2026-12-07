import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { clearLocal, raiseLocal } from './store/attention.js';
import { now as clockNow, useNow } from './store/clock.js';
import { hydrateLiveDropOnce, useLiveState } from './store/live.js';
import {
  addMinute, dismissTimer, markDone, pauseTimer, remaining, resumeTimer, useTimers,
} from './store/timers.js';
import { untilStart } from './TodayCommand.jsx';

const LivePillPopup = lazy(() => import('./LivePillPopup.jsx'));

/** Format remaining seconds as `m:ss` or `h:mm:ss`. */
export function formatLiveClock(seconds) {
  const s = Math.max(0, Math.round(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(r).padStart(2, '0')}` : `${m}:${String(r).padStart(2, '0')}`;
}

/** Order timers soonest-ending first so the compact pill leads with what rings next. */
export function sortTimersSoonest(timers, nowMs) {
  return [...(timers || [])].sort((a, b) => remaining(a, nowMs) - remaining(b, nowMs));
}

/**
 * Pure presentation for `/__states` and tests:
 * Renders the Dynamic Island-style capsule in the shell bar (or nothing when
 * idle) plus an optional Base UI Popover with opaque surface and 44px controls.
 */
export function LivePillView({
  mode = 'idle', // 'idle' | 'timer' | 'drop' | 'trip'
  label = '',
  clock = '',
  done = false,
  timers = [],
  nowMs = 0,
  drop = null,
  trip = null,
  expanded = false,
  onToggle,
  onClose,
  onOpenRoute,
  onPause,
  onResume,
  onAddMinute,
  onStop,
}) {
  const triggerRef = useRef(null);
  const prevExpanded = useRef(expanded);
  const skipFocusReturn = useRef(false);

  useEffect(() => {
    const wasExpanded = prevExpanded.current;
    prevExpanded.current = expanded;
    if (wasExpanded && !expanded && !skipFocusReturn.current) {
      const active = globalThis.document?.activeElement;
      if (!active || active === globalThis.document?.body) {
        triggerRef.current?.focus?.();
      }
    }
    skipFocusReturn.current = false;
  }, [expanded]);

  if (mode === 'idle') return null;

  const accessibleLabel = clock ? `${label} ${clock}` : label;

  return (
    <div className="live-pill-wrap">
      <button
        ref={triggerRef}
        type="button"
        className={`live-pill is-${mode}${done ? ' is-done' : ''}`}
        aria-label={accessibleLabel}
        aria-expanded={expanded}
        aria-haspopup="dialog"
        onClick={onToggle}
      >
        <span className="live-pill-dot" aria-hidden="true" />
        <span className="live-pill-label">{label}</span>
        {clock && (
          <>
            {' '}
            <span className="live-pill-clock" role="timer" aria-live="off">
              {clock}
            </span>
          </>
        )}
      </button>

      {expanded && (
        <Suspense fallback={null}>
          <LivePillPopup
            anchor={triggerRef}
            timers={timers}
            nowMs={nowMs}
            drop={drop}
            trip={trip}
            formatClock={formatLiveClock}
            onClose={(reason) => (onClose || onToggle)?.(reason)}
            onOpenRoute={(path) => {
              skipFocusReturn.current = true;
              onOpenRoute?.(path);
            }}
            onPause={onPause}
            onResume={onResume}
            onAddMinute={onAddMinute}
            onStop={onStop}
          />
        </Suspense>
      )}
    </div>
  );
}

const DROP_LEAD_MS = 1_800_000;
const DROP_TAIL_MS = 120_000;
const TRIP_LEAD_MS = 10_800_000;
const MAX_TIMEOUT_MS = 2_147_483_647;

/**
 * Ambient Live Pill in Shell top bar (Wave A UX):
 * Replaces the separate bottom TimerTray and surfaces running cook timers,
 * imminent Date Night drops, and active Trip legs from the shared live store.
 */
export default function LivePill() {
  const timers = useTimers();
  const { nextDrop, tripHero } = useLiveState();
  const [expanded, setExpanded] = useState(false);
  const [wakeNow, setWakeNow] = useState(() => clockNow());
  const navigate = useNavigate();

  // Hydrate board drop state when visible; no 60s /api/home poll.
  useEffect(() => {
    hydrateLiveDropOnce();
  }, []);

  const hasTimers = timers.length > 0;
  const dropMs = nextDrop?.drop_at_utc ? Date.parse(nextDrop.drop_at_utc) : NaN;
  const tripMs = tripHero?.kind === 'trip' && tripHero?.starts_at ? Date.parse(tripHero.starts_at) : NaN;
  const dropDue = !Number.isNaN(dropMs) && dropMs - wakeNow >= -DROP_TAIL_MS && dropMs - wakeNow <= DROP_LEAD_MS;
  const tripDue = !Number.isNaN(tripMs) && tripMs - wakeNow >= 0 && tripMs - wakeNow < TRIP_LEAD_MS;
  const activeClock = hasTimers || dropDue || tripDue;

  // Schedule a single wakeup timer for the next live window transition (drop/trip entering window or drop expiring)
  // so distant drops don't keep a 1s clock running while idle.
  useEffect(() => {
    const cur = clockNow();
    const curDropDue = !Number.isNaN(dropMs) && dropMs - cur >= -DROP_TAIL_MS && dropMs - cur <= DROP_LEAD_MS;
    const curTripDue = !Number.isNaN(tripMs) && tripMs - cur >= 0 && tripMs - cur < TRIP_LEAD_MS;
    if (curDropDue !== dropDue || curTripDue !== tripDue) {
      const id = globalThis.setTimeout(() => setWakeNow(clockNow()), 0);
      return () => globalThis.clearTimeout(id);
    }
    const candidates = [];
    let expiringDrop = false;
    if (!Number.isNaN(dropMs)) {
      if (cur < dropMs - DROP_LEAD_MS) candidates.push(dropMs - DROP_LEAD_MS - cur + 50);
      else if (cur <= dropMs + DROP_TAIL_MS) {
        candidates.push(dropMs + DROP_TAIL_MS - cur + 50);
        expiringDrop = true;
      }
    }
    if (!Number.isNaN(tripMs) && cur < tripMs) {
      const tripStart = tripMs - TRIP_LEAD_MS;
      if (cur < tripStart) candidates.push(tripStart - cur + 50);
      else candidates.push(tripMs - cur + 50);
    }
    if (!candidates.length) return undefined;
    const wait = Math.max(10, Math.min(Math.min(...candidates), MAX_TIMEOUT_MS));
    const id = globalThis.setTimeout(() => {
      if (expiringDrop) hydrateLiveDropOnce({ force: true });
      setWakeNow(clockNow());
    }, wait);
    return () => globalThis.clearTimeout(id);
  }, [dropMs, tripMs, wakeNow, dropDue, tripDue]);

  // Only subscribe to ticking clock when there is an active live item inside its window.
  return activeClock ? (
    <LivePillClocked
      timers={timers}
      nextDrop={nextDrop}
      homeHero={tripHero}
      expanded={expanded}
      setExpanded={setExpanded}
      onOpenRoute={(path) => {
        setExpanded(false);
        navigate(path);
      }}
    />
  ) : null;
}

function LivePillClocked({ timers, nextDrop, homeHero, expanded, setExpanded, onOpenRoute }) {
  const nowMs = useNow();

  useEffect(() => {
    for (const t of timers) {
      if (!t.done && t.endsAt != null && remaining(t, nowMs) === 0 && markDone(t.id)) {
        raiseLocal({ id: `timer-${t.id}`, level: 'now', section: 'kitchen', title: 'Timer done', detail: t.name });
        try { globalThis.navigator?.vibrate?.([200, 100, 200]); } catch { /* not every phone */ }
      }
    }
  }, [timers, nowMs]);

  const orderedTimers = sortTimersSoonest(timers, nowMs);
  const dropMs = nextDrop?.drop_at_utc ? Date.parse(nextDrop.drop_at_utc) : NaN;
  const dropGapS = Number.isNaN(dropMs) ? null : Math.round((dropMs - nowMs) / 1000);
  const dropLive = dropGapS != null && dropGapS >= -120 && dropGapS <= 1800 ? nextDrop : null;

  const tripSoon = homeHero?.kind === 'trip' && homeHero?.starts_at ? untilStart(homeHero.starts_at, nowMs) : '';
  const tripLive = tripSoon ? homeHero : null;

  let mode = 'idle';
  let label = '';
  let clock = '';
  let done = false;

  if (orderedTimers.length > 0) {
    mode = 'timer';
    const lead = orderedTimers[0];
    const left = remaining(lead, nowMs);
    done = lead.done || left === 0;
    label = orderedTimers.length > 1 ? `${orderedTimers.length} timers` : lead.name;
    clock = done ? 'Time' : formatLiveClock(left);
  } else if (dropLive) {
    mode = 'drop';
    label = dropLive.restaurant_name || 'Drop';
    clock = dropGapS <= 0 ? 'Now' : formatLiveClock(dropGapS);
  } else if (tripLive) {
    mode = 'trip';
    label = tripLive.title;
    clock = tripSoon;
  }

  return (
    <LivePillView
      mode={mode}
      label={label}
      clock={clock}
      done={done}
      timers={orderedTimers}
      nowMs={nowMs}
      drop={dropLive}
      trip={tripLive}
      expanded={expanded}
      onToggle={() => setExpanded((v) => !v)}
      onClose={() => setExpanded(false)}
      onOpenRoute={onOpenRoute}
      onPause={(id) => pauseTimer(id)}
      onResume={(id) => resumeTimer(id)}
      onAddMinute={(id) => { clearLocal(`timer-${id}`); addMinute(id); }}
      onStop={(id) => {
        clearLocal(`timer-${id}`);
        dismissTimer(id);
        if (timers.length <= 1) setExpanded(false);
      }}
    />
  );
}
