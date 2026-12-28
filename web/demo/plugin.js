/**
 * The demo copy's API: recorded, fictional responses instead of the server.
 *
 * Active only when Vite runs with `SUPERAPP_SEED=demo` (dev or preview); the
 * normal build and the deployed app never include it. The responses come from
 * `scripts/demo-seed.py`, which seeds a throwaway copy of the real server with
 * invented data and records what each screen asks for when it opens.
 *
 *   GET with a recording       the recording
 *   GET /api/day/<other date>  an empty day, so Today can page through dates
 *   GET with no recording      404 {"detail": "Not in the demo copy"}
 *   anything else             403 {"detail": "The demo copy is read-only"}
 *
 * A lookup matches the exact path and query first, then the path alone, so a
 * screen that adds `?today=` for a different day still gets its data.
 */
import { readFileSync, statSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { gzipSync } from 'node:zlib';

// Not `new URL(…, import.meta.url)`: under jsdom, where src/headings.test.jsx reads this copy, Vite
// rewrites that to an http address.
export const DEMO_FILE = join(dirname(fileURLToPath(import.meta.url)), 'api.json');

export function loadDemo(file = DEMO_FILE) {
  return JSON.parse(readFileSync(file, 'utf8'));
}

/**
 * The demo copy's "now": 18:30 on its recorded day in New York (EDT until
 * Nov 1, EST after). The screenshots freeze the browser's clock here
 * (e2e/fixtures.js), and every time this copy stamps into an answer is this
 * one, never the machine's: a trip sync stamped with the real time read
 * "Synced 6 h ago" in baselines rendered at noon on the demo day and "Synced
 * just now" in every run after it, so Trip failed at all 16 sizes (Nov 7).
 */
export function demoNow(today) {
  const [, m, d] = today.split('-').map(Number);
  const edt = (m > 3 && m < 11) || (m === 11 && d === 1) || (m === 3 && d >= 8);
  return new Date(`${today}T18:30:00${edt ? '-04:00' : '-05:00'}`);
}

/** demoNow as the server writes a stamp: UTC, whole seconds, with a `Z`. */
const demoStamp = (demo) => demoNow(demo.today).toISOString().replace(/\.\d+Z$/, 'Z');

const EMPTY_DAY = (date) => ({
  date,
  dining: { planned: null, block: null },
  kitchen: { meals: [] },
  city: { saved: [] },
  trip: { stops: [] },
});

function enrichHome(demo, rawHome) {
  if (!rawHome || typeof rawHome !== 'object') return rawHome;
  const home = structuredClone(rawHome);
  const tiles = home.tiles || {};
  const baseDate = new Date(`${demo.today}T12:00:00Z`);

  if (tiles.money && !tiles.money.quiet) {
    if (!tiles.money.pacing || typeof tiles.money.pacing !== 'object') {
      tiles.money.pacing = {
        ratio: 0.78,
        days_left: 8,
        per_day: 702.5,
        short: false,
      };
    }
    if (!tiles.money.pacing.series) {
      const daysLeft = Math.max(2, Math.min(14, Number(tiles.money.pacing.days_left) || 8));
      const perDay = Number(tiles.money.pacing.per_day) || 120;
      const startBal = Math.round(perDay * daysLeft);
      const series = [];
      for (let i = 0; i <= daysLeft; i += 1) {
        const iso = new Date(baseDate.getTime() + i * 86400000).toISOString().slice(0, 10);
        const isLast = i === daysLeft;
        const balance = isLast ? startBal + 2400 : Math.max(0, Math.round(startBal - i * (perDay * 0.65)));
        series.push({ date: iso, balance });
      }
      tiles.money.pacing.series = series;
    }
  }

  if (tiles.kitchen && tiles.kitchen.pantry_total == null) {
    const dayRec = demo.responses[`GET /api/day/${demo.today}`];
    const meal = dayRec?.kitchen?.meals?.[0];
    const recipes = Array.isArray(demo.responses['GET /api/kitchen/recipes'])
      ? demo.responses['GET /api/kitchen/recipes']
      : (demo.responses['GET /api/kitchen/recipes']?.recipes || []);
    const recipe = meal?.recipeId ? recipes.find((r) => String(r.id) === String(meal.recipeId)) : null;
    const ingLines = String(recipe?.ingredients || '').split('\n').map((l) => l.trim()).filter(Boolean);
    if (ingLines.length > 0) {
      tiles.kitchen.pantry_total = ingLines.length;
      tiles.kitchen.pantry_matched = Math.max(1, Math.min(ingLines.length, ingLines.length - 1));
    }
  }

  return home;
}

const DEMO_HOOD_COORDS = {
  gowanus: [40.6733, -73.9903],
  williamsburg: [40.7081, -73.9571],
  'park-slope': [40.6721, -73.9778],
  'prospect-heights': [40.6775, -73.9685],
  greenpoint: [40.7304, -73.9514],
  bushwick: [40.6944, -73.9213],
};

function enrichCityEvents(body) {
  if (!body?.data?.events) return body;
  const out = structuredClone(body);
  // Leave up to 2 tail events unplaced so client-side geocoding (/venues/locate) runs in the demo.
  const cutoff = Math.max(0, out.data.events.length - 2);
  out.data.events = out.data.events.map((ev, idx) => {
    if (Number.isFinite(Number(ev.lat)) && Number.isFinite(Number(ev.lon))) return ev;
    if (idx >= cutoff) return ev;
    const hood = (ev.neighborhood_keys || [])[0];
    const base = DEMO_HOOD_COORDS[hood] || [40.6892, -73.9857];
    const jitter = (idx % 5) * 0.0018;
    return { ...ev, lat: Number((base[0] + jitter).toFixed(4)), lon: Number((base[1] - jitter).toFixed(4)) };
  });
  return out;
}

function moneyCategoryMatcher(demo, categoryId) {
  if (!categoryId) return () => true;
  if (categoryId === 'none') return (tx) => !tx.category;
  const cats = demo.responses['GET /api/money/categories']?.items || [];
  const family = new Set([categoryId]);
  for (const c of cats) {
    if (c.parent === categoryId) family.add(c.id);
  }
  return (tx) => family.has(tx.category);
}

/** What the demo copy answers for one request: { status, body }. */
export function answer(demo, method, url, reqBody = null) {
  const parsed = new URL(url, 'http://demo.local');
  const { pathname, search, searchParams } = parsed;

  if (method === 'GET' && pathname === '/api/money/activity' && search) {
    const work = searchParams.get('work');
    if (work && work !== 'only' && work !== 'hide') {
      return { status: 422, body: { detail: 'String should match pattern \'^(only|hide)$\'' } };
    }
    const base = demo.responses['GET /api/money/activity'] || { items: [], next: null, sort: 'newest', summary: {} };
    const account = searchParams.get('account');
    const owner = searchParams.get('owner');
    const start = searchParams.get('start');
    const end = searchParams.get('end');
    const category = searchParams.get('category');
    const kinds = searchParams.get('kind') ? new Set(searchParams.get('kind').split(',')) : null;
    const leastRaw = searchParams.get('least');
    const mostRaw = searchParams.get('most');
    const least = leastRaw !== null && leastRaw !== '' ? Number(leastRaw) : null;
    const most = mostRaw !== null && mostRaw !== '' ? Number(mostRaw) : null;
    const flag = searchParams.get('flag');
    const shop = searchParams.get('shop');
    const workTrip = searchParams.get('work_trip');
    const tag = searchParams.get('tag');
    const reviewOnly = ['1', 'true'].includes((searchParams.get('review') || '').toLowerCase());
    const q = (searchParams.get('q') || '').trim().toLowerCase();
    const sortParam = searchParams.get('sort') || 'newest';
    const sort = ['newest', 'oldest', 'largest', 'smallest'].includes(sortParam) ? sortParam : 'newest';
    const before = searchParams.get('before') || '';
    const limit = Math.max(1, Math.min(500, Number(searchParams.get('limit')) || 100));
    const catMatch = moneyCategoryMatcher(demo, category);
    const matched = (base.items || []).filter((tx) => {
      const txKind = tx.kind || 'spend';
      if (account && tx.account_id !== account) return false;
      if (owner) {
        const payer = tx.account_joint ? 'joint' : (tx.account_owner || 'me');
        if (payer !== owner) return false;
      }
      if (start && tx.date < start) return false;
      if (end && tx.date > end) return false;
      if (kinds && !kinds.has(txKind)) return false;
      if (!catMatch(tx)) return false;
      if (Number.isFinite(least) && Math.abs(Number(tx.amount) || 0) < least) return false;
      if (Number.isFinite(most) && Math.abs(Number(tx.amount) || 0) > most) return false;
      if (flag === 'need_you' && (tx.looked_at || !tx.guess)) return false;
      if (flag === 'unsorted' && tx.category) return false;
      if (flag === 'pending' && !tx.pending) return false;
      if (flag === 'private' && !tx.private) return false;
      if (flag === 'shared' && !tx.shared) return false;
      if (flag === 'noted' && !String(tx.note || tx.partner_note || '').trim()) return false;
      if (shop && (tx.private || String(tx.merchant_key || '').toLowerCase() !== shop.toLowerCase())) return false;
      if (work === 'hide' && tx.work) return false;
      if (work === 'only' && !tx.work) return false;
      if (workTrip && (!tx.work || String(tx.work_trip_id ?? '') !== String(workTrip))) return false;
      if (tag && (!Array.isArray(tx.tags) || !tx.tags.some((t) => String(t?.id ?? t) === String(tag)))) return false;
      if (reviewOnly && (tx.looked_at || (txKind !== 'spend' && txKind !== 'refund'))) return false;
      if (q) {
        const hay = [tx.name, tx.shown_name, tx.merchant_name, tx.category_name, tx.note]
          .filter(Boolean).join(' ').toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    matched.sort((a, b) => {
      if (sort === 'oldest') return a.date.localeCompare(b.date) || String(a.id).localeCompare(String(b.id));
      if (sort === 'largest') return Math.abs(Number(b.amount) || 0) - Math.abs(Number(a.amount) || 0) || b.date.localeCompare(a.date);
      if (sort === 'smallest') return Math.abs(Number(a.amount) || 0) - Math.abs(Number(b.amount) || 0) || b.date.localeCompare(a.date);
      return b.date.localeCompare(a.date) || String(b.id).localeCompare(String(a.id));
    });

    const round2 = (n) => Math.round(n * 100) / 100;
    const spent = round2(matched.reduce((s, tx) => {
      const k = tx.kind || 'spend';
      return k === 'spend' || k === 'refund' ? s + (Number(tx.amount) || 0) : s;
    }, 0));
    const income = round2(matched.reduce((s, tx) => (
      (tx.kind || 'spend') === 'income' ? s - (Number(tx.amount) || 0) : s
    ), 0));
    const net = round2(income - spent);
    const unreviewed = matched.filter((tx) => {
      const k = tx.kind || 'spend';
      return !tx.looked_at && (k === 'spend' || k === 'refund');
    }).length;

    let offset = 0;
    let sliceSource = matched;
    if (before.startsWith('o:')) {
      offset = Math.max(0, Number(before.slice(2)) || 0);
      sliceSource = matched.slice(offset);
    } else if (before.includes('|')) {
      const [bDate, bId] = before.split('|');
      sliceSource = matched.filter((tx) => (
        sort === 'oldest'
          ? (tx.date > bDate || (tx.date === bDate && String(tx.id) > bId))
          : (tx.date < bDate || (tx.date === bDate && String(tx.id) < bId))
      ));
    }
    const page = sliceSource.slice(0, limit);
    const hasMore = sliceSource.length > page.length;
    const last = page.at(-1);
    const next = hasMore && last
      ? (sort === 'newest' || sort === 'oldest' ? `${last.date}|${last.id}` : `o:${offset + page.length}`)
      : null;

    return {
      status: 200,
      body: {
        items: page,
        next,
        sort,
        summary: { count: matched.length, spent, income, net, unreviewed },
      },
    };
  }

  if (method === 'POST' && pathname === '/api/city/venues/locate') {
    const venues = Array.isArray(reqBody?.venues) ? reqBody.venues : [];
    const events = demo.responses['POST /api/city/events']?.data?.events || [];
    const pins = venues.map((v, idx) => {
      const venueName = String(v?.venue || '').toLowerCase();
      const hit = venueName && events.find((ev) => String(ev.venue || '').toLowerCase() === venueName);
      const hood = (hit?.neighborhood_keys || [])[0];
      const base = DEMO_HOOD_COORDS[hood] || [40.7128, -74.006];
      const offset = (idx % 5) * 0.0014;
      return {
        lat: Number((base[0] + offset).toFixed(4)),
        lon: Number((base[1] - offset).toFixed(4)),
        origin: 'demo',
      };
    });
    return { status: 200, body: { pins, pending: false } };
  }

  if (method === 'GET' && pathname === '/api/money/spending/category/purchases') {
    const work = searchParams.get('work');
    const category = searchParams.get('category') || 'none';
    const month = searchParams.get('month') || '';
    const onlyType = searchParams.get('type');
    const limit = Math.max(1, Math.min(100, Number(searchParams.get('limit')) || 15));
    const base = demo.responses['GET /api/money/activity'] || { items: [] };
    const catMatch = onlyType === 'own'
      ? (tx) => tx.category === category
      : moneyCategoryMatcher(demo, onlyType || category);
    const matched = (base.items || []).filter((tx) => {
      if ((tx.kind || 'spend') !== 'spend' && tx.kind !== 'refund') return false;
      if (month && !String(tx.date || '').startsWith(`${month}-`)) return false;
      if (!catMatch(tx)) return false;
      if (work !== 'include' && tx.work) return false;
      return true;
    });
    const spent = Math.round(matched.reduce((s, tx) => s + (Number(tx.amount) || 0), 0) * 100) / 100;
    return {
      status: 200,
      body: {
        category,
        count: matched.length,
        spent,
        items: matched.slice(0, limit).map((tx) => ({
          id: tx.id,
          date: tx.date,
          name: tx.shown_name || tx.merchant_name || tx.name,
          amount: tx.amount,
          category: tx.category,
          category_name: tx.category_name,
          pending: Boolean(tx.pending),
          private: Boolean(tx.private),
          split: Boolean(tx.split),
        })),
      },
    };
  }

  const exact = demo.responses[`${method} ${pathname}${search}`];
  if (exact !== undefined) {
    let body = method === 'GET' && pathname === '/api/home' ? enrichHome(demo, exact) : exact;
    if (method === 'POST' && pathname === '/api/city/events') body = enrichCityEvents(body);
    return { status: 200, body };
  }
  const byPath = Object.entries(demo.responses)
    .find(([key]) => key.split('?')[0] === `${method} ${pathname}`);
  if (byPath) {
    let body = method === 'GET' && pathname === '/api/home' ? enrichHome(demo, byPath[1]) : byPath[1];
    if (method === 'POST' && pathname === '/api/city/events') body = enrichCityEvents(body);
    return { status: 200, body };
  }
  // Measurements the demo build's own pages send: accepted and dropped, so
  // the demo copy logs no errors (Lighthouse counts them).
  if (method === 'POST' && (pathname === '/api/vitals' || pathname === '/api/usage')) {
    return { status: 200, body: { kept: 0, skipped: 0, demo: true } };
  }
  if (method === 'POST' && pathname === '/api/handoff') {
    return { status: 200, body: { ok: true, hid: 1, demo: true } };
  }
  // The trip refreshes itself from Notion when its copy is over 30 minutes
  // old, which the recording always is. A refusal here put a red "read-only"
  // banner above the tabs and pushed the page down (a 0.067 layout shift);
  // answering as a sync that found nothing new is what the real server says
  // when Notion has not changed.
  // Trip's menu reader (phase 4.10): a fictional menu, read, so the card
  // works in the demo copy without a model.
  // The short version of a long note (phase 4.11): none in the demo copy,
  // which has no model behind it, so notes show as themselves.
  if (method === 'GET' && pathname.startsWith('/api/kitchen/recipes/') && pathname !== '/api/kitchen/recipes/trash') {
    const rid = decodeURIComponent(pathname.slice('/api/kitchen/recipes/'.length).replace(/\/$/, ''));
    if (rid && !rid.includes('/')) {
      const raw = demo.responses['GET /api/kitchen/recipes'];
      const list = Array.isArray(raw) ? raw : (raw?.recipes || []);
      const found = list.find((r) => String(r.id) === rid);
      return found ? { status: 200, body: found } : { status: 404, body: { error: 'not found' } };
    }
  }
  if (method === 'GET' && pathname.startsWith('/api/trip/gist/')) {
    return { status: 200, body: { line: null, reason: 'demo' } };
  }
  if (method === 'POST' && pathname === '/api/trip/menu') {
    return { status: 200, body: { model: 'demo', read_at: demoStamp(demo), items: [
      { original: 'Tacos al pastor', english: 'Spit-roasted pork tacos with pineapple', price: 85, section: 'Tacos', ask: '' },
      { original: 'Tacos de suadero', english: 'Slow-cooked beef brisket tacos', price: 80, section: 'Tacos', ask: '' },
      { original: 'Pescado a la talla', english: 'Butterflied grilled fish, red and green chile', price: 520, section: 'Del mar', ask: 'sold by weight' },
      { original: 'Agua de jamaica', english: 'Hibiscus iced drink', price: 45, section: 'Bebidas', ask: '' },
    ] } };
  }
  // The AI log: a few fictional calls, so /ai-log has something to show.
  if (method === 'GET' && pathname === '/api/ai-log') {
    const at = (h, m) => `2026-10-22T${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:00Z`;
    return { status: 200, body: {
      summary: [{ feature: 'capture', calls: 12, failed: 0, typical_ms: 1420, last: at(22, 10) },
        { feature: 'gist', calls: 5, failed: 1, typical_ms: 2210, last: at(19, 40) }],
      calls: [{ feature: 'capture', model: 'claude-haiku-5-5', latency_ms: 1210, outcome: 'ok', at: at(22, 10) },
        { feature: 'gist', model: 'claude-haiku-5-5', latency_ms: 2210, outcome: 'ok', at: at(19, 40) },
        { feature: 'gist', model: 'claude-haiku-5-5', latency_ms: 3010, outcome: 'error', at: at(19, 2) }],
    } };
  }
  // Quick capture (phase 4.3): an empty tray, and a filed card for whatever
  // is typed, so Add shows its card in the demo copy without a model. Save
  // is a write, so it gets the read-only answer like every other.
  if (method === 'GET' && pathname === '/api/capture') return { status: 200, body: { items: [] } };
  if (method === 'POST' && pathname === '/api/capture') {
    return { status: 200, body: { id: 'demo', status: 'draft', source: 'app', text: 'Lilia in Williamsburg, the mafaldini',
      filed: { kind: 'restaurant', kind_name: 'Restaurant', confidence: 0.94, ask: false, how: 'model', model: 'demo',
        title: 'Lilia', why: 'A restaurant to try, with the dish to order.', match: null,
        fields: { name: 'Lilia', neighborhood: 'Williamsburg', cuisine: 'Italian', url: '', note: 'Order the mafaldini.' } } } };
  }
  if (method === 'POST' && pathname === '/api/trip/sync') {
    // What the real server answers when Notion has not changed: every source
    // counted, nothing new, so the phone keeps the plan it has (2026-10-22).
    const none = { added: 0, changed: 0, removed: 0 };
    const success = { ok: true, demo: true, finished_at: demoStamp(demo),
      trip_name: 'Mexico City', missing_properties: [], error: null,
      changes: { itinerary: none, places: none, days: none, stops: [], first: false } };
    return { status: 200, body: { last_attempt: success, last_success: success } };
  }
  // The event stream answers 204, which tells a browser's EventSource to stop
  // reconnecting without logging an error, and so greets it with no `now`: the app's clock takes the server's time as the truth (store/
  // clock.js), and this machine's time is not the demo's. It once sent the
  // real time, the tests' browser at the demo day read it as the day after
  // Lilia's recorded drop, and the launch pad sent the sweep off to Resy
  // (main, Nov 2, from the morning that drop passed).
  if (method === 'GET' && pathname === '/api/events') return { status: 204, body: null };
  // Needs-you (phase 2.7): nothing needs anyone in the demo copy.
  if (method === 'GET' && pathname === '/api/attention') {
    return { status: 200, body: { items: [], counts: { now: 0, today: 0, fyi: 0 }, badge: 0, unread_sources: [] } };
  }
  // Saved searches, arrangements sent from another device, and what dinners
  // cost (Nov 2): none of them in the demo copy, said the way the server says
  // it, so a screen shows its usual state rather than an error.
  if (method === 'GET' && pathname === '/api/prefs/searches') return { status: 200, body: { searches: {} } };
  if (method === 'GET' && pathname === '/api/prefs/layouts') return { status: 200, body: { layouts: {} } };
  // Today's interactive week strip (GET /api/week-strip?around=YYYY-MM-DD):
  // synthesized Mon–Sun from the recorded day and section snapshots so demo
  // screenshots and Playwright tests on /today have realistic pips.
  if (method === 'GET' && pathname === '/api/week-strip') {
    const around = new URL(url, 'http://demo.local').searchParams.get('around') || demo.today;
    const anchor = /^\d{4}-\d{2}-\d{2}$/.test(around) ? new Date(`${around}T12:00:00Z`) : new Date(NaN);
    if (Number.isNaN(anchor.getTime()) || anchor.toISOString().slice(0, 10) !== around) {
      return { status: 400, body: { error: 'around must be a real date, as YYYY-MM-DD' } };
    }
    const monday = new Date(anchor.getTime() - ((anchor.getUTCDay() + 6) % 7) * 86400000);
    const days = [];
    const byIso = new Map();
    for (let i = 0; i < 7; i += 1) {
      const iso = new Date(monday.getTime() + i * 86400000).toISOString().slice(0, 10);
      const entry = {
        date: iso,
        has_meal: false,
        meal_count: 0,
        has_dining: false,
        dining_label: '',
        dining_time: null,
        dining_locked: false,
        has_block: false,
        has_event: false,
        event_count: 0,
        has_trip: false,
        trip_stops: 0,
        has_drop: false,
      };
      days.push(entry);
      byIso.set(iso, entry);

      const recDay = demo.responses[`GET /api/day/${iso}`];
      if (recDay) {
        const meals = recDay.kitchen?.meals || [];
        if (meals.length) { entry.has_meal = true; entry.meal_count = meals.length; }
        const planned = recDay.dining?.planned;
        if (planned && planned.status !== 'cancelled') {
          entry.has_dining = true;
          entry.dining_label = planned.name || '';
          entry.dining_time = planned.time ?? null;
          entry.dining_locked = Boolean(planned.locked);
        }
        if (recDay.dining?.block) entry.has_block = true;
        const saved = recDay.city?.saved || [];
        if (saved.length) { entry.has_event = true; entry.event_count = saved.length; }
        const stops = recDay.trip?.stops || [];
        if (stops.length) { entry.has_trip = true; entry.trip_stops = stops.length; }
      }
    }

    const mealsRec = answer(demo, 'GET', '/api/kitchen/planned');
    if (mealsRec.status === 200 && Array.isArray(mealsRec.body)) {
      const counts = new Map();
      for (const m of mealsRec.body) {
        if (byIso.has(m.date)) counts.set(m.date, (counts.get(m.date) || 0) + 1);
      }
      for (const [iso, count] of counts) {
        const entry = byIso.get(iso);
        if (entry && entry.meal_count === 0) { entry.has_meal = true; entry.meal_count = count; }
      }
    }

    const nightsRec = answer(demo, 'GET', '/api/dining/planned-nights');
    if (nightsRec.status === 200 && Array.isArray(nightsRec.body)) {
      for (const n of nightsRec.body) {
        if (n.status === 'cancelled') continue;
        const entry = byIso.get(n.date);
        if (entry && !entry.has_dining) {
          entry.has_dining = true;
          entry.dining_label = n.display_name || n.custom_name || 'Planned';
          entry.dining_time = n.reservation_time ?? null;
          entry.dining_locked = Boolean(n.locked);
        }
      }
    }

    const savedRec = answer(demo, 'GET', '/api/city/saved');
    const savedEvents = savedRec.status === 200 ? (savedRec.body?.events || []) : [];
    if (Array.isArray(savedEvents)) {
      const counts = new Map();
      for (const ev of savedEvents) {
        const iso = ev._event_date || ev.date;
        if (byIso.has(iso)) counts.set(iso, (counts.get(iso) || 0) + 1);
      }
      for (const [iso, count] of counts) {
        const entry = byIso.get(iso);
        if (entry && entry.event_count === 0) { entry.has_event = true; entry.event_count = count; }
      }
    }

    const tripRec = answer(demo, 'GET', '/api/trip/plan');
    if (tripRec.status === 200 && tripRec.body?.synced) {
      for (const d of tripRec.body.days || []) {
        const entry = byIso.get(d.date);
        const stops = (d.stops || []).length;
        if (entry && stops > 0 && entry.trip_stops === 0) {
          entry.has_trip = true;
          entry.trip_stops = stops;
        }
      }
    }

    const alarmsRec = answer(demo, 'GET', '/api/dining/alarms');
    if (alarmsRec.status === 200 && alarmsRec.body) {
      for (const a of [...(alarmsRec.body.pending || []), ...(alarmsRec.body.alarms || [])]) {
        const iso = String(a.drop_at || '').slice(0, 10);
        const entry = byIso.get(iso);
        if (entry) entry.has_drop = true;
      }
    }

    return { status: 200, body: { start: days[0].date, end: days[6].date, days } };
  }
  // The widgets' answer is Home's, cut down as server/widgets.py cuts it.
  if (method === 'GET' && pathname === '/api/widgets') {
    const home = answer(demo, 'GET', '/api/home');
    if (home.status !== 200) return home;
    const keep = ['today', 'dining', 'kitchen', 'city', 'trip'];
    const tiles = Object.fromEntries(keep.filter((id) => home.body.tiles?.[id]).map((id) => [id, home.body.tiles[id]]));
    return { status: 200, body: { date: home.body.date, at: home.body.at, hero: home.body.hero, tiles } };
  }
  // Date Night's first screen (app/routers/first_screen.py), from the five
  // recordings it is made of, so the two can never differ here either.
  if (method === 'GET' && pathname === '/api/dining/first-screen') {
    const parts = {
      months: '/api/dining/calendar/months', plans: '/api/dining/planned-nights',
      status: '/api/dining/calendar/sync/status', alarms: '/api/dining/alarms',
      drop_checks: '/api/dining/drop-checks/pending',
    };
    const body = {};
    for (const [key, path] of Object.entries(parts)) {
      const part = answer(demo, 'GET', path);
      if (part.status !== 200) return part;
      body[key] = part.body;
    }
    return { status: 200, body };
  }
  // Search takes its words in a POST body (sweep, 2026-11-05), and the demo
  // answers it as it always answered the GET: not recorded.
  if (method === 'POST' && pathname === '/api/search') return { status: 404, body: { detail: 'Not in the demo copy' } };
  if (method === 'GET' && pathname === '/api/nights/costs') {
    return { status: 200, body: { nights: {}, places: {}, safe: null } };
  }
  if (method === 'GET' && pathname === '/api/dining/board') {
    const baseMs = demoNow(demo.today).getTime();
    const dropUtc = new Date(baseMs + 5 * 60 * 1000).toISOString();
    const nightDate = new Date(baseMs + 7 * 86400_000).toISOString().slice(0, 10);
    const link = {
      date: nightDate,
      filled: true,
      label: 'Next week',
      url: `https://resy.com/cities/ny/don-angie?date=${nightDate}&seats=2`,
    };
    const next = {
      key: '3-demo-next',
      restaurant_id: 3,
      restaurant_name: 'Don Angie',
      platform: 'resy',
      platform_name: 'Resy',
      speed_tier: 1,
      speed_label: 'Gone in minutes',
      drop_at: `${demo.today}T18:35:00`,
      drop_at_utc: dropUtc,
      drop_label: 'Today at 6:35pm',
      night: nightDate,
      nights: [{ date: nightDate, label: 'Next week' }],
      booked_nights: [],
      planned: true,
      party: 2,
      window_start: '18:00',
      window_end: '20:00',
      window_label: '6:00–8:00pm',
      status: 'be_ready',
      status_label: 'Be ready',
      rule_problem: null,
      answered: false,
      outcome: null,
      booked_time: null,
      gone_at: null,
      notify_on: false,
      skipped: false,
      link,
      links: [link],
      open_label: 'Open in Resy',
      seconds_until: 300,
      next_steps: [],
    };
    return {
      status: 200,
      body: {
        server_time: `${demo.today}T18:30:00`,
        server_now: demoStamp(demo),
        drop_mode_lead_seconds: 120,
        defaults: { party: 2, window_start: '18:00', window_end: '20:00' },
        metrics: {
          date_nights_this_month: 1,
          date_nights_line: '1 date night this month',
          tables_booked_this_season: 0,
          season: 'Fall',
          tables_line: 'Tables booked this fall: 0',
        },
        next,
        targets: [next],
        nights: [{
          date: nightDate,
          label: 'Next week',
          week_of: demo.today,
          free: true,
          booked: false,
          winnable: 1,
          targets: [next.key],
        }],
        skipped: [],
      },
    };
  }
  if (method === 'GET') {
    const day = /^\/api\/day\/(\d{4}-\d{2}-\d{2})$/.exec(pathname);
    if (day) return { status: 200, body: EMPTY_DAY(day[1]) };
    // A restaurant's next nights, for its card: three weeks from the demo's day, all open.
    const ahead = /^\/api\/dining\/restaurants\/(\d+)\/nights$/.exec(pathname);
    if (ahead) {
      const plans = answer(demo, 'GET', '/api/dining/planned-nights').body || [];
      const taken = new Set(plans.map((p) => p.date));
      const nights = Array.from({ length: 21 }, (_, i) => {
        const d = new Date(`${demo.today}T12:00:00Z`);
        d.setUTCDate(d.getUTCDate() + i + 1);
        const date = d.toISOString().slice(0, 10);
        return {
          date,
          date_label: d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC' }).replace(',', ''),
          state: 'open', opens: null, opens_label: null, drop_label: null,
          verdict_head: 'Open now — should just be there', verdict_cls: 'ok',
          block_type: null, block_label: null, already_planned: taken.has(date),
        };
      });
      return { status: 200, body: { restaurant_id: Number(ahead[1]), message: '', starred: false, nights } };
    }
    const night = /^\/api\/dining\/nights\/(\d{4}-\d{2}-\d{2})$/.exec(pathname);
    if (night) {
      const date = night[1];
      const plans = answer(demo, 'GET', '/api/dining/planned-nights').body || [];
      const plan = Array.isArray(plans) ? plans.find((p) => p.date === date) || null : null;
      const d = new Date(`${date}T12:00:00Z`);
      const label = Number.isNaN(d.getTime())
        ? date
        : d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC' });
      const base = new Date(`${demo.today}T12:00:00Z`);
      const daysOut = Math.max(0, Math.round((d - base) / 86400000));
      return {
        status: 200,
        body: {
          date,
          date_label: label,
          days_out: daysOut,
          block: null,
          plan,
          scans: [],
          alarm: [],
          open_now: [],
          out: [],
          clashes: [],
        },
      };
    }
    return { status: 404, body: { detail: 'Not in the demo copy' } };
  }
  return { status: 403, body: { detail: 'The demo copy is read-only' } };
}

/** The recording, read again whenever the seed rewrites it. */
function live(file) {
  let demo = loadDemo(file);
  let stamp = statSync(file).mtimeMs;
  return () => {
    const now = statSync(file).mtimeMs;
    if (now !== stamp) { demo = loadDemo(file); stamp = now; }
    return demo;
  };
}

function middleware(current) {
  const respond = (demo, req, res, body) => {
    const { status, body: out } = answer(demo, req.method, req.url, body);
    res.statusCode = status;
    res.setHeader('X-Demo-Copy', demo.today);
    if (status === 204) {
      res.end();
      return undefined;
    }
    res.setHeader('Content-Type', 'application/json');
    res.end(encode(JSON.stringify(out), req.headers['accept-encoding'], res));
    return undefined;
  };
  return (req, res, next) => {
    if (!req.url.startsWith('/api/') && !req.url.startsWith('/auth/')) return next();
    const demo = current();
    if (req.method === 'POST' && req.url.split('?')[0] === '/api/city/venues/locate') {
      const chunks = [];
      req.on('data', (chunk) => chunks.push(chunk));
      req.on('end', () => {
        let parsed = null;
        try { parsed = JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}'); } catch { parsed = null; }
        respond(demo, req, res, parsed);
      });
      return undefined;
    }
    return respond(demo, req, res, null);
  };
}

/**
 * Compressed as the server compresses (server/main.py: GZipMiddleware, from
 * 1 KB). Sent raw, Date Night's first screen was 34 KB on Lighthouse's
 * throttled line where the app sends about a sixth of that, and the demo
 * measured a cost the app does not have (Nov 2).
 */
export function encode(text, acceptEncoding = '', res = null) {
  res?.setHeader('Vary', 'Accept-Encoding');
  if (text.length < 1024 || !/\bgzip\b/.test(acceptEncoding || '')) return text;
  res?.setHeader('Content-Encoding', 'gzip');
  return gzipSync(text);
}

/** The Vite plugin. Added by vite.config.js only under SUPERAPP_SEED=demo. */
export function demoApi(file = DEMO_FILE) {
  const current = live(file);
  return {
    name: 'superapp-demo-api',
    configureServer(server) { server.middlewares.use(middleware(current)); },
    configurePreviewServer(server) { server.middlewares.use(middleware(current)); },
  };
}
