/**
 * Today: one date, across all three sections.
 *
 * The only screen here that no section could have built. All three already turn
 * on a date — dining plans a night out, kitchen plans a night in, city knows
 * what you said you wanted to go to — and none of them could see the others.
 *
 * It reads and does not write. Every action belongs to a section that already
 * does it properly, so each block links there rather than growing a second,
 * shallower version of the same form.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Today, { startMinutes } from './Today.jsx';
import { setViewer } from './viewer.js';

const EMPTY = { dining: { planned: null, block: null }, kitchen: { meals: [] }, city: { saved: [] }, trip: { stops: [] } };

let payloads;

function stub(byDate = {}) {
  payloads = byDate;
  globalThis.fetch = vi.fn(async (url) => {
    const date = String(url).split('?')[0].split('/').pop();
    const body = { date, ...EMPTY, ...(payloads[date] || {}) };
    return { ok: true, status: 200, json: async () => body };
  });
}

const show = () => render(<MemoryRouter><Today /></MemoryRouter>);
/** A finger across Today: 'left' is the next day, 'right' the one before. */
const swipe = (way) => {
  const page = document.querySelector('.today-page');
  const [from, to] = way === 'left' ? [300, 120] : [120, 300];
  fireEvent.pointerDown(page, { clientX: from, clientY: 200, pointerType: 'touch' });
  fireEvent.pointerUp(page, { clientX: to, clientY: 205, pointerType: 'touch' });
};
/**
 * Today, local, as YYYY-MM-DD — the same day the component asks the API for.
 *
 * This was `new Date(Date.now()).toISOString().slice(0, 10)`, which is UTC. The
 * component gets it right (`iso()` in today.jsx subtracts the zone offset), so
 * after 8pm in New York the fixtures were keyed to tomorrow, the component
 * fetched today, and nine tests failed — every night, for four hours, and
 * never during the working day. A test that is wrong about the thing it is
 * testing for a fifth of the clock is worse than no test: it teaches you to
 * re-run the suite until it goes green.
 *
 * Computed here rather than imported from today.jsx on purpose. Sharing the
 * function would make the two agree by construction and stop the date being
 * checked at all — the guard on the component's own arithmetic is the
 * "jump to a date" assertion below, which is why it does this same sum.
 */
const today = (now = new Date()) =>
  new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);

beforeEach(() => stub());

describe('a day with nothing in it', () => {
  it('says so, and offers the three places something could come from', async () => {
    show();
    expect(await screen.findByText(/nothing planned/i)).toBeTruthy();
    expect(screen.getByRole('link', { name: /see what is on/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /plan a meal/i })).toBeTruthy();
    expect(screen.getByRole('link', { name: /book a night out/i })).toBeTruthy();
  });
});

