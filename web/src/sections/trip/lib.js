/**
 * The trip section's pure helpers: labels, dates, and freshness.
 *
 * Kept out of the components so they can be tested without rendering, and
 * because two of them are the kind of thing that is wrong by a day without
 * anyone noticing.
 */

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/**
 * `"2026-10-23"` as a local calendar date.
 *
 * `new Date("2026-10-23")` is midnight **UTC**, which in New York is the
 * evening of the 22nd — so every day of the trip would be labeled a day
 * early. Built from its parts, it is the date it says.
 */
export function localDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '');
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

export function dayLabel(iso) {
  const d = localDate(iso);
  if (!d) return '';
  return `${WEEKDAYS[d.getDay()]} ${MONTHS[d.getMonth()]} ${d.getDate()}`;
}

export function tripRange(trip) {
  if (!trip?.start) return '';
  if (!trip.end || trip.end === trip.start) return dayLabel(trip.start);
  return `${dayLabel(trip.start)} – ${dayLabel(trip.end)}`;
}

/** "10 days to go", "Tomorrow", "Day 3 of 11", "Over". */
export function countdown(trip, todayIso) {
  if (!trip?.start || !todayIso) return '';
  const today = localDate(todayIso);
  const start = localDate(trip.start);
  const end = localDate(trip.end || trip.start);
  const day = 24 * 60 * 60 * 1000;
  const until = Math.round((start - today) / day);
  if (until > 1) return `${until} days to go`;
  if (until === 1) return 'Tomorrow';
  const length = Math.round((end - start) / day) + 1;
  const into = Math.round((today - start) / day) + 1;
  if (into <= length) return `Day ${into} of ${length}`;
  return 'Over';
}

/**
 * When a sync happened, said the way a person would.
 *
 * The stamp is UTC with a `Z` (`2026-10-13T14:02:11Z`), written by SQLite in
 * the database's own words, so it parses unambiguously.
 */
export function ago(stamp, now = new Date()) {
  if (!stamp) return 'never';
  const then = new Date(stamp);
  if (Number.isNaN(then.getTime())) return 'never';
  const minutes = Math.round((now - then) / 60000);
  if (minutes < 1) return 'just now';
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? 'yesterday' : `${days} days ago`;
}

/* A sync older than this is redone on opening the section. Long enough that
   switching tabs does not hit Notion, short enough that an edit made in
   Notion over lunch is there by the evening. */
export const STALE_MINUTES = 30;

export function isStale(stamp, now = new Date(), minutes = STALE_MINUTES) {
  if (!stamp) return true;
  const then = new Date(stamp);
  if (Number.isNaN(then.getTime())) return true;
  return now - then > minutes * 60000;
}

/**
 * The research marks some values with emoji — a gold medal before "Must", a
 * star before "Standout". This app draws its own marks and carries no
 * pictographic emoji, so the word is kept and the picture dropped.
 */
export function plainLabel(value) {
  return String(value ?? '').replace(/\p{Extended_Pictographic}️?/gu, '').trim();
}

/* Booking state → what to call it and how loud to be. `tone` is a class
   suffix; the colors come from the shared status tokens. */
export const BOOKING = {
  late: { label: 'Past window', tone: 'critical' },
  due: { label: 'Due', tone: 'warning' },
  open: { label: 'Bookable now', tone: 'accent' },
  upcoming: { label: 'Later', tone: 'dim' },
  unknown: { label: 'No window', tone: 'dim' },
  opens: { label: 'Not yet', tone: 'dim' },
  pending: { label: 'Requested', tone: 'dim' },
  'sold-out': { label: 'Sold out', tone: 'quiet' },
  cancelled: { label: 'Canceled', tone: 'quiet' },
  booked: { label: 'Booked', tone: 'positive' },
  'none-needed': { label: 'No booking', tone: 'quiet' },
};

export const OPEN = {
  open: { label: 'Open', tone: 'positive' },
  closed: { label: 'Closed that day', tone: 'critical' },
  outside: { label: 'Outside hours', tone: 'warning' },
  'not-listed': { label: 'Day not listed', tone: 'warning' },
  conflict: { label: 'Sources disagree', tone: 'warning' },
  unknown: { label: 'Unchecked', tone: 'quiet' },
};

export function bookingOf(status) {
  return BOOKING[status] || BOOKING.unknown;
}

export function openOf(status) {
  return OPEN[status] || OPEN.unknown;
}

/** The worst opening-hours result among a stop's places, for its row marker. */
const OPEN_ORDER = ['closed', 'outside', 'not-listed', 'conflict', 'unknown', 'open'];

export function worstOpen(checks) {
  if (!Array.isArray(checks) || !checks.length) return null;
  return [...checks].sort(
    (a, b) => OPEN_ORDER.indexOf(a.status) - OPEN_ORDER.indexOf(b.status),
  )[0];
}

/* What an online check concluded, beside what Notion says. A finding is a
   proposal: the source's words are shown with it, and nothing is changed. */
export const FINDING = {
  problem: { label: 'Source disagrees', tone: 'critical' },
  resolves: { label: 'Source settles it', tone: 'positive' },
  agrees: { label: 'Source agrees', tone: 'positive' },
  unreadable: { label: 'Found, unreadable', tone: 'dim' },
  unsupported: { label: 'Unverified, ignored', tone: 'quiet' },
  'not-found': { label: 'Nothing found online', tone: 'quiet' },
  'no-results': { label: 'Search unavailable', tone: 'quiet' },
  error: { label: 'Check failed', tone: 'quiet' },
};

export const EVENT = {
  'on-plan': { label: 'On your plan', tone: 'positive' },
  'time-differs': { label: 'Time differs', tone: 'warning' },
  'date-differs': { label: 'Date differs', tone: 'warning' },
  'not-planned': { label: 'Not on your plan', tone: 'accent' },
};

export function findingOf(status) {
  return FINDING[status] || FINDING.error;
}

export function eventOf(status) {
  return EVENT[status] || EVENT['not-planned'];
}

/** "Checking 4 of 12…" while a run goes; null when nothing is running. */
export function runProgress(run, noun) {
  if (!run || run.state !== 'running') return null;
  if (!run.total) return `Starting…`;
  return `Checking ${Math.min(run.done + 1, run.total)} of ${run.total} ${noun}…`;
}

/** The one line a finished run leaves behind. */
export function runOutcome(run, now = new Date()) {
  if (!run || run.state === 'running') return '';
  if (run.state === 'failed') return `The last check failed: ${run.error || 'no reason given'}`;
  if (run.state === 'interrupted') return 'The last check was interrupted by a restart.';
  return `Checked ${ago(run.finished_at, now)}${run.summary ? ` — ${run.summary}` : ''}.`;
}

export function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch {
    return '';
  }
}


// ── On the ground ───────────────────────────────────────────────────────────

/** The phone's own date as YYYY-MM-DD — local, not UTC (see localDate). */
export function localIso(now = new Date()) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

export function minuteOf(now = new Date()) {
  return now.getHours() * 60 + now.getMinutes();
}

/**
 * Today's date and minute on the trip's clock, wherever the phone is.
 *
 * The server sends the trip's zone (Mexico City). On the morning of the flight
 * the phone is still on New York time, two hours ahead, and "next" must be
 * worked out on the clock the itinerary is written in. Falls back to the
 * phone's own clock if the browser cannot do zones.
 */
