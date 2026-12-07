/**
 * The one API client.
 *
 * dining's `request()` is the base; what is new is the section prefix, which is
 * the only place the three-backends-today split is visible in the frontend.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiFetch, career, clientFor, getActiveTrip, searchEverything, setActiveTrip, trip, kitchen, __testing } from './api.js';
import { api as kitchenApi } from '../sections/kitchen/api.js';

const { buildUrl } = __testing;

function mockFetch(response) {
  const fetchMock = vi.fn().mockResolvedValue(response);
  globalThis.fetch = fetchMock;
  return fetchMock;
}

function jsonResponse(body, { status = 200, ok = status < 400 } = {}) {
  return { ok, status, statusText: 'OK', json: () => Promise.resolve(body) };
}

beforeEach(() => {
  globalThis.fetch = vi.fn();
});
afterEach(() => {
  vi.restoreAllMocks();
});

describe('url building', () => {
  it('prefixes every path with its section', () => {
    expect(buildUrl('kitchen', '/recipes')).toBe('/api/kitchen/recipes');
  });

  it('appends query params', () => {
    expect(buildUrl('dining', '/nights', { month: '2026-09' })).toBe(
      '/api/dining/nights?month=2026-09',
    );
  });

  it('drops empty params rather than sending them blank', () => {
    // A bare `?focus=` means something different to a backend than no param.
    expect(buildUrl('city', '/events', { q: '', n: null, z: undefined, ok: 'yes' })).toBe(
      '/api/city/events?ok=yes',
    );
  });

  it('keeps a zero, which is a real value', () => {
    expect(buildUrl('dining', '/x', { n: 0 })).toBe('/api/dining/x?n=0');
  });
});

describe('requests', () => {
  it('sends JSON on a post', async () => {
    const fetchMock = mockFetch(jsonResponse({ id: '1' }));
    await clientFor('kitchen').post('/recipes', { title: 'X' });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/kitchen/recipes');
    expect(init.method).toBe('POST');
    expect(init.headers['Content-Type']).toBe('application/json');
    expect(JSON.parse(init.body)).toEqual({ title: 'X' });
    // The server refuses a write without it (core/access.py csrf_ok).
    expect(init.headers['X-Requested-With']).toBe('XMLHttpRequest');
  });

  it('marks every write, whatever the method, as the app’s', async () => {
    const fetchMock = mockFetch(jsonResponse({}));
    const client = clientFor('kitchen');
    await client.patch('/recipes/1', { title: 'Y' });
    await client.del('/recipes/1');
    for (const [, init] of fetchMock.mock.calls) {
      expect(init.headers['X-Requested-With']).toBe('XMLHttpRequest');
    }
  });

  it('sends no body or content-type on a get', async () => {
    const fetchMock = mockFetch(jsonResponse([]));
    await clientFor('dining').get('/restaurants');

    const [, init] = fetchMock.mock.calls[0];
    expect(init.body).toBeUndefined();
    // Only the header that makes Access answer 401 rather than a login page.
    expect(init.headers).toEqual({ 'X-Requested-With': 'XMLHttpRequest' });
    expect(init.credentials).toBe('same-origin');
  });

  it('returns null for a 204 without trying to parse it', async () => {
    const json = vi.fn();
    mockFetch({ ok: true, status: 204, json });
    await expect(clientFor('kitchen').del('/recipes/1')).resolves.toBeNull();
    expect(json).not.toHaveBeenCalled();
  });

  it('sends search words in the body, never the address', async () => {
    // An address lands in the access log and in this device's kept copies.
    const fetchMock = mockFetch(jsonResponse({ results: {}, total: 0 }));
    const controller = new AbortController();
    await searchEverything('Acme salary', { signal: controller.signal });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/search');
    expect(url).not.toContain('Acme');
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual({ q: 'Acme salary' });
    expect(init.signal).toBe(controller.signal);
  });

  it('passes an abort signal through', async () => {
    const fetchMock = mockFetch(jsonResponse([]));
    const controller = new AbortController();
    await clientFor('city').get('/events', { signal: controller.signal });
    expect(fetchMock.mock.calls[0][1].signal).toBe(controller.signal);
  });
});

describe('errors', () => {
  it('throws an ApiError carrying the status', async () => {
    mockFetch(jsonResponse({ error: 'not found' }, { status: 404 }));
    await expect(clientFor('kitchen').get('/recipes/x')).rejects.toMatchObject({
      name: 'ApiError',
      status: 404,
      message: 'not found',
    });
  });

  it('reads the FastAPI detail shape as well as the Express one', async () => {
    // Express sent `{error}`; FastAPI's HTTPException wraps it in `{detail}`.
    // Both backends are live during the port, so both have to read.
    mockFetch(jsonResponse({ detail: { error: 'title is required' } }, { status: 400 }));
    await expect(clientFor('kitchen').post('/recipes', {})).rejects.toThrow('title is required');
  });

  it("Recipe Box's own client reads the server's words too", async () => {
    // It read only `{error}`, and the kitchen server raises `{detail: {error}}`,
    // so its messages reached the screen as "400 Bad Request" (Oct 29).
    mockFetch(jsonResponse({ detail: { error: 'Add ingredients and instructions before saving.' } }, { status: 400 }));
    await expect(kitchenApi.listRecipes()).rejects.toThrow('Add ingredients and instructions before saving.');
    mockFetch(jsonResponse({ detail: 'Not in the demo copy' }, { status: 404 }));
    await expect(kitchenApi.listPlanned('2026-10-26', '2026-11-01')).rejects.toThrow('Not in the demo copy');
  });

  it('falls back to the status line when there is no message', async () => {
    mockFetch({ ok: false, status: 502, statusText: 'Bad Gateway', json: () => Promise.resolve(null) });
    await expect(clientFor('dining').get('/x')).rejects.toThrow('502 Bad Gateway');
  });

  it('keeps the status when the body is not JSON at all', async () => {
    // A tunnel or proxy failure returns HTML. Losing the status code to a
    // SyntaxError would throw away the only useful part.
    mockFetch({
      ok: false,
      status: 403,
      statusText: 'Forbidden',
      json: () => Promise.reject(new SyntaxError('Unexpected token <')),
    });
    await expect(clientFor('city').get('/events')).rejects.toMatchObject({ status: 403 });
  });

  it('is an Error, so existing catch blocks still work', async () => {
    mockFetch(jsonResponse({ error: 'nope' }, { status: 400 }));
    await expect(clientFor('dining').get('/x')).rejects.toBeInstanceOf(Error);
    expect(new ApiError('x', 400, null)).toBeInstanceOf(Error);
  });
});

describe('no reservation platform is ever called', () => {
  it('every path goes through the section prefix', async () => {
    // Availability only ever enters dining through a human-run scan (SPEC §6).
    // The client cannot reach an absolute URL, so it cannot reach Resy.
    const fetchMock = mockFetch(jsonResponse({}));
    await clientFor('dining').get('https://resy.com/steal-a-table');
    expect(fetchMock.mock.calls[0][0]).toBe('/api/dininghttps://resy.com/steal-a-table');
    expect(fetchMock.mock.calls[0][0].startsWith('/api/')).toBe(true);
  });
});

describe('uploading a file', () => {
  it('passes FormData through without stringifying it', async () => {
    /* `JSON.stringify(new FormData())` is the literal "[object FormData]" —
       a request that arrives well-formed by its headers and empty by its body,
       which the server reports as a missing field rather than a broken call. */
    const form = new FormData();
    form.append('upload', new File(['x'], 'a.txt'));
    global.fetch = vi.fn(async () => ({
      ok: true, status: 200, json: async () => ({ text: 'x' }),
    }));

    await career.upload('/files/read', form);

    const [url, options] = global.fetch.mock.calls[0];
    expect(url).toBe('/api/career/files/read');
    expect(options.method).toBe('POST');
    expect(options.body).toBe(form);
    // No Content-Type: the browser has to write its own multipart boundary.
    expect(options.headers).toEqual({ 'X-Requested-With': 'XMLHttpRequest' });
  });

  it('still sets a JSON content type for an ordinary body', async () => {
    global.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({}) }));
    await career.post('/talks', { title: 'A keynote' });

    const [, options] = global.fetch.mock.calls[0];
    expect(options.headers).toEqual({ 'X-Requested-With': 'XMLHttpRequest', 'Content-Type': 'application/json' });
    expect(options.body).toBe('{"title":"A keynote"}');
  });

  it('adds a request\u2019s own headers to the ones every call sends', async () => {
    global.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({}) }));
    await career.get('/talks', { keep: false, headers: { 'X-Money-Unlock': 'tok' } });
    await career.post('/talks', { title: 'A keynote' }, { headers: { 'X-Money-Unlock': 'tok' } });

    expect(global.fetch.mock.calls[0][1].headers).toEqual({ 'X-Requested-With': 'XMLHttpRequest', 'X-Money-Unlock': 'tok' });
    expect(global.fetch.mock.calls[1][1].headers).toEqual({
      'X-Requested-With': 'XMLHttpRequest', 'Content-Type': 'application/json', 'X-Money-Unlock': 'tok' });
  });
});

