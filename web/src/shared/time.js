/**
 * Clock times as the app writes them: "8:00pm", "7:30pm", "12:00am (midnight)".
 * One way, everywhere (2026-10-29): 12-hour, lowercase, no space, and
 * always the minutes; twelve o'clock on its own also says "(midnight)" or
 * "(noon)", but not inside a range ("12:00–2:00pm"). Before this NYC and Date Night wrote "8:00 PM" beside Home's
 * "8pm". core/clock.py is the same rule for the server; the tests hold the two
 * to the same examples. A time input still needs "HH:MM".
 */

const WORDS = { am: 'midnight', pm: 'noon' };

/** An hour and minute: (20, 0) -> "8:00pm", (12, 0) -> "12:00pm (noon)"; without `words`, "12:00pm". */
export function twelve(hour, minute = 0, words = true) {
  const h = ((hour % 24) + 24) % 24;
  const half = h < 12 ? 'am' : 'pm';
  const out = `${h % 12 || 12}:${String(minute).padStart(2, '0')}${half}`;
  return words && minute === 0 && h % 12 === 0 ? `${out} (${WORDS[half]})` : out;
}

/** A Date's clock on this device: "7:30pm". */
export function clockAt(at) {
  const d = new Date(at);
  return Number.isNaN(d.getTime()) ? '' : twelve(d.getHours(), d.getMinutes());
}

const MERIDIEM = String.raw`(am|pm|a\.m\.|p\.m\.)(?![a-z])`;

// A 24-hour time: a two-digit hour ("09:00", "19:15") or any hour from 13.
// Not inside an ISO stamp (nor its zone, "…T02:40:00-04:00"), not followed by seconds ("nightly at 04:30: saved
// events" is punctuation, Oct 29), not already am/pm, and not the start of a
// range whose end says am/pm ("10:00–11:00pm"). A bare "8:30" is left alone:
// in the research it is usually already evening ("seatings Mon 1:30, 4:30,
// 8:30pm"). The research's "13:00h" and "13:00 hrs" lose the "h".
const CLOCK_24 = /(?<![\dT:.])(?<!:\d\d:\d\d[+-])(?<!\d\d\d[+-])(\d{1,2}):([0-5]\d)(?!\d|:\d)(?!\s?(?:am|pm|a\.m\.|p\.m\.))(?!\s*[–-]\s*\d{1,2}(?::\d\d)?\s?(?:am|pm|a\.m\.|p\.m\.))(\s?h(?:rs?)?\b)?/gi;
// "7-9pm", "11:30–1pm": the first time takes the second's half of the day
// unless that would put it after the second.
const RANGE_12 = new RegExp(String.raw`(?<![\d:.])(\d{1,2})(?::([0-5]\d))?(\s*[–-]\s*)(\d{1,2})(?::([0-5]\d))?\s?` + MERIDIEM, 'gi');
const CLOCK_12 = new RegExp(String.raw`(?<![\d:.])(\d{1,2})(?::([0-5]\d))?\s?` + MERIDIEM, 'gi');
// Twelve o'clock standing alone: not an end or start of a range, not already named.
const TWELVE_SHARP = /(?<![–-]\s?)(?<![\d:])12:00(am|pm)(?!\s*[–-]\s*\d)(?!\s*\((?:noon|midnight)\))/g;

const isPm = (meridiem) => meridiem.toLowerCase().startsWith('p');

/**
 * A moment as the app writes it: "Oct 22, 1:26pm". The browser's own
 * toLocaleString wrote "10/22/2026, 1:26:17 PM" on the Speed page beside
 * "Oct 22, 6:10pm" on the AI log (iPhone simulator walk, Oct 29).
 */
export function shortMoment(at) {
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return at;
  return `${d.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}, ${twelve(d.getHours(), d.getMinutes())}`;
}

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
export const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/**
 * A calendar day as the app writes it: "Sat Oct 24", and "Sat Jan 2, 2027"
 * when it is not this year. Takes "YYYY-MM-DD", or an ISO stamp whose date it
 * reads as written (no zone conversion, so a night never shows as the day
 * before). Date Night said "2026-10-24" beside "Sat Oct 24" (section audit,
 * 2026-11-06). core/clock.py `day` is the same rule; tests/clock_examples.json
 * holds both to it. Anything that is not a date comes back as it was.
 */