export function zonedNow(timeZone, now = new Date()) {
  if (timeZone) {
    try {
      const parts = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
        timeZone, year: 'numeric', month: '2-digit', day: '2-digit',
        hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
      }).formatToParts(now).map((p) => [p.type, p.value]));
      return { iso: `${parts.year}-${parts.month}-${parts.day}`,
        minute: (Number(parts.hour) % 24) * 60 + Number(parts.minute) };
    } catch {
      // An unknown zone name: the phone's own clock is the honest fallback.
    }
  }
  return { iso: localIso(now), minute: minuteOf(now) };
}

/** Is the trip happening on this date? */
export function tripActive(trip, todayIso) {
  return Boolean(trip?.start && todayIso >= trip.start && todayIso <= (trip.end || trip.start));
}

/** Booking statuses that mean the stop is not happening as planned. */
export const OFF_STATUSES = ['cancelled', 'sold-out'];

/**
 * What is happening now and what is next, by the phone's clock.
 *
 * `starts`/`ends` are minutes from midnight, from the server's reading of the
 * Time column. A stop with no readable time cannot be "now" or "next" — it is
 * shown in the day, not guessed into the card. Optional stops are passed over
 * for "next" while a planned one is coming: the card is for what you are
 * actually doing.
 */
export function nowAndNext(days, todayIso, minute) {
  const day = (days || []).find((d) => d.date === todayIso);
  // A canceled or sold-out stop is not happening: it stays in the day, struck
  // through, and never becomes "now" or "next".
  const on = (stops) => (stops || []).filter((s) => s.starts != null && !OFF_STATUSES.includes(s.booking?.status));
  const timed = on(day?.stops);
  // Last night's, still going after midnight, is now until it ends (review, Dec 24 2026).
  const lastNight = on((days || []).find((d) => d.date === dayAfter(todayIso, -1))?.stops)
    .filter((s) => minute < endOf(s) - 1440);
  const latest = (stops) => stops.sort((a, b) => b.starts - a.starts)[0] || null;
  const now = latest(timed.filter((s) => s.starts <= minute && minute < endOf(s))) || latest(lastNight);
  // Soonest first: days run in Notion's Order (plan.in_order), which is not
  // always the clock's, and "next" is the next by the clock.
  const later = timed.filter((s) => s.starts > minute && s !== now).sort((a, b) => a.starts - b.starts);
  const next = later.find((s) => !s.optional) || later[0] || null;
  return { now, next, minutesToNext: next ? next.starts - minute : null };
}

/** The date `n` days after `iso` (before, when negative). */
export function dayAfter(iso, n = 1) {
  const at = new Date(`${iso}T12:00:00Z`);
  if (Number.isNaN(at.getTime())) return '';
  at.setUTCDate(at.getUTCDate() + n);
  return at.toISOString().slice(0, 10);
}

/** When a stop ends, in minutes from its own day's midnight: past 1440 is the next morning. */
const endOf = (stop) => stop.ends ?? stop.starts + 60;

/** "in 40 min", "in 2 h 5 min". */
export function untilLabel(minutes) {
  if (minutes == null) return '';
  if (minutes < 60) return `in ${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `in ${h} h ${m} min` : `in ${h} h`;
}

/** Has this stop finished, by the phone's clock? */
export function isPast(stop, todayIso, minute) {
  if (!stop?.date) return false;
  if (stop.date > todayIso) return false;
  if (stop.date < todayIso) {
    const stillOn = stop.starts != null && stop.date === dayAfter(todayIso, -1) && minute < endOf(stop) - 1440;
    return !stillOn;
  }
  return stop.starts != null && minute >= endOf(stop);
}

/**
 * Text with the things a phone can act on made tappable: phone numbers,
 * WhatsApp numbers, emails and links. The notes are full of them —
 * "WhatsApp +52 1 55 5010 4050", "+52 55 5010 2030 / reservas@em.example" —
 * and a number you have to copy by hand on a street corner is one you do not call.
 *
 * A number counts only with a leading + (an international number, which is
 * what every venue number in this trip is written as). Bare digit runs are
 * prices, order numbers and confirmation codes far more often than phones.
 */
const LINKS = /(https?:\/\/[^\s)]+)|([\w.+-]+@[\w-]+(?:\.[\w-]+)+)|(\+\d[\d\s().-]{7,}\d)/g;

export function linkify(text) {
  const out = [];
  const source = String(text ?? '');
  let last = 0;
  for (const m of source.matchAll(LINKS)) {
    if (m.index > last) out.push({ type: 'text', value: source.slice(last, m.index) });
    const [whole, url, email, phone] = m;
    if (url) {
      const clean = url.replace(/[.,;:]+$/, '');
      out.push({ type: 'url', value: clean, href: clean });
      if (clean.length < url.length) out.push({ type: 'text', value: url.slice(clean.length) });
    } else if (email) {
      out.push({ type: 'email', value: email, href: `mailto:${email}` });
    } else if (phone) {
      const digits = phone.replace(/\D/g, '');
      const before = source.slice(Math.max(0, m.index - 14), m.index).toLowerCase();
      if (before.includes('whatsapp')) {
        out.push({ type: 'whatsapp', value: phone.trim(), href: `https://wa.me/${digits}` });
      } else {
        out.push({ type: 'tel', value: phone.trim(), href: `tel:+${digits}` });
      }
    }
    last = m.index + whole.length;
  }
  if (last < source.length) out.push({ type: 'text', value: source.slice(last) });
  return out;
}

/**
 * Walking directions in Google Maps, to the business rather than a point.
 *
 * Built from Google's documented Maps URLs (`/maps/dir/?api=1`). A place id
 * lands on the business itself; failing that, its name and neighborhood are a
 * search Maps resolves well. Coordinates are a last resort, because the trip's
 * may be rounded to about a kilometer.
 */
export const TRAVEL = [
  { id: 'walking', label: 'Walk' },
  { id: 'transit', label: 'Transit' },
  { id: 'driving', label: 'Drive' },
];

const MAPS_KEY = 'trip.maps';

/**
 * Where directions open on this phone: 'app' (the Google Maps app, by its
 * own URL scheme), 'apple' (Apple Maps) or 'web' (a maps.google.com link).
 * An iPhone defaults to the Google app. The web link is a universal link the
 * app is meant to take, but iOS stops handing a site's links to its app once
 * you have ever chosen "open in Safari" for that site — which is what
 * happened on the phone, silently and per domain. The scheme has no such
 * memory. Kept per phone, because a phone without the app gets a dead link
 * from the scheme.
 */
export const MAPS_CHOICES = ['app', 'apple', 'web'];

export function mapsOpenIn(storage = viewerStorage(), nav = globalThis.navigator) {
  try {
    const kept = storage?.getItem(MAPS_KEY);
    if (MAPS_CHOICES.includes(kept)) return kept;
  } catch { /* convenience only */ }
  return isAppleMobile(nav) ? 'app' : 'web';
}

export function setMapsOpenIn(value, storage = viewerStorage()) {
  try { storage?.setItem(MAPS_KEY, MAPS_CHOICES.includes(value) ? value : 'web'); } catch { /* convenience only */ }
}

const folded = (text) => String(text || '').normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

/**
 * The words that say which city a target is in, to end a search with: the trip's own (`mapCity`, tripConfig.js),
 * and none when the address says it already: it names the city or the country, or carries a postcode. A second
 * city after a full address ("Sintra 2710, Portugal, Lisbon") contradicts it.
 */
