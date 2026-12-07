/**
 * Section colors (accents.js): what is kept, and how a choice paints.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ACCENTS_KEY, PENDING_KEY, applyAccents, cleanAccents, readAccents, saveAccents, swatchFor, syncAccents, writeAccents,
} from './accents.js';
import { DEFAULT_SWATCH, SWATCHES } from './swatches.js';

function memoryStore() {
  const data = new Map();
  return {
    getItem: (k) => (data.has(k) ? data.get(k) : null),
    setItem: (k, v) => data.set(k, String(v)),
    removeItem: (k) => data.delete(k),
    data,
  };
}

const json = (body, status = 200) => ({
  ok: status < 400, status, statusText: 'OK', json: () => Promise.resolve(body),
});

afterEach(() => {
  vi.restoreAllMocks();
  document.documentElement.removeAttribute('style');
});

describe('what a choice may be', () => {
  it('keeps known sections on known swatches, and drops a section’s own color', () => {
    expect(cleanAccents({ dining: 'teal', kitchen: 'violet', garden: 'teal', city: 'chartreuse' }))
      .toEqual({ dining: 'teal' });
  });

  it('is nothing at all for anything that is not an object', () => {
    expect(cleanAccents(null)).toEqual({});
    expect(cleanAccents('teal')).toEqual({});
  });

  it('shows a section’s own swatch when nothing is chosen', () => {
    expect(swatchFor({}, 'trip')).toBe('leaf');
    expect(swatchFor({ trip: 'sky' }, 'trip')).toBe('sky');
  });
});

describe('kept on this device', () => {
  it('round-trips, and an empty set removes the key rather than storing {}', () => {
    const store = memoryStore();
    writeAccents({ career: 'green' }, store);
    expect(readAccents(store)).toEqual({ career: 'green' });
    writeAccents({}, store);
    expect(store.data.has(ACCENTS_KEY)).toBe(false);
  });

  it('reads garbage as no choice', () => {
    const store = memoryStore();
    store.setItem(ACCENTS_KEY, '{not json');
    expect(readAccents(store)).toEqual({});
  });

  it('survives a store whose getter throws (a private window)', () => {
    const store = { getItem: () => { throw new Error('denied'); } };
    expect(readAccents(store)).toEqual({});
  });
});

describe('how a choice paints', () => {
  const root = () => document.documentElement;

  it('points all twelve steps, dark and light, at the swatch', () => {
    applyAccents({ dining: 'teal' }, root());
    for (let n = 1; n <= 12; n += 1) {
      expect(root().style.getPropertyValue(`--dining-${n}`)).toBe(`var(--swatch-teal-${n})`);
      expect(root().style.getPropertyValue(`--dining-${n}-light`)).toBe(`var(--swatch-teal-${n}-light)`);
    }
    expect(root().style.getPropertyValue('--kitchen-9')).toBe('');
  });

  it('takes a section back to its own color when its choice goes', () => {
    applyAccents({ dining: 'teal', city: 'sky' }, root());
    applyAccents({ city: 'sky' }, root());
    expect(root().style.getPropertyValue('--dining-9')).toBe('');
    expect(root().style.getPropertyValue('--city-9')).toBe('var(--swatch-sky-9)');
  });

  it('every swatch has a scale in palette.css to point at, in both themes', () => {
    const palette = readFileSync(resolve(process.cwd(), 'src/shared/palette.css'), 'utf8');
    for (const { id } of SWATCHES) {
      for (let n = 1; n <= 12; n += 1) {
        expect(palette).toContain(`--swatch-${id}-${n}: #`);
        expect(palette).toContain(`--swatch-${id}-${n}-light: #`);
      }
    }
  });

  it('a section’s own swatch is exactly its own scale, so the default changes nothing', () => {
    const palette = readFileSync(resolve(process.cwd(), 'src/shared/palette.css'), 'utf8');
    const value = (name) => new RegExp(`^  ${name}: (#[0-9A-F]{6});`, 'm').exec(palette)?.[1];
    for (const [section, swatch] of Object.entries(DEFAULT_SWATCH)) {
      for (const n of [1, 9, 11, 12]) {
        expect(value(`--swatch-${swatch}-${n}`)).toBe(value(`--${section}-${n}`));
        expect(value(`--swatch-${swatch}-${n}-light`)).toBe(value(`--${section}-${n}-light`));
      }
    }
  });

  it('the first frame paints what this device saved (index.html), with the same names', () => {
    const html = readFileSync(resolve(process.cwd(), 'index.html'), 'utf8');
    // Under the looking person's own prefix (shared/viewer.js): the owner's is none.
    expect(html).toContain(`localStorage.getItem(q + '${ACCENTS_KEY}')`);
    expect(html).toContain("'var(--swatch-' + a[s] + '-' + n + ')'");
    expect(html).toContain("'var(--swatch-' + a[s] + '-' + n + '-light)'");
  });
});

describe('the same everywhere', () => {
  it('takes the server’s choice when it differs, and paints it', async () => {
    const store = memoryStore();
    globalThis.fetch = vi.fn().mockResolvedValue(json({ accents: { career: 'lime' } }));
    expect(await syncAccents({ storage: store, root: document.documentElement })).toEqual({ career: 'lime' });
    expect(readAccents(store)).toEqual({ career: 'lime' });
    expect(document.documentElement.style.getPropertyValue('--career-9')).toBe('var(--swatch-lime-9)');
    expect(globalThis.fetch.mock.calls[0][0]).toBe('/api/prefs/accents');
  });

  it('keeps what this device knew when the server cannot be reached', async () => {
    const store = memoryStore();
    writeAccents({ dining: 'amber' }, store);
    globalThis.fetch = vi.fn().mockRejectedValue(new TypeError('offline'));
    expect(await syncAccents({ storage: store })).toEqual({ dining: 'amber' });
  });

  it('never takes a replayed copy of the server’s answer for the server’s choice', async () => {
    // Offline, a GET is answered from the device's copy; that copy is the
    // server's choice as it was, and it painted over a newer one made here.
    const store = memoryStore();
    globalThis.fetch = vi.fn().mockResolvedValue(json({ accents: { career: 'lime' } }));
    await syncAccents({ storage: store });
    writeAccents({ career: 'teal' }, store);
    globalThis.fetch = vi.fn().mockRejectedValue(new TypeError('offline'));
    expect(await syncAccents({ storage: store })).toEqual({ career: 'teal' });
    expect(readAccents(store)).toEqual({ career: 'teal' });
  });

  it('a choice that never reached the server is not undone by the server’s older one', async () => {
    const store = memoryStore();
    globalThis.fetch = vi.fn().mockRejectedValue(new TypeError('offline'));
    await expect(saveAccents({ kitchen: 'teal' }, { storage: store })).rejects.toThrow();
    expect(store.getItem(PENDING_KEY)).toBe('1');
    // Next launch, online again: the server still has the old choice. The
    // device's pick is sent, not replaced.
    globalThis.fetch = vi.fn().mockResolvedValue(json({ accents: { kitchen: 'teal' } }));
    expect(await syncAccents({ storage: store, root: document.documentElement })).toEqual({ kitchen: 'teal' });
    const [url, init] = globalThis.fetch.mock.calls[0];
    expect(url).toBe('/api/prefs/accents');
    expect(init.method).toBe('PUT');
    expect(JSON.parse(init.body)).toEqual({ accents: { kitchen: 'teal' } });
    expect(store.getItem(PENDING_KEY)).toBeNull();
  });

  it('still unsent: kept, and tried again on the launch after', async () => {
    const store = memoryStore();
    globalThis.fetch = vi.fn().mockRejectedValue(new TypeError('offline'));
    await expect(saveAccents({ kitchen: 'teal' }, { storage: store })).rejects.toThrow();
    expect(await syncAccents({ storage: store })).toEqual({ kitchen: 'teal' });
    expect(readAccents(store)).toEqual({ kitchen: 'teal' });
    expect(store.getItem(PENDING_KEY)).toBe('1');
    expect(globalThis.fetch.mock.calls.every(([, init]) => init?.method === 'PUT')).toBe(true);
  });

  it('a save paints and keeps it here before the server answers, then sends the whole set', async () => {
    const store = memoryStore();
    let answer;
    globalThis.fetch = vi.fn().mockReturnValue(new Promise((r) => { answer = r; }));
    const saving = saveAccents({ trip: 'teal' }, { storage: store, root: document.documentElement });
    expect(readAccents(store)).toEqual({ trip: 'teal' });
    expect(document.documentElement.style.getPropertyValue('--trip-9')).toBe('var(--swatch-teal-9)');
    answer(json({ accents: { trip: 'teal' } }));
    expect(await saving).toEqual({ trip: 'teal' });
    const [url, init] = globalThis.fetch.mock.calls[0];
    expect(url).toBe('/api/prefs/accents');
    expect(init.method).toBe('PUT');
    expect(JSON.parse(init.body)).toEqual({ accents: { trip: 'teal' } });
  });
});