export function dayDate(iso, today = new Date()) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(typeof iso === 'string' ? iso : '');
  if (!m) return iso ?? '';
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const at = new Date(y, mo - 1, d);
  if (at.getMonth() !== mo - 1) return iso;
  const thisYear = typeof today === 'string' ? Number(today.slice(0, 4)) : today.getFullYear();
  const out = `${WEEKDAYS[at.getDay()]} ${MONTHS[mo - 1]} ${d}`;
  return y === thisYear ? out : `${out}, ${y}`;
}

/** Text someone else wrote, with every time it is sure of written the app's way. */
export function twelveHour(text) {
  if (typeof text !== 'string' || !text) return text;
  return text
    .replace(CLOCK_24, (whole, hh, mm, h) => {
      const hour = Number(hh);
      if (hour > 23) return whole;
      if (hh.length < 2 && hour < 13 && !h) return whole;
      return twelve(hour, Number(mm), false);
    })
    .replace(RANGE_12, (whole, a, am, sep, b, bm, meridiem) => {
      const h1 = Number(a);
      const h2 = Number(b);
      if (h1 < 1 || h1 > 12 || h2 < 1 || h2 > 12) return whole;
      const pm = isPm(meridiem);
      const end = (h2 % 12) + (pm ? 12 : 0);
      let start = (h1 % 12) + (pm ? 12 : 0);
      const m1 = Number(am || 0);
      const m2 = Number(bm || 0);
      if (start * 60 + m1 > end * 60 + m2) start = (start + 12) % 24;
      let first = twelve(start, m1, false);
      if ((start < 12) === (end < 12)) first = first.slice(0, -2);
      return `${first}${sep}${twelve(end, m2, false)}`;
    })
    .replace(CLOCK_12, (whole, hh, mm, meridiem, offset, all) => {
      const hour = Number(hh);
      if (hour < 1 || hour > 12) return whole;
      const out = twelve((hour % 12) + (isPm(meridiem) ? 12 : 0), Number(mm || 0), false);
      // "Doors at 7 p.m. Bring cash": the "p.m." was also the sentence's
      // stop. A time on its own ("9 a.m.") has no sentence to end.
      const before = all.slice(0, offset);
      const rest = all.slice(offset + whole.length);
      return meridiem.endsWith('.') && before.trim() && (!rest.trim() || /^\s+[A-Z]/.test(rest)) ? `${out}.` : out;
    })
    .replace(TWELVE_SHARP, (whole, half) => `${whole} (${WORDS[half]})`);
}

/**
 * A stop's Time column for display. Notion's Time column is a clock: a bare
 * "9:00" there is 9am, and the server reads it so (apps/trip/hours.py
 * stop_window), which is when its alerts ring. twelveHour leaves a bare
 * single-digit "9:00" alone because in prose "8:30" is often already evening;
 * here it is shown from the server's reading (`starts`, minutes after
 * midnight), so the screen and the alert always agree. The Plan said "9:00"
 * on Oct 26.
 */
export function timeColumn(text, starts) {
  const t = twelveHour(text);
  const trimmed = typeof t === 'string' ? t.trim() : '';
  const bare = /^(~?)\s*(\d{1,2}):([0-5]\d)$/.exec(trimmed);
  if (bare && starts != null) {
    const m = ((starts % 1440) + 1440) % 1440;
    return `${bare[1]}${twelve(Math.floor(m / 60), m % 60)}`;
  }
  // No reading from the server (an older copy): the column is a clock all the same.
  if (bare && Number(bare[2]) < 24) return `${bare[1]}${twelve(Number(bare[2]), Number(bare[3]))}`;
  if (trimmed) return trimmed;
  if (starts == null) return '';
  const m = ((starts % 1440) + 1440) % 1440;
  return twelve(Math.floor(m / 60), m % 60);
}

