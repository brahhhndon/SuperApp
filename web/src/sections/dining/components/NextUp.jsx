import { clockAt, dayDate, twelveHour } from '../../../shared/time.js';
import StatusPill from '../../../shared/StatusPill.jsx';
import { useNow } from '../../../shared/store/clock.js';
import { LaunchLink } from './DiningNav.jsx';

/**
 * The single most time-critical thing, named at the top.
 *
 * Five panels stack below this and four of them are about the same moment: a
 * drop is coming, a drop has passed and needs checking, an alarm exists for it,
 * a night was queued to scan. Each is a good panel. Together they are a page
 * you have to read in full to learn whether anything needs doing today, which
 * is the opposite of what a tracker is for.
 *
 * So this says one thing, in the order the day actually demands it, and links
 * to the panel that already handles it. It deliberately does not duplicate any
 * of them — no forms, no actions, no second way to record a check. A summary
 * that grows buttons becomes a fifth panel about the same moment.
 *
 * One link is the exception (2027-01-01): a release within twelve hours offers
 * the Launch countdown, which was a tab of its own until then, and the line
 * stands at the top of the screen instead of under the calendar.
 */

/**
 * Minutes until an alarm's drop, or null if it is not a time. From `drop_at_utc`, the
 * instant: `drop_at` is New York's wall clock with no zone, which a phone elsewhere
 * reads as its own, so a drop 30 minutes off in Mexico City said 90 (review,
 * 2026-11-15). An answer without it (an older server) falls back to `drop_at`.
 */
function minutesUntil(alarm, now) {
  const at = new Date(alarm.drop_at_utc || alarm.drop_at);
  if (Number.isNaN(at.getTime())) return null;
  return Math.round((at.getTime() - now.getTime()) / 60000);
}

/**
 * The restaurant the Launch countdown can count down to, or null: one still to open, with a
 * booking page to go to (Launch leaves the others out, and would show another place's instead).
 */
function launchFor(alarm, now) {
  const ahead = new Date(alarm.drop_at_utc || alarm.drop_at) > now;
  return ahead && alarm.has_link !== false && alarm.restaurant_id != null ? alarm.restaurant_id : null;
}

/**
 * What matters most right now, or null.
 *
 * The order is the point, and it is an order of *irreversibility*: a drop you
 * can still be present for outranks one that has already happened, because the
 * first is an opportunity with a deadline and the second is bookkeeping that
 * will keep.
 */
export function nextUp({ alarms, dropChecks, plans }, now = new Date()) {
  // `status.alarms` is what Google already holds; `status.pending` is what
  // would be written on the next sync. Before a first sync only the second
  // exists — and `alarms.alarms || alarms.pending` does not express that,
  // because an empty array is truthy in JavaScript and shadows the fallback.
  // AlarmsPanel gets this right with a length check; this did not.
  const written = (alarms && alarms.alarms) || [];
  const waiting = (alarms && alarms.pending) || [];
  const live = written.length ? written : waiting;

  // 1. A drop within the next twelve hours. The only thing here with a deadline.
  const soon = live
    .map((alarm) => ({ alarm, mins: minutesUntil(alarm, now) }))
    .filter((row) => row.mins !== null && row.mins >= -15 && row.mins <= 12 * 60)
    .sort((a, b) => a.mins - b.mins)[0];
  if (soon) {
    const { alarm, mins } = soon;
    // The same boundary as `urgent` below. With one at `< 60` and the other at
    // `<= 60`, a drop exactly an hour out was styled as urgent and worded as a
    // clock time — two answers to the same question on one line.
    const when = mins <= 0 ? 'now'
      : mins <= 60 ? `in ${mins} min`
      : `at ${clockAt(alarm.drop_at)}`;
    return {
      kind: 'drop',
      urgent: mins <= 60,
      text: `${alarm.restaurant_name} opens ${when}`,
      restaurant: alarm.restaurant_name,
      detail: alarm.drop_label || alarm.target_labels || '',
      launch: launchFor(alarm, now),
    };
  }

  // 2. A drop that has passed with nothing recorded against it. Bookkeeping,
  //    but it is the only thing that can settle a disputed release time.
  if (dropChecks && dropChecks.length) {
    const n = dropChecks.length;
    return {
      kind: 'check',
      urgent: false,
      text: `${n} drop${n === 1 ? '' : 's'} to confirm`,
      detail: dropChecks.map((row) => row.name).filter(Boolean).slice(0, 3).join(', '),
    };
  }

  // 3. The next night out. Not urgent, and the reason the rest of this exists.
  // Today on this device, not in UTC: `toISOString()` is tomorrow from 8pm
  // in New York, which dropped tonight's own table from this line.
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  const upcoming = (plans || [])
    .filter((plan) => plan.date && plan.date >= today)
    .sort((a, b) => a.date.localeCompare(b.date))[0];
  if (upcoming) {
    return {
      kind: 'plan',
      urgent: false,
      text: `Next night out: ${upcoming.display_name || upcoming.custom_name || 'planned'}`,
      detail: upcoming.date === today ? 'Tonight' : dayDate(upcoming.date, now),
    };
  }

  return null;
}

/* What kind of thing this is, as a status: a drop inside the hour needs you
   (warning, as a missed drop is); a drop to confirm is bookkeeping; a planned
   night is settled (the same "Planned" blue as the calendar). */
const KIND = {
  soon: { tone: 'warning', children: 'Drop soon' },
  drop: { tone: 'neutral', children: 'Drop' },
  check: { tone: 'neutral', children: 'To confirm' },
  plan: { tone: 'info', icon: 'check', children: 'Planned' },
};

/**
 * The drop path doing nothing, said where it is seen. Alarms, the Launch pad
 * and the release pushes all start from a starred restaurant or a planned
 * night; with neither, nothing is armed, and the only place that said so was
 * a folded panel (2026-11-14: none of the restaurants checked live was starred).
 */
export function idleNote(alarms) {
  if (!alarms || !alarms.idle) return null;
  return 'No drop alarms are set: nothing is starred or planned, so no alarm, Launch pad countdown or release push is armed.';
}

/** `near`: true draws only a release within twelve hours, false only the rest. The screen has a place for each. */
export default function NextUp({ alarms, dropChecks, plans, near, go }) {
  // The app's one clock, corrected by the server's, read once a minute.
  const nowMs = useNow({ every: 60000 });
  const first = nextUp({ alarms, dropChecks, plans }, new Date(nowMs));
  const item = first && (first.kind === 'drop') === near ? first : null;
  const idle = near ? null : idleNote(alarms);
  if (!item && !idle) return null;

  return (
    <>
      {item && (
        <div className={`dn-nextup${item.urgent ? ' urgent' : ''}`} role="status">
          <StatusPill className="dn-nextup-kind" {...KIND[item.kind === 'drop' && item.urgent ? 'soon' : item.kind]} />
          <strong>{item.text}</strong>
          {item.detail && <span className="dn-nextup-detail">{twelveHour(item.detail)}</span>}
          {item.launch != null && <LaunchLink restaurantId={item.launch} name={item.restaurant} go={go} />}
        </div>
      )}
      {idle && <p className="dn-flag" role="note">{idle}</p>}
    </>
  );
}
