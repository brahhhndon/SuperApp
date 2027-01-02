/**
 * "Next up": one line above five panels that are mostly about the same moment.
 *
 * A drop is coming, a drop has passed and needs checking, an alarm exists for
 * it, a night was queued to scan. Each is a good panel. Together they are a
 * page you have to read in full to learn whether anything needs doing today,
 * which is the opposite of what a tracker is for.
 *
 * The ordering is the whole feature, and it is an order of *irreversibility*:
 * a drop you can still be present for outranks one that has already happened,
 * because the first is an opportunity with a deadline and the second is
 * bookkeeping that will keep.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import NextUp, { nextUp } from './NextUp.jsx';

const NOW = new Date('2026-09-15T09:00:00');

const alarm = (over = {}) => ({
  id: 1, restaurant_name: 'Torrisi', drop_at: '2026-09-15T10:00:00',
  drop_label: '30 days out', ...over,
});

describe('what comes first', () => {
  it('a drop inside the hour beats everything else', () => {
    const item = nextUp({
      alarms: { alarms: [alarm()] },
      dropChecks: [{ name: 'Blue Hill' }],
      plans: [{ date: '2026-09-16', display_name: 'Fausto' }],
    }, NOW);
    expect(item.kind).toBe('drop');
    expect(item.text).toMatch(/Torrisi opens in 60 min/);
    expect(item.urgent).toBe(true);
  });

  it('a drop later today is named but not urgent', () => {
    const item = nextUp({ alarms: { alarms: [alarm({ drop_at: '2026-09-15T17:00:00' })] } }, NOW);
    expect(item.kind).toBe('drop');
    expect(item.urgent).toBe(false);
    expect(item.text).toMatch(/opens at/);
  });

  it('a drop tomorrow is not next up', () => {
    // Twelve hours is the window. Beyond that it is a fact, not a thing to do.
    const item = nextUp({
      alarms: { alarms: [alarm({ drop_at: '2026-09-16T10:00:00' })] },
      dropChecks: [{ name: 'Blue Hill' }],
    }, NOW);
    expect(item.kind).toBe('check');
  });

  it('a drop fifteen minutes ago still counts, because you may still be at the keyboard', () => {
    const item = nextUp({ alarms: { alarms: [alarm({ drop_at: '2026-09-15T08:50:00' })] } }, NOW);
    expect(item.kind).toBe('drop');
    expect(item.text).toMatch(/opens now/);
  });

  it('a drop an hour ago has passed into bookkeeping', () => {
    const item = nextUp({
      alarms: { alarms: [alarm({ drop_at: '2026-09-15T08:00:00' })] },
      dropChecks: [{ name: 'Blue Hill' }],
    }, NOW);
    expect(item.kind).toBe('check');
  });

  it('falls back to drops awaiting confirmation', () => {
    const item = nextUp({ dropChecks: [{ name: 'Blue Hill' }, { name: 'Torrisi' }] }, NOW);
    expect(item.text).toBe('2 drops to confirm');
    expect(item.detail).toBe('Blue Hill, Torrisi');
  });

  it('falls back to the next night out', () => {
    const item = nextUp({ plans: [
      { date: '2026-09-20', display_name: 'Fausto' },
      { date: '2026-09-17', display_name: 'Chez Ma Tante' },
    ] }, NOW);
    expect(item.text).toMatch(/Chez Ma Tante/);
    // The app's way of writing a day, not the ISO date (section audit, Nov 6).
    expect(item.detail).toBe('Thu Sep 17');
  });

  it("keeps tonight's table after 8pm, when UTC is already tomorrow", () => {
    // 9:30pm on the device's own clock. In New York that is 01:30 the next
    // day in UTC, and the old filter used `toISOString()` and dropped
    // tonight's own night. Built in local time so the test means the same in
    // CI, which runs in UTC.
    const late = new Date(2026, 8, 15, 21, 30);
    const item = nextUp({ plans: [{ date: '2026-09-15', display_name: 'Fausto' }] }, late);
    expect(item.text).toMatch(/Fausto/);
    expect(item.detail).toBe('Tonight');
  });

  it('ignores a night that has already been', () => {
    const item = nextUp({ plans: [{ date: '2026-09-01', display_name: 'Last week' }] }, NOW);
    expect(item).toBeNull();
  });

  it('says nothing at all when there is nothing', () => {
    expect(nextUp({}, NOW)).toBeNull();
    expect(nextUp({ alarms: null, dropChecks: [], plans: [] }, NOW)).toBeNull();
  });

  it('reads pending alarms when none have been written to the calendar yet', () => {
    // `status.alarms` is what Google has; `status.pending` is what would be
    // written. Before a first sync only the second exists.
    const item = nextUp({ alarms: { alarms: [], pending: [alarm()] } }, NOW);
    expect(item.kind).toBe('drop');
  });

  it('counts to the drop as a UTC instant, wherever the phone is', () => {
    // 10:00 in New York is 15:00Z. The zoneless drop_at says 10:00 too, which a
    // phone in Mexico City read as its own 10:00, an hour later (review, 2026-11-15).
    const at = new Date('2026-09-15T14:30:00Z');
    const item = nextUp({ alarms: { alarms: [alarm({ drop_at: '2026-09-15T23:59:00', drop_at_utc: '2026-09-15T15:00:00.000Z' })] } }, at);
    expect(item.text).toMatch(/Torrisi opens in 30 min/);
    expect(item.urgent).toBe(true);
  });

  it('survives an alarm with an unreadable time', () => {
    const item = nextUp({
      alarms: { alarms: [alarm({ drop_at: 'sometime' })] },
      dropChecks: [{ name: 'Blue Hill' }],
    }, NOW);
    expect(item.kind).toBe('check');
  });
});

describe('rendering', () => {
  it('renders nothing rather than an empty bar', () => {
    const { container } = render(<NextUp near={false} alarms={null} dropChecks={[]} plans={[]} />);
    expect(container.querySelector('.dn-nextup')).toBeNull();
  });

  it('says what kind of thing it is in a word, as a status', () => {
    const { container } = render(<NextUp near={false} alarms={null} dropChecks={[{ name: 'Blue Hill' }]} plans={[]} />);
    const pill = container.querySelector('.status-pill');
    expect(pill.textContent).toBe('To confirm');
  });

  it('is announced, because it changes without the page moving', () => {
    render(<NextUp near={false} alarms={null} dropChecks={[{ name: 'Blue Hill' }]} plans={[]} />);
    expect(screen.getByRole('status')).toBeTruthy();
  });
});

describe('an idle drop path is said, not folded away', () => {
  it('says nothing is armed when nothing is starred or planned', () => {
    render(<NextUp near={false} alarms={{ idle: true, alarms: [], pending: [] }} dropChecks={[]} plans={[]} />);
    expect(screen.getByRole('note').textContent).toMatch(/No drop alarms are set: nothing is starred or planned/);
  });

  it('keeps the next night beside it', () => {
    render(<NextUp near={false} alarms={{ idle: true }} dropChecks={[]} plans={[{ date: '2099-01-01', display_name: 'Fausto' }]} />);
    expect(screen.getByRole('status').textContent).toContain('Fausto');
    expect(screen.getByRole('note')).toBeTruthy();
  });

  it('is quiet when something is armed', () => {
    const { container } = render(<NextUp near={false} alarms={{ idle: false, alarms: [], pending: [] }} dropChecks={[]} plans={[]} />);
    expect(container.innerHTML).toBe('');
  });
});

describe('a release that is near', () => {
  // The line reads the app's clock, so these are made from it.
  const inMinutes = (n, over = {}) => alarm({ restaurant_id: 7, drop_at_utc: new Date(Date.now() + n * 60000).toISOString(), ...over });
  const launch = () => screen.queryByRole('link', { name: 'Launch countdown for Torrisi' });

  it('stands in its own place, with the way to Launch', () => {
    const alarms = { alarms: [inMinutes(40)] };
    const { rerender, container } = render(<NextUp near alarms={alarms} dropChecks={[]} plans={[]} />);
    expect(screen.getByRole('status').textContent).toMatch(/Torrisi opens in 4[01] min/);
    expect(launch().getAttribute('href')).toBe('/dining#launchpad?restaurant=7');
    rerender(<NextUp near={false} alarms={alarms} dropChecks={[]} plans={[]} />);
    expect(container.innerHTML).toBe('');
  });

  it('offers no Launch once it has opened, or without a booking page', () => {
    const { rerender } = render(<NextUp near alarms={{ alarms: [inMinutes(-5)] }} dropChecks={[]} plans={[]} />);
    expect(screen.getByRole('status').textContent).toContain('opens now');
    expect(launch()).toBeNull();
    rerender(<NextUp near alarms={{ alarms: [inMinutes(40, { has_link: false })] }} dropChecks={[]} plans={[]} />);
    expect(screen.getByRole('status')).toBeTruthy();
    expect(launch()).toBeNull();
  });

  it('leaves everything that is not a release to the other place', () => {
    const { container } = render(<NextUp near alarms={{ idle: true }} dropChecks={[{ name: 'Blue Hill' }]} plans={[]} />);
    expect(container.innerHTML).toBe('');
  });
});