describe('today with nothing planned (Dec 29)', () => {
  const MODE = { id: 'evening', label: 'Evening', reason: '', modes: [], overridden: false };
  const NO_CARDS = { top: [], ahead: [], handled: [], total: 0, handled_count: 0, empty: 'Nothing needs you today.' };
  const SHUTDOWN = { happened: ['Nothing was planned here today'], planned: [], dinner: null, first: null, quiet: true, done: false };
  const tile = (line, quiet = false, more = {}) => ({ line, more: '', href: '/x', quiet, ...more });
  const TILES = {
    money: tile('$100 safe to spend'), trip: tile('No trip planned', true), dining: tile('Sat · Lilia'),
    kitchen: tile('Nothing planned', true), city: tile("Couldn't load", true, { error: true }), career: tile('Up to date', true),
  };
  const GOALS = [{ id: 'cooked', label: 'Cooked at home', count: 0, target: 3, period: 'this week', met: false },
    { id: 'dates', label: 'Date nights', count: 0, target: 2, period: 'this month', met: false }];
  const answer = ({ day = {}, brief = NO_CARDS, lead = null, shutdown = SHUTDOWN, goals = GOALS, home = { tiles: TILES } } = {}) => {
    globalThis.fetch = vi.fn(async (url) => {
      const path = String(url);
      let body = { date: today(), ...EMPTY, mode: MODE, today: { brief, lead, shutdown, end: null }, ...day };
      if (path.includes('/api/home')) body = home;
      else if (path.includes('/api/review')) body = { due: false, goals };
      return { ok: true, status: 200, json: async () => body };
    });
  };
  const before = (a, b) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);

  it('puts Money first, keeps only tiles with news or trouble, and says "nothing" once', async () => {
    answer();
    show();
    const money = await screen.findByText('$100 safe to spend');
    expect(money.closest('.today-rail')).toBeNull();
    expect(before(money, screen.getByText(/Nothing planned/))).toBe(true);
    expect([...document.querySelectorAll('.today-rail .glance-card')].map((t) => t.dataset.for)).toEqual(['dining', 'city']);
    for (const gone of ['Brief', 'Evening wrap-up', 'Goals']) expect(screen.queryByLabelText(gone)).toBeNull();
    expect(screen.queryByText('Your feedback')).toBeNull();
    expect(screen.getAllByText(/nothing/i)).toHaveLength(1);
  });

  it('still draws a brief with a card, a release, and goals with a count', async () => {
    answer({
      brief: { ...NO_CARDS, empty: '', total: 1, ahead: [{ id: 'n', section: 'dining', headline: 'Sat: Lilia' }] },
      lead: { kind: 'release', eyebrow: 'Release', title: 'Torrisi releases' },
      goals: [{ ...GOALS[0], count: 1 }, GOALS[1]],
    });
    show();
    const lead = await screen.findByText('Torrisi releases');
    expect(before(lead, await screen.findByText('$100 safe to spend'))).toBe(true);
    expect(screen.getByLabelText('Brief')).toHaveTextContent('Sat: Lilia');
    expect(await screen.findByLabelText('Goals')).toHaveTextContent('1 of 3');
  });

  it('is not quiet when a section could not be read', async () => {
    answer({ day: { errors: { kitchen: 'locked' } } });
    show();
    expect(await screen.findByText(/kitchen could not be read/)).toBeInTheDocument();
    expect((await screen.findByText('$100 safe to spend')).closest('.today-rail')).not.toBeNull();
    expect(screen.getByLabelText('Brief')).toBeInTheDocument();
  });

  it('a day with a plan keeps every tile beside it', async () => {
    answer({ day: { kitchen: { meals: [{ id: 'm1', title: 'Short Ribs', recipeId: 'r1' }] } } });
    show();
    await screen.findByText('Short Ribs');
    expect((await screen.findByText('$100 safe to spend')).closest('.today-rail')).not.toBeNull();
    expect(document.querySelectorAll('.today-rail .glance-card')).toHaveLength(6);
  });

  it('keeps its column with no other section in the news', async () => {
    answer({ home: { tiles: { ...TILES, dining: tile('No nights planned', true), city: tile('Nothing saved', true) } } });
    show();
    expect((await screen.findByText('$100 safe to spend')).closest('.today-grid')).not.toBeNull();
    expect(document.querySelector('.today-rail')).toBeNull();
  });

  it('a wrap-up already finished can still be undone', async () => {
    answer({ shutdown: { ...SHUTDOWN, done: true } });
    show();
    expect(await screen.findByLabelText('Evening wrap-up')).toHaveTextContent('Done for the day');
  });
});

