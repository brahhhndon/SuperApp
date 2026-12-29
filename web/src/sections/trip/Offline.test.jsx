/**
 * The offline pack and Show driver (Offline.jsx): what the phone holds, one
 * button for what it lacks, and an address a driver can read with no signal.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { OfflineCard, ShowDriver, driverLines, offlineStatus } from './Offline.jsx';
import { rememberPlan, rememberPlaces } from './lib.js';
import { trip } from '../../shared/api.js';

const PLAN = { synced: true, trip: { name: 'Mexico City' }, days: [{ date: '2026-10-29', stops: [
  { name: 'Rosetta', confirmation: 'OT-4471' }, { name: 'Walk', confirmation: '' }] }] };

const fold = (node) => (
  node
);

beforeEach(() => {
  globalThis.localStorage.clear();
  vi.restoreAllMocks();
});

describe('the offline pack', () => {
  it('is not ready until the plan and the places are on the phone', () => {
    expect(offlineStatus().ready).toBe(false);
    rememberPlan(PLAN);
    expect(offlineStatus()).toMatchObject({ ready: false, confirmations: 1 });
    rememberPlaces([{ id: 'p1', name: 'Contramar' }]);
    expect(offlineStatus()).toMatchObject({ ready: true, places: { count: 1 } });
    // Saved four days ago is not ready: hours and bookings move.
    expect(offlineStatus(Date.now() + 4 * 24 * 3600e3).ready).toBe(false);
  });

  it('says a copy is old, not that there is none, and one tap saves the places again', async () => {
    const DAY = 24 * 3600e3;
    vi.useFakeTimers({ shouldAdvanceTime: true, now: Date.now() - 4 * DAY });
    rememberPlan(PLAN);
    rememberPlaces([{ id: 'p1', name: 'Contramar' }]);
    vi.useRealTimers();
    vi.spyOn(trip, 'get').mockResolvedValue({ places: [{ id: 'p1' }, { id: 'p2' }] });
    render(<OfflineCard city="Mexico City" timezone="America/Mexico_City" />);
    expect(screen.getByText('Not ready')).toBeInTheDocument();
    expect(screen.queryByText(/not saved yet/)).not.toBeInTheDocument();
    expect(screen.getByText(/The plan on this phone was saved 4 days ago/)).toBeInTheDocument();
    expect(screen.getByText(/The places on this phone were saved 4 days ago/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Save places now' }));
    expect(await screen.findByText(/2 places are on this phone/)).toBeInTheDocument();
  });

  it('says not saved yet when there is no copy', () => {
    render(<OfflineCard city="Mexico City" />);
    expect(screen.getByText(/The plan is not saved yet/)).toBeInTheDocument();
    expect(screen.getByText(/The places are not saved yet/)).toBeInTheDocument();
  });

  it('saves the places with one tap, then says Ready offline', async () => {
    rememberPlan(PLAN);
    const get = vi.spyOn(trip, 'get').mockResolvedValue({ places: [{ id: 'p1' }, { id: 'p2' }] });
    render(fold(<OfflineCard city="Mexico City" timezone="America/Mexico_City" />));
    expect(screen.getByText('Not ready')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Save places now' }));
    expect(get).toHaveBeenCalledWith('/places', expect.anything());
    expect(await screen.findByText('Ready offline')).toBeInTheDocument();
    expect(screen.getByText(/2 places are on this phone/)).toBeInTheDocument();
  });

  it('says which stops’ tickets need a connection, and does not call the phone ready without them', () => {
    const days = [{ date: '2099-10-29', stops: [{ id: 'a', name: 'Museo', date: '2099-10-29', tickets: 2 }, { id: 'b', name: 'Walk', date: '2099-10-29', tickets: 0 }] },
      { date: '2020-10-29', stops: [{ id: 'c', name: 'Long over', date: '2020-10-29', tickets: 1 }] }];
    rememberPlan({ ...PLAN, days });
    rememberPlaces([{ id: 'p1', name: 'Contramar' }]);
    render(<OfflineCard city="Mexico City" />);
    expect(screen.getByText('Ready, except tickets')).toBeInTheDocument();
    if (!screen.queryByText(/Tickets need a connection/)) fireEvent.click(screen.getByRole('button', { name: /Offline/ }));
    expect(screen.getByText(/Tickets need a connection.*: Museo\./)).toBeInTheDocument();
  });

  it('remembers that the Apple Maps download was done', async () => {
    render(fold(<OfflineCard city="Mexico City" />));
    expect(screen.getByRole('link', { name: 'Open Apple Maps' })).toHaveAttribute('href', 'https://maps.apple.com/?q=Mexico%20City');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Done' }));
    expect(offlineStatus().maps).toBe(true);
  });
});

describe('Show driver', () => {
  const place = { name: 'Contramar', address: 'Calle de Durango 200', neighborhood: 'Roma Norte' };

  it('says where to go in Spanish, with the colonia when the address lacks it', () => {
    expect(driverLines(place)).toEqual({ name: 'Contramar', address: 'Calle de Durango 200', colonia: 'Colonia Roma Norte', landmark: '' });
    expect(driverLines({ ...place, address: 'Calle de Durango 200, Roma Norte' }).colonia).toBe('');
    render(<ShowDriver place={place} onClose={() => {}} />);
    const card = screen.getByRole('dialog', { name: 'For the driver: Contramar' });
    expect(card).toHaveAttribute('lang', 'es');
    expect(card).toHaveTextContent('Por favor, lléveme a:');
    expect(card).toHaveTextContent('Colonia Roma Norte');
    expect(screen.getByRole('button', { name: 'Done' })).toHaveFocus();
  });

  it('Tab stays on the card', () => {
    render(<ShowDriver place={place} onClose={() => {}} />);
    const done = screen.getByRole('button', { name: 'Done' });
    expect(fireEvent.keyDown(done, { key: 'Tab' })).toBe(false);       // not the browser's own step
    expect(done).toHaveFocus();
  });

  it('Escape closes the card and nothing under it', () => {
    const onClose = vi.fn();
    const under = vi.fn();
    globalThis.addEventListener('keydown', under);
    render(<ShowDriver place={place} onClose={onClose} />);
    fireEvent.keyDown(globalThis, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
    expect(under).not.toHaveBeenCalled();
    globalThis.removeEventListener('keydown', under);
  });
});
