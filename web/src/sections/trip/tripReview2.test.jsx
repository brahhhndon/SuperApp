/**
 * review2 (2026-11-12): L1 the Spanish driver card is Mexico City's alone, on the Home card and in the offline
 * checklist; L4 an Undo of a change of the Home base keeps the stay's address.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { HomeCard } from './App.jsx';
import { backTo } from './EditTrip.jsx';
import { OfflineCard } from './Offline.jsx';
import { MEXICO_CITY, TripConfigContext, fromPlan } from './tripConfig.js';

const LISBON = fromPlan({ is_default: false, city: 'Lisbon', currency: 'EUR', currency_word: 'euros', currency_symbol: '€', fx_quote: 'USD',
  home: { lat: 38.7, lon: -9.1, label: 'Alfama flat' } });
const stay = { address: 'Rua Augusta 1, Lisbon', note: 'booked on Airbnb', lat: 38.7, lon: -9.1 };

const home = (config) => {
  render(<TripConfigContext.Provider value={config}><HomeCard stay={stay} /></TripConfigContext.Provider>);
  fireEvent.click(screen.getByRole('button', { name: /^Home/ }));
};

describe('L1: Show driver is Mexico City\'s', () => {
  it('is on Mexico City\'s Home card, as before', () => {
    home(MEXICO_CITY);
    expect(screen.getByRole('button', { name: 'Show driver' })).toBeInTheDocument();
  });

  it('is not on a Lisbon trip\'s Home card, which keeps Copy address', () => {
    home(LISBON);
    expect(screen.queryByRole('button', { name: 'Show driver' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Copy address' })).toBeInTheDocument();
  });

  it('is promised offline for Mexico City, and not for another trip', () => {
    const offline = (config) => render(<TripConfigContext.Provider value={config}><OfflineCard city="the city" /></TripConfigContext.Provider>);
    const first = offline(MEXICO_CITY);
    expect(screen.getByText(/Show driver works with no signal/)).toBeInTheDocument();
    first.unmount();
    offline(LISBON);
    expect(screen.queryByText(/Show driver works with no signal/)).toBeNull();
  });
});

describe('L4: Undo of a change of the Home base', () => {
  const trip = (address) => ({ name: 'Lisbon', start: '2026-12-02', end: '2026-12-04',
    settings: { timezone: 'Europe/Lisbon', currency: 'EUR', home: { lat: 38.7, lon: -9.1, label: 'Alfama flat', ...(address ? { address } : {}) } } });

  it('writes the address back when the list knows it', () => {
    expect(backTo(trip('Rua Augusta 1, Lisbon'), { home: {} }).home).toEqual({ lat: 38.7, lon: -9.1, label: 'Alfama flat', address: 'Rua Augusta 1, Lisbon' });
  });

  it('names no address when it is not known, so the server keeps the row\'s own', () => {
    expect('address' in backTo(trip(null), { home: {} }).home).toBe(false);
  });
});
