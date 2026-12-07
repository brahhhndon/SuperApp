/**
 * A viewer switch stops the query client's persister too (review, 2026-11-20).
 * Its throttled save, pending when confirmViewer deleted `<person>:superapp-data`,
 * wrote the departing person's mirror back under that key a moment later.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

const set = vi.fn(async () => {});
vi.mock('idb-keyval', () => ({ get: vi.fn(async () => undefined), set, del: vi.fn(async () => {}) }));

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.resetModules();
  set.mockClear();
});

async function load() {
  // client.js decides at load whether this browser has IndexedDB.
  vi.stubGlobal('indexedDB', {});
  vi.resetModules();
  const client = await import('./client.js');
  const copies = await import('./copies.js');
  return { client, copies };
}

describe('the persister on a viewer switch', () => {
  it('a save waiting on the throttle is not written once saving stops', async () => {
    vi.useFakeTimers();
    const { client, copies } = await load();
    const saved = client.persister.persistClient({ clientState: { queries: ['theirs'] } });
    copies.stopSaving();
    await vi.advanceTimersByTimeAsync(2000);
    await saved;
    expect(set).not.toHaveBeenCalled();
  });

  it('and nothing later is written either', async () => {
    vi.useFakeTimers();
    const { client, copies } = await load();
    copies.stopSaving();
    await client.persister.persistClient({ clientState: { queries: ['theirs'] } });
    await vi.advanceTimersByTimeAsync(2000);
    expect(set).not.toHaveBeenCalled();
  });

  it('saves as before while nothing has stopped it', async () => {
    vi.useFakeTimers();
    const { client } = await load();
    const saved = client.persister.persistClient({ clientState: {} });
    await vi.advanceTimersByTimeAsync(1000);
    await saved;
    expect(set).toHaveBeenCalledTimes(1);
  });
});
