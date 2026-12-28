/**
 * The pure logic from `apps/city/index.html`, lifted out of the DOM.
 *
 * These are ported behavior-for-behavior, quirks included, and pinned by
 * `lib.test.js` before anything reads from them — the same discipline the Python
 * side got. In the original these were 2,733 lines of hand-written HTML with
 * nothing checking them; sorting, the ICS builder and the time parser all carry
 * decisions worth keeping, and one of them (undated events sorting last) exists
 * because of a bug that was already fixed once.
 *
 * Anything that touched `document` stayed behind. What is here takes values and
 * returns values.
 */

import { pointOf } from './mapData.js';

// ── Status ───────────────────────────────────────────────────────────────────

/**
 * What a listing says about the event itself: 'sold_out', 'cancelled', 'moved'
 * (postponed or rescheduled), or null. The server's `event_status` first, then
 * the older `tickets_sold_out` flag, which is all a result cached before
 * 2026-11-06 carries. Mirrors `event_status()` in apps/city/city.py.
 */
export const EVENT_STATUS_WORDS = { sold_out: 'Sold out', cancelled: 'Cancelled', moved: 'Moved' };

export function eventStatus(event) {
  const status = event?.event_status;
  if (Object.hasOwn(EVENT_STATUS_WORDS, status ?? '')) return status;
  return event?.tickets_sold_out === true ? 'sold_out' : null;
}

// ── Time ─────────────────────────────────────────────────────────────────────

const MONTH = '(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)';
// The 12 of "Dec 12 - 8pm" (or "12/12 - 8pm", "2026-12-12 - 8pm") is a day, not an hour.
const SPAN = new RegExp(`(?<!\\b${MONTH}\\.?\\s+|\\d/|\\d-\\d{1,2}-)\\b(\\d{1,2})(?::(\\d{2}))?\\s*(?:-|–|—|to|until|till)\\s*(\\d{1,2})(?::(\\d{2}))?\\s*([ap])\\.?m\\b`, 'i');

/**
 * Minutes past midnight for an event's start, mirroring the server's parser.
 *
 * All-day and unparseable events return 1441 — past the end of the day — so they
 * sort *after* everything with a real time rather than at 00:00 above it.
 */
export function startMinutes(event) {
  const text = (event?.time || '').slice(0, 120);
  const at = (hour, minute, half) =>
    (parseInt(hour, 10) % 12) * 60 + (parseInt(minute, 10) || 0) + (/p/i.test(half) ? 720 : 0);
  const m = /\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b/i.exec(text);
  if (!m) return 24 * 60 + 1;
  // "7-9pm" starts at 7pm, not 9pm: the pm belongs to both ends. "11-1pm"
  // starts in the morning.
  const span = SPAN.exec(text);
  if (span && span.index < m.index && parseInt(span[1], 10) <= 12) {
    const start = at(span[1], span[2], span[5]);
    return start > at(span[3], span[4], span[5]) ? (start + 720) % 1440 : start;
  }
  return at(m[1], m[2], m[3]);
}

// How long an event with no end listed is taken to run.
const USUAL_MINUTES = 180;

