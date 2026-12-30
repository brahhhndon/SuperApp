/**
 * Check now on a restaurant's card: offered only where the server says the
 * link can be checked, busy while it asks, and a live verdict marked as live.
 */
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import RestaurantCard from './RestaurantCard.jsx';

function row({ liveCheck = true, verdict = {} } = {}) {
  return {
    restaurant: {
      id: 7, name: 'Le Bernardin', neighborhood: 'Midtown', borough: 'Manhattan', cuisine: 'French',
      price_tier: '$$$$', michelin: '***', difficulty_name: 'Very hard', platform: 'resy', platform_name: 'Resy',
      drop_type: 'monthly_1', speed_tier: 2, booking_url: 'https://resy.com/cities/new-york-ny/venues/le-bernardin',
      link_verified: true, live_check: liveCheck, starred: false,
    },
    window: { state: 'open', since_days: 20 },
    verdict: { cls: 'cold', head: 'Open 20 days ago — likely tight', sub: '', ...verdict },
  };
}

function card(props) {
  render(<RestaurantCard row={props.row} daysOut={10} isOpen onToggle={() => {}} isPlanned={false}
    onPlan={() => {}} onLogScan={() => {}} onToggleStar={() => {}} onLiveCheck={props.onLiveCheck} scansForNight={props.scans || []} />);
}

describe('Check now', () => {
  it('asks once per press and says it is asking', async () => {
    let finish;
    const onLiveCheck = vi.fn(() => new Promise((resolve) => { finish = resolve; }));
    card({ row: row(), onLiveCheck });
    await userEvent.click(screen.getByRole('button', { name: 'Check now' }));
    expect(onLiveCheck).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('button', { name: 'Asking Resy…' })).toBeDisabled();
    finish();
    expect(await screen.findByRole('button', { name: 'Check now' })).toBeEnabled();
  });

  it('is not offered where the link cannot be checked', () => {
    card({ row: row({ liveCheck: false }), onLiveCheck: vi.fn() });
    expect(screen.queryByRole('button', { name: 'Check now' })).toBeNull();
  });

  it('a live verdict says so, and a live scan is marked in the night’s checks', () => {
    card({
      row: row({ verdict: { cls: 'ok', head: 'Live: 18:30, 19:00 for 2 on Resy', sub: 'Checked 4:10 pm.', live: true } }),
      onLiveCheck: vi.fn(),
      scans: [{ id: 1, restaurant_id: 7, result: 'open', checked_by: 'live', detail: '18:30, 19:00 for 2 on Resy' }],
    });
    expect(screen.getByText('Live')).toBeInTheDocument();
    // Checks saved before Oct 29 say "18:30"; the card says them the app's way.
    expect(screen.getAllByText('6:30pm, 7:00pm for 2 on Resy', { exact: false }).length).toBeGreaterThan(0);
    expect(screen.getByText(/\(live\)/)).toBeInTheDocument();
  });
});

it('a booking link on no known site is just the booking page', () => {
  const r = row();
  card({ row: { ...r, restaurant: { ...r.restaurant, platform: null, platform_name: 'the platform' } } });
  expect(screen.getByRole('link', { name: /Open the booking page/ })).toBeInTheDocument();
  expect(screen.queryByText(/the platform/)).toBeNull();
});

describe('meals on the card (2026-11-04)', () => {
  const withMeals = (meals, daytime) => {
    const r = row();
    r.restaurant = { ...r.restaurant, meals, daytime_only: daytime };
    r.window = { state: 'upcoming', lead_days: 3, opens: '2026-11-10T09:00:00' };
    return r;
  };

  it('a daytime-only place says so, and its bar ends at the meal, not dinner', () => {
    card({ row: withMeals(['breakfast', 'lunch'], true), onLiveCheck: vi.fn() });
    expect(screen.getByText('Breakfast and lunch only, no dinner.')).toBeInTheDocument();
    expect(screen.getByText('Lunch')).toBeInTheDocument();
    expect(screen.queryByText('Dinner')).toBeNull();
  });

  it('a place with dinner lists what else it serves', () => {
    card({ row: withMeals(['brunch', 'lunch', 'dinner'], false), onLiveCheck: vi.fn() });
    expect(screen.getByText('Serves brunch, lunch and dinner.')).toBeInTheDocument();
    expect(screen.getByText('Dinner')).toBeInTheDocument();
  });

  it('says nothing when nobody has checked', () => {
    card({ row: withMeals(null, false), onLiveCheck: vi.fn() });
    expect(screen.queryByText(/Serves|no dinner/)).toBeNull();
  });
});

describe('the research jobs’ sources (Notion, 2026-11-06)', () => {
  it('shows each line of evidence and when the row was last researched, folded away', () => {
    const r = row();
    r.restaurant.sources = 'Days out: 30 — Resy (2026-11-06) "Opens 30 days ahead"\nMeals: Dinner — the restaurant’s site (2026-11-06)';
    r.restaurant.researched_on = '2026-11-06';
    card({ row: r });
    const summary = screen.getByText('Sources · researched Nov 6');
    expect(summary.closest('details').open).toBe(false);
    expect(screen.getByText(/Days out: 30 — Resy/)).toBeTruthy();
    expect(screen.getByText(/Meals: Dinner/)).toBeTruthy();
  });

  it('shows nothing when research hasn’t touched the row', () => {
    card({ row: row() });
    expect(screen.queryByText(/^Sources/)).toBeNull();
  });
});

it('a star on a place with no release time never says an alarm is on (2026-12-24)', () => {
  const unsaid = row({ verdict: { cls: '', head: 'Release time not known' } });
  Object.assign(unsaid.restaurant, { drop_hour: null, starred: true });
  card({ row: unsaid });
  expect(screen.getByRole('button', { name: /Starred, no alarm/ })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Alarm on/ })).toBeNull();
});
