/**
 * Getting there from a place's card: Walk and Transit in the maps app this
 * phone chose, Citymapper for the metro and buses when the pin is exact, and
 * an Uber (shared/links.js builds every one).
 */
import { render, screen, within } from '@testing-library/react';
import { Suspense } from 'react';
import { describe, expect, it } from 'vitest';
import PlaceSheet from './PlaceSheet.jsx';
import { PlaceContext } from './places.js';

const place = { id: 'p', name: 'Lardo', neighborhood: 'Condesa', lat: 19.4136, lon: -99.1745, google_place_id: 'ChIJlardo', tier: 'must' };

// The sheet's Drawer loads on first open, inside Trip's Suspense boundary.
async function open(p) {
  render(
    <PlaceContext.Provider value={{ goToDay: () => {}, days: [], todayIso: '2026-10-23' }}>
      <Suspense fallback={null}><PlaceSheet place={p} onClose={() => {}} /></Suspense>
    </PlaceContext.Provider>,
  );
  return within(await screen.findByRole('group', { name: 'Get there' }));
}

describe('getting there from a place', () => {
  it('offers Citymapper to an exact pin', async () => {
    const go = await open(place);
    const link = go.getByRole('link', { name: 'Citymapper' });
    expect(new URL(link.href).searchParams.get('endcoord')).toBe('19.4136,-99.1745');
    expect(go.getByRole('link', { name: 'Uber' })).toBeInTheDocument();
  });

  it('leaves Citymapper out when the pin is rounded', async () => {
    const go = await open({ ...place, approximate: true });
    expect(go.queryByRole('link', { name: 'Citymapper' })).toBeNull();
    expect(go.getByRole('link', { name: /Walk/ })).toBeInTheDocument();
  });
});
