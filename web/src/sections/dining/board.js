// The airport board's pure parts (docs/specs/date-night.md, "Statuses",
// "Countdown", "Phone"): how each status looks, the countdown's three tiers,
// the Drops list's groups, the Nights agenda's weeks, and when Drop mode
// opens. The server decides each target's status (apps/dining/app/services/
// board.py `status_of`); this file only draws it.

import { twelve } from '../../shared/time.js';

export const NY = 'America/New_York';

/** Each status: word, StatusPill tone and look, and an icon. Never color alone. */
export const STATUS_LOOK = {
  planned: { label: 'Planned', tone: 'neutral', look: 'tint', icon: null },
  upcoming: { label: 'Upcoming', tone: 'neutral', look: 'outline', icon: null },
  be_ready: { label: 'Be ready', tone: 'accent', look: 'fill', icon: 'clock' },
  live: { label: 'Live', tone: 'accent', look: 'tint', icon: 'spark' },
  booked: { label: 'Booked', tone: 'good', look: 'tint', icon: 'check' },
  missed: { label: 'Missed', tone: 'warning', look: 'tint', icon: null },
  notify_on: { label: 'Notify on', tone: 'info', look: 'outline', icon: 'bell' },
  check_rule: { label: 'Check rule', tone: 'neutral', look: 'dashed', icon: null },
};

export const STATUS_ORDER = Object.keys(STATUS_LOOK);

/** Whether a booking link is a Resy page, the one site whose calendar answers for many nights at once. */
export const isResy = (url) => /resy\.com\/cities\//i.test(url || '');

/**
 * Whether the app knows when a restaurant releases a night, so that a star
 * means an alarm: the server's rule (booking_window.py `has_release_rule`).
 */
export function hasReleaseRule(r) {
  if (r.drop_hour === null || r.drop_hour === undefined) return false;
  if (r.drop_type === 'rolling') return r.days_out !== null && r.days_out !== undefined;
  return r.drop_type === 'monthly_1' || r.drop_type === 'monthly_15';
}

// Made once each. Building an Intl formatter costs far more than using one, and
// every row on the board asked for several on every tick of the clock.
const clocks = new Map();
function clockFormat(timeZone) {
  let made = clocks.get(timeZone);
  if (!made) {
    made = new Intl.DateTimeFormat('en-US', {
      timeZone, weekday: 'short', hour: 'numeric', minute: '2-digit', hourCycle: 'h23', timeZoneName: 'short',
    });
    clocks.set(timeZone, made);
  }
  return made;
}

function parts(ms, timeZone) {
  const out = {};
  clockFormat(timeZone).formatToParts(new Date(ms)).forEach((p) => { out[p.type] = p.value; });
  return out;
}

/** "10:00am" in a zone, and its weekday and short zone name. */
export function clockIn(ms, timeZone = NY) {
  const p = parts(ms, timeZone);
  const hour = Number(p.hour) % 24;
  return { clock: twelve(hour, Number(p.minute), false), weekday: p.weekday, zone: p.timeZoneName };
}

// Asked again only when the device's offset moves (a flight, daylight saving).
let device = { offset: null, zone: NY };
function deviceZone() {
  const offset = new Date().getTimezoneOffset();
  if (device.offset !== offset) {
    let zone = NY;
    try {
      zone = Intl.DateTimeFormat().resolvedOptions().timeZone || NY;
    } catch { /* New York, then */ }
    device = { offset, zone };
  }
  return device.zone;
}

const pad = (n) => String(n).padStart(2, '0');

/**
 * The countdown's tiers (the spec's "Countdown"):
 *   more than a day   "Fri 10:00am ET · 1d 14h"
 *   within a day      "10:00am · 2h 14m"
 *   the last hour     main "14:32" (ticking), sub "10:00am ET"
 *   from the drop     "Open now", sub the clock time
 * Outside New York the device's own clock is added: "10:00am ET · 9:00am CST".
 * `zone` is the device's time zone, passed in tests.
 */
export function countdown(dropMs, nowMs, zone = deviceZone()) {
  const left = Math.floor((dropMs - nowMs) / 1000);
  const ny = clockIn(dropMs, NY);
  const here = clockIn(dropMs, zone);
  const local = here.clock !== ny.clock || here.weekday !== ny.weekday ? ` · ${here.clock} ${here.zone}` : '';
  const at = `${ny.clock} ET${local}`;
  if (left <= 0) return { tier: 'past', main: 'Open now', sub: at, label: `Open since ${at}` };
  const days = Math.floor(left / 86400);
  const hours = Math.floor((left % 86400) / 3600);
  const minutes = Math.floor((left % 3600) / 60);
  const seconds = left % 60;
  if (left > 86400) {
    return { tier: 'days', main: `${ny.weekday} ${at} · ${days}d ${hours}h`, sub: '',
      label: `Opens ${ny.weekday} ${at}, in ${days} days ${hours} hours` };
  }
  if (left > 3600) {
    return { tier: 'hours', main: `${ny.clock}${local ? ` ET${local}` : ''} · ${hours}h ${pad(minutes)}m`, sub: '',
      label: `Opens ${at}, in ${hours} hours ${minutes} minutes` };
  }
  return { tier: 'hour', main: `${pad(minutes)}:${pad(seconds)}`, sub: at,
    label: `Opens ${at}, in ${minutes} minutes ${seconds} seconds` };
}

/**
 * What a screen reader is told, and only at the spec's thresholds: T−15, T−2
 * and T−0. `prev` and `next` are seconds left before and after a tick; null
 * when no threshold was crossed.
 */