describe('a day with things in it', () => {
  it('a travel day shows the trip headline, warnings, and stops chronologically on the timeline', async () => {
    stub({
      [today()]: {
        trip: { name: 'Mexico City', title: 'Coyoacán + Em’s counter', warnings: ['Early start tomorrow: balloon at 04:30.'],
          stops: [
            { id: 'w1', name: 'Lunch at Corazón de Maguey', time: '13:00', starts: 780, optional: false, booking: 'none-needed',
              place: 'Corazón de Maguey', area: 'Coyoacán' },
            { id: 'em', name: 'Em: kitchen counter', time: '21:30', starts: 1290, optional: false, booking: 'booked',
              place: 'Em', area: 'Condesa' },
          ] },
        kitchen: { meals: [{ id: 'm1', title: 'Leftovers', recipeId: null }] },
      },
    });
    show();
    const tripHead = (await screen.findByRole('heading', { name: 'Mexico City' })).closest('.today-trip-head');
    expect(tripHead).toHaveAttribute('data-for', 'trip');
    expect(within(tripHead).getByText('Coyoacán + Em’s counter')).toBeTruthy();
    expect(within(tripHead).getByText(/Early start tomorrow/)).toBeTruthy();
    expect(within(tripHead).getByRole('link', { name: 'Open Mexico City' })).toHaveAttribute('href', '/trip#plan');
    const emRow = screen.getByText('Em: kitchen counter').closest('li');
    expect(emRow).toHaveTextContent('Booked');
    expect(screen.getByText('Leftovers')).toBeTruthy();
    expect(screen.queryByText(/Nothing planned/)).toBeNull();
  });

  it('reads the trip in 12-hour time and marks a canceled stop (Oct 25: Handshake)', async () => {
    stub({
      [today()]: {
        trip: { name: 'Mexico City', title: '', warnings: [],
          stops: [
            { id: 'h', name: 'Handshake speakeasy', time: '22:30', starts: 1350, optional: true, booking: 'cancelled',
              place: 'Handshake', area: 'Juárez' },
          ] },
      },
    });
    show();
    const row = (await screen.findByText('Handshake speakeasy')).closest('li');
    expect(row).toHaveTextContent('10:30pm');
    expect(row).not.toHaveTextContent('22:30');
    expect(row).toHaveTextContent('Canceled');
    expect(row.className).toContain('is-optional');
  });

  it('shows all three sections at once', async () => {
    // The whole point: three facts that lived in three databases.
    stub({
      [today()]: {
        dining: { planned: { id: 1, name: 'Torrisi', status: 'confirmed', time: '7:30 PM' }, block: null },
        kitchen: { meals: [{ id: 'm1', title: 'Braised Short Ribs', recipeId: 'r1' }] },
        city: { saved: [{ title: 'Loft Show', venue: 'Elsewhere', time: '9:00 PM' }] },
      },
    });
    show();
    expect(await screen.findByText('Torrisi')).toBeTruthy();
    expect(screen.getByText('Braised Short Ribs')).toBeTruthy();
    expect(screen.getByText('Loft Show')).toBeTruthy();
  });

  it('confirms tonight\'s night by its id from the timeline (Wave 2 sent the whole night)', async () => {
    stub({ [today()]: { dining: { planned: { id: 9, name: 'Torrisi', status: 'planned', time: '7:30 PM' }, block: null } } });
    show();
    fireEvent.click(await screen.findByRole('button', { name: 'Confirm' }));
    await screen.findByText('Torrisi is confirmed');
    const patch = globalThis.fetch.mock.calls.find(([, init]) => init?.method === 'PATCH');
    expect(String(patch[0])).toMatch(/\/planned-nights\/9$/);
    expect(JSON.parse(patch[1].body)).toEqual({ status: 'confirmed' });
  });

  it('marks a planned idea as an idea', async () => {
    stub({ [today()]: { kitchen: { meals: [{ id: 'm1', title: 'Something with the chicken' }] } } });
    show();
    const row = (await screen.findByText('Something with the chicken')).closest('li');
    expect(within(row).getByText('Idea')).toBeTruthy();
  });

  it('links each timeline item back to the section that owns it', async () => {
    stub({ [today()]: { kitchen: { meals: [{ id: 'm1', title: 'Ribs', recipeId: 'r-7' }] } } });
    show();
    await screen.findByText('Ribs');
    expect(screen.getByRole('link', { name: 'Cook Ribs' }).getAttribute('href')).toBe('/kitchen?open=r-7');
  });

  it('shows a calendar block when there is no reservation', async () => {
    stub({ [today()]: { dining: { planned: null, block: { type: 'busy', label: 'In Springfield' } } } });
    show();
    expect(await screen.findByText('In Springfield')).toBeTruthy();
  });
});

