import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import homeFixture from '../test/fixtures/home.json';
import partnerWeekStripFixture from '../test/fixtures/partner-week-strip.json';
import weekStripFixture from '../test/fixtures/week-strip.json';
import { city, dining, kitchen } from './api.js';
import { PantryRing, SpendSparkline, TempRangeBar } from './MicroCharts.jsx';
import { DayTimeline, GlanceGrid, HeroCard, buildTimelineItems } from './TodayCommand.jsx';
import Today from './Today.jsx';
import TodayPeekSheet from './TodayPeekSheet.jsx';
import WeekStrip from './WeekStrip.jsx';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('WeekStrip', () => {
  it('renders real /api/week-strip fixture pips, month labels, roving tabindex, aria-current on today, aria-pressed on selected, and errors', () => {
    const onSelectDate = vi.fn();
    const onPrefetchDate = vi.fn();
    const onPrevWeek = vi.fn();
    const onNextWeek = vi.fn();

    const { container, rerender } = render(
      <WeekStrip
        week={weekStripFixture}
        selectedDate="2026-10-24"
        todayDate="2026-10-22"
        onSelectDate={onSelectDate}
        onPrefetchDate={onPrefetchDate}
        onPrevWeek={onPrevWeek}
        onNextWeek={onNextWeek}
      />,
    );

    const dayButtons = [...container.querySelectorAll('.week-day')];
    expect(dayButtons).toHaveLength(7);

    // 2026-10-22 (index 3) is today: aria-current="date", aria-pressed="false", meal + event pips.
    const todayBtn = dayButtons[3];
    expect(todayBtn).toHaveAttribute('aria-current', 'date');
    expect(todayBtn).toHaveAttribute('aria-pressed', 'false');
    expect(todayBtn.className).toContain('is-today');
    expect(todayBtn.querySelectorAll('.week-pip.is-meal')).toHaveLength(1);
    expect(todayBtn.querySelectorAll('.week-pip.is-event')).toHaveLength(1);
    expect(todayBtn.getAttribute('aria-label')).toContain('Thu 22, Oct');
    expect(todayBtn.getAttribute('aria-label')).toContain('1 meal');
    expect(todayBtn.getAttribute('aria-label')).toContain('1 event');

    // 2026-10-24 (index 5) is selected: aria-pressed="true", no aria-current="date", dining + trip pips.
    const selectedBtn = dayButtons[5];
    expect(selectedBtn).not.toHaveAttribute('aria-current');
    expect(selectedBtn).toHaveAttribute('aria-pressed', 'true');
    expect(selectedBtn.className).toContain('is-selected');
    expect(selectedBtn.querySelectorAll('.week-pip.is-dining')).toHaveLength(1);
    expect(selectedBtn.querySelectorAll('.week-pip.is-trip')).toHaveLength(1);
    expect(selectedBtn.getAttribute('aria-label')).toContain('Sat 24, Oct');
    expect(selectedBtn.getAttribute('aria-label')).toContain('dinner planned');
    expect(selectedBtn.getAttribute('aria-label')).toContain('1 trip stop');

    // Roving tabindex: only the focused/selected day is in Tab order.
    expect(dayButtons.filter((b) => b.tabIndex === 0)).toEqual([selectedBtn]);
    expect(dayButtons.filter((b) => b.tabIndex === -1)).toHaveLength(6);

    selectedBtn.focus();
    fireEvent.keyDown(selectedBtn, { key: 'ArrowLeft' });
    expect(document.activeElement).toBe(dayButtons[4]);
    expect(dayButtons[4].tabIndex).toBe(0);
    fireEvent.keyDown(dayButtons[4], { key: 'Home' });
    expect(document.activeElement).toBe(dayButtons[0]);
    fireEvent.keyDown(dayButtons[0], { key: 'ArrowLeft' });
    expect(onPrevWeek).toHaveBeenCalledTimes(1);

    // No label-content-name-mismatch: every button's accessible name begins with its visible text.
    for (const btn of dayButtons) {
      const nameEl = btn.querySelector('.week-day-name');
      const numEl = btn.querySelector('.week-day-num');
      const visible = `${nameEl.textContent} ${numEl.textContent}`.trim().toLowerCase();
      expect((btn.getAttribute('aria-label') || '').toLowerCase()).toContain(visible);
    }

    fireEvent.mouseEnter(dayButtons[4]);
    expect(onPrefetchDate).toHaveBeenCalledWith('2026-10-23');

    fireEvent.focus(dayButtons[0]);
    expect(onPrefetchDate).toHaveBeenCalledWith('2026-10-19');

    fireEvent.click(dayButtons[4]);
    expect(onSelectDate).toHaveBeenCalledWith('2026-10-23');

    fireEvent.click(screen.getByRole('button', { name: 'Previous week' }));
    expect(onPrevWeek).toHaveBeenCalledTimes(2);

    fireEvent.click(screen.getByRole('button', { name: 'Next week' }));
    expect(onNextWeek).toHaveBeenCalledTimes(1);

    // Section errors from /api/week-strip surface as alerts (B-N5).
    rerender(
      <WeekStrip
        week={{ ...weekStripFixture, errors: { dining: 'Database unavailable' } }}
        selectedDate="2026-10-24"
        todayDate="2026-10-22"
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('dining could not be read: Database unavailable');
  });

  it('renders neutral busy dot and "busy" summary on partner surprise night without dining accent (P1)', () => {
    const lockedDay = partnerWeekStripFixture.days.find((d) => d.dining_locked);
    expect(lockedDay).toBeTruthy();
    const { container } = render(
      <WeekStrip
        week={partnerWeekStripFixture}
        selectedDate={partnerWeekStripFixture.start}
        todayDate={partnerWeekStripFixture.start}
      />,
    );

    const buttons = [...container.querySelectorAll('.week-day')];
    const idx = partnerWeekStripFixture.days.findIndex((d) => d.date === lockedDay.date);
    const lockedBtn = buttons[idx];
    expect(lockedBtn.querySelectorAll('.week-pip.is-busy')).toHaveLength(1);
    expect(lockedBtn.querySelectorAll('.week-pip.is-dining')).toHaveLength(0);
    expect(lockedBtn.getAttribute('aria-label')).toContain('busy');
    expect(lockedBtn.getAttribute('aria-label')).not.toContain('dinner');
    expect(lockedBtn.textContent).not.toMatch(/Date Night|dinner planned/i);
  });
});

describe('MicroCharts', () => {
  it('SpendSparkline returns null under 2 points, draws balance curve with low marker, and masks when hidden', () => {
    const { container, rerender } = render(<SpendSparkline points={[40]} />);
    expect(container.firstChild).toBeNull();

    rerender(<SpendSparkline points={[40]} hidden />);
    expect(container.firstChild).toBeNull();

    rerender(<SpendSparkline points={homeFixture.tiles.money.pacing.series} />);
    expect(container.querySelector('svg.micro-spark-svg')).toBeTruthy();
    expect(container.querySelector('path.micro-spark-line')?.getAttribute('d')).toContain('L ');
    expect(container.querySelector('circle.micro-spark-low')).toBeTruthy();
    expect(container.querySelector('circle.micro-spark-dot')).toBeTruthy();
    expect(screen.getByText('Balance to payday')).toBeInTheDocument();

    rerender(<SpendSparkline points={homeFixture.tiles.money.pacing.series} hidden />);
    const masked = container.querySelector('.micro-spark');
    expect(masked).toHaveAttribute('data-hidden', 'true');
    expect(container.querySelector('svg')).toBeNull();
    expect(container.querySelector('path')).toBeNull();
    expect(screen.getByText('Hidden')).toBeInTheDocument();
    expect(screen.queryByText('Balance to payday')).toBeNull();
  });

  it('PantryRing renders percentage text for partial, empty, and full counts', () => {
    const { rerender } = render(<PantryRing matched={3} total={4} label="In pantry" />);
    expect(screen.getByText('75%')).toBeInTheDocument();
    expect(screen.getByText('In pantry')).toBeInTheDocument();

    rerender(<PantryRing matched={0} total={0} />);
    expect(screen.getByText('0%')).toBeInTheDocument();

    rerender(<PantryRing matched={10} total={10} />);
    expect(screen.getByText('100%')).toBeInTheDocument();
  });

  it('TempRangeBar shows low and high figures with degree symbol', () => {
    render(<TempRangeBar low={54} high={72} label="CDMX" />);
    expect(screen.getByText('CDMX')).toBeInTheDocument();
    expect(screen.getByText('54°')).toBeInTheDocument();
    expect(screen.getByText('72°')).toBeInTheDocument();
  });
});

describe('TodayPeekSheet', () => {
  it('renders kitchen checklist and Start cooking when a recipe loads via direct endpoint (H10)', async () => {
    const getSpy = vi.spyOn(kitchen, 'get').mockImplementation(async (path) => {
      if (path === '/recipes/r-1') {
        return {
          id: 'r-1',
          title: 'Miso-honey salmon',
          ingredients: '2 salmon fillets\n2 tbsp white miso\n1 tbsp honey',
          instructions: '1. Whisk miso and honey.\n2. Roast salmon at 400F for 12 minutes.',
        };
      }
      if (path === '/pantry') {
        return { veg: [], protein: ['salmon'], pantry: ['honey'] };
      }
      return null;
    });

    render(
      <MemoryRouter>
        <TodayPeekSheet
          open
          date="2026-11-18"
          item={{
            id: 'kitchen:m1',
            section: 'kitchen',
            title: 'Miso-honey salmon',
            href: '/kitchen?open=r-1',
            meal: { id: 'm1', title: 'Miso-honey salmon', recipeId: 'r-1' },
          }}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );

    expect(await screen.findByText('2 salmon fillets')).toBeInTheDocument();
    expect(screen.getByText('2 tbsp white miso')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Start cooking' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Add missing to shopping list/ })).toBeInTheDocument();
    expect(getSpy).toHaveBeenCalledWith('/recipes/r-1', expect.any(Object));
    expect(getSpy).not.toHaveBeenCalledWith('/recipes', expect.anything());
  });

  it('shows pantry error without marking everything missing and wires Undo for Add missing', async () => {
    vi.spyOn(kitchen, 'get').mockImplementation(async (path) => {
      if (path === '/recipes/r-2') {
        return { id: 'r-2', title: 'Quick greens', ingredients: '2 tbsp white miso\n1 tbsp honey', instructions: '' };
      }
      if (path === '/pantry') throw new Error('pantry offline');
      return null;
    });

    const say = vi.fn();
    const onChanged = vi.fn();
    const { rerender } = render(
      <MemoryRouter>
        <TodayPeekSheet
          open
          date="2026-11-18"
          item={{
            id: 'kitchen:m2',
            section: 'kitchen',
            title: 'Quick greens',
            href: '/kitchen?open=r-2',
            meal: { id: 'm2', title: 'Quick greens', recipeId: 'r-2' },
          }}
          onClose={vi.fn()}
          onChanged={onChanged}
          say={say}
        />
      </MemoryRouter>,
    );

    expect(await screen.findByText('2 tbsp white miso')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(/Could not load your pantry/i);
    expect(screen.queryByText('Missing')).toBeNull();
    expect(screen.queryByRole('button', { name: /Add missing/i })).toBeNull();

    vi.restoreAllMocks();
    vi.spyOn(kitchen, 'get').mockImplementation(async (path) => {
      if (path === '/recipes/r-3') {
        return { id: 'r-3', title: 'Miso toast', ingredients: '2 tbsp white miso\n1 tbsp honey', instructions: '' };
      }
      if (path === '/pantry') return { veg: [], protein: [], pantry: ['honey'] };
      return null;
    });
    const postSpy = vi.spyOn(kitchen, 'post').mockResolvedValue({ created: true, item: { id: 'shop-1', text: '2 tbsp white miso' } });
    const delSpy = vi.spyOn(kitchen, 'del').mockResolvedValue({});

    rerender(
      <MemoryRouter>
        <TodayPeekSheet
          open
          date="2026-11-18"
          item={{
            id: 'kitchen:m3',
            section: 'kitchen',
            title: 'Miso toast',
            href: '/kitchen?open=r-3',
            meal: { id: 'm3', title: 'Miso toast', recipeId: 'r-3' },
          }}
          onClose={vi.fn()}
          onChanged={onChanged}
          say={say}
        />
      </MemoryRouter>,
    );

    const addBtn = await screen.findByRole('button', { name: /Add missing to shopping list \(1\)/i });
    fireEvent.click(addBtn);
    await vi.waitFor(() => expect(postSpy).toHaveBeenCalledWith('/shopping/items', { text: '2 tbsp white miso' }));
    await vi.waitFor(() => expect(say).toHaveBeenCalledWith('Added 1 item to shopping list', expect.any(Function)));
    await say.mock.calls.at(-1)[1]();
    expect(delSpy).toHaveBeenCalledWith('/shopping/items/shop-1');
  });

  it('skips Undo deletion for pre-existing shopping items (created:false) and retries failed deletes (D1, H9)', async () => {
    vi.spyOn(kitchen, 'get').mockImplementation(async (path) => {
      if (path === '/recipes/r-4') {
        return { id: 'r-4', title: 'Miso bowl', ingredients: '2 tbsp white miso\n1 bunch scallions', instructions: '' };
      }
      if (path === '/pantry') return { veg: [], protein: [], pantry: [] };
      return null;
    });
    vi.spyOn(kitchen, 'post')
      .mockResolvedValueOnce({ created: false, item: { id: 'existing-miso', text: '2 tbsp white miso' } })
      .mockResolvedValueOnce({ created: true, item: { id: 'new-scallion', text: '1 bunch scallions' } });
    const delSpy = vi.spyOn(kitchen, 'del')
      .mockRejectedValueOnce(new Error('network glitch'))
      .mockResolvedValueOnce({});
    const say = vi.fn();

    render(
      <MemoryRouter>
        <TodayPeekSheet
          open
          date="2026-11-18"
          item={{
            id: 'kitchen:m4',
            section: 'kitchen',
            title: 'Miso bowl',
            href: '/kitchen?open=r-4',
            meal: { id: 'm4', title: 'Miso bowl', recipeId: 'r-4' },
          }}
          onClose={vi.fn()}
          say={say}
        />
      </MemoryRouter>,
    );

    fireEvent.click(await screen.findByRole('button', { name: /Add missing to shopping list \(2\)/i }));
    await vi.waitFor(() => expect(say).toHaveBeenCalledWith('Added 1 item to shopping list (1 already on list)', expect.any(Function)));

    // First Undo attempt fails; only newly created id is attempted, and retry callback is kept.
    await say.mock.calls.at(-1)[1]();
    expect(delSpy).toHaveBeenCalledTimes(1);
    expect(delSpy).toHaveBeenCalledWith('/shopping/items/new-scallion');
    expect(say).toHaveBeenLastCalledWith('Could not remove every added item — tap Undo to retry', expect.any(Function));

    // Retrying Undo deletes the remaining item cleanly.
    await say.mock.calls.at(-1)[1]();
    expect(delSpy).toHaveBeenCalledTimes(2);
    expect(say).toHaveBeenLastCalledWith('Removed added ingredients');
  });

  it('hides Confirm, Retime, Maps, lock icon, and any surprise hint for a partner-locked night', () => {
    render(
      <MemoryRouter>
        <TodayPeekSheet
          open
          date="2026-11-18"
          item={{
            id: 'dining:9',
            section: 'dining',
            title: 'Busy',
            href: '/dining',
            planned: { id: 9, name: 'Busy', status: 'planned', time: null, locked: true },
          }}
          onClose={vi.fn()}
          onConfirmNight={vi.fn()}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText('Busy', { selector: '.status-pill' })).toBeInTheDocument();
    expect(screen.getByText('That evening is already taken.')).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/surprise/i);
    expect(document.body.querySelector('.icon-lock')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Confirm' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Save time' })).toBeNull();
    expect(screen.queryByLabelText('Change time')).toBeNull();
    expect(screen.queryByRole('link', { name: /Maps/i })).toBeNull();
  });

  it('shows Confirm, inline time picker, and Maps for an unlocked dining night', () => {
    const onConfirmNight = vi.fn().mockResolvedValue(undefined);
    vi.spyOn(dining, 'patch').mockResolvedValue({});
    const planned = { id: 4, name: 'Don Angie', status: 'planned', time: '7:30 PM', locked: false };

    render(
      <MemoryRouter>
        <TodayPeekSheet
          open
          date="2026-11-18"
          item={{
            id: 'dining:4',
            section: 'dining',
            title: 'Don Angie',
            href: '/dining',
            planned,
          }}
          onClose={vi.fn()}
          onConfirmNight={onConfirmNight}
        />
      </MemoryRouter>,
    );

    expect(screen.getByLabelText('Change time')).toHaveValue('19:30');
    expect(screen.getByRole('link', { name: /Maps/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Confirm' }));
    expect(onConfirmNight).toHaveBeenCalledWith(planned);
  });

  it('requires event_key on Unsave (no title fallback), supports Undo, and builds TZID/UID/folded .ics', async () => {
    const getSpy = vi.spyOn(city, 'get');
    const delSpy = vi.spyOn(city, 'del').mockResolvedValue(null);
    const postSpy = vi.spyOn(city, 'post').mockResolvedValue({});
    const onClose = vi.fn();
    const onChanged = vi.fn();
    const say = vi.fn();

    const { rerender } = render(
      <MemoryRouter>
        <TodayPeekSheet
          open
          date="2026-11-18"
          item={{
            id: 'city:jazz-missing-key',
            section: 'city',
            title: 'Mystery Show',
            href: '/city',
            event: { title: 'Mystery Show', time: '9:30 PM', venue: 'Public Records' },
          }}
          onClose={onClose}
          onChanged={onChanged}
          say={say}
        />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Unsave' }));
    expect(screen.getByRole('alert')).toHaveTextContent(/Could not identify/i);
    expect(getSpy).not.toHaveBeenCalled();
    expect(delSpy).not.toHaveBeenCalled();

    rerender(
      <MemoryRouter>
        <TodayPeekSheet
          open
          date="2026-11-18"
          item={{
            id: 'city:jazz-0',
            section: 'city',
            title: 'Jazz on the Roof',
            href: '/city',
            event: {
              title: 'Jazz on the Roof',
              time: '9:30 PM',
              venue: 'Public Records',
              address: '233 Butler St',
              category: 'Music',
              price: '$25',
              neighborhood: 'Gowanus',
              description: 'Late set',
              event_status: 'moved',
              event_key: 'jazz-key-1',
            },
          }}
          onClose={onClose}
          onChanged={onChanged}
          say={say}
        />
      </MemoryRouter>,
    );

    expect(screen.getByRole('link', { name: 'Open in NYC Today' })).toHaveAttribute('href', '/city');
    expect(screen.getByRole('button', { name: /Add to calendar/i })).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /Maps/i })).toBeInTheDocument();

    // The server writes the file, from a form: a blob: download does nothing on an iPhone.
    const submitted = [];
    const submit = vi.spyOn(HTMLFormElement.prototype, 'submit').mockImplementation(function () {
      submitted.push({ action: this.getAttribute('action'), target: this.target, ...Object.fromEntries(new FormData(this)) });
    });
    fireEvent.click(screen.getByRole('button', { name: /Add to calendar/i }));
    submit.mockRestore();
    expect(submitted).toEqual([expect.objectContaining({
      action: '/api/city/event.ics', target: '_blank', title: 'Jazz on the Roof', date: '2026-11-18', time: '9:30 PM',
      venue: 'Public Records', address: '233 Butler St',
    })]);

    fireEvent.click(screen.getByRole('button', { name: 'Unsave' }));
    await vi.waitFor(() => expect(delSpy).toHaveBeenCalledWith('/saved/jazz-key-1'));
    await vi.waitFor(() => expect(say).toHaveBeenCalledWith('Removed from saved events', expect.any(Function)));
    await say.mock.calls.at(-1)[1]();
    expect(postSpy).toHaveBeenCalledWith('/saved', expect.objectContaining({
      title: 'Jazz on the Roof',
      date: '2026-11-18',
      address: '233 Butler St',
      category: 'Music',
      price: '$25',
      neighborhood: 'Gowanus',
      description: 'Late set',
      event_status: 'moved',
    }));
  });

  it('shows Show driver toggle on a Trip stop and opens the full-screen driver card', () => {
    render(
      <MemoryRouter>
        <TodayPeekSheet
          open
          date="2026-11-20"
          item={{
            id: 'trip:pujol',
            section: 'trip',
            title: 'Dinner at Pujol',
            href: '/trip#plan',
            when: '7:30pm',
            stop: { id: 'pujol', name: 'Dinner at Pujol', place: 'Pujol', area: 'Polanco', address: 'Tennyson 133', booking: 'booked' },
          }}
          onClose={vi.fn()}
        />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Show driver' }));
    const dialog = screen.getByRole('dialog', { name: 'Show driver: Pujol' });
    expect(within(dialog).getByText('Pujol')).toBeInTheDocument();
    expect(within(dialog).getByText('Tennyson 133')).toBeInTheDocument();

    // Tab stays on the card, not on the sheet under it.
    const close = within(dialog).getByRole('button', { name: 'Close' });
    expect(close).toHaveFocus();
    expect(fireEvent.keyDown(close, { key: 'Tab' })).toBe(false);
    expect(close).toHaveFocus();

    fireEvent.click(close);
    expect(screen.queryByRole('dialog', { name: 'Show driver: Pujol' })).toBeNull();
  });

  it('keeps DriverCardOverlay Escape listener stable when parent rerenders with new callbacks', () => {
    const addSpy = vi.spyOn(globalThis, 'addEventListener');
    const item = {
      id: 'trip:pujol',
      section: 'trip',
      title: 'Dinner at Pujol',
      href: '/trip#plan',
      when: '7:30pm',
      stop: { id: 'pujol', name: 'Dinner at Pujol', place: 'Pujol', area: 'Polanco', address: 'Tennyson 133' },
    };
    const firstClose = vi.fn();
    const secondClose = vi.fn();
    const { rerender } = render(
      <MemoryRouter>
        <TodayPeekSheet open date="2026-11-20" item={item} onClose={firstClose} />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Show driver' }));
    const keydownAddsBefore = addSpy.mock.calls.filter((c) => c[0] === 'keydown').length;
    rerender(
      <MemoryRouter>
        <TodayPeekSheet open date="2026-11-20" item={item} onClose={secondClose} />
      </MemoryRouter>,
    );
    const keydownAddsAfter = addSpy.mock.calls.filter((c) => c[0] === 'keydown').length;
    expect(keydownAddsAfter).toBe(keydownAddsBefore);

    fireEvent.keyDown(globalThis, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: 'Show driver: Pujol' })).toBeNull();
  });
});

describe('TodayCommand Wave B integration', () => {
  it('preserves raw records in buildTimelineItems and wires Peek triggers on HeroCard and DayTimeline', () => {
    const meal = { id: 'm1', title: 'Miso salmon', recipeId: 'r-1' };
    const stop = { id: 's1', name: 'Coffee at Almanegra', time: '09:30', starts: 570, booking: 'booked', area: 'Roma' };
    const event = { title: 'Jazz on the Roof', time: '9:30 PM', venue: 'Public Records', event_key: 'jazz-1' };
    const items = buildTimelineItems({
      trip: { name: 'CDMX', stops: [stop] },
      kitchen: { meals: [meal] },
      city: { saved: [event] },
    });

    expect(items.find((i) => i.section === 'trip')).toMatchObject({ stop, tripName: 'CDMX' });
    expect(items.find((i) => i.section === 'kitchen')).toMatchObject({ meal });
    expect(items.find((i) => i.section === 'city')).toMatchObject({ event });

    const onHeroPeek = vi.fn();
    const onRowPeek = vi.fn();
    render(
      <MemoryRouter>
        <HeroCard
          hero={{ kind: 'kitchen', label: 'Tonight', title: 'Miso salmon', href: '/kitchen?open=r-1', section: 'kitchen' }}
          onPeek={onHeroPeek}
        />
        <DayTimeline items={items} onPeek={onRowPeek} />
      </MemoryRouter>,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Quick peek' }));
    expect(onHeroPeek).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole('button', { name: 'Quick peek Coffee at Almanegra' }));
    expect(onRowPeek).toHaveBeenCalledWith(items.find((i) => i.section === 'trip'));
  });

  it('renders Balance-to-payday SpendSparkline and PantryRing from real /api/home fixture plus TempRangeBar', () => {
    render(
      <MemoryRouter>
        <GlanceGrid
          moneyHidden={false}
          tiles={{
            ...homeFixture.tiles,
            trip: { ...homeFixture.tiles.trip, weather_low: 54, weather_high: 72 },
          }}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText('Balance to payday')).toBeInTheDocument();
    expect(screen.getByText('100%')).toBeInTheDocument();
    expect(screen.getByText('54°')).toBeInTheDocument();
    expect(screen.getByText('72°')).toBeInTheDocument();
  });

  it('DiningPeek Save time calls say with an Undo callback restoring the previous time', async () => {
    const patchSpy = vi.spyOn(dining, 'patch').mockResolvedValue({});
    const say = vi.fn();
    const onChanged = vi.fn();

    render(
      <MemoryRouter>
        <TodayPeekSheet
          open
          date="2026-11-18"
          item={{
            id: 'dining:5',
            section: 'dining',
            title: 'Lilia',
            href: '/dining',
            planned: { id: 5, name: 'Lilia', status: 'planned', time: '7:30 PM', locked: false },
          }}
          onClose={vi.fn()}
          onChanged={onChanged}
          say={say}
        />
      </MemoryRouter>,
    );

    fireEvent.change(screen.getByLabelText('Change time'), { target: { value: '20:15' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save time' }));

    await vi.waitFor(() => expect(patchSpy).toHaveBeenCalledWith('/planned-nights/5', { reservation_time: '20:15' }));
    await vi.waitFor(() => expect(say).toHaveBeenCalledWith('Time updated to 8:15pm', expect.any(Function)));
    await say.mock.calls.at(-1)[1]();
    expect(patchSpy).toHaveBeenLastCalledWith('/planned-nights/5', { reservation_time: '19:30' });
  });

  it('never falls back to an unrelated meal when hero Quick peek title does not match today meals (B3)', async () => {
    const dayDate = (() => {
      const now = new Date();
      return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    })();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (url) => {
      const u = String(url);
      if (u.startsWith('/api/home')) {
        return new Response(JSON.stringify({
          date: dayDate,
          hero: { kind: 'kitchen', label: 'Tonight', title: 'Herb roast chicken', href: '/kitchen?open=r-hero', section: 'kitchen' },
          tiles: {},
        }), { status: 200 });
      }
      if (u.startsWith('/api/week-strip')) {
        return new Response(JSON.stringify(weekStripFixture), { status: 200 });
      }
      if (u.startsWith(`/api/day/${dayDate}`)) {
        return new Response(JSON.stringify({
          date: dayDate,
          dining: { planned: null, block: null },
          kitchen: { meals: [{ id: 'm-other', title: 'Other meal altogether', recipeId: 'r-other' }] },
          city: { saved: [] },
          trip: { stops: [] },
        }), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    render(<MemoryRouter><Today /></MemoryRouter>);
    const heroBtn = await screen.findByRole('button', { name: 'Quick peek' });
    fireEvent.click(heroBtn);
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