describe('a request index.html already started', () => {
  // build/section-preload.js starts Date Night's first screen before any of
  // this code runs; the first GET of that URL takes it instead of asking again.
  const URL = '/api/dining/first-screen';
  afterEach(() => { delete globalThis.__superappEarly; });

  it('is taken by the first GET of its URL, once', async () => {
    const fetchMock = mockFetch(jsonResponse({ fresh: true }));
    globalThis.__superappEarly = { [URL]: { at: performance.now(), response: Promise.resolve(jsonResponse({ early: true })) } };
    expect(await (await apiFetch(URL, {}, { keep: false })).json()).toEqual({ early: true });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(await (await apiFetch(URL, {}, { keep: false })).json()).toEqual({ fresh: true });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('is never reused once it is stale, and is no answer to a write', async () => {
    const fetchMock = mockFetch(jsonResponse({ fresh: true }));
    globalThis.__superappEarly = { [URL]: { at: performance.now() - 60000, response: Promise.resolve(jsonResponse({ early: true })) } };
    expect(await (await apiFetch(URL, {}, { keep: false })).json()).toEqual({ fresh: true });
    globalThis.__superappEarly = { [URL]: { at: performance.now(), response: Promise.resolve(jsonResponse({ early: true })) } };
    await apiFetch(URL, { method: 'POST' }, { keep: false });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('fails as a request this code made would', async () => {
    globalThis.__superappEarly = { [URL]: { at: performance.now(), response: Promise.reject(new TypeError('Load failed')) } };
    await expect(apiFetch(URL, {}, { keep: false })).rejects.toThrow(/No connection/);
  });
});


describe('the trip on screen', () => {
  const urlOf = (fetchMock) => fetchMock.mock.calls.at(-1)[0];
  afterEach(() => setActiveTrip(null));

  it('goes with every request to the trip section, and with no other', async () => {
    const fetchMock = mockFetch(jsonResponse({}));
    setActiveTrip('lisbon', false);
    await trip.get('/status');
    expect(urlOf(fetchMock)).toBe('/api/trip/status?trip=lisbon');
    await trip.post('/sync', {});
    expect(urlOf(fetchMock)).toBe('/api/trip/sync?trip=lisbon');
    await kitchen.get('/recipes', { keep: false });
    expect(urlOf(fetchMock)).toBe('/api/kitchen/recipes');
  });

  it('is added to a request that has params of its own, and an explicit trip wins', async () => {
    const fetchMock = mockFetch(jsonResponse({}));
    setActiveTrip('lisbon', false);
    await trip.get('/plan', { params: { today: '2026-11-11' } });
    expect(urlOf(fetchMock)).toBe('/api/trip/plan?today=2026-11-11&trip=lisbon');
    await trip.get('/plan', { params: { trip: 'tokyo' }, keep: false });
    expect(urlOf(fetchMock)).toBe('/api/trip/plan?trip=tokyo');
  });

  it('is not sent with a request about the trips themselves: the list, a pin, a setup, a trash name the trip in their own address', async () => {
    // H1 (review 2026-11-11): the list reload after trashing the trip on screen carried `?trip=<trashed id>`,
    // the server answered 404 for it, and the screen stayed on a trip that was gone.
    const fetchMock = mockFetch(jsonResponse({}));
    setActiveTrip('lisbon', false);
    await trip.get('/trips', { params: { today: '2026-11-11' } });
    expect(urlOf(fetchMock)).toBe('/api/trip/trips?today=2026-11-11');
    await trip.post('/trips/lisbon/trash');
    expect(urlOf(fetchMock)).toBe('/api/trip/trips/lisbon/trash');
    await trip.post('/trips/tokyo/pin', undefined, { params: { today: '2026-11-11' } });
    expect(urlOf(fetchMock)).toBe('/api/trip/trips/tokyo/pin?today=2026-11-11');
    await trip.del('/trips/pin', { params: { today: '2026-11-11' } });
    expect(urlOf(fetchMock)).toBe('/api/trip/trips/pin?today=2026-11-11');
    await trip.post('/trips/geocode', { q: 'Paris' });
    expect(urlOf(fetchMock)).toBe('/api/trip/trips/geocode');
    // ...and still goes with everything else, including a path that only begins the same way.
    await trip.get('/tripwire');
    expect(urlOf(fetchMock)).toBe('/api/trip/tripwire?trip=lisbon');
  });

  it('is not sent when no trip is on screen, so a request is for Mexico City as it always was', async () => {
    const fetchMock = mockFetch(jsonResponse({}));
    await trip.get('/status');
    expect(urlOf(fetchMock)).toBe('/api/trip/status');
  });

  it('remembers which trip, and whether it is the one the section was built around', () => {
    setActiveTrip('mx', true);
    expect(getActiveTrip()).toEqual({ id: 'mx', isDefault: true });
    setActiveTrip(null);
    expect(getActiveTrip()).toBeNull();
  });
});