describe('moving between days', () => {
  it('steps forward and back', async () => {
    show();
    await screen.findByText('Today');
    swipe('left');
    expect(await screen.findByText('Tomorrow')).toBeTruthy();
    swipe('right');
    expect(await screen.findByText('Today')).toBeTruthy();
  });

  it('a slower answer for a day already left is never drawn', async () => {
    // Two quick swipes: tomorrow's answer arriving after the next day's drew
    // tomorrow's dinner under the next day's heading (review, 2026-11-15).
    const plus = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return today(d); };
    let release;
    const slow = new Promise((resolve) => { release = resolve; });
    globalThis.fetch = vi.fn(async (url) => {
      const date = String(url).split('?')[0].split('/').pop();
      const meals = { [plus(1)]: [{ id: 'a', title: 'Tomorrow soup' }], [plus(2)]: [{ id: 'b', title: 'Later stew' }] }[date] || [];
      if (date === plus(1)) await slow;
      return { ok: true, status: 200, json: async () => ({ date, ...EMPTY, kitchen: { meals } }) };
    });
    show();
    await screen.findByText('Today');
    swipe('left');
    swipe('left');
    expect(await screen.findByText('Later stew')).toBeTruthy();
    await act(async () => { release(); await slow; });
    expect(screen.queryByText('Tomorrow soup')).toBeNull();
    expect(screen.getByText('Later stew')).toBeTruthy();
  });

  it('offers a way back once you have wandered off', async () => {
    const user = userEvent.setup();
    show();
    await screen.findByText('Today');
    expect(screen.queryByRole('button', { name: 'Today' })).toBeNull();
    swipe('left');
    await user.click(await screen.findByRole('button', { name: 'Today' }));
    expect(await screen.findByText('Today')).toBeTruthy();
  });
});

describe('past midnight with the screen still open (review, 2026-11-20)', () => {
  // The date was fixed when the screen mounted: left open overnight, "Today"
  // kept asking for yesterday and filed Done against it.
  const asked = () => globalThis.fetch.mock.calls.map(([url]) => String(url).split('?')[0].split('/').pop());

  it('moves on to the new day under the same heading', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.setSystemTime(new Date(2026, 10, 20, 23, 59, 30));
      show();
      await screen.findByText('Today');
      expect(asked()).toContain('2026-11-20');
      await act(async () => { await vi.advanceTimersByTimeAsync(60 * 1000); });
      expect(asked().at(-1)).toBe('2026-11-21');
      expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Today');
      expect(screen.getByLabelText(/jump to a date/i).value).toBe('2026-11-21');
    } finally {
      vi.useRealTimers();
    }
  });

  it('keeps a day picked by hand, and calls it Today once it is', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.setSystemTime(new Date(2026, 10, 20, 23, 59, 30));
      show();
      await screen.findByText('Today');
      swipe('left');
      expect(await screen.findByText('Tomorrow')).toBeTruthy();
      await act(async () => { await vi.advanceTimersByTimeAsync(60 * 1000); });
      expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Today');
      expect(screen.getByLabelText(/jump to a date/i).value).toBe('2026-11-21');
      // And from there a swipe is tomorrow again, not two days on.
      swipe('left');
      expect(await screen.findByText('Tomorrow')).toBeTruthy();
      expect(screen.getByLabelText(/jump to a date/i).value).toBe('2026-11-22');
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('when a section cannot be read', () => {
  it('names the section rather than hiding the failure', async () => {
    // A broken recipe box must not be able to make a night look free.
    globalThis.fetch = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({
        date: today(), ...EMPTY, kitchen: null,
        errors: { kitchen: 'RuntimeError: the recipe box fell over' },
      }),
    }));
    show();
    expect(await screen.findByText(/kitchen could not be read/i)).toBeTruthy();
  });

  it('still shows the sections that answered', async () => {
    globalThis.fetch = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({
        date: today(), ...EMPTY, kitchen: null,
        dining: { planned: { id: 1, name: 'Torrisi', status: 'planned' }, block: null },
        errors: { kitchen: 'RuntimeError: boom' },
      }),
    }));
    show();
    expect(await screen.findByText('Torrisi')).toBeTruthy();
  });

  it('reports a server that will not answer at all', async () => {
    globalThis.fetch = vi.fn(async () => { throw new TypeError('Failed to fetch'); });
    show();
    expect(await screen.findByText(/No connection/)).toBeTruthy();
  });
});

