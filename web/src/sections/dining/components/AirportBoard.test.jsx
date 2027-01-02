import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import fixture from '../../../test/fixtures/dining-board.json';

vi.mock('../api.js', () => ({ default: { board: vi.fn() } }));

import api from '../api.js';
import AirportBoard from './AirportBoard.jsx';

// Two releases still ahead by the app's clock, the nearer one named first.
const target = (minutes, over = {}) => ({
  ...fixture.next, status: 'upcoming', key: `k${minutes}`, drop_at_utc: new Date(Date.now() + minutes * 60000).toISOString(), ...over,
});
async function show(targets) {
  const go = vi.fn();
  api.board.mockResolvedValue({ ...fixture, server_now: new Date().toISOString(), next: targets[0] || null, targets });
  await act(async () => { render(<AirportBoard route="#board" go={go} say={() => {}} />); });
  return go;
}
const launch = () => screen.queryByRole('link', { name: /^Launch countdown for/ });

afterEach(() => vi.clearAllMocks());

describe('the Launch countdown on the board', () => {
  it('is for the soonest release', async () => {
    const go = await show([target(40), target(90, { restaurant_id: 8, restaurant_name: 'Lilia' })]);
    expect(launch().getAttribute('aria-label')).toBe('Launch countdown for Don Angie');
    fireEvent.click(launch());
    expect(go).toHaveBeenCalledWith('#launchpad?restaurant=3');
  });

  it('passes over one with no booking page, which Launch leaves out', async () => {
    await show([target(40, { link: null, links: [] }), target(90, { restaurant_id: 8, restaurant_name: 'Lilia' })]);
    expect(launch().getAttribute('aria-label')).toBe('Launch countdown for Lilia');
  });

  it('is not there with nothing ahead', async () => {
    await show([target(-5, { status: 'live' })]);
    expect(launch()).toBeNull();
  });
});
