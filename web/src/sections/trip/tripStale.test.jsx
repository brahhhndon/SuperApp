/**
 * M1 (review 2026-11-11): a plan that was asked for one trip and arrives after the screen has moved to another must
 * never be saved as the other's offline copy ("Mexico City's plan stored as Lisbon's": offline later, Lisbon showed
 * Mexico City's days). The key is the trip the request was for, taken when it went out.
 */
import { render } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setActiveTrip } from '../../shared/api.js';
import { viewerStorage } from '../../shared/viewer.js';
import TripApp from './App.jsx';

const plan = (name) => ({
  synced: true, configured: true, missing: [], today: '2026-11-11',
  sync: { last_success: { id: 1, ok: true, finished_at: new Date().toISOString(), trip_name: name }, last_attempt: null },
  trip: { name, start: '2026-12-02', end: '2026-12-04', days_until: 21 },
  counts: { stops: 0, places: 0, booked: 0, to_book: 0, issues: 0 }, to_book: [], issues: [], days: [],
});

let release;
beforeEach(() => {
  globalThis.localStorage?.clear();
  globalThis.fetch = vi.fn((url) => {
    if (String(url).includes('/api/trip/plan')) {
      return new Promise((resolve) => { release = () => resolve({ ok: true, status: 200, json: async () => plan('Lisbon') }); });
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({}) });
  });
});
afterEach(() => { setActiveTrip(null); });

describe('a plan that arrives after the screen has moved to another trip', () => {
  it('is kept as the trip it was asked for, never as the one now on screen', async () => {
    setActiveTrip('lisbon', false);
    const view = render(<MemoryRouter><TripApp /></MemoryRouter>);
    await vi.waitFor(() => expect(release).toBeTypeOf('function'));
    // Back to another trip while Lisbon's plan is still on its way.
    view.unmount();
    setActiveTrip('rome', false);
    release();
    const storage = viewerStorage();
    // The write is waited for, not slept on (review Nov 20): after a fixed 30ms the positive check
    // failed whenever the write was slower, and the absent keys are only worth checking after it.
    await vi.waitFor(() => expect(JSON.parse(storage.getItem('trip.plan.v1:lisbon'))?.plan.trip.name).toBe('Lisbon'));
    expect(storage.getItem('trip.plan.v1:rome')).toBeNull();
    expect(storage.getItem('trip.plan.v1')).toBeNull();                    // nor Mexico City's
  });
});