describe('reading the reservation and the show together', () => {
  /**
   * The one thing this screen can say that neither section could. Dining knows
   * there is a table at 7:30; city knows a show was saved. Only something
   * looking at both can say they do not fit — or, more often, that they do,
   * which is the more useful message and the one nothing was giving you.
   */
  const night = (time) => ({ id: 1, name: 'Torrisi', status: 'confirmed', time });
  const show = (title, time) => ({ title, venue: 'Elsewhere', time });

  it('says a late show works after dinner', async () => {
    stub({ [today()]: {
      dining: { planned: night('7:30 PM'), block: null },
      city: { saved: [show('Loft Show', '10:00 PM')] },
    } });
    render(<MemoryRouter><Today /></MemoryRouter>);
    const note = await screen.findByText(/after dinner at Torrisi/i);
    expect(note.className).toContain('fits');
  });

  it('warns when a show starts during dinner', async () => {
    stub({ [today()]: {
      dining: { planned: night('7:30 PM'), block: null },
      city: { saved: [show('Loft Show', '8:00 PM')] },
    } });
    render(<MemoryRouter><Today /></MemoryRouter>);
    const note = await screen.findByText(/during dinner at Torrisi/i);
    expect(note.className).toContain('clash');
  });

  it('stays silent when the night was canceled', async () => {
    stub({ [today()]: {
      dining: { planned: { ...night('7:30 PM'), status: 'cancelled' }, block: null },
      city: { saved: [show('Loft Show', '8:00 PM')] },
    } });
    render(<MemoryRouter><Today /></MemoryRouter>);
    await screen.findByText('Torrisi');
    expect(screen.queryByText(/dinner at Torrisi/i)).toBeNull();
  });

  it('stays silent when the reservation has no time', async () => {
    // A reservation with no time and an event with no time is two facts, not a
    // conflict. Guessing at either produces exactly the false alarm that makes
    // the whole line ignorable.
    stub({ [today()]: {
      dining: { planned: night(null), block: null },
      city: { saved: [show('Loft Show', '8:00 PM')] },
    } });
    render(<MemoryRouter><Today /></MemoryRouter>);
    await screen.findByText('Torrisi');
    expect(screen.queryByText(/dinner at Torrisi/i)).toBeNull();
  });

  it('stays silent when the event has no time', async () => {
    stub({ [today()]: {
      dining: { planned: night('7:30 PM'), block: null },
      city: { saved: [show('Loft Show', '')] },
    } });
    render(<MemoryRouter><Today /></MemoryRouter>);
    await screen.findByText('Torrisi');
    expect(screen.queryByText(/dinner at Torrisi/i)).toBeNull();
  });

  it('says nothing when there is no reservation at all', async () => {
    stub({ [today()]: { city: { saved: [show('Loft Show', '8:00 PM')] } } });
    render(<MemoryRouter><Today /></MemoryRouter>);
    await screen.findByText('Loft Show');
    expect(screen.queryByText(/dinner/i)).toBeNull();
  });
});

describe('reading a clock', () => {
  it('reads both the clocks the sources actually use', () => {
    // Dining writes "7:30 PM"; city's sources write both that and "20:00",
    // because NYC Parks publishes a 24-hour clock straight out of its feed.
    expect(startMinutes('7:30 PM')).toBe(19 * 60 + 30);
    expect(startMinutes('7 PM')).toBe(19 * 60);
    expect(startMinutes('20:00')).toBe(20 * 60);
    expect(startMinutes('12:00 AM')).toBe(0);
    expect(startMinutes('12:00 PM')).toBe(12 * 60);
  });

  it('is null rather than zero for anything it cannot read', () => {
    // Zero would be midnight, and midnight is a time — so an unreadable value
    // would silently become "starts at 00:00" and clash with nothing.
    for (const bad of ['', null, undefined, 'all day', 'tonight', '25:99']) {
      expect(startMinutes(bad)).toBeNull();
    }
  });
});