export function cityFor(target, city) {
  if (!city || !target?.address) return city || '';
  const parts = String(city).split(',').map((p) => folded(p).trim()).filter(Boolean);
  const address = folded(target.address);
  const named = [parts[0], parts[parts.length - 1]].some((p) => p && address.includes(p));
  const postcode = /\d{4,}/.test(address.split(',').slice(1).join(','));
  return named || postcode ? '' : city;
}

/** A trip place or stop as the shared link builder's target (shared/links.js). */
export function linkTarget(target) {
  if (!target) return null;
  return {
    name: target.name, address: target.address, lat: target.lat, lon: target.lon,
    google_place_id: target.google_place_id, approximate: target.approximate,
    area: plainLabel(target.neighborhood || target.zone || '').replace(/\s*\(home\)$/i, ''),
  };
}

/**
 * Directions to a target; `mode` is one of TRAVEL's. Opens where this phone
 * was told to (mapsOpenIn): the Google Maps app, Apple Maps, or Google's web
 * link with the place id when there is one. `city` is the trip's (`mapCity`);
 * with none, the target is named on its own, never with another trip's city.
 */
export function directionsUrl(target, mode = 'walking', { app = null, city = '' } = {}) {
  if (!target) return null;
  const travel = TRAVEL.some((t) => t.id === mode) ? mode : 'walking';
  const choice = app === null ? mapsOpenIn() : app ? 'app' : 'web';
  const to = linkTarget(target);
  const where = cityFor(to, city);
  if (choice === 'apple') return appleDirections(to, { mode: travel, city: where });
  return googleDirections(to, { mode: travel, city: where, app: choice === 'app' });
}

/** An Uber to the target, from wherever the phone is (shared/links.js). */
export function uberUrl(target) {
  return uberRide(target);
}

/** Citymapper's transit directions, only to an exact pin (shared/links.js). */
export function citymapperUrl(target) {
  return citymapperDirections(linkTarget(target));
}

/**
 * When to leave for the next stop, from where the phone is: the walk there,
 * and the minute to set off to arrive five minutes early. Null without a
 * position, a target with coordinates, or a start time.
 */
export function leaveBy(stop, here, minute) {
  const target = stopTarget(stop);
  if (!stop || stop.starts == null || !here || target?.lat == null || target?.lon == null) return null;
  const meters = distanceM(here.lat, here.lon, target.lat, target.lon);
  const walk = walkMinutes(meters);
  const leave = stop.starts - walk - 5;
  return { meters: Math.round(meters), walk, leave, slack: leave - minute };
}

/**
 * The evening's booked stop on a day — the one a laptop plans the night
 * around: the latest booked stop starting at 5pm or after, else the latest
 * booked stop with a time.
 */
export function eveningBooking(day) {
  const booked = (day?.stops || []).filter((s) => s.starts != null && isBooked(s))
    .sort((a, b) => a.starts - b.starts);
  return booked.filter((s) => s.starts >= 17 * 60).pop() || booked.pop() || null;
}

/* Another trip keeps its own copy: Mexico City's plan must never be shown, offline, for a
   different trip. Mexico City's keeps the key it always had. */
export const tripKey = (base, trip = getActiveTrip()) => (trip && !trip.isDefault ? `${base}:${trip.id}` : base);


/* The list of trips as the device last read it, for when the server cannot be reached (the trips screen shows it, and
   offers nothing to change). Not one trip's: it names them all. */
const TRIPS_KEY = 'trip.trips.v1';

export function rememberTrips(list, storage = viewerStorage()) {
  try {
    storage?.setItem(TRIPS_KEY, JSON.stringify({ saved: new Date().toISOString(), list }));
  } catch {
    // A full store or private mode: the copy is a convenience.
  }
}

export function recallTrips(storage = viewerStorage()) {
  try {
    const kept = JSON.parse(storage?.getItem(TRIPS_KEY) || 'null');
    return kept?.list && Array.isArray(kept.list.trips) ? kept.list : null;
  } catch {
    return null;
  }
}

/** The server answered that it has no trips list (an older server, the demo copy): said in the same place, so a list that
 *  comes later replaces it, and with no signal the screen is the one that server always had. */
export function rememberNoTrips(storage = viewerStorage()) {
  try {
    storage?.setItem(TRIPS_KEY, JSON.stringify({ saved: new Date().toISOString(), none: true }));
  } catch {
    // A full store or private mode: the copy is a convenience.
  }
}

export function recallNoTrips(storage = viewerStorage()) {
  try {
    return Boolean(JSON.parse(storage?.getItem(TRIPS_KEY) || 'null')?.none);
  } catch {
    return false;
  }
}

const PLACES_KEY = 'trip.places.v1';

/**
 * The last places list, kept on the phone for the Metro. Open-now is dropped
 * on the way back out: it was true at a minute that has passed.
 */
export function rememberPlaces(places, storage = viewerStorage(), trip = getActiveTrip()) {
  try {
    storage?.setItem(tripKey(PLACES_KEY, trip), JSON.stringify({ saved: new Date().toISOString(), places }));
  } catch {
    // A full store or private mode: the copy is a convenience, not the data.
  }
}

export function recallPlaces(storage = viewerStorage(), trip = getActiveTrip()) {
  try {
    const kept = JSON.parse(storage?.getItem(tripKey(PLACES_KEY, trip)) || 'null');
    if (!kept?.places) return null;
    return { saved: kept.saved, places: kept.places.map((p) => ({ ...p, open: 'unknown', open_detail: '' })) };
  } catch {
    return null;
  }
}

/** Where a stop takes you: its first place, or its own address, or its name. */
export function stopTarget(stop) {
  if (!stop) return null;
  const place = (stop.places || [])[0];
  if (place) return { ...place, address: stop.address || place.address };
  if (stop.address) return { name: stop.name, address: stop.address };
  return null;
}

export function walkLabel(place) {
  if (!place) return '';
  const minutes = place.walk_min;
  return `${place.approximate ? '≈' : ''}${minutes} min walk`;
}

/** Open-now for a nearby place, in one honest phrase. */
export function openNowLabel(open) {
  if (!open) return { label: 'Hours unknown', tone: 'quiet' };
  if (open.status === 'open') {
    if (open.closing_soon) return { label: `Closes in ${open.minutes_left} min`, tone: 'warning' };
    return { label: 'Open now', tone: 'positive' };
  }
  if (['closed', 'outside', 'not-listed'].includes(open.status)) return { label: 'Closed now', tone: 'critical' };
  if (open.status === 'conflict') return { label: 'Hours disputed', tone: 'warning' };
  return { label: 'Hours unknown', tone: 'quiet' };
}

/* The last good plan, kept on the phone for when there is no signal. The
   service worker caches responses by exact URL, and the plan's URL carries the
   day, so tomorrow morning's request would find nothing there. */
const PLAN_KEY = 'trip.plan.v1';


export function rememberPlan(plan, storage = viewerStorage(), trip = getActiveTrip()) {
  try {
    storage?.setItem(tripKey(PLAN_KEY, trip), JSON.stringify({ saved: new Date().toISOString(), plan }));
  } catch {
    // Private mode or a full store: the copy is a convenience, not the data.
  }
}