/** Whether an event is over at `minute` of the day `today`. Never for one whose time can't be read. */
export function isOver(event, today, minute) {
  if (!today || event?._event_date !== today) return false;
  const start = startMinutes(event);
  if (start > 24 * 60) return false;
  const text = (event.time || '').slice(0, 120);
  const span = /(?:-|–|—|to|until|till)\s*(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\b/i.exec(text);
  let end = start + USUAL_MINUTES;
  if (span) {
    end = (parseInt(span[1], 10) % 12) * 60 + (parseInt(span[2], 10) || 0) + (/p/i.test(span[3]) ? 720 : 0);
    if (end <= start) end += 24 * 60;            // past midnight
  }
  return minute >= end;
}

/**
 * Chronological, undated last.
 *
 * The `!da` branches are load-bearing. Reddit threads carry no `_event_date`,
 * and an empty string sorts before every real date — which put a 6 PM discussion
 * post above the 7:30 AM events until it was fixed.
 */
export function cmpWhen(a, b) {
  const da = a._event_date || '';
  const db = b._event_date || '';
  if (!da && !db) return startMinutes(a) - startMinutes(b);
  if (!da) return 1;
  if (!db) return -1;
  return da.localeCompare(db) || startMinutes(a) - startMinutes(b);
}

export const SORT_MODES = ['best', 'time', 'popular'];

/** The server returns its own ranking; 'best' preserves that order exactly. */
export function applySort(list, mode) {
  if (mode === 'best') return list;
  const copy = list.slice();
  if (mode === 'time') {
    copy.sort(cmpWhen);
  } else if (mode === 'popular') {
    copy.sort((a, b) => (b.popularity ?? 0.5) - (a.popularity ?? 0.5) || cmpWhen(a, b));
  }
  return copy;
}

// ── Dates ────────────────────────────────────────────────────────────────────

const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;

/**
 * "Sat, Sep 12" in the viewer's locale.
 *
 * Built from the parts rather than `new Date(iso)`, deliberately: the string
 * form is parsed as UTC and then rendered locally, so west of Greenwich every
 * date displays as the day before.
 */
export function formatCardDate(iso) {
  const m = ISO.exec(iso || '');
  if (!m) return iso || '';
  const d = new Date(+m[1], +m[2] - 1, +m[3]);
  return d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
}

/** Today in local time as YYYY-MM-DD — again not via toISOString, same reason. */
export function todayIso(now = new Date()) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

export function addDays(iso, days) {
  const m = ISO.exec(iso || '');
  if (!m) return iso || '';
  const d = new Date(+m[1], +m[2] - 1, +m[3]);
  d.setDate(d.getDate() + days);
  return todayIso(d);
}

/**
 * The Friday of the coming weekend, and whether "this weekend" spans a range.
 *
 * Saturday and Sunday count as already in the weekend and return themselves —
 * clicking "This Weekend" on a Saturday should not jump you forward six days.
 */
export function weekendStart(iso) {
  const m = ISO.exec(iso || '');
  if (!m) return iso || '';
  const d = new Date(+m[1], +m[2] - 1, +m[3]);
  const day = d.getDay();                       // 0 Sun … 6 Sat
  if (day === 0 || day === 6) return iso;
  return addDays(iso, 5 - day);
}

/* The .ics builder lived here — `buildIcs`, `icsFilename`, `icsStamp`,
   `icsEscape` and `hashString`. The server builds the file now
   (`POST /api/city/event.ics`, using `core/ics.py`, which dining shares),
   because the delivery was the broken half: a Blob plus a synthetic
   `<a download>` does not reliably produce a file on iOS Safari, and a real
   form navigation does.

   Deleted rather than left in place. Two implementations of one format is how
   they drift, and a tested-but-uncalled builder is the one a future caller
   reaches for by mistake. The format is pinned in `apps/city/tests/
   test_event_ics.py` and `apps/dining/tests/test_ics_export.py`. */

// ── Filtering ────────────────────────────────────────────────────────────────

/**
 * Apply the source chips and the sort, in that order.
 *
 * Order matters for 'best': the server's ranking is a property of the whole
 * result set, so filtering first and sorting second preserves the relative
 * order of what survives, while sorting first and filtering second would too —
 * but only because 'best' is a no-op. Keeping filter-then-sort makes that
 * independent of the mode.
 */
export function visibleEvents(events, { disabledSources = new Set(), sort = 'best' } = {}) {
  const kept = events.filter((e) => !disabledSources.has(e.source));
  return applySort(kept, sort);
}

/** Every source present, with a count, ordered by count then name. */
export function sourceCounts(events) {
  const counts = new Map();
  for (const e of events) {
    const src = e.source || 'Unknown';
    counts.set(src, (counts.get(src) || 0) + 1);
  }
  return [...counts.entries()]
    .map(([source, count]) => ({ source, count }))
    .sort((a, b) => b.count - a.count || a.source.localeCompare(b.source));
}

/**
 * Every source the search *asked*, not only the ones that answered.
 *
 * Counting the events can only ever show sources that returned something,
 * which makes the one case worth seeing — a scraper that returned nothing —
 * indistinguishable from a quiet day. Reddit was blocked for three days and
 * this screen looked completely normal; it was found by curling the health
 * endpoint.
 *
 * `unconfigured` is kept apart from `silent` on purpose. A source nobody has
 * given a key to has not failed, and folding it in is how "not set up" starts
 * reading as "broken" — the same mistake `source_health` avoids server-side by
 * refusing to record a zero for a source it never asked.
 *
 * Falls back to the event-derived counts when the server sent no `sources`
 * block, so an older response still renders.
 */
export function sourceRows(events, sources) {
  const answered = new Map(sourceCounts(events).map((r) => [r.source, r.count]));
  if (!sources || !sources.counts) {
    return [...answered].map(([source, count]) => ({ source, count, state: 'ok' }));
  }

  const unconfigured = new Set(sources.unconfigured || []);
  const rows = [];
  for (const [source, count] of Object.entries(sources.counts)) {
    if (unconfigured.has(source)) continue;
    rows.push({ source, count: answered.get(source) ?? count, state: count > 0 ? 'ok' : 'silent' });
  }
  // A source that produced events but is somehow absent from the server's list
  // still belongs on screen — better a row we cannot explain than a missing one.
  for (const [source, count] of answered) {
    if (!rows.some((r) => r.source === source)) rows.push({ source, count, state: 'ok' });
  }
  for (const source of unconfigured) {
    rows.push({ source, count: 0, state: 'unconfigured' });
  }

  const rank = { ok: 0, silent: 1, unconfigured: 2 };
  return rows.sort((a, b) =>
    rank[a.state] - rank[b.state]
    || b.count - a.count
    || a.source.localeCompare(b.source));
}

// ── The filter stack ─────────────────────────────────────────────────────────

const FREE_PRICES = new Set(['free', '$0', '', 'unknown']);

/**
 * Every filter the controls expose, applied in the original's order.
 *
 * Ported as-is, asymmetries included — they are recorded in `lib.test.js` rather
 * than tidied, because this runs against the same server the old page ran
 * against and "the results changed" during a UI port is indistinguishable from
 * a scraper regression.
 *
 * Two are worth knowing before reading the code:
 *
 *   - **Unknown is indoors.** `indoorOnly` keeps events whose `indoor_outdoor`
 *     is empty; `outdoorOnly` drops them. Most sources publish nothing, so the
 *     alternative was an outdoors filter that returned almost nothing.
 *   - **An unknown price is both free and paid.** `freeOnly` counts `"unknown"`
 *     as free; `paidOnly` only excludes `""`, so `"unknown"` survives that too.
 *     An event priced `"unknown"` therefore appears under both, which is
 *     inconsistent but errs toward showing rather than hiding.
 */
export function inBounds(event, bbox) {
  if (!Array.isArray(bbox) || bbox.length !== 4) return true;
  const point = pointOf(event);
  if (!point) return false;
  const [lon, lat] = point;
  const [west, south, east, north] = bbox;
  return lon >= west && lon <= east && lat >= south && lat <= north;
}

/**
 * The events in one borough, from a harvest that covers every enabled borough.
 *
 * The server asks each source once for all the boroughs switched on (one
 * request covers them all) and stamps each event with the borough its address
 * resolves to. Picking Manhattan used to change the neighborhood chips and
 * nothing else, so Brooklyn events stayed on the page under a Manhattan pick.
 * An event with no borough (no address the server could place) stays: it
 * can't be ruled out, and hiding it would hide every citywide listing.
 */
export function inBorough(events, label) {
  if (!label) return events;
  const want = label.toLowerCase();
  return events.filter((e) => !e.borough || e.borough.toLowerCase() === want);
}

export function filterEvents(events, filters = {}) {
  const {
    query = '',
    categories = new Set(),          // empty or containing 'all' means no filter
    neighborhoods = new Set(),
    zips = new Set(),
    zipsForSelection = [],
    times = new Set(),
    disabledSources = new Set(),
    bbox = null,
    outdoorOnly = false,
    indoorOnly = false,
    freeOnly = false,
    paidOnly = false,
  } = filters;

  let out = events;

  // Text first: it is the cheapest way to cut a hundred events to five, and
  // every other filter then runs over less. Matches title, venue and
  // description because "jazz" might be any of the three — the title names the
  // act, the venue names the room, and a description often carries the only
  // mention of what a thing actually is.
  const needle = query.trim().toLowerCase();
  if (needle) {
    out = out.filter((e) => (
      `${e.title || ''} ${e.venue || ''} ${e.description || ''} ${e.category || ''}`
        .toLowerCase()
        .includes(needle)
    ));
  }

  if (categories.size && !categories.has('all')) {
    out = out.filter((e) => categories.has(e.category));
  }

  // Picking a neighborhood means everywhere inside it; an explicit zip
  // selection narrows within that. Events the server could not place are
  // excluded once either is on — "in Williamsburg" has to actually mean it.
  if (zips.size) {
    out = out.filter((e) => matchesZip(e, [...zips]));
  } else if (neighborhoods.size) {
    out = out.filter((e) => {
      const keys = e.neighborhood_keys || [];
      if (keys.some((k) => neighborhoods.has(k))) return true;
      // Fall back to zips for anything the server labeled loosely.
      return matchesZip(e, zipsForSelection);
    });
  }

  if (times.size) out = out.filter((e) => times.has(e.time_of_day || ''));
  if (disabledSources.size) out = out.filter((e) => !disabledSources.has(e.source || 'Unknown'));
  if (Array.isArray(bbox) && bbox.length === 4) out = out.filter((e) => inBounds(e, bbox));

  if (outdoorOnly) {
    out = out.filter((e) => {
      const val = (e.indoor_outdoor || '').toLowerCase();
      return val === 'outdoor' || val === 'both';
    });
  }
  if (indoorOnly) {
    out = out.filter((e) => {
      const val = (e.indoor_outdoor || '').toLowerCase();
      return val === 'indoor' || val === 'both' || val === '';
    });
  }
  if (freeOnly) {
    out = out.filter((e) => {
      if (typeof e.is_free === 'boolean') return e.is_free;
      return FREE_PRICES.has((e.price || '').toLowerCase());
    });
  }
  if (paidOnly) {
    out = out.filter((e) => {
      if (typeof e.is_free === 'boolean') return !e.is_free;
      const price = (e.price || '').toLowerCase();
      return price !== 'free' && price !== '$0' && price !== '';
    });
  }

  return out;
}

function matchesZip(event, zips) {
  const zip = (event.zip_code || '').toString().trim();
  const address = event.address || '';
  return zips.some((z) => zip === z || address.includes(z));
}

/**
 * Which filters are responsible for an empty result, each with a key to clear it.
 *
 * The empty state names them rather than saying "no events": with nine filters
 * available it is genuinely easy to have two on and forget one, and "0 events"
 * then reads as a broken scraper.
 */
export function activeFilterSummary(filters = {}, labels = {}) {
  const {
    query = '',
    categories = new Set(), neighborhoods = new Set(), zips = new Set(),
    times = new Set(), disabledSources = new Set(), bbox = null,
    freeOnly = false, paidOnly = false, outdoorOnly = false, indoorOnly = false,
  } = filters;
  const active = [];
  const plural = (n, word) => `${n} ${word}${n > 1 ? 's' : ''}`;

  // First, because when a search matches nothing it is almost always the
  // reason. Leaving it out made "116 events found, none match" report itself
  // as "no events found for this date" — the broken-scraper reading this whole
  // summary exists to prevent, reintroduced by adding a filter it did not know
  // about.
  if (query.trim()) active.push({ key: 'query', label: `Search: "${query.trim()}"` });

  if (categories.size && !categories.has('all')) {
    active.push({ key: 'cats', label: `Categories: ${[...categories].join(', ')}` });
  }
  if (neighborhoods.size) {
    active.push({
      key: 'nbhds',
      label: [...neighborhoods].map((k) => labels[k] || k).join(', '),
    });
  }
  if (zips.size) active.push({ key: 'zips', label: plural(zips.size, 'zip code') });
  if (times.size) active.push({ key: 'times', label: `Time: ${[...times].join(', ')}` });
  if (freeOnly) active.push({ key: 'free', label: 'Free only' });
  if (paidOnly) active.push({ key: 'paid', label: 'Paid only' });
  if (outdoorOnly) active.push({ key: 'outdoor', label: 'Outdoors only' });
  if (indoorOnly) active.push({ key: 'indoor', label: 'Indoors only' });
  if (Array.isArray(bbox) && bbox.length === 4) active.push({ key: 'bbox', label: 'Map area' });
  if (disabledSources.size) {
    active.push({ key: 'sources', label: `${plural(disabledSources.size, 'source')} hidden` });
  }
  return active;
}

// ── The sentence ─────────────────────────────────────────────────────────────
//
// The controls read as a sentence — "I want to go out today in Brooklyn ·
// Williamsburg. I want to see anything but only anything goes at any time." —
// so each slot needs a short phrase rather than a control label. These build
// them.

const TIME_LABELS = {
  Morning: 'mornings',
  Afternoon: 'afternoons',
  Evening: 'evenings',
  'All Day': 'all day',
};

/**
 * "today", "tomorrow", "this Friday", "Sep 20", or a weekend range.
 *
 * `today` is injected rather than read from the clock so the boundary cases are
 * testable: "this Friday" only applies inside the coming week, and the
 * arithmetic is done on local midnight because a date at 23:00 is otherwise a
 * day out.
 */
export function dateLabel(iso, { isWeekend = false, today = new Date() } = {}) {
  const m = ISO.exec(iso || '');
  if (!m) return '';
  const date = new Date(+m[1], +m[2] - 1, +m[3]);
  const fmt = (d, opts) => d.toLocaleDateString('en-US', opts);

  if (isWeekend) {
    const monday = new Date(date);
    monday.setDate(date.getDate() + 3);
    const short = { month: 'short', day: 'numeric' };
    return `the weekend (${fmt(date, short)}–${fmt(monday, short)})`;
  }

  const midnight = new Date(today);
  midnight.setHours(0, 0, 0, 0);
  const days = Math.round((date - midnight) / 86400000);
  if (days === 0) return 'today';
  if (days === 1) return 'tomorrow';
  if (days > 1 && days < 7) return 'this ' + fmt(date, { weekday: 'long' });
  return fmt(date, { month: 'short', day: 'numeric' });
}

export function categoryLabel(categories) {
  if (!categories.size || categories.has('all')) return 'anything';
  const names = [...categories];
  return names.length === 1 ? names[0].toLowerCase() : `${names.length} categories`;
}

export function filterLabel({ freeOnly, paidOnly, outdoorOnly, indoorOnly } = {}) {
  const active = [];
  if (freeOnly) active.push('free');
  if (paidOnly) active.push('paid');
  if (outdoorOnly) active.push('outdoors');
  if (indoorOnly) active.push('indoors');
  return active.length ? active.join(' · ') : 'anything goes';
}

export function timeLabel(times) {
  if (!times.size) return 'any time';
  const names = [...times].map((t) => TIME_LABELS[t] || t);
  return names.length === 1 ? names[0] : `${names.length} times`;
}

/**
 * How many events each filter option would leave, given every *other* filter.
 *
 * This is what lets the controls show a live count beside each option, and it
 * is the whole reason the search sentence could be retired. That interface
 * hid nine filters behind six dropdowns, so choosing one meant opening a menu,
 * picking blind, closing it, and reading a number that might be zero. Counts
 * computed here mean the number is on the control before it is clicked, and an
 * option that would empty the page can be shown as unavailable rather than
 * discovered by trying it.
 *
 * A facet excludes *itself* from the filters it counts against — the standard
 * rule for faceted search, and the one that makes multi-select read correctly.
 * Counting Music against a filter set that already says "category = Music"
 * would report every other category as zero, which is true and useless: with
 * Music on, the question a reader is asking of the Food chip is "and how many
 * if I add Food", not "how many Food events are also Music".
 */
export function facetCounts(events, filters = {}, options = {}) {
  const { neighborhoodKeys = [] } = options;

  const without = (name) => {
    const rest = { ...filters };
    // `query` is deliberately never lifted. It has no chips of its own to
    // count, and a search for "jazz" should narrow what every other chip
    // promises — otherwise Music would offer forty while the page shows three.
    if (name === 'neighborhoods') {
      // zips are the finer half of the same choice, so they lift together.
      rest.neighborhoods = new Set();
      rest.zips = new Set();
      rest.zipsForSelection = [];
    } else if (name === 'price') {
      rest.freeOnly = false;
      rest.paidOnly = false;
    } else if (name === 'place') {
      rest.outdoorOnly = false;
      rest.indoorOnly = false;
    } else {
      rest[name] = new Set();
    }
    return filterEvents(events, rest);
  };

  const tally = (pool, pick) => {
    const counts = {};
    for (const event of pool) {
      for (const key of pick(event)) {
        if (key) counts[key] = (counts[key] || 0) + 1;
      }
    }
    return counts;
  };

  const categoryPool = without('categories');
  const timePool = without('times');
  const hoodPool = without('neighborhoods');
  const pricePool = without('price');
  const placePool = without('place');

  return {
    categories: tally(categoryPool, (e) => [e.category || 'Other']),
    times: tally(timePool, (e) => [e.time_of_day || '']),
    // An event can sit in more than one neighborhood, and counting it in each
    // is correct: both chips would genuinely return it.
    neighborhoods: (() => {
      const counts = tally(hoodPool, (e) => e.neighborhood_keys || []);
      // Anything the server could not place is invisible to every chip, which
      // is worth surfacing rather than leaving as a silent gap between the
      // total and the sum of the parts.
      for (const key of neighborhoodKeys) if (!(key in counts)) counts[key] = 0;
      return counts;
    })(),
    // Counted by running the real filter, not by restating it. The first
    // version restated it and drifted immediately: filterEvents treats an
    // "unknown" price as paid, and the copy here treated it as neither, so the
    // Paid chip would have promised fewer events than clicking it returned.
    // A count that disagrees with its own filter is worse than no count.
    free: filterEvents(pricePool, { freeOnly: true }).length,
    paid: filterEvents(pricePool, { paidOnly: true }).length,
    outdoor: filterEvents(placePool, { outdoorOnly: true }).length,
    indoor: filterEvents(placePool, { indoorOnly: true }).length,
  };
}

/** The order a day reads in. Anything unrecognized falls to the end. */
export const TIME_BANDS = ['Morning', 'Afternoon', 'Evening', 'All Day'];

/**
 * Events split into the bands of a day, in the order a day happens.
 *
 * A hundred cards in one grid is a list you scroll past rather than read, and
 * the question being asked of it is almost always "what is on when I am free".
 * Grouping answers that directly; sorting cannot, because whatever the sort
 * puts first, the reader still has to scan the whole grid to find the evening.
 *
 * The sort is not replaced — it orders events *within* each band, so "best
 * match" still means the strongest listings lead, just within the part of the
 * day they belong to.
 *
 * Empty bands are dropped rather than shown empty: a heading with nothing
 * under it is a gap the reader has to interpret.
 */
export function groupByTime(events, { today, minute } = {}) {
  const over = events.filter((event) => isOver(event, today, minute));
  const buckets = new Map(TIME_BANDS.map((band) => [band, []]));
  const other = [];

  for (const event of events) {
    if (over.includes(event)) continue;
    const band = event.time_of_day || '';
    if (buckets.has(band)) buckets.get(band).push(event);
    else other.push(event);
  }

  const groups = TIME_BANDS
    .map((band) => ({ key: band, label: band, events: buckets.get(band) }))
    .filter((group) => group.events.length > 0);

  // Events whose time nothing could read still have to appear somewhere, and
  // the end of the day is the least misleading place for them — the beginning
  // would claim a morning the data does not support.
  if (other.length) groups.push({ key: 'unscheduled', label: 'Time not listed', events: other });
  // Last, so the first thing on the screen can still be gone to.
  if (over.length) groups.push({ key: 'over', label: 'Earlier today', events: over });
  return groups;
}

/**
 * The acts an event names, to offer as artists to follow: the title split
 * where a bill divides ("Caribou: Honey Tour" → Caribou; "Four Tet b2b
 * Floating Points" → both), then each line-up entry. Never a model: the
 * server matches names by the same kind of rule (apps/city/follows.py).
 */
const BILL_SPLIT = /\s[-–—|]\s|:|,|\s\+\s|\s(?:w\/|with|feat\.?|ft\.?|featuring|b2b|presents)\s/i;
const TAIL = /\s*\((?:dj set|live|live set)\)\s*$|\s+(?:dj set|live)$/i;

export function followableArtists(event) {
  const out = [];
  const seen = new Set();
  const add = (raw) => {
    const name = String(raw || '').replace(TAIL, '').replace(/\s+/g, ' ').trim();
    const key = name.toLowerCase();
    if (!name || name.length > 80 || seen.has(key) || /^and \d+ more listing/i.test(name)) return;
    seen.add(key);
    out.push(name);
  };
  const parts = String(event?.title || '').split(BILL_SPLIT);
  // The title's first part is the headline; its later parts are a tour name
  // as often as an act, so only a bill's ("b2b", "with") are offered.
  add(parts[0]);
  if (/\s(?:w\/|with|b2b|feat\.?|ft\.?|featuring)\s|\s\+\s/i.test(event?.title || '')) parts.slice(1).forEach(add);
  for (const entry of Array.isArray(event?.lineup) ? event.lineup : []) add(entry);
  return out.slice(0, 6);
}

/** The same key the server stores a follow under, closely enough to say "Following". */
export function followKey(name) {
  return String(name || '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase()
    .replace(/&/g, ' and ').replace(/['’`]/g, '').replace(/[^a-z0-9]+/g, ' ').trim()
    .replace(/\s(?:feat|ft|featuring)\b.*$/, '').replace(/^the /, '');
}