describe('jumping to a date', () => {
  /**
   * Stepping is right for "what about tomorrow" and wrong for "what about the
   * 24th", which was eleven clicks away.
   */
  it('goes to the date you pick', async () => {
    // `fireEvent.change` rather than typing: `<input type="date">` in jsdom
    // does not accept keystrokes the way the real control does, and a test
    // that types into it is testing jsdom.
    const target = new Date();
    target.setDate(target.getDate() + 11);
    const iso = today(target);

    stub({ [iso]: { kitchen: { meals: [{ id: 'm', title: 'Eleven days out' }] } } });
    show();
    await screen.findByText('Today');

    fireEvent.change(screen.getByLabelText(/jump to a date/i), { target: { value: iso } });
    expect(await screen.findByText('Eleven days out')).toBeTruthy();
  });

  it('shows the current day in the input, so it is never blank', async () => {
    show();
    await screen.findByText('Today');
    expect(screen.getByLabelText(/jump to a date/i).value).toBe(today());
  });

  it('ignores a cleared input rather than jumping to 1970', async () => {
    // `<input type="date">` reports an empty string mid-edit, and Number('')
    // is 0 — which would land on the epoch.
    show();
    await screen.findByText('Today');
    fireEvent.change(screen.getByLabelText(/jump to a date/i), { target: { value: '' } });
    expect(await screen.findByText('Today')).toBeTruthy();
  });
});

describe('the weekly check-in and goals', () => {
  it('is not asked for by the partner, who is refused it', async () => {
    setViewer({ person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'dining', 'kitchen', 'city', 'trip', 'money'] });
    try {
      show();
      await screen.findByText(/nothing planned/i);
      expect(globalThis.fetch.mock.calls.some(([url]) => String(url).startsWith('/api/review'))).toBe(false);
    } finally {
      setViewer({ person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'dining', 'kitchen', 'city', 'trip', 'money', 'career'] });
    }
  });

  it('on a Sunday it leads with the check-in, and shows the goals', async () => {
    const day = globalThis.fetch;
    stub();
    const days = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, init) => (String(url).startsWith('/api/review')
      ? { ok: true, status: 200, json: async () => ({
        due: true, week: { label: 'Nov 2–8' },
        goals: [{ id: 'cooked', label: 'Cooked at home', period: 'this week', count: 2, target: 3, met: false }],
      }) }
      : days(url, init)));
    show();
    expect(await screen.findByRole('link', { name: /Weekly check-in · Nov 2–8/ })).toHaveAttribute('href', '/review');
    expect(screen.getByRole('list', { name: 'Goals' })).toHaveTextContent('2 of 3 this week');
    globalThis.fetch = day;
  });
});