export function recallPlan(storage = viewerStorage(), trip = getActiveTrip()) {
  try {
    const raw = storage?.getItem(tripKey(PLAN_KEY, trip));
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

/** A trip that is not there any more (trashed, or not shared now): its copies on this phone go too. */
export function forgetTrip(storage = viewerStorage(), trip = getActiveTrip()) {
  try {
    for (const key of [PLAN_KEY, PLACES_KEY]) storage?.removeItem(tripKey(key, trip));
  } catch {
    // Nothing kept, then.
  }
}

/**
 * What a refresh brought in, in a sentence. "Refreshed" alone cannot be told
 * apart from "nothing happened", and the point of pressing it is knowing.
 */
/**
 * Whether a sync brought in nothing at all: every source's counts zero and
 * not the first read. Then the plan just drawn is still the plan, and the check
 * on opening does not download it again (the trip's places are most of a megabyte).
 */
export function nothingChanged(changes) {
  if (!changes || changes.first) return false;
  const counts = Object.entries(changes).filter(([k]) => k !== 'stops' && k !== 'first').map(([, c]) => c);
  return counts.length > 0 && counts.every((c) => c && !c.added && !c.changed && !c.removed);
}

export function changesLabel(changes) {
  if (!changes) return '';
  if (changes.first) return 'Read the trip from Notion.';
  const part = (counts, noun) => {
    if (!counts) return [];
    const out = [];
    if (counts.added) out.push(`${counts.added} ${noun}${counts.added === 1 ? '' : 's'} added`);
    if (counts.changed) out.push(`${counts.changed} ${noun}${counts.changed === 1 ? '' : 's'} changed`);
    if (counts.removed) out.push(`${counts.removed} ${noun}${counts.removed === 1 ? '' : 's'} removed`);
    return out;
  };
  const guide = ['days', 'muertos', 'crawls', 'crawl_stops'].map((k) => changes[k]).filter(Boolean)
    .reduce((sum, c) => ({ added: sum.added + (c.added || 0), changed: sum.changed + (c.changed || 0),
      removed: sum.removed + (c.removed || 0) }), { added: 0, changed: 0, removed: 0 });
  const bits = [...part(changes.itinerary, 'stop'), ...part(changes.places, 'place'), ...part(guide, 'guide entry')];
  if (!bits.length) return 'Already up to date with Notion.';
  const names = (changes.stops || []).slice(0, 3);
  return `From Notion: ${bits.join(', ')}${names.length ? ` — ${names.join(', ')}${changes.stops.length > 3 ? '…' : ''}` : ''}.`;
}

// ── Booking links ───────────────────────────────────────────────────────────

/* The platforms the trip's notes name, and how to recognize their links.
   A link on one of these hosts opens the platform's app on an iPhone that has
   it installed — that is how universal links work — so a web link is the
   right thing to hand over. */
const PLATFORMS = [
  { id: 'opentable', label: 'OpenTable', host: /opentable\./i, word: /\bopentable\b/i },
  { id: 'resy', label: 'Resy', host: /(^|\.)resy\.com/i, word: /\bresy\b/i },
  { id: 'tock', label: 'Tock', host: /exploretock\.com/i, word: /\btock\b/i },
  { id: 'covermanager', label: 'CoverManager', host: /covermanager\.com/i, word: /\bcovermanager\b/i },
  { id: 'sevenrooms', label: 'SevenRooms', host: /sevenrooms\.com/i, word: /\bsevenrooms\b/i },
  { id: 'meitre', label: 'Meitre', host: /meitre\.(?:app|com)/i, word: /\bmeitre\b/i },
  { id: 'ticketmaster', label: 'Ticketmaster', host: /ticketmaster\./i, word: /\bticketmaster\b/i },
];

const BARE_URL = /\b(?:https?:\/\/)?(?:www\.)?((?:[a-z0-9-]+\.)+(?:com\.mx|com|mx|org|rest|net|io|co))(\/[^\s),;]*)?/gi;
const HANDLE = /(?:^|[\s(])@([a-z0-9._]{3,30})\b/gi;

function hostLabel(url) {
  const platform = PLATFORMS.find((p) => p.host.test(url));
  if (platform) return platform.label;
  if (/wa\.me\//i.test(url)) return 'WhatsApp';
  if (/instagram\.com/i.test(url)) return 'Instagram';
  return hostOf(url) || 'Website';
}

/**
 * Every way to book a stop or place that its own notes give, best first.
 *
 * Taken from the data, never invented: the Link column, then URLs written in
 * "How to book" and the notes (`opentable.com.mx/r/plonk-…` usually has no
 * https), then WhatsApp numbers and Instagram handles. A platform named with
 * no link — "OpenTable (Rosetta Mexico)" — gets a search for the place on that
 * platform, labeled as a search so it is never mistaken for the page itself.
 */
export function bookingLinks({ name, link, texts = [], city = '' }) {
  const out = [];
  const seen = new Set();
  const add = (href, label, kind = 'page') => {
    const key = href.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '').toLowerCase();
    if (seen.has(key)) return;
    seen.add(key);
    out.push({ href, label, kind });
  };
  // Explicit links first: a string, or {href, label} when the label is known
  // ("Manage booking", "Book"), so a host name does not stand in for it.
  for (const given of (Array.isArray(link) ? link : [link])) {
    if (!given) continue;
    if (typeof given === 'string') add(given, hostLabel(given));
    else if (given.href) add(given.href, given.label || hostLabel(given.href));
  }
  const text = texts.filter(Boolean).join(' \n ');
  for (const m of text.matchAll(BARE_URL)) {
    const before = text[m.index - 1];
    if (before === '@' || /[\w.+-]@$/.test(text.slice(Math.max(0, m.index - 30), m.index))) continue;  // an email
    const href = /^https?:/i.test(m[0]) ? m[0] : `https://${m[0]}`;
    add(href.replace(/[.,]+$/, ''), hostLabel(href));
  }
  for (const part of linkify(text)) {
    if (part.type === 'whatsapp') add(part.href, 'WhatsApp');
  }
  for (const m of text.matchAll(HANDLE)) {
    add(`https://www.instagram.com/${m[1].replace(/\.$/, '')}/`, 'Instagram');
  }
  for (const platform of PLATFORMS) {
    if (!platform.word.test(text) || out.some((o) => o.label === platform.label)) continue;
    const q = encodeURIComponent([name, platform.label, city.split(',')[0]].filter(Boolean).join(' '));
    out.push({ href: `https://www.google.com/search?q=${q}`, label: `Find on ${platform.label}`, kind: 'search' });
  }
  return out;
}

/**
 * A stop's booking links: Manage booking from the confirmation email first,
 * then its own Link, its places' Booking link, and whatever its notes and
 * "How to book" name.
 */
export function stopBookingLinks(stop, city = '') {
  const place = (stop?.places || [])[0];
  return bookingLinks({
    name: place?.name || stop?.name,
    link: [
      stop?.reservation?.manage && { href: stop.reservation.manage, label: 'Manage booking' },
      stop?.link,
      // With more than one place on a stop, each place's link carries its
      // name: two buttons both saying "OpenTable" can't be told apart.
      ...(stop?.places || []).map((p) => (p.booking_link && (stop.places.length > 1
        ? { href: p.booking_link, label: p.name || hostLabel(p.booking_link) } : p.booking_link))),
    ],
    texts: [stop?.notes, ...(stop?.places || []).map((p) => p.how_to_book)],
    city,
  });
}

/**
 * A place's own links, from Notion's columns: book it, its website, its
 * Instagram, its Google Maps page, a call. Each only when the column has one.
 */
export function placeLinks(place, city = '') {
  if (!place) return [];
  const out = [];
  const booking = bookingLinks({ name: place.name, link: place.booking_link && { href: place.booking_link, label: 'Book' },
    texts: [place.how_to_book], city })[0];
  if (booking) out.push(booking);
  if (place.website) out.push({ href: place.website, label: 'Website', kind: 'page' });
  if (place.instagram) out.push({ href: place.instagram, label: 'Instagram', kind: 'page' });
  if (place.google_maps) out.push({ href: place.google_maps, label: 'Google Maps', kind: 'page' });
  if (place.phone) out.push({ href: `tel:${String(place.phone).replace(/[^\d+]/g, '')}`, label: 'Call', kind: 'call' });
  const seen = new Set();
  return out.filter((l) => !seen.has(l.href) && seen.add(l.href));
}

/** "Cancel by 20:30", "Reconfirm by 21:30", or a note's own deadline. */
export function deadlineLabel(r) {
  const at = r?.minute != null ? ` ${timeLabel(r.minute)}` : '';
  if (r?.kind === 'cancel') return `Cancel by${at}`;
  if (r?.kind === 'reconfirm') return `Reconfirm by${at}`;
  return 'Deadline';
}

/** "★ 4.6 (2,310) · $$$" from Google's numbers, when there are any. */
export function ratingLabel(place) {
  const parts = [];
  if (typeof place?.rating === 'number') {
    parts.push(`★ ${place.rating.toFixed(1)}${typeof place.reviews === 'number' ? ` (${place.reviews.toLocaleString('en-US')})` : ''}`);
  }
  if (place?.price) parts.push(place.price);
  return parts.join(' · ');
}

/** The finer Categories where Notion has them, else the Type. */
export function whatLabel(place) {
  const cats = (place?.categories || []).slice(0, 2).join(', ');
  return cats || plainLabel(place?.type);
}

/**
 * Whether a stop is booked. The server's status already reads both columns,
 * with Notion's Reservation status winning where it is set; the Booking column
 * alone is the answer only for a copy saved before there was a status. Asking
 * either column ("status booked OR Booking booked") kept Handshake booked on
 * Oct 25 after it was canceled: Booking still said Booked.
 */
export function isBooked(stop) {
  const status = stop?.booking?.status;
  if (status) return status === 'booked';
  return String(stop?.booking_state || '').toLowerCase() === 'booked';
}

/** What has been booked, in date and time order, from the plan's days. */
export function bookedStops(days) {
  return (days || []).flatMap((d) => d.stops)
    .filter(isBooked)
    .sort((a, b) => (a.date || '').localeCompare(b.date || '') || ((a.starts ?? 9999) - (b.starts ?? 9999)));
}

// ── The map ─────────────────────────────────────────────────────────────────

/* Who recommended a place, strongest first: how many of the three friends'
   lists it is on, with the lead (the first in TRIP_FRIENDS) breaking ties.
   Matches endorsements() in apps/trip/rating.py, which decides the group. */
export function recs(lead = DEFAULT_FRIENDS[0]) {
  return [
    { id: 'all3', label: 'All three' },
    { id: 'two_lead', label: `${lead} + 1` },
    { id: 'two', label: 'Two friends' },
    { id: 'lead', label: lead },
    { id: 'one', label: 'One friend' },
    { id: 'research', label: 'Research' },
  ];
}
export const RECS = recs();

export const TIERS = [
  { id: 'must', label: 'Must' },
  { id: 'worth', label: 'Worth it' },
  { id: 'nearby', label: 'If nearby' },
  { id: 'none', label: 'Unrated' },
];

/**
 * Which places a map shows, and in which color group, for the filters set.
 *
 * Two ways to color, because they answer different questions: by *rating*
 * (where is the best of what friends and guides named?) and by *day* (where
 * does the plan take me on Thursday, and what is around it?). In day mode a
 * place on the chosen day is its own group and everything else recedes.
 */
export function mapGroups(places, { mode = 'friends', day = null, kinds = [], openOnly = false, plannedOnly = false } = {}) {
  return (places || [])
    .filter((p) => !kinds.length || kinds.includes(p.kind))
    .filter((p) => !openOnly || p.open === 'open')
    .filter((p) => !plannedOnly || p.days.length > 0)
    .map((p) => {
      let group;
      if (mode === 'day') {
        if (day && p.days.includes(day)) group = 'today';
        else if (p.days.length) group = 'planned';
        else group = 'other';
      } else if (mode === 'friends') {
        group = p.rec || 'research';
      } else {
        group = p.tier;
      }
      return { ...p, group };
    })
    // Drawn last on top: the group that matters most in each mode.
    .sort((a, b) => GROUP_ORDER.indexOf(b.group) - GROUP_ORDER.indexOf(a.group));
}

const GROUP_ORDER = ['today', 'all3', 'two_lead', 'must', 'two', 'lead', 'planned', 'worth', 'one',
  'nearby', 'none', 'research', 'other'];

/** Sort for a list of places: friends first, then rating, then name. */
export function byRecommendation(a, b) {
  const rec = (p) => { const i = RECS.findIndex((r) => r.id === (p.rec || 'research')); return i < 0 ? 99 : i; };
  const tier = (p) => { const i = TIERS.findIndex((t) => t.id === p.tier); return i < 0 ? 99 : i; };
  return rec(a) - rec(b) || tier(a) - tier(b) || Number(b.standout) - Number(a.standout)
    || String(a.name).localeCompare(String(b.name));
}

/** 1140 → "19:00". */
export function clockLabel(minutes) {
  if (minutes == null) return '';
  const m = ((minutes % 1440) + 1440) % 1440;
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
}

// ── 12-hour time (the owner prefers it; 2026-10-22) ───────────────────────────
//
// `clockLabel` stays 24-hour: a time input needs "HH:MM". Everything shown
// reads the app's way (shared/time.js): "7:15pm", "2:00pm".

/** Minutes after midnight as a 12-hour time: 1155 -> "7:15pm", 840 -> "2:00pm". */
export function timeLabel(minutes) {
  if (minutes == null) return '';
  const m = ((minutes % 1440) + 1440) % 1440;
  return twelve(Math.floor(m / 60), m % 60);
}

// twelveHour and the 12-hour rules live in shared/time.js now, for every
// section (Schedules said "daily at 07:30"; 2026-10-25).

// ── Long notes, readable ────────────────────────────────────────────────────

// Where one sentence ends and the next begins: after . ! or ?, before a
// capital. Not after a short capitalized abbreviation ("Av. Juárez",
// "Col. Roma", "No. 5", "Oct. 25"), which would cut an address in two. Times
// and decimals stay whole: "~4:30am", "18:00." and "8.5" have no space after
// their dot, or end the sentence for real.
const SENTENCE_END = /(?<=[.!?])(?<!(?:^|[\s(])\p{Lu}\p{Ll}{0,2}\.)\s+(?=[\p{Lu}¿¡])/u;
const LONG_NOTE = 160;

// A lowercase abbreviation is not a sentence's end either, and nothing ends
// inside a bracket: "Most museums (incl. Bellas Artes) are closed Mondays"
// was cut after "incl." on the phone (Oct 26).
const ABBREVIATION = /(?:^|[\s(])(?:incl|approx|e\.g|i\.e|etc|vs|min|mins|hr|hrs|no|nos|est|ca|aka|opp|nr|tel|ext|avg|pp|esq|depto|col|av|ave|blvd|st)\.$/i;
const unclosed = (t) => (t.match(/\(/g) || []).length > (t.match(/\)/g) || []).length;

/** Text one sentence at a time. */
export function splitSentences(text) {
  const parts = String(text || '').split(SENTENCE_END).map((t) => t.trim()).filter(Boolean);
  const out = [];
  for (const part of parts) {
    const last = out[out.length - 1];
    if (last && (ABBREVIATION.test(last) || unclosed(last))) out[out.length - 1] = `${last} ${part}`;
    else out.push(part);
  }
  return out;
}

/**
 * A note as short paragraphs: its own line breaks first, then each long
 * paragraph one sentence at a time. A short note stays one paragraph.
 * 2026-10-25: the Mega Procesión's note was one block of eight
 * sentences and hard to read on the phone.
 */
export function noteParagraphs(text) {
  const paras = String(text || '').split(/\n+/).map((t) => t.trim()).filter(Boolean);
  return paras.flatMap((para) => (para.length > LONG_NOTE ? splitSentences(para) : [para]));
}

/**
 * A day's title as a heading and the day's items. Notion's titles read
 * "Balloon rained out — Expendio de Maíz, Anthropology museum 1–4, Contramar
 * ~4:15, Roma cocktail": the part before the dash is what the day is, the
 * rest a list, and as one heading it was five lines of display type
 * (2026-10-25). A title without a dash and a list stays whole.
 */
export function dayTitle(text) {
  const whole = String(text || '').trim();
  const m = /^(.+?)\s+[—–]\s+(.+)$/u.exec(whole);
  const items = m ? m[2].split(/,\s+/).map((t) => t.trim()).filter(Boolean) : [];
  return items.length >= 2 ? { title: m[1], items } : { title: whole, items: [] };
}

// A source in brackets: "(Publimetro, Oct 12, 2026)", "(Sep 23)",
// "(organizer site, Oct 2026)". Named by a month and a day or year.
const CITATION = /\((?:[^()]*?,\s*)?(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,4}(?:,\s*\d{4})?\)/g;

/** Text split into plain runs and the citations in it, so the sources can sit back. */
export function citations(text) {
  const out = [];
  let last = 0;
  for (const m of String(text || '').matchAll(CITATION)) {
    if (m.index > last) out.push({ cite: false, text: text.slice(last, m.index) });
    out.push({ cite: true, text: m[0] });
    last = m.index + m[0].length;
  }
  if (last < String(text || '').length) out.push({ cite: false, text: text.slice(last) });
  return out;
}

// ── Opening apps on an iPhone ───────────────────────────────────────────────

/** An iPhone or iPad — including an iPad that reports itself as a Mac. */
// Opening apps on an iPhone lives in shared/links.js now, for every section.
// Imported and re-exported, not `export … from`: a bare re-export makes no
// local binding, and mapsOpenIn() below calls isAppleMobile().
import { twelve, twelveHour } from '../../shared/time.js';
import { tabsOf } from '../../shared/sections.js';
import {
  appleDirections, citymapperDirections, googleDirections, googleRoute, isAppleMobile, linkProps, opensApp, uberRide,
} from '../../shared/links.js';
import { viewerStorage } from '../../shared/viewer.js';
import { getActiveTrip } from '../../shared/api.js';
import { DEFAULT_FRIENDS } from './tripConfig.js';

export { isAppleMobile, opensApp, linkProps, twelveHour };

// ── The explorer ────────────────────────────────────────────────────────────

/** What a place is, the way someone looking for something to do asks. */
export const WHAT = [
  { id: 'eat', label: 'Eat', types: ['Tacos & street food', 'Restaurants', 'Mercados', 'Panaderías & sweets'] },
  { id: 'coffee', label: 'Coffee & sweets', types: ['Cafés', 'Panaderías & sweets'] },
  { id: 'drink', label: 'Drink & dance', types: ['Bars & cantinas', 'Music & dancing'] },
  { id: 'see', label: 'See', types: ['Sights & museums', 'Parks & plazas'] },
  { id: 'shop', label: 'Shop', types: ['Shops', 'Mercados'] },
  { id: 'wellness', label: 'Wellness', types: ['Spas & wellness'] },
  { id: 'trips', label: 'Day trips', types: ['Day trips'] },
];

export const SCOPES = [
  { id: 'top', label: 'Top' },
  { id: 'picks', label: 'Standouts' },
  { id: 'all', label: 'All' },
  { id: 'saved', label: 'Saved' },
];

/** The "On whose list" choices: each friend, then the research picks. */
export function whose(friends = DEFAULT_FRIENDS) {
  return [...friends, 'Research'];
}

export const SORTS = [
  { id: 'friends', label: 'Friends first' },
  { id: 'best', label: 'Best rated' },
  { id: 'home', label: 'Nearest home' },
  { id: 'me', label: 'Nearest me' },
  { id: 'az', label: 'A–Z' },
];

export const EXPLORE_DEFAULTS = {
  q: '', scope: 'top', what: '', zone: '', whose: [], shortlist: '', openOnly: false, planned: 'any',
  cashOnly: false, walkInOnly: false, needsLook: false, sort: 'friends', view: 'list', colorBy: 'friends',
  goodFor: '', openLate: false, michelin: false,
};

/** The Places "Good for" choices, in the order of a day. */
export const GOOD_FOR = ['Breakfast', 'Lunch', 'Dinner', 'Late night'];

/** The ♥: Notion's own "Want to go", so it is the same on both phones. */
export const SAVED = 'Want to go';
export function isSaved(place) {
  return place?.status === SAVED;
}

// The floor of each band, as the research drew them, for a row with no Score.
const TIER_FLOOR = { must: 7, worth: 4.5, nearby: 2.5, none: 0 };
export function scoreOf(place) {
  return typeof place?.score === 'number' ? place.score : TIER_FLOOR[place?.tier] ?? 0;
}

export function tierLabel(tier) {
  return TIERS.find((t) => t.id === tier && t.id !== 'none')?.label || '';
}

/** The friends on a place's lists by initial — or R for a research pick with no friend behind it. */
export function sourceLetters(place) {
  const lists = place?.lists || [];
  return lists.length ? lists.map((who) => who[0]) : ['R'];
}

export function distanceM(lat1, lon1, lat2, lon2) {
  const r = 6371000;
  const rad = Math.PI / 180;
  const dp = (lat2 - lat1) * rad;
  const dl = (lon2 - lon1) * rad;
  const a = Math.sin(dp / 2) ** 2 + Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(dl / 2) ** 2;
  return 2 * r * Math.asin(Math.sqrt(a));
}

/** Straight line plus a third for the street grid, at 80 m a minute — as nearby.py. */
export function walkMinutes(meters) {
  return Math.max(1, Math.round((meters * 1.3) / 80));
}

/** "250 m · 4 min walk" for something close, "3.5 km" for something not. */
export function metersLabel(meters) {
  if (meters == null) return '';
  if (meters < 1000) return `${Math.round(meters / 10) * 10} m · ${walkMinutes(meters)} min walk`;
  const minutes = walkMinutes(meters);
  return minutes <= 30 ? `${(meters / 1000).toFixed(1)} km · ${minutes} min walk` : `${(meters / 1000).toFixed(1)} km`;
}

/** How far from home: the Walk (min) column where the research gave one, else km. */
export function homeLabel(place) {
  if (place?.walk_min != null && place.walk_min <= 30) return `${place.walk_min} min walk`;
  if (place?.km != null) return `${Number(place.km).toFixed(1)} km`;
  return '';
}

function inScope(place, scope) {
  if (scope === 'top') return place.tier === 'must' || place.tier === 'worth';
  if (scope === 'picks') return Boolean(place.standout);
  if (scope === 'saved') return isSaved(place);
  return true;
}

function searchable(place) {
  return [place.name, place.neighborhood, place.zone, place.type, place.notes, place.accolades, place.review_summary,
    ...(place.tags || []), ...(place.lists || []), ...(place.categories || []), ...(place.shortlists || []),
    ...(place.friends || []).map((f) => f.said)]
    .filter(Boolean).join(' ').toLowerCase();
}

/**
 * The explorer's list: the filters applied, then the order asked for.
 *
 * `here` is the phone's position, for "Nearest me"; each place then carries
 * `from_me` in meters. Without it that sort falls back to nearest home.
 */
export function explorePlaces(places, filters = EXPLORE_DEFAULTS, here = null) {
  const f = { ...EXPLORE_DEFAULTS, ...filters };
  const q = f.q.trim().toLowerCase();
  const what = WHAT.find((w) => w.id === f.what);
  const out = (places || [])
    .filter((p) => inScope(p, f.scope))
    .filter((p) => !what || what.types.includes(p.type))
    .filter((p) => !f.zone || p.zone === f.zone)
    .filter((p) => !f.shortlist || (p.shortlists || []).includes(f.shortlist))
    .filter((p) => !f.whose.length || f.whose.some((who) => (who === 'Research'
      ? !(p.lists || []).length || (p.from || []).includes('Research')
      : (p.lists || []).includes(who))))
    .filter((p) => !f.openOnly || p.open === 'open')
    .filter((p) => !f.cashOnly || p.payment === 'Cash only')
    .filter((p) => !f.walkInOnly || p.walk_in === 'Walk-in only')
    .filter((p) => !f.needsLook || needsLook(p))
    .filter((p) => !f.goodFor || (p.good_for || []).includes(f.goodFor))
    .filter((p) => !f.openLate || p.open_late)
    .filter((p) => !f.michelin || (p.michelin || []).length > 0)
    .filter((p) => f.planned === 'any' || (f.planned === 'off' ? !(p.days || []).length : (p.days || []).length > 0))
    .filter((p) => !q || searchable(p).includes(q))
    .map((p) => (here && p.lat != null
      ? { ...p, from_me: Math.round(distanceM(here.lat, here.lon, p.lat, p.lon)) } : p));
  const km = (p) => (p.km == null ? 1e9 : Number(p.km));
  const sorts = {
    friends: byRecommendation,
    best: (a, b) => scoreOf(b) - scoreOf(a) || byRecommendation(a, b),
    home: (a, b) => km(a) - km(b) || byRecommendation(a, b),
    me: here ? (a, b) => (a.from_me ?? 1e9) - (b.from_me ?? 1e9) : (a, b) => km(a) - km(b),
    az: (a, b) => String(a.name).localeCompare(String(b.name)),
  };
  return out.sort(sorts[f.sort] || byRecommendation);
}

/** Every zone with a count, home first and then the busiest. */
export function zonesOf(places) {
  const counts = new Map();
  for (const p of places || []) if (p.zone) counts.set(p.zone, (counts.get(p.zone) || 0) + 1);
  return [...counts].map(([zone, count]) => ({ zone, count }))
    .sort((a, b) => Number(/\(home\)/.test(b.zone)) - Number(/\(home\)/.test(a.zone)) || b.count - a.count);
}

/** Which stops visit a place: what the place sheet's "In the plan" lists. */
export function visitsOf(days, placeId) {
  const out = [];
  for (const day of days || []) {
    for (const stop of day.stops || []) {
      if ((stop.places || []).some((p) => p.id === placeId)) {
        out.push({ date: day.date, stop });
      }
    }
  }
  return out;
}


/**
 * Walking directions through a list of places, in order, from wherever the
 * phone is (shared/links.js has Google's limits).
 */
export function routeUrl(places, city = '') {
  return googleRoute((places || []).map(linkTarget), { city });
}

const EXPLORE_KEY = 'trip.explore.v1';

export function readExplore(storage = viewerStorage()) {
  try {
    const saved = JSON.parse(storage?.getItem(tripKey(EXPLORE_KEY)) || 'null');
    return saved && typeof saved === 'object' ? { ...EXPLORE_DEFAULTS, ...saved, q: '' } : { ...EXPLORE_DEFAULTS };
  } catch {
    return { ...EXPLORE_DEFAULTS };
  }
}

export function writeExplore(filters, storage = viewerStorage()) {
  try { storage?.setItem(tripKey(EXPLORE_KEY), JSON.stringify({ ...filters, q: '' })); } catch { /* convenience only */ }
}

// ── What the research pass checked (Places, 2026-10-21) ─────────────────────

const SIGHTS = ['Sights & museums', 'Parks & plazas'];
const PAYMENT_LABEL = { 'Cash only': 'Cash only', Cards: 'Cards', 'Cards (cash preferred)': 'Cards, cash preferred' };
const WALK_IN_LABEL = { 'Walk-in only': 'Walk-in only', 'Book ahead': 'Book ahead', Either: 'Walk in or book' };

/**
 * The checked facts a place shows as chips: how to pay and whether to book.
 * "Unknown" arrives as null from the server and shows nothing; an empty
 * Payment on a checked sight means it is free.
 */
export function placeFacts(place) {
  if (!place) return [];
  const out = [];
  if (PAYMENT_LABEL[place.payment]) {
    out.push({ key: 'payment', label: PAYMENT_LABEL[place.payment], tone: place.payment === 'Cash only' ? 'warning' : 'quiet' });
  } else if (!place.payment && place.verified && SIGHTS.includes(place.type)) {
    out.push({ key: 'payment', label: 'Free', tone: 'quiet' });
  }
  if (WALK_IN_LABEL[place.walk_in]) {
    out.push({ key: 'walk_in', label: WALK_IN_LABEL[place.walk_in], tone: place.walk_in === 'Book ahead' ? 'accent' : 'quiet' });
  }
  return out;
}

// What the research pass flagged in its notes: a place that may have closed or
// moved, a possible duplicate, a listing the booking site won't take. Words,
// not a parse — "Closed: Sun" in a quoted schedule is not one of them.
const NEEDS_LOOK = /\b(?:closed (?:for good|permanently|down)|permanently closed|has closed|moved|relocated|duplicate)\b|not available on opentable/i;

/** Whether a place's Verify notes flag something to look at in Notion. */
export function needsLook(place) {
  return NEEDS_LOOK.test(place?.verify_notes || '');
}

/** Oct 31, Nov 1 and Nov 2: the days the Places "Holiday hours" are for. */
export function isMuertosDay(iso) {
  return ['10-31', '11-01', '11-02'].includes(String(iso || '').slice(5, 10));
}

// ── What the research pass checked (2026-10-22) ─────────────────────────────

/** Whether "Closed on trip days" names this date. */
export function closedOn(place, iso) {
  return Boolean(iso) && (place?.closed_days || []).includes(String(iso).slice(5, 10));
}

/**
 * The hours to show for a day: on Oct 31 – Nov 2 the Holiday hours when they
 * are written (the app guide prefers them), otherwise the regular Hours. `muertos`
 * is false for any trip but Mexico City's: its Holiday hours are Día de Muertos's.
 */
export function hoursFor(place, iso, muertos = true) {
  if (iso && muertos && isMuertosDay(iso) && place?.holiday_hours) return { text: place.holiday_hours, holiday: true };
  return { text: place?.hours || '', holiday: false };
}

const MICHELIN_LABEL = {
  '★★★': 'Michelin ★★★', '★★': 'Michelin ★★', '★': 'Michelin ★', 'Bib Gourmand': 'Bib Gourmand',
  Recommended: 'Michelin Recommended', 'Green Star': 'Michelin Green Star',
};

/**
 * Michelin 2026 and 50 Best as badges. The 50 Best column is a sentence —
 * "World's 50 Best Restaurants 2025 #46 · Latin America's 50 Best 2025 #39
 * (2025 = latest)" — and each ranking in it is a badge; one that does not
 * read as a ranking is shown as "50 Best".
 */
export function honors(place) {
  const out = (place?.michelin || []).map((m) => ({ key: `m-${m}`, label: MICHELIN_LABEL[m] || `Michelin ${m}` }));
  const text = String(place?.fifty_best || '').replace(/\([^)]*\)/g, '');
  const ranks = [...text.matchAll(/(World[’']s|Latin America[’']s|North America[’']s)\s+50 Best[^#·]*#(\d+)/g)];
  ranks.forEach((m) => {
    const where = m[1].startsWith('World') ? 'World' : m[1].replace(/[’']s$/, '');
    out.push({ key: `b-${where}`, label: `${where}’s 50 Best #${m[2]}` });
  });
  if (!ranks.length && text.trim()) out.push({ key: 'b', label: '50 Best' });
  return out;
}

/** The Itinerary's Hours check mark as a chip. "—" (not a venue) shows none. */
export const HOURS_CHECK = {
  open: { label: 'Hours OK', tone: 'positive' },
  warning: { label: 'Check hours', tone: 'warning' },
  closed: { label: 'Closed then', tone: 'critical' },
  unknown: { label: 'Hours unknown', tone: 'quiet' },
};

/** Rain this likely makes an outdoor stop's Backup worth showing. */
export const RAINY = 50;

/**
 * Whether to show a stop's Backup: the research's hours check says no, or it
 * is outdoors on a day the forecast gives rain at even odds or worse.
 */
export function needsBackup(stop, weather) {
  if (!stop?.backup) return false;
  const state = stop.hours_check?.state;
  if (state === 'warning' || state === 'closed') return true;
  return stop.setting === 'Outdoor' && typeof weather?.rain === 'number' && weather.rain >= RAINY;
}

/** "90 min", "2 h", "2 h 30 min". */
export function durationLabel(minutes) {
  if (typeof minutes !== 'number' || minutes <= 0) return '';
  if (minutes < 60) return `${minutes} min`;
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return m ? `${h} h ${m} min` : `${h} h`;
}

const BRING_KEY = 'trip.bring.v1';

/** What has been ticked on each stop's Bring list, on this phone only. */
export function readBring(storage = viewerStorage()) {
  try {
    const kept = JSON.parse(storage?.getItem(tripKey(BRING_KEY)) || '{}');
    return kept && typeof kept === 'object' ? kept : {};
  } catch {
    return {};
  }
}

export function writeBring(ticks, storage = viewerStorage()) {
  try { storage?.setItem(tripKey(BRING_KEY), JSON.stringify(ticks)); } catch { /* convenience only */ }
}

/** The Día de Muertos events' 2026 status, where it is not plainly confirmed. */
export const STATUS_2026 = {
  unannounced: { label: 'Not announced yet', tone: 'dim' },
  conflict: { label: 'Sources conflict', tone: 'warning' },
};

// ── Tabs and the chosen day ─────────────────────────────────────────────────

// In the section registry (sections.js), which the command palette reads too.
export const TABS = tabsOf('trip');

/**
 * The trip's tabs: Muertos only for a trip Día de Muertos belongs to (the plan's `config.muertos`, apps/trip/config.py:
 * a trip in Mexico over Oct 31 to Nov 2), or one whose Notion has Día de Muertos events to show. A Paris trip had a
 * Muertos tab of nothing (review 2026-11-13, #20). Without a config (an older server) it is Mexico City's, as it was.
 */
export function tripTabs(config, guide, tabs = TABS) {
  const muertos = config ? (config.muertos ?? Boolean(config.is_default)) : true;
  const entries = (guide?.muertos || []).length > 0;
  return tabs.filter((t) => t.id !== 'muertos' || muertos || entries);
}

/**
 * A temperature written in °F (Notion's Trip days are, as the owner reads them) shown in the trip's own units: °C on a
 * metric trip, from the °C / °F choice on New trip and Edit trip, which did nothing before (review 2026-11-13, #20).
 */
export function temperature(fahrenheit, units) {
  if (typeof fahrenheit !== 'number' || !Number.isFinite(fahrenheit)) return '';
  if (units === 'metric') return `${Math.round(((fahrenheit - 32) * 5) / 9)}°C`;
  return `${Math.round(fahrenheit)}°F`;
}

/** The tab to open on: the address's #explore, then this phone's last, then Plan. */
export function initialTab(hash = globalThis.location?.hash, storage = viewerStorage()) {
  const fromHash = String(hash || '').replace(/^#/, '');
  if (TABS.some((t) => t.id === fromHash)) return fromHash;
  try {
    const kept = storage?.getItem('trip.tab');
    if (TABS.some((t) => t.id === kept)) return kept;
  } catch { /* convenience only */ }
  return 'plan';
}

/** During the trip, today; otherwise the day last looked at, or the first. */
export function initialDay(dates, todayIso, kept) {
  if (dates.includes(todayIso)) return todayIso;
  if (kept && dates.includes(kept)) return kept;
  return dates[0] || null;
}

/** "Wed 28" for a day chip. */
export function chipLabel(iso) {
  const d = localDate(iso);
  if (!d) return { weekday: '', day: '' };
  return { weekday: d.toLocaleDateString('en-US', { weekday: 'short' }), day: String(d.getDate()) };
}

/** "Wednesday October 28" over a day's headline. */
export function longDayLabel(iso) {
  const d = localDate(iso);
  return d ? d.toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' }) : '';
}

/**
 * How much of the booking is done: stops that need a booking, and those that
 * have one. Notion's Reservation status decides where it is set — a walk-in,
 * a sold-out or a canceled stop needs nothing more and is not counted.
 */
export function bookingProgress(days) {
  const OFF = ['none-needed', 'cancelled', 'sold-out'];
  const needing = (days || []).flatMap((d) => d.stops || []).filter((s) => {
    const status = s.booking?.status;
    if (!status) return ['booked', 'to book'].includes(String(s.booking_state || '').toLowerCase());
    if (status === 'booked') return true;
    if (status && OFF.includes(status)) return false;
    return String(s.booking_state || '').toLowerCase() === 'to book';
  });
  const done = needing.filter((s) => s.booking?.status === 'booked'
    || (!s.booking && String(s.booking_state).toLowerCase() === 'booked')).length;
  return { done, total: needing.length };
}
