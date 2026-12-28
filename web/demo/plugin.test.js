// @vitest-environment node
/**
 * The demo copy's API answers: recorded responses, an empty day for any other
 * date, 404 for what was never recorded, and no writes.
 */
import { describe, expect, it } from 'vitest';
import { gunzipSync } from 'node:zlib';
import { answer, demoNow, encode, loadDemo } from './plugin.js';

const demo = loadDemo();

describe('the demo copy', () => {
  it('is fictional and recorded, with the day it was recorded on', () => {
    expect(demo.today).toMatch(/^\d{4}-\d{2}-\d{2}$/);
    expect(Object.keys(demo.responses).length).toBeGreaterThan(15);
    // Nothing of the owner's. The seed builds its data from scratch, and this
    // is the check that it stayed that way: no real address book domain, no
    // email outside example.com, and none of the words a machine lists in
    // DEMO_PRIVATE_WORDS (comma separated: the household's names, say), which
    // stay out of the repository.
    const text = JSON.stringify(demo);
    expect(text).not.toMatch(/gmail\.com/i);
    expect(text).not.toMatch(/[A-Za-z0-9._%+-]+@(?!example\.com\b)[A-Za-z0-9-]+\.[A-Za-z]{2,}/);
    const words = (process.env.DEMO_PRIVATE_WORDS || '').split(',').map((w) => w.trim().toLowerCase()).filter(Boolean);
    for (const word of words) expect(text.toLowerCase()).not.toContain(word);
  });

  it('answers a search as unrecorded, as it did when search was a GET', () => {
    expect(answer(demo, 'POST', '/api/search')).toEqual({ status: 404, body: { detail: 'Not in the demo copy' } });
  });

  it('answers a recorded request with its recording', () => {
    const { status, body } = answer(demo, 'GET', '/api/kitchen/recipes');
    expect(status).toBe(200);
    expect(body.length).toBeGreaterThan(3);
  });

  it('matches a path whose query differs from the recording', () => {
    const { status, body } = answer(demo, 'GET', '/api/trip/plan?today=2030-01-01');
    expect(status).toBe(200);
    expect(body.trip.name).toBe('Mexico City');
  });

  it('gives the app no clock to trust: the machine’s time is not the demo’s', () => {
    // A real `now` here moved the app's clock past the recorded drops, and
    // the launch pad navigated the tab to Resy.
    expect(answer(demo, 'GET', '/api/events')).toEqual({ status: 204, body: null });
    expect(JSON.stringify(demo.responses)).not.toMatch(/"now":"\d{4}-/);
  });

  it('stamps its answers with the demo’s time, so a screenshot reads the same on any day', () => {
    // A trip sync stamped with the machine's time read "Synced 6 h ago" at
    // noon on the demo day and "just now" ever after (Nov 7).
    expect(demoNow('2026-11-06').toISOString()).toBe('2026-11-06T23:30:00.000Z');
    expect(demoNow('2026-10-22').toISOString()).toBe('2026-10-22T22:30:00.000Z');
    const stamp = demoNow(demo.today).toISOString().replace(/\.\d+Z$/, 'Z');
    const { body } = answer(demo, 'POST', '/api/trip/sync');
    expect(body.last_success.finished_at).toBe(stamp);
    expect(body.last_attempt.finished_at).toBe(stamp);
    expect(answer(demo, 'POST', '/api/trip/menu').body.read_at).toBe(stamp);
  });

  it('answers Date Night’s first screen with the five recordings it is made of', () => {
    const { status, body } = answer(demo, 'GET', '/api/dining/first-screen');
    expect(status).toBe(200);
    expect(body.months).toEqual(answer(demo, 'GET', '/api/dining/calendar/months').body);
    expect(body.plans).toEqual(answer(demo, 'GET', '/api/dining/planned-nights').body);
    expect(body.status).toEqual(answer(demo, 'GET', '/api/dining/calendar/sync/status').body);
    expect(body.alarms).toEqual(answer(demo, 'GET', '/api/dining/alarms').body);
    expect(body.drop_checks).toEqual(answer(demo, 'GET', '/api/dining/drop-checks/pending').body);
  });

  it('compresses as the server does: from 1 KB, when the browser asks', () => {
    const big = JSON.stringify(answer(demo, 'GET', '/api/dining/first-screen').body);
    const headers = {};
    const res = { setHeader: (k, v) => { headers[k] = v; } };
    const sent = encode(big, 'gzip, deflate, br', res);
    expect(headers['Content-Encoding']).toBe('gzip');
    expect(gunzipSync(sent).toString()).toBe(big);
    expect(sent.length).toBeLessThan(big.length / 3);
    expect(encode(big, '')).toBe(big);
    expect(encode('{"ok":true}', 'gzip')).toBe('{"ok":true}');
  });

  it('gives any unrecorded date an empty day rather than an error', () => {
    const { status, body } = answer(demo, 'GET', '/api/day/2031-05-05');
    expect(status).toBe(200);
    expect(body).toMatchObject({ date: '2031-05-05', kitchen: { meals: [] } });
  });

  it('answers an unrecorded Date Night date with a valid night shape', () => {
    const { status, body } = answer(demo, 'GET', '/api/dining/nights/2031-05-05');
    expect(status).toBe(200);
    expect(body).toMatchObject({ date: '2031-05-05', alarm: [], open_now: [], out: [], clashes: [] });
  });

  it('answers a restaurant’s next nights, in order from the day after its own', () => {
    const { status, body } = answer(demo, 'GET', '/api/dining/restaurants/7/nights');
    expect(status).toBe(200);
    expect(body.nights).toHaveLength(21);
    expect(body.nights[0].date > demo.today).toBe(true);
    expect(body.nights[0].date_label).toMatch(/^[A-Z][a-z]{2} [A-Z][a-z]{2} \d+$/);
  });

  it('has no saved searches, sent arrangements or dinner costs, and says so as the server does', () => {
    expect(answer(demo, 'GET', '/api/prefs/searches')).toEqual({ status: 200, body: { searches: {} } });
    expect(answer(demo, 'GET', '/api/prefs/layouts')).toEqual({ status: 200, body: { layouts: {} } });
    expect(answer(demo, 'GET', '/api/nights/costs').body).toEqual({ nights: {}, places: {}, safe: null });
  });

  it('answers the widgets from its Home, without Money or Career', () => {
    const { status, body } = answer(demo, 'GET', '/api/widgets');
    expect(status).toBe(200);
    expect(Object.keys(body.tiles).sort()).toEqual(['city', 'dining', 'kitchen', 'today', 'trip']);
    expect(body.hero).toBeTruthy();
  });

  it('says what it does not have, and refuses writes', () => {
    expect(answer(demo, 'GET', '/api/nothing/here').status).toBe(404);
    expect(answer(demo, 'DELETE', '/api/kitchen/recipes/x').status).toBe(403);
    expect(answer(demo, 'POST', '/api/city/events').status).toBe(200);   // the recorded search
    expect(answer(demo, 'POST', '/api/vitals').body).toMatchObject({ kept: 0, demo: true });
    expect(answer(demo, 'POST', '/api/handoff')).toMatchObject({ status: 200, body: { ok: true, demo: true } });
    // A trip sync "finds nothing new" rather than failing on screen.
    // A refresh that found nothing new, every source counted (so the phone keeps its plan).
    expect(answer(demo, 'POST', '/api/trip/sync')).toMatchObject({ status: 200, body: {
      last_success: { ok: true, changes: { itinerary: { added: 0, changed: 0, removed: 0 }, first: false } } } });
  });

  it('serves a real-shaped dining board for LivePill and Drop Mode', () => {
    const { status, body } = answer(demo, 'GET', '/api/dining/board');
    expect(status).toBe(200);
    expect(body.next).toBeTruthy();
    expect(body.next.key).toBeTruthy();
    expect(Array.isArray(body.targets)).toBe(true);
    expect(body.targets[0].key).toBe(body.next.key);
  });

  it('serves single recipe details for Peek without fetching the full list', () => {
    const list = answer(demo, 'GET', '/api/kitchen/recipes').body;
    const target = list[0];
    const hit = answer(demo, 'GET', `/api/kitchen/recipes/${encodeURIComponent(target.id)}`);
    expect(hit.status).toBe(200);
    expect(hit.body.id).toBe(target.id);
    expect(answer(demo, 'GET', '/api/kitchen/recipes/nonexistent-recipe').status).toBe(404);
  });

  it('has every endpoint the screens read when they open', () => {
    const paths = Object.keys(demo.responses).map((k) => k.split('?')[0]);
    for (const needed of [
      'GET /api/dining/calendar/months', 'GET /api/dining/planned-nights', 'GET /api/dining/alarms',
      'GET /api/kitchen/recipes', 'GET /api/kitchen/pantry', 'GET /api/city/boroughs',
      'GET /api/city/saved', 'POST /api/city/events', 'GET /api/career/profile',
      'GET /api/career/coach', 'GET /api/trip/plan', 'GET /api/schedules', `GET /api/day/${demo.today}`,
    ]) expect(paths, needed).toContain(needed);
  });

  it('D-N3: rejects work=include on /activity, filters /activity by query, synthesizes /spending/category/purchases, and enriches City events with coords', () => {
    expect(answer(demo, 'GET', '/api/money/activity?work=include').status).toBe(422);

    const dayAct = answer(demo, 'GET', `/api/money/activity?start=${demo.today}&end=${demo.today}&kind=spend,refund&work=hide`);
    expect(dayAct.status).toBe(200);
    expect(dayAct.body.items.every((tx) => tx.date === demo.today)).toBe(true);
    expect(dayAct.body.summary.count).toBe(dayAct.body.items.length);

    const catPurchases = answer(demo, 'GET', `/api/money/spending/category/purchases?category=eating_out&month=${demo.today.slice(0, 7)}`);
    expect(catPurchases.status).toBe(200);
    expect(catPurchases.body.category).toBe('eating_out');
    expect(catPurchases.body.count).toBeGreaterThanOrEqual(catPurchases.body.items.length);

    const cityEv = answer(demo, 'POST', '/api/city/events');
    expect(cityEv.status).toBe(200);
    const events = cityEv.body.data.events;
    const unlocated = events.filter((e) => !Number.isFinite(e.lat) || !Number.isFinite(e.lon));
    expect(unlocated).toHaveLength(2);
    expect(events.length - unlocated.length).toBeGreaterThan(0);

    const located = answer(demo, 'POST', '/api/city/venues/locate', {
      venues: unlocated.map((e) => ({ venue: e.venue, address: e.address || '' })),
    });
    expect(located.status).toBe(200);
    expect(located.body.pins).toHaveLength(2);
    expect(Number.isFinite(located.body.pins[0].lat)).toBe(true);
    expect(Number.isFinite(located.body.pins[0].lon)).toBe(true);
    expect(located.body.pending).toBe(false);
  });

  it('H3: demo /api/money/activity honors owner, account, shop, flag, sort, cursor pagination, and accurate income/unreviewed summary', () => {
    const base = answer(demo, 'GET', '/api/money/activity?limit=500').body;
    const sampleSpend = base.items.find((t) => (t.kind || 'spend') === 'spend');
    const sampleIncome = base.items.find((t) => t.kind === 'income');
    expect(sampleSpend).toBeTruthy();

    const byAcc = answer(demo, 'GET', `/api/money/activity?account=${encodeURIComponent(sampleSpend.account_id)}&work=hide`);
    expect(byAcc.status).toBe(200);
    expect(byAcc.body.items.every((t) => t.account_id === sampleSpend.account_id)).toBe(true);

    if (sampleSpend.merchant_key) {
      const byShop = answer(demo, 'GET', `/api/money/activity?shop=${encodeURIComponent(sampleSpend.merchant_key)}`);
      expect(byShop.body.items.length).toBeGreaterThan(0);
      expect(byShop.body.items.every((t) => !t.private && t.merchant_key === sampleSpend.merchant_key)).toBe(true);
    }

    const oldest = answer(demo, 'GET', '/api/money/activity?sort=oldest&limit=2');
    expect(oldest.body.sort).toBe('oldest');
    expect(oldest.body.items[0].date <= oldest.body.items[1].date).toBe(true);
    if (oldest.body.next) {
      const page2 = answer(demo, 'GET', `/api/money/activity?sort=oldest&limit=2&before=${encodeURIComponent(oldest.body.next)}`);
      expect(page2.body.items[0].id).not.toBe(oldest.body.items[0].id);
    }

    if (sampleIncome) {
      const onlyInc = answer(demo, 'GET', '/api/money/activity?kind=income');
      expect(onlyInc.body.summary.spent).toBe(0);
      expect(onlyInc.body.summary.income).toBeGreaterThan(0);
      expect(onlyInc.body.summary.net).toBeCloseTo(onlyInc.body.summary.income, 2);
    }

    const needYou = answer(demo, 'GET', '/api/money/activity?flag=need_you');
    expect(needYou.body.items.every((t) => !t.looked_at && Boolean(t.guess))).toBe(true);
    expect(needYou.body.summary.unreviewed).toBe(needYou.body.items.filter((t) => !t.looked_at && (t.kind === 'spend' || t.kind === 'refund')).length);
  });
});
