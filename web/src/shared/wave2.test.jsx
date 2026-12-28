import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { describe, expect, it, vi } from 'vitest';
import { startTarget } from '../App.jsx';
import { DayTimeline, GlanceGrid, HeroCard, buildTimelineItems, withoutHero } from './TodayCommand.jsx';

describe('Unified Today launch', () => {
  it('always launches to /today', () => {
    expect(startTarget()).toEqual({ path: '/today', state: null });
  });
});

describe('buildTimelineItems', () => {
  it('interleaves trip stops, reservations, saved events and meals chronologically (timed first, untimed after)', () => {
    const items = buildTimelineItems({
      trip: {
        name: 'CDMX',
        stops: [{ id: 's1', name: 'Coffee at Almanegra', time: '09:30', starts: 570, booking: 'none-needed', area: 'Roma' }],
      },
      city: { saved: [{ title: 'Jazz on the Roof', time: '9:30 PM', venue: 'Public Records' }] },
      dining: { planned: { id: 5, name: 'Don Angie', status: 'planned', time: '7:30 PM' }, block: null },
      kitchen: { meals: [{ id: 'm1', title: 'Miso salmon', recipeId: 'r-1' }] },
    });
    expect(items.map((i) => i.title)).toEqual([
      'Coffee at Almanegra',
      'Don Angie',
      'Jazz on the Roof',
      'Miso salmon',
    ]);
    expect(items[0].when).toBe('9:30am');
    expect(items[1].when).toBe('7:30pm');
    expect(items[2].when).toBe('9:30pm');
    expect(items[3].when).toBe('');
  });
});

describe('HeroCard', () => {
  it('renders a direct action button and ticking timer for the live hero', () => {
    render(
      <MemoryRouter>
        <HeroCard
          hero={{
            kind: 'kitchen',
            label: 'Tonight',
            title: 'Miso-honey salmon',
            detail: 'Cooking at home',
            href: '/kitchen?open=r-1',
            section: 'kitchen',
          }}
        />
      </MemoryRouter>,
    );
    expect(screen.getByText('Miso-honey salmon')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Start cooking' })).toHaveAttribute('href', '/kitchen?open=r-1&cook=1');
  });

  it('a meal that is only a name has nothing to cook from, so its button opens the week', () => {
    render(
      <MemoryRouter>
        <HeroCard hero={{ kind: 'kitchen', label: 'Tonight', title: 'Leftovers', href: '/kitchen#week', section: 'kitchen' }} />
      </MemoryRouter>,
    );
    expect(screen.queryByRole('link', { name: 'Start cooking' })).toBeNull();
    expect(screen.getByRole('link', { name: 'Open this week' })).toHaveAttribute('href', '/kitchen#week');
  });

  it('stays hidden for quiet empty heroes', () => {
    const { container } = render(
      <MemoryRouter>
        <HeroCard hero={{ kind: 'none', label: 'Tonight', title: 'Nothing planned', quiet: true }} />
      </MemoryRouter>,
    );
    expect(container.firstChild).toBeNull();
  });
});

describe('DayTimeline direct actions', () => {
  it('offers one-tap Confirm for an unconfirmed planned night', () => {
    const onConfirm = vi.fn();
    const planned = { id: 9, name: 'Torrisi', status: 'planned', time: '7:30 PM' };
    const items = buildTimelineItems({ dining: { planned, block: null } });
    render(
      <MemoryRouter>
        <DayTimeline items={items} onConfirmNight={onConfirm} />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(onConfirm).toHaveBeenCalledWith(planned);
  });

  it('offers no Confirm on a night locked to this viewer (her view of his surprise)', () => {
    const planned = { id: 9, name: 'Busy', status: 'planned', time: null, locked: true };
    const items = buildTimelineItems({ dining: { planned, block: null } });
    render(
      <MemoryRouter>
        <DayTimeline items={items} onConfirmNight={vi.fn()} />
      </MemoryRouter>,
    );
    expect(screen.queryByRole('button', { name: 'Confirm' })).toBeNull();
  });
});

describe('withoutHero', () => {
  const items = buildTimelineItems({
    kitchen: { meals: [{ id: 'm1', title: 'Ribs', recipeId: 'r1' }] },
    city: { saved: [{ title: 'Loft Show', time: '9:00 PM' }] },
  });

  it('leaves out the row the hero shows, and only that one', () => {
    expect(withoutHero(items, { kind: 'kitchen', title: 'Ribs' }).map((i) => i.title)).toEqual(['Loft Show']);
  });

  it('keeps every row for a trip hero, a quiet hero, or none', () => {
    expect(withoutHero(items, { kind: 'trip', title: 'Ribs' })).toHaveLength(2);
    expect(withoutHero(items, null)).toHaveLength(2);
  });
});

describe('GlanceGrid Money pacing and privacy', () => {
  const TILES = {
    money: {
      line: '$1,500 safe to spend',
      more: 'Rent Mon',
      href: '/money',
      pacing: { ratio: 0.75, days_left: 10, per_day: 150, short: false },
    },
    trip: { line: 'Mexico City tomorrow', more: '5 stops to book', href: '/trip#plan' },
  };

  it('shows safe-to-spend and pay-period pacing bar when amounts are visible', () => {
    render(
      <MemoryRouter>
        <GlanceGrid tiles={TILES} moneyHidden={false} />
      </MemoryRouter>,
    );
    expect(screen.getByText('$1,500 safe to spend')).toBeInTheDocument();
    expect(screen.getByRole('progressbar', { name: 'Safe to spend remaining before payday' })).toHaveAttribute('aria-valuenow', '75');
    expect(screen.getByText('$150/day · 10d left')).toBeInTheDocument();
  });

  it('masks dollar figure and hides pacing bar progress when hideAmounts is on', () => {
    render(
      <MemoryRouter>
        <GlanceGrid tiles={TILES} moneyHidden />
      </MemoryRouter>,
    );
    expect(screen.queryByText('$1,500 safe to spend')).toBeNull();
    expect(screen.queryByText('$150/day · 10d left')).toBeNull();
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(screen.getByText('Amounts hidden')).toBeInTheDocument();
  });

  it('says when the figure starts from an old balance, and not while amounts are hidden', () => {
    const at = new Date(new Date().getFullYear(), 0, 2, 12).toISOString();
    const old = { ...TILES, money: { ...TILES.money, old_checking: [{ name: 'Everyday', since: at }] } };
    const show = (tiles, moneyHidden) => <MemoryRouter><GlanceGrid tiles={tiles} moneyHidden={moneyHidden} /></MemoryRouter>;
    const { rerender } = render(show(old, false));
    expect(screen.getByText('Starts from an old balance: Everyday (Jan 2)')).toBeInTheDocument();
    rerender(show(old, true));
    expect(screen.queryByText(/old balance|Everyday/)).toBeNull();
    rerender(show(TILES, false));
    expect(screen.queryByText(/old balance/)).toBeNull();
  });
});