describe('the ways to change the day (Jan 1 2027: the week strip, a swipe and Go to a day)', () => {
  it('has no arrows beside the heading', async () => {
    show();
    await screen.findByRole('heading', { level: 1, name: 'Today' });
    expect(screen.queryByRole('button', { name: /(next|previous) day/i })).toBeNull();
    expect(screen.getByLabelText(/jump to a date/i)).toBeInTheDocument();
  });

  it('by keyboard alone: along the week, over its end into the next, and back to today', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.setSystemTime(new Date(2026, 10, 21, 10, 0));                 // a Saturday
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      show();
      (await screen.findByRole('button', { name: /^Sat 21, Nov, today/ })).focus();
      await user.keyboard('{ArrowRight}{Enter}');
      expect(await screen.findByRole('heading', { level: 1, name: 'Tomorrow' })).toBeInTheDocument();
      await user.keyboard('{ArrowRight}');
      expect(document.activeElement).toHaveAccessibleName(/^Mon 23, Nov/);
      await user.keyboard('{Enter}');
      expect(await screen.findByRole('heading', { level: 1, name: /Monday/ })).toBeInTheDocument();
      await user.keyboard('{ArrowLeft}');
      expect(document.activeElement).toHaveAccessibleName(/^Sun 22, Nov/);
      screen.getByRole('button', { name: 'Today' }).focus();
      await user.keyboard('{Enter}');
      expect(await screen.findByRole('heading', { level: 1, name: 'Today' })).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('the day in one sentence', () => {
  const BRIEF = { sentence: 'Dinner 8pm at Lilia · nothing else planned here.', parts: ['Dinner 8pm at Lilia'] };
  const withBrief = (brief) => {
    const days = globalThis.fetch;
    globalThis.fetch = vi.fn(async (url, init) => {
      const answer = await days(url, init);
      if (!String(url).includes('brief=true')) return answer;
      const body = { ...(await answer.json()), brief };
      return { ok: true, status: 200, json: async () => body };
    });
  };

  it('leads Today with the brief’s sentence, on today only', async () => {
    stub();
    withBrief(BRIEF);
    show();
    expect(await screen.findByText(BRIEF.sentence)).toBeInTheDocument();
    swipe('left');
    expect(screen.queryByText(BRIEF.sentence)).toBeNull();
  });

  it('comes in the day’s own answer, so it cannot arrive late and push the day down', async () => {
    stub();
    withBrief(BRIEF);
    show();
    await screen.findByText(BRIEF.sentence);
    const asked = globalThis.fetch.mock.calls.map(([url]) => String(url));
    expect(asked.some((url) => url.startsWith('/api/brief'))).toBe(false);
    expect(asked.filter((url) => url.startsWith(`/api/day/${today()}`))).toEqual([`/api/day/${today()}?brief=true`]);
  });

  it('is left out on a day with nothing in it, where the empty state says so', async () => {
    stub();
    withBrief({ sentence: 'Nothing planned here today.', parts: [] });
    show();
    expect(await screen.findByText(/Nothing planned/)).toBeInTheDocument();
    expect(screen.queryByText('Nothing planned here today.')).toBeNull();
  });
});

describe('arranged (2026-11-01)', () => {
  const BUSY = {
    dining: { planned: { id: 1, name: 'Torrisi', status: 'confirmed', time: '7:30 PM' }, block: null },
    kitchen: { meals: [{ id: 'm1', title: 'Braised Short Ribs', recipeId: 'r1' }] },
    city: { saved: [{ title: 'Loft Show', venue: 'Elsewhere', time: '9:00 PM' }] },
  };

  it('leaves out hidden sections from the chronological timeline', async () => {
    const { resetArrangements } = await import('./arrange.js');
    localStorage.setItem('superapp.arrange.v1', JSON.stringify({ today: { order: ['city', 'kitchen', 'dining'], hidden: ['kitchen'] } }));
    resetArrangementsKeeping(resetArrangements);
    stub({ [today()]: BUSY });
    show();
    await screen.findByText('Loft Show');
    const rows = [...document.querySelectorAll('.today-timeline .today-tl-row')].map((b) => b.dataset.for);
    expect(rows).toEqual(['dining', 'city']);
    expect(screen.queryByText('Braised Short Ribs')).toBeNull();
    expect(screen.getByRole('button', { name: 'Arrange · 1 hidden' })).toBeTruthy();
    resetArrangements();
  });
});

// The store caches what it read; make it read storage again as a fresh start would.
function resetArrangementsKeeping(reset) {
  const kept = localStorage.getItem('superapp.arrange.v1');
  reset();
  if (kept !== null) localStorage.setItem('superapp.arrange.v1', kept);
}


describe('coming back to it', () => {
  it('asks for the day again, not only the hero', async () => {
    stub();
    show();
    await screen.findByText(/Nothing planned/);
    stub({ [today()]: { city: { saved: [{ title: 'Loft Show', venue: 'Elsewhere', time: '9:00 PM' }] } } });
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    expect(await screen.findByText('Loft Show')).toBeInTheDocument();
  });

  it('tells the server which day the phone is on', async () => {
    stub();
    show();
    await screen.findByText(/Nothing planned/);
    const [, init] = globalThis.fetch.mock.calls.find(([url]) => String(url) === '/api/home');
    expect(init.headers['X-Local-Day']).toBe(today());
  });

  it('never shows one day’s plans under another day’s heading', async () => {
    stub({ [today()]: { city: { saved: [{ title: 'Loft Show', venue: 'Elsewhere', time: '9:00 PM' }] } } });
    show();
    await screen.findByText('Loft Show');
    const days = globalThis.fetch;
    globalThis.fetch = vi.fn((url, init) => (String(url).startsWith('/api/day/') ? new Promise(() => {}) : days(url, init)));
    swipe('left');
    expect(screen.getByRole('heading', { level: 1, name: 'Tomorrow' })).toBeInTheDocument();
    expect(screen.queryByText('Loft Show')).toBeNull();
    expect(screen.queryByText(/Nothing planned/)).toBeNull();      // not known yet is not "nothing"
  });
});

describe('the top card by the clock (Jan 1 2027)', () => {
  const HERO = { kind: 'city', label: 'Today', title: 'Noon Show', time: '12:00pm', detail: 'Elsewhere', href: '/city', section: 'city',
    then: 'Torrisi · 7:30pm', then_title: 'Torrisi' };
  const BRIEF = { parts: ['Dinner 7:30pm at Torrisi', 'Noon Show 12:00pm', '1 thing needs you'], titles: ['Torrisi', 'Noon Show', ''],
    ending: 'nothing else planned here', sentence: 'the whole sentence' };
  const answer = (hero, brief = BRIEF) => {
    globalThis.fetch = vi.fn(async (url) => ({ ok: true, status: 200, json: async () => (String(url).includes('/api/home')
      ? { hero, tiles: {} }
      : { date: today(), ...EMPTY, brief, dining: { planned: { id: 1, name: 'Torrisi', status: 'confirmed', time: '7:30 PM' }, block: null },
        city: { saved: [{ title: 'Noon Show', venue: 'Elsewhere', time: '12:00 PM' }] } }) }));
  };
  const sentence = () => document.querySelector('.today-sentence')?.textContent;

  it('the sentence leaves out what the card names, its own plan and the one after', async () => {
    answer(HERO);
    show();
    expect(await screen.findByText('1 thing needs you · nothing else planned here.')).toBeInTheDocument();
    expect(screen.getByText('Then · Torrisi · 7:30pm')).toBeInTheDocument();
  });

  it('with nothing left to add it only closes the day', async () => {
    answer(HERO, { ...BRIEF, parts: BRIEF.parts.slice(0, 2), titles: BRIEF.titles.slice(0, 2) });
    show();
    expect(await screen.findByText('Nothing else planned here.')).toBeInTheDocument();
  });

  it('is whole with no card, with one it does not name, and from a copy saved before this', async () => {
    for (const [hero, brief] of [[{ kind: 'none', quiet: true, title: 'Nothing planned' }, BRIEF], [{ ...HERO, title: 'Other', then_title: '' }, BRIEF],
      [HERO, { parts: BRIEF.parts, sentence: BRIEF.sentence }]]) {
      answer(hero, brief);
      const { unmount } = show();
      await screen.findByText('the whole sentence');
      expect(sentence()).toBe('the whole sentence');
      unmount();
    }
  });

  it('left open, it asks again when the next plan takes over, and once', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      vi.setSystemTime(new Date(2026, 10, 20, 11, 59, 0));
      answer({ ...HERO, changes_at: new Date(2026, 10, 20, 12, 0).toISOString() });
      show();
      await screen.findByText('Then · Torrisi · 7:30pm');
      const homes = () => globalThis.fetch.mock.calls.filter(([url]) => String(url).startsWith('/api/home')).length;
      expect(homes()).toBe(1);
      await act(async () => { await vi.advanceTimersByTimeAsync(3 * 60 * 1000); });
      expect(homes()).toBe(2);
    } finally {
      vi.useRealTimers();
    }
  });
});