export function announcement(prev, next, name) {
  if (prev == null || next == null) return null;
  if (prev > 900 && next <= 900 && next > 120) return `${name} opens in 15 minutes.`;
  if (prev > 120 && next <= 120 && next > 0) return `${name} opens in 2 minutes.`;
  if (prev > 0 && next <= 0) return `${name} is open now.`;
  return null;
}

// en-CA writes YYYY-MM-DD.
const NY_DATE = new Intl.DateTimeFormat('en-CA', { timeZone: NY, year: 'numeric', month: '2-digit', day: '2-digit' });
const NY_SECOND = new Intl.DateTimeFormat('en-US', {
  timeZone: NY, hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
});

function nyDate(ms) {
  return NY_DATE.format(new Date(ms));
}

const WEEKDAY = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTH = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

function dayLabel(iso) {
  const [y, m, d] = iso.split('-').map(Number);
  const date = new Date(Date.UTC(y, m - 1, d));
  return `${WEEKDAY[date.getUTCDay()]} ${MONTH[m - 1]} ${d}`;
}

const AFTER = new Set(['booked', 'missed', 'notify_on']);

/**
 * The Drops list: Now (live and be ready), Today, Tomorrow, then each day,
 * sorted by drop time; what is past and answered last, under "After the drop".
 */
export function groupDrops(targets, nowMs) {
  const today = nyDate(nowMs);
  const tomorrow = nyDate(nowMs + 86400000);
  const groups = new Map();
  const put = (id, label, t) => {
    if (!groups.has(id)) groups.set(id, { id, label, targets: [] });
    groups.get(id).targets.push(t);
  };
  const sorted = [...(targets || [])].sort((a, b) => Date.parse(a.drop_at_utc) - Date.parse(b.drop_at_utc));
  const now = sorted.filter((t) => t.status === 'live' || t.status === 'be_ready');
  now.forEach((t) => put('now', 'Now', t));
  const ahead = sorted.filter((t) => !now.includes(t) && !AFTER.has(t.status) && Date.parse(t.drop_at_utc) > nowMs);
  ahead.forEach((t) => {
    const day = nyDate(Date.parse(t.drop_at_utc));
    if (day === today) put('today', 'Today', t);
    else if (day === tomorrow) put('tomorrow', 'Tomorrow', t);
    else put(day, dayLabel(day), t);
  });
  sorted.filter((t) => !now.includes(t) && !ahead.includes(t)).forEach((t) => put('after', 'After the drop', t));
  const order = [...groups.values()];
  const after = order.filter((g) => g.id === 'after');
  return [...order.filter((g) => g.id !== 'after'), ...after];
}

/** The Nights agenda by week ("Week of Sun Nov 15"), optionally winnable only. */
export function nightsByWeek(nights, winnableOnly = false) {
  const weeks = new Map();
  (nights || []).filter((n) => !winnableOnly || n.winnable > 0).forEach((n) => {
    if (!weeks.has(n.week_of)) weeks.set(n.week_of, { id: n.week_of, label: `Week of ${dayLabel(n.week_of)}`, nights: [] });
    weeks.get(n.week_of).nights.push(n);
  });
  return [...weeks.values()];
}

/** "Sat 11/22 · 2 · 6:00–8:00pm", the row's middle line. */
export function targetLine(t) {
  const first = t.nights?.find((n) => n.date === t.night) || t.nights?.[0];
  let when = '';
  if (first) {
    const [, m, d] = first.date.split('-').map(Number);
    when = `${first.label.split(' ')[0]} ${m}/${d}`;
  }
  const more = (t.nights?.length || 0) > 1 ? ` +${t.nights.length - 1}` : '';
  return [when + more, String(t.party), t.window_label].filter(Boolean).join(' · ');
}

/**
 * The target Drop mode should open on by itself: the app is open, a drop
 * with a link is within the last two minutes before it (or up to ten after,
 * unanswered), and it was not put away. The soonest wins.
 */
export function dueForDropMode(targets, nowMs, dismissed = new Set(), leadSeconds = 120) {
  const due = (targets || []).filter((t) => {
    if (!t.link?.url || t.answered || dismissed.has(t.key)) return false;
    const left = (Date.parse(t.drop_at_utc) - nowMs) / 1000;
    return left <= leadSeconds && left > -600;
  });
  due.sort((a, b) => Date.parse(a.drop_at_utc) - Date.parse(b.drop_at_utc));
  return due[0] || null;
}

/** The drop a link asked for: `#board?drop=12` (the T−2 push) is restaurant 12's soonest unanswered. */
export function dropOf(hash, targets) {
  const m = /[?&]drop=([\w-]+)/.exec(String(hash || ''));
  if (!m) return null;
  const list = targets || [];
  const byKey = list.find((t) => t.key === m[1]);
  if (byKey) return byKey;
  const id = Number(m[1]);
  return list.filter((t) => t.restaurant_id === id && !t.answered)
    .sort((a, b) => Date.parse(a.drop_at_utc) - Date.parse(b.drop_at_utc))[0] || null;
}

/** The other drops in the same minute: Drop mode's backups. */
export function sameMinute(target, targets) {
  if (!target) return [];
  const minute = Math.floor(Date.parse(target.drop_at_utc) / 60000);
  return (targets || []).filter((t) => t.key !== target.key && !t.answered
    && Math.floor(Date.parse(t.drop_at_utc) / 60000) === minute);
}

/** "10:00:41", this device's corrected clock in New York: when a table was seen gone. */
export function goneAt(nowMs) {
  const p = {};
  NY_SECOND.formatToParts(new Date(nowMs)).forEach((x) => { p[x.type] = x.value; });
  return `${pad(Number(p.hour) % 24)}:${p.minute}:${p.second}`;
}
