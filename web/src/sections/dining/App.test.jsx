/**
 * Date Night, end to end in jsdom.
 *
 * The section had no App-level test, so nothing rendered its tree: the
 * calendar, the sync banner, the alarms panel, the drop-check panel, the
 * planned nights list. Each component was reachable only by reading it.
 *
 * This is deliberately a smoke test rather than a second suite of unit tests.
 * What it pins is that the whole thing mounts, asks for what it needs, and
 * survives each of the shapes the server actually returns — including the
 * empty and unauthorized ones, which are what a fresh install looks like and
 * are therefore the states most likely to be hit and least likely to have been
 * clicked through.
 *
 * The response shapes below were read off the running server rather than
 * invented, so a change in the API breaks this rather than passing against a
 * fiction.
 */

import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi, onTestFinished } from 'vitest';
import { installOpener } from '../../shared/opener.js';

import DiningApp from './App.jsx';
import { plannedHere } from './components/NightDetail.jsx';
import api from './api.js';
import { drafts } from './drafts.js';

vi.mock('./api.js', () => ({
  url: (path) => path,
  default: {
    firstScreen: vi.fn(), months: vi.fn(), plans: vi.fn(), plansNow: vi.fn(), syncStatus: vi.fn(), alarms: vi.fn(),
    dropChecksPending: vi.fn(), night: vi.fn(), scanQueue: vi.fn(),
    recordDropCheck: vi.fn(), acceptDropCheck: vi.fn(), syncAlarms: vi.fn(),
    deleteAlarm: vi.fn(), sync: vi.fn(), primeSpeedPreview: vi.fn(),
    primeSpeedApply: vi.fn(), logScan: vi.fn(), saveBlock: vi.fn(),
    deleteBlock: vi.fn(), plan: vi.fn(), unplanDate: vi.fn(), deletePlan: vi.fn(),
    liveCheck: vi.fn(), confirmPlan: vi.fn(), updatePlan: vi.fn(), createHold: vi.fn(), removeHold: vi.fn(),
    updateRestaurant: vi.fn(), restaurants: vi.fn(), restaurantNights: vi.fn(), previewWindow: vi.fn(), measureAllProgress: vi.fn(), settings: vi.fn(),
    availableCalendars: vi.fn(), launchpadUpcoming: vi.fn(),
  },
}));

const day = (n, over = {}) => ({
  date: `2026-09-${String(n).padStart(2, '0')}`,
  day: n, is_past: false, is_today: false,
  block_type: null, block_label: null, planned_name: null,
  winnable: 0, selectable: true, ...over,
});

/** One month, in the shape /api/calendar/months actually returns. */
const MONTH = {
  year: 2026, month: 9, month_name: 'September', lead_blanks: 2,
  days: [
    day(1, { is_past: true, selectable: false }),
    day(10, { planned_name: 'Gallery opening' }),
    day(11, { winnable: 2 }),
    day(12, { winnable: 2 }),
    day(16, { block_type: 'travel', block_label: 'Riverton', selectable: false }),
  ],
};

const SYNC_UNAUTHORIZED = {
  authorized: false,
  message: 'No Google token yet. Run scripts/authorize.py on a machine with a browser.',
  jobs: [], last_run: null, last_synced_row_at: null, next_sync: null,
  scheduler_running: true, sync_scheduled: false,
};

const ALARMS_EMPTY = {
  enabled: true, authorized: false, horizon_days: 21, reminder_minutes: 10,
  starred_count: 0, message: 'Star a restaurant to get an alarm when its books open.',
  alarms: [], pending: [],
};

beforeEach(() => {
  // Call history accumulates across tests otherwise, and "called once" then
  // counts the previous test's call too. Setting a return value does not
  // clear it.
  vi.clearAllMocks();
  // Two screens, no router: the hash is global state and one test navigates.
  window.location.hash = '';

  api.months.mockResolvedValue([MONTH]);
  api.plans.mockResolvedValue([]);
  api.syncStatus.mockResolvedValue(SYNC_UNAUTHORIZED);
  api.alarms.mockResolvedValue(ALARMS_EMPTY);
  api.dropChecksPending.mockResolvedValue([]);
  // Arriving asks for all five at once; the answer is whatever each part's
  // own mock says, so a test that changes one part changes the first screen.
  api.firstScreen.mockImplementation(async () => ({
    months: await api.months(), plans: await api.plans(), status: await api.syncStatus(),
    alarms: await api.alarms(), drop_checks: await api.dropChecksPending(),
  }));
  api.scanQueue.mockResolvedValue([]);
  api.night.mockResolvedValue({
    date: '2026-09-10', date_label: 'Thu Sep 10', days_out: 9,
    block: null, plan: null, scans: [], alarm: [], open_now: [], out: [], clashes: [],
  });
});

// The frame's heading is drawn before the first screen's answer, so it is not enough: the tests then
// read the month at once, and on a busy machine (the late-effects run, Nov 20) the answer had not
// been drawn yet. Ready is when the loading placeholder has gone.
const ready = async () => {
  await screen.findByRole('heading', { name: 'Date Night' });
  await waitFor(() => expect(document.querySelector('.dn-loading')).toBeNull());
};

describe('arriving at the tracker', () => {
  it('mounts and renders the month', async () => {
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    // The heading is `{month_name} <span>{year}</span>`, so its text is split
    // across elements and only its accessible name reads as one string.
    expect(screen.getByRole('heading', { name: /September 2026/ })).toBeTruthy();
  });

  it('asks for everything it needs, once, in one request', async () => {
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    await waitFor(() => expect(api.months).toHaveBeenCalled());
    // One request: index.html can start it before this code runs.
    expect(api.firstScreen).toHaveBeenCalledTimes(1);
    // Once each. Every loader is a useCallback with empty deps, so the mount
    // effect must not re-run — a second pass would double the requests on
    // every visit.
    const counts = Object.fromEntries(
      [['months', api.months], ['plans', api.plans], ['syncStatus', api.syncStatus],
       ['alarms', api.alarms], ['dropChecksPending', api.dropChecksPending]]
        .map(([n, f]) => [n, f.mock.calls.length]),
    );
    expect(counts).toEqual({
      months: 1, plans: 1, syncStatus: 1, alarms: 1, dropChecksPending: 1,
    });
  });

  it('shows the winnable count on a night that has one', async () => {
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    // The month is in the document twice — the grid for a laptop and the
    // list for a phone — so the grid is asked.
    // Waited for: the month arrives in its own request after the screen is
    // ready, and on a busy machine the grid was read before it (a 20 ms
    // failure in the full suite, Nov 1).
    await waitFor(() => {
      const grid = within(document.querySelector('.dn-grid'));
      const eleventh = grid.getByText('11').closest('button');
      expect(within(eleventh).getByText('2')).toBeTruthy();
    });
  });

  it('marks a night that is spoken for, and names it to a screen reader', async () => {
    // A planned night renders a ✓ rather than the name — the name is in the
    // cell's aria-label, which is the only place it is readable.
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    expect(screen.getByLabelText(/^10, September, booked: Gallery opening/)).toBeTruthy();
    // A travel block shows its label on the face of the cell, and in the list.
    expect(within(document.querySelector('.dn-grid')).getByText('Riverton')).toBeTruthy();
    expect(within(document.querySelector('.dn-agenda')).getByText('Riverton')).toBeTruthy();
  });
});

describe('the states a fresh install is actually in', () => {
  it('says Google is not connected rather than failing quietly', async () => {
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    expect(await screen.findByText("Google Calendar isn't connected")).toBeTruthy();
    // The server's developer text stays off the main screen…
    expect(screen.queryByText(/No Google token yet/)).toBeNull();
  });

  it('keeps the setup steps in a sheet behind "How to connect"', async () => {
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    await userEvent.click(await screen.findByRole('button', { name: 'How to connect' }));
    // …and the sheet has the steps, and what the server said, quietly.
    expect(await screen.findByRole('dialog')).toBeTruthy();
    expect(screen.getByText('scripts/authorize.py')).toBeTruthy();
    expect(screen.getByText(/What the server reported: No Google token yet/)).toBeTruthy();
  });

  it('hands focus back to "How to connect" when the steps close', async () => {
    // DESIGN.md §6: focus goes back where it came from when a sheet closes.
    onTestFinished(installOpener());          // as main.jsx does at app start
    const user = userEvent.setup();
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    const how = await screen.findByRole('button', { name: 'How to connect' });
    await user.click(how);
    await screen.findByRole('dialog');
    await user.click(screen.getByRole('button', { name: 'Close the steps' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(how).toHaveFocus());
  });

  it('survives a month with no days at all', async () => {
    api.months.mockResolvedValue([{ ...MONTH, days: [] }]);
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    expect(screen.getByRole('heading', { name: /September 2026/ })).toBeTruthy();
  });

  it('survives no months at all', async () => {
    api.months.mockResolvedValue([]);
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
  });

  it('reports an unreachable API instead of rendering nothing', async () => {
    api.months.mockRejectedValue(new Error('Failed to fetch'));
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    expect(await screen.findByRole('heading', { name: /Can't reach the API/ })).toBeTruthy();
    // The detail is the half that says *why*, and a phone rule once hid it.
    expect(screen.getByText(/Failed to fetch/)).toBeTruthy();
  });
});

describe('the drop-check panel', () => {
  it('stays out of the way when nothing has fired', async () => {
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    expect(screen.queryByText(/Did it drop\?/)).toBeNull();
  });

  it('asks about an alarm whose moment has passed', async () => {
    api.dropChecksPending.mockResolvedValue([{
      restaurant_id: 7, name: 'Blue Hill at Stone Barns',
      expected_at: '2026-09-15T13:00:00', expected_time: '13:00',
      flag_note: "Tock's FAQ and its infobox disagree (9 AM vs 1 PM).",
    }]);
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    const heading = await screen.findByText(/Did it drop\?/);
    // Scoped to the panel: "Next up" now names the same restaurant at the top
    // of the page, which is the point of it, and an unscoped query finds both.
    const panel = heading.closest('.dn-panel');
    expect(within(panel).getByText('Blue Hill at Stone Barns')).toBeTruthy();
  });

  it('records what you saw and asks the server again', async () => {
    api.dropChecksPending.mockResolvedValue([{
      restaurant_id: 7, name: 'Blue Hill at Stone Barns',
      expected_at: '2026-09-15T13:00:00', expected_time: '13:00', flag_note: null,
    }]);
    api.recordDropCheck.mockResolvedValue({
      restaurant_id: 7, observations: 1, configured: '13:00', observed: '13:00',
      agrees: true, settled: false, conflicting: [], proposes_change: false,
      clears_flag: false,
    });
    const user = userEvent.setup();
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await screen.findByText(/Did it drop\?/);

    await user.click(screen.getByRole('button', { name: 'On time' }));
    expect(api.recordDropCheck).toHaveBeenCalledWith({
      restaurant_id: 7, expected_at: '2026-09-15T13:00:00',
      outcome: 'on_time', dropped_at: '13:00',
    });
    await waitFor(() => expect(api.dropChecksPending).toHaveBeenCalledTimes(2));
  });
});

describe('what the drop checks settled (2026-12-24)', () => {
  const settled = {
    restaurant_id: 7, name: 'Blue Hill at Stone Barns', observations: 2, configured: '13:00', observed: '09:00',
    agrees: false, settled: true, conflicting: [], proposes_change: true, clears_flag: false,
  };

  it('is still offered after a reload, with no question waiting', async () => {
    api.firstScreen.mockImplementation(async () => ({
      months: [MONTH], plans: [], status: SYNC_UNAUTHORIZED, alarms: ALARMS_EMPTY, drop_checks: [], drop_proposals: [settled],
    }));
    api.acceptDropCheck.mockResolvedValue({});
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    const use = await screen.findByRole('button', { name: 'Use 09:00' });
    expect(within(use.closest('.dn-panel')).getByText('Blue Hill at Stone Barns')).toBeTruthy();
    await userEvent.click(use);
    expect(api.acceptDropCheck).toHaveBeenCalledWith(7);
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Use 09:00' })).toBeNull());
  });

  it('an answer that could not be saved says so', async () => {
    api.dropChecksPending.mockResolvedValue([{
      restaurant_id: 7, name: 'Blue Hill at Stone Barns', expected_at: '2026-09-15T13:00:00', expected_time: '13:00', flag_note: null,
    }]);
    api.recordDropCheck.mockRejectedValue(new Error('The answer was not saved.'));
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await userEvent.click(await screen.findByRole('button', { name: 'On time' }));
    expect(await screen.findByText(/The answer was not saved/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'On time' })).toBeEnabled();
  });
});

describe('navigating away and back', () => {
  it('reaches Discoveries and the tracker again', async () => {
    api.discoveries = vi.fn().mockResolvedValue([]);
    api.discoveryStatus = vi.fn().mockResolvedValue({
      enabled: true, scheduled_hour: 6, last_run_message: null, last_run_at: null,
    });
    const user = userEvent.setup();
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();

    // Inside Restaurants since 2027-01-01: its switch, which keeps the keyboard.
    api.restaurants.mockResolvedValue([]);
    await user.click(screen.getByRole('link', { name: 'Restaurants' }));
    await user.click(await screen.findByRole('button', { name: 'Discoveries' }));
    expect(await screen.findByRole('heading', { name: 'Discoveries' })).toBeTruthy();
    expect(window.location.hash).toBe('#discoveries');
    expect(screen.getByRole('link', { name: 'Restaurants' }).getAttribute('aria-current')).toBe('page');
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Discoveries' }));
    await user.click(screen.getByRole('button', { name: 'Your list' }));
    expect(await screen.findByRole('heading', { name: 'Restaurants' })).toBeTruthy();
    await user.click(screen.getByRole('link', { name: 'Tracker' }));
    expect(await screen.findByRole('heading', { name: 'Date Night' })).toBeTruthy();
  });
});

describe('recovering from an unreachable API', () => {
  /**
   * The section used to stay on its error screen until a full page reload. The
   * usual cause is the tunnel blinking, which fixes itself in seconds — and
   * telling someone to reload the page to recover from a three-second outage is
   * the app failing twice.
   */
  it('says what went wrong and offers a way back', async () => {
    api.months.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    expect(await screen.findByText(/can't reach the api/i)).toBeTruthy();
    expect(screen.getByRole('button', { name: /try again/i })).toBeTruthy();
  });

  it('reloads and clears the error when the server comes back', async () => {
    const user = userEvent.setup();
    api.months.mockRejectedValueOnce(new TypeError('Failed to fetch'));
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await screen.findByText(/can't reach the api/i);

    await user.click(screen.getByRole('button', { name: /try again/i }));

    await waitFor(() =>
      expect(screen.queryByText(/can't reach the api/i)).toBeNull());
  });

  it('stays on the error screen if it is still down', async () => {
    const user = userEvent.setup();
    api.months.mockRejectedValue(new TypeError('Failed to fetch'));
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await screen.findByText(/can't reach the api/i);

    await user.click(screen.getByRole('button', { name: /try again/i }));
    expect(await screen.findByText(/can't reach the api/i)).toBeTruthy();
    api.months.mockReset();
  });
});

describe('the four screens as tabs', () => {
  it('switches screens directly, without waiting on hashchange', async () => {
    api.restaurants.mockResolvedValue([]);
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    const tabs = screen.getByRole('navigation', { name: 'Date Night' });
    expect(within(tabs).getByRole('link', { name: 'Tracker' }).getAttribute('aria-current')).toBe('page');

    // jsdom fires no hashchange for pushState, so this only passes if the tab
    // switches the screen itself.
    const hashchange = vi.fn();
    window.addEventListener('hashchange', hashchange);
    await userEvent.click(within(tabs).getByRole('link', { name: 'Restaurants' }));
    expect(await screen.findByRole('heading', { name: 'Restaurants' })).toBeTruthy();
    expect(window.location.hash).toBe('#admin');

    await userEvent.click(screen.getByRole('button', { name: /Back to the tracker/ }));
    await ready();
    expect(window.location.hash).toBe('');
    expect(hashchange).not.toHaveBeenCalled();
    window.removeEventListener('hashchange', hashchange);
    // Leaving Restaurants refreshes what the night view reads.
    expect(api.months.mock.calls.length).toBeGreaterThan(1);
  });
});

describe('on a wide screen', () => {
  it('is a board of panels that can be arranged', async () => {
    const original = window.matchMedia;
    window.matchMedia = (query) => ({ matches: query === '(width >= 1200px)', addEventListener() {}, removeEventListener() {} });
    try {
      render(<MemoryRouter><DiningApp /></MemoryRouter>);
      await ready();
      const board = document.querySelector('.board');
      expect(board).toBeTruthy();
      expect(document.querySelector('.dn-plan')).toBeNull();
      expect(document.querySelector('[data-panel="calendar"]').style.gridColumn).toBe('span 6');
      expect(document.querySelector('[data-panel="night"]').classList.contains('is-sticky')).toBe(true);
      await waitFor(() => expect(api.night).toHaveBeenCalledWith('2026-09-10'));
      await userEvent.click(screen.getByRole('button', { name: 'Arrange' }));
      expect(screen.getByRole('radio', { name: 'Calendar: the full width' })).toBeTruthy();
    } finally {
      window.matchMedia = original;
      try { localStorage.removeItem('super-app:board:dining'); } catch { /* none */ }
    }
  });
});

describe('the night a wide screen opens on (review, 2026-11-23)', () => {
  it('stays on that night when the months reload with a different first choice', async () => {
    const original = window.matchMedia;
    window.matchMedia = (query) => ({ matches: query === '(width >= 1200px)', addEventListener() {}, removeEventListener() {} });
    api.restaurants.mockResolvedValue([]);
    try {
      render(<MemoryRouter><DiningApp /></MemoryRouter>);
      await ready();
      await waitFor(() => expect(api.night).toHaveBeenCalledWith('2026-09-10'));
      // The plan on the 10th is cancelled and another night is planned: by the old
      // rule the first planned night, the 5th, would take the panel over.
      api.months.mockResolvedValue([{ ...MONTH, days: [
        day(5, { planned_name: 'Somewhere new' }), day(10), day(11, { winnable: 2 }),
      ] }]);
      const tabs = screen.getByRole('navigation', { name: 'Date Night' });
      await userEvent.click(within(tabs).getByRole('link', { name: 'Restaurants' }));
      await screen.findByRole('heading', { name: 'Restaurants' });
      await userEvent.click(within(tabs).getByRole('link', { name: 'Tracker' }));
      await ready();
      await waitFor(() => expect(api.months.mock.calls.length).toBeGreaterThan(1));
      expect(api.night).not.toHaveBeenCalledWith('2026-09-05');
      expect(api.night.mock.calls.at(-1)[0]).toBe('2026-09-10');
    } finally {
      window.matchMedia = original;
      try { localStorage.removeItem('super-app:board:dining'); } catch { /* none */ }
    }
  });
});

describe('Back with a night open (2026-12-28)', () => {
  const back = () => act(async () => {
    const gone = new Promise((resolve) => { window.addEventListener('popstate', resolve, { once: true }); });
    window.history.back();
    await gone;
  });
  const square = (n) => within(document.querySelector('.dn-grid')).getByText(String(n)).closest('button');
  const panel = () => document.querySelector('.dn-detail.is-open');
  const arrive = async (hash = '') => {
    window.history.replaceState({ here: true }, '', `/dining${hash}`);
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
  };
  beforeEach(() => {
    api.night.mockImplementation(async (date) => ({
      date, date_label: date, days_out: 9, block: null, plan: null, scans: [], alarm: [], open_now: [], out: [], clashes: [],
    }));
    api.restaurants.mockResolvedValue([]);
    onTestFinished(async () => {
      cleanup();
      // What was open steps back as it goes: here, not in the next test.
      const until = Date.now() + 500;
      while (window.history.state?.sheet && Date.now() < until) await new Promise((resolve) => { setTimeout(resolve, 10); });
      window.history.replaceState(null, '', '/');
    });
  });
  const wideScreen = () => {
    const original = window.matchMedia;
    window.matchMedia = (query) => ({ matches: query === '(width >= 1200px)', addEventListener() {}, removeEventListener() {} });
    onTestFinished(() => { window.matchMedia = original; });
  };

  it('closes the night, and leaves the calendar and the keyboard where they were', async () => {
    await arrive();
    const entries = window.history.length;
    await userEvent.click(square(11));
    await screen.findByRole('heading', { name: '2026-09-11' });
    await userEvent.click(square(12));                 // the same entry
    await screen.findByRole('heading', { name: '2026-09-12' });
    expect(window.location.hash).toBe('#tracker?night=2026-09-12');
    expect(window.history.length).toBeLessThanOrEqual(entries + 1);
    await back();
    expect(panel()).toBeNull();
    expect(window.location.pathname + window.location.hash).toBe('/dining');
    expect(window.history.state).toEqual({ here: true });
    expect(document.activeElement.dataset.night).toBe('2026-09-12');
  });

  it('its Close takes the entry out, so Back afterwards goes where it would have', async () => {
    await arrive();
    await userEvent.click(square(11));
    await userEvent.click(await screen.findByRole('button', { name: 'Close 2026-09-11' }));
    expect(panel()).toBeNull();
    await waitFor(() => expect(window.history.state).toEqual({ here: true }));
  });

  it('the table form over it closes first, then the night', async () => {
    await arrive();
    await userEvent.click(square(11));
    await userEvent.click(await screen.findByRole('button', { name: 'We have a table' }));
    await waitFor(() => expect(window.history.state.sheet).toBeTruthy());
    await back();
    expect(screen.queryByLabelText('Where')).toBeNull();
    expect(panel()).toBeTruthy();
    await back();
    expect(panel()).toBeNull();
    expect(window.history.state).toEqual({ here: true });
  });

  it('Close with the table form open takes both entries out', async () => {
    await arrive();
    await userEvent.click(square(11));
    await userEvent.click(await screen.findByRole('button', { name: 'We have a table' }));
    await waitFor(() => expect(window.history.state.sheet).toBeTruthy());
    await userEvent.click(screen.getByRole('button', { name: 'Close 2026-09-11' }));
    await waitFor(() => expect(window.history.state).toEqual({ here: true }));
  });

  it('the question over it closes first, then the night', async () => {
    const booked = { id: 5, date: '2026-09-11', date_label: 'Fri Sep 11', restaurant_id: 1, custom_name: null, display_name: 'Don Angie', status: 'confirmed', reservation_time: '19:30' };
    api.plansNow.mockResolvedValue([booked]);
    await arrive();
    await userEvent.click(square(11));
    await userEvent.click(await screen.findByRole('button', { name: 'We have a table' }));
    await userEvent.type(screen.getByLabelText('Where'), 'Rolo’s');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByRole('dialog', { name: 'Don Angie is booked for 7:30pm' });
    await back();
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(screen.getByLabelText('Where')).toHaveValue('Rolo’s');
    await back();
    expect(screen.queryByLabelText('Where')).toBeNull();
    expect(panel()).toBeTruthy();
    await back();
    expect(panel()).toBeNull();
  });

  it('an address opens the night, and closing it leaves the calendar without stepping back', async () => {
    await arrive('#tracker?night=2026-09-12');
    await screen.findByRole('heading', { name: '2026-09-12' });
    await userEvent.click(screen.getByRole('button', { name: 'Close 2026-09-12' }));
    expect(window.location.pathname + window.location.hash).toBe('/dining');
    expect(window.history.state).toEqual({ here: true });
  });

  it('another tab, then Back, is the night again', async () => {
    await arrive();
    await userEvent.click(square(11));
    await userEvent.click(await screen.findByRole('button', { name: 'We have a table' }));
    const tabs = screen.getByRole('navigation', { name: 'Date Night' });
    await userEvent.click(within(tabs).getByRole('link', { name: 'Restaurants' }));
    await screen.findByRole('heading', { name: 'Restaurants' });
    await act(async () => { await new Promise((resolve) => { setTimeout(resolve, 30); }); });
    expect(window.location.hash).toBe('#admin');
    await back();
    expect(await screen.findByRole('heading', { name: '2026-09-11' })).toBeInTheDocument();
  });

  const withForm = async (n = 11) => {
    await userEvent.click(square(n));
    await userEvent.click(await screen.findByRole('button', { name: 'We have a table' }));
    await waitFor(() => expect(window.history.state.sheet).toBeTruthy());
  };
  const BASE = { here: true };
  const atBase = () => waitFor(() => {
    expect(window.location.pathname + window.location.hash).toBe('/dining');
    expect(window.history.state).toEqual(BASE);
    expect(panel()).toBeNull();
  });
  const settle = () => act(async () => { await new Promise((resolve) => { setTimeout(resolve, 60); }); });

  it.each([['Back'], ['Close']])('another night tapped with the table form open is the night open, and %s closes it', async (how) => {
    await arrive();
    await withForm();
    await userEvent.click(square(12));
    await screen.findByRole('heading', { name: '2026-09-12' });
    await waitFor(() => expect(window.history.state.sheet).toBeUndefined());      // the form's entry is out
    await settle();
    expect(screen.getByRole('heading', { name: '2026-09-12' })).toBeInTheDocument();
    expect(window.location.hash).toBe('#tracker?night=2026-09-12');
    if (how === 'Back') await back();
    else await userEvent.click(screen.getByRole('button', { name: 'Close 2026-09-12' }));
    await atBase();
  });

  it('a night tapped right after Close is the one open', async () => {
    await arrive();
    await userEvent.click(square(11));
    const shut = await screen.findByRole('button', { name: 'Close 2026-09-11' });
    act(() => { shut.click(); square(12).click(); });
    await screen.findByRole('heading', { name: '2026-09-12' });
    await settle();
    expect(window.location.hash).toBe('#tracker?night=2026-09-12');
    await back();
    await atBase();
  });

  it.each([['Back'], ['Close']])('another tab from the table form, back to the night, then %s', async (how) => {
    await arrive();
    await withForm();
    const tabs = screen.getByRole('navigation', { name: 'Date Night' });
    await userEvent.click(within(tabs).getByRole('link', { name: 'Restaurants' }));
    await screen.findByRole('heading', { name: 'Restaurants' });
    await settle();
    expect(window.history.state).toEqual(BASE);        // none of the night's marks
    await back();
    await screen.findByRole('heading', { name: '2026-09-11' });
    if (how === 'Back') await back();
    else await userEvent.click(screen.getByRole('button', { name: 'Close 2026-09-11' }));
    await atBase();
  });

  it('a night opened on a page reloaded with a sheet open does not take the sheet’s mark', async () => {
    window.history.replaceState({ ...BASE, sheet: 'sheet-before' }, '', '/dining');
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    await userEvent.click(square(11));
    await screen.findByRole('heading', { name: '2026-09-11' });
    expect(window.history.state).toEqual({ ...BASE, detail: true });
  });

  describe('the Restaurants tab tapped on Restaurants', () => {
    const PLACE = {
      id: 3, name: 'Torrisi', neighborhood: 'Nolita', borough: 'Manhattan', cuisine: 'Italian', price_tier: '$$$',
      platform: 'resy', platform_name: 'Resy', drop_type: 'rolling', days_out: 14, drop_hour: 9, drop_minute: 0,
      drop_label: '9:00am', open_days: null, meals: null, starred: false, closed: false, cuisine_families: ['Italian'], booking_url: null,
    };
    const head = () => within(screen.getByText('Torrisi').closest('.dn-card')).getAllByRole('button')[0];
    const tab = (name) => within(screen.getByRole('navigation', { name: 'Date Night' })).getByRole('link', { name });
    const openPlace = async () => {
      api.restaurants.mockResolvedValue([PLACE]);
      api.settings.mockResolvedValue({});
      api.restaurantNights.mockResolvedValue({ message: '', nights: [] });
      api.previewWindow.mockResolvedValue({ ok: true, message: '', entries: [] });
      api.measureAllProgress.mockResolvedValue({ running: false, done: 0, total: 0, results: [] });
      api.availableCalendars.mockResolvedValue([]);
      window.history.replaceState(BASE, '', '/dining#admin');
      render(<MemoryRouter><DiningApp /></MemoryRouter>);
      await screen.findByText('Torrisi');
      await userEvent.click(head());
      expect(window.location.hash).toBe('#admin?open=3');
    };
    const form = () => document.querySelector('.dn-adminform');
    const edit = async () => {
      await openPlace();
      await userEvent.click(screen.getByRole('button', { name: 'Edit' }));
      await waitFor(() => expect(window.history.state.sheet).toBeTruthy());
    };
    const answer = (yes) => {
      const ask = vi.spyOn(window, 'confirm').mockReturnValue(yes);
      onTestFinished(() => ask.mockRestore());
      return ask;
    };

    it('closes the open place, and Back opens it again', async () => {
      await openPlace();
      await userEvent.click(tab('Restaurants'));
      expect(window.location.hash).toBe('#admin');
      await waitFor(() => expect(head()).toHaveAttribute('aria-expanded', 'false'));
      await back();
      expect(window.location.hash).toBe('#admin?open=3');
      expect(head()).toHaveAttribute('aria-expanded', 'true');
    });

    it('closes its form too, unasked when nothing was typed', async () => {
      const ask = answer(true);
      await edit();
      await userEvent.click(tab('Restaurants'));
      await waitFor(() => expect(form()).toBeNull());
      await settle();
      expect(ask).not.toHaveBeenCalled();
      expect(head()).toHaveAttribute('aria-expanded', 'false');
      expect(window.location.hash).toBe('#admin');
      expect(window.history.state).toEqual(BASE);
    });

    it('typed in the form, another tab leaves unasked, and it is there on the way back', async () => {
      const ask = answer(false);
      await edit();
      await userEvent.type(within(form()).getByLabelText('Name'), ' Bar');
      await userEvent.click(tab('Tracker'));
      await waitFor(() => expect(form()).toBeNull());
      expect(ask).not.toHaveBeenCalled();
      await userEvent.click(tab('Restaurants'));
      await screen.findByText('Torrisi');
      await userEvent.click(head());
      await userEvent.click(screen.getByRole('button', { name: 'Edit' }));
      expect(within(form()).getByLabelText('Name')).toHaveValue('Torrisi Bar');
      drafts.clear();
    });
  });

  it.each([['Back'], ['Close']])('after Replace from the table form, %s closes the night and its address', async (how) => {
    const booked = { id: 5, date: '2026-09-11', date_label: 'Fri Sep 11', restaurant_id: 1, custom_name: null, display_name: 'Don Angie', status: 'confirmed', reservation_time: '19:30' };
    api.plansNow.mockResolvedValue([booked]);
    api.plan.mockResolvedValue({ id: 9, date_label: 'Fri Sep 11' });
    await arrive();
    await withForm();
    // Saved, the night has a booking, so its form is gone.
    api.night.mockImplementation(async (date) => ({
      date, date_label: date, days_out: 9, block: null, plan: { ...booked, id: 9, restaurant_id: null, display_name: 'Rolo’s' },
      scans: [], alarm: [], open_now: [], out: [], clashes: [],
    }));
    await userEvent.type(screen.getByLabelText('Where'), 'Rolo’s');
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Replace with Rolo’s' }));
    await waitFor(() => expect(screen.queryByLabelText('Where')).toBeNull());
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    await waitFor(() => expect(window.history.state.sheet).toBeUndefined());
    await settle();
    if (how === 'Back') await back();
    else await userEvent.click(screen.getByRole('button', { name: 'Close 2026-09-11' }));
    await atBase();
  });

  it('a linked night closed with the table form open stays closed', async () => {
    await arrive('#tracker?night=2026-09-12');
    await userEvent.click(await screen.findByRole('button', { name: 'We have a table' }));
    await waitFor(() => expect(window.history.state.sheet).toBeTruthy());
    await userEvent.click(screen.getByRole('button', { name: 'Close 2026-09-12' }));
    await settle();
    await atBase();
  });

  it('reloaded with the table form open, Close takes both entries out', async () => {
    window.history.replaceState(BASE, '', '/dining');
    window.history.pushState({ ...BASE, detail: true }, '', '/dining#tracker?night=2026-09-12');
    window.history.pushState({ ...BASE, detail: true, sheet: 'sheet-before' }, '');
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    await userEvent.click(await screen.findByRole('button', { name: 'Close 2026-09-12' }));
    await atBase();
  });

  it('docked beside the calendar, a night tapped adds nothing to the history', async () => {
    wideScreen();
    await arrive();
    const push = vi.spyOn(window.history, 'pushState');
    onTestFinished(() => push.mockRestore());
    await userEvent.click(square(11));
    await userEvent.click(square(12));
    await screen.findByRole('heading', { name: '2026-09-12' });
    expect(push).not.toHaveBeenCalled();
    expect(window.location.hash).toBe('');
  });

  it('a night opened by its address on a wide screen is the one docked', async () => {
    wideScreen();
    await arrive('#tracker?night=2026-09-12');
    await screen.findByRole('heading', { name: '2026-09-12' });
  });
});

describe('a night that could not be read (2026-12-28)', () => {
  const answer = (date) => ({
    date, date_label: date, days_out: 10, block: null, plan: null, scans: [], alarm: [], open_now: [], out: [], clashes: [],
  });
  const OFFLINE = 'No connection, and this device has no saved copy of this yet.';
  let down;
  beforeEach(() => {
    down = false;
    api.night.mockImplementation(async (date) => { if (down) throw new Error(OFFLINE); return answer(date); });
  });
  const square = (n) => within(document.querySelector('.dn-grid')).getByText(String(n)).closest('button');
  const arrive = async () => {
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
  };
  const failed = async () => {
    await arrive();
    down = true;
    await userEvent.click(square(11));
    await screen.findByRole('heading', { name: 'Fri, Sep 11' });
    expect(within(document.querySelector('.dn-detail.is-open')).getByRole('alert')).toHaveTextContent(OFFLINE);
  };

  it('says so with Try again, which opens it', async () => {
    await failed();
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(api.night).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeEnabled();
    down = false;
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('heading', { name: '2026-09-11' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
  });

  it('opens by itself when the connection is back', async () => {
    await failed();
    down = false;
    act(() => { window.dispatchEvent(new Event('online')); });
    expect(await screen.findByRole('heading', { name: '2026-09-11' })).toBeInTheDocument();
  });

  it('opens when it is tapped again', async () => {
    await failed();
    down = false;
    await userEvent.click(square(11));
    expect(await screen.findByRole('heading', { name: '2026-09-11' })).toBeInTheDocument();
  });

  it('can be closed, and stays closed when the connection is back', async () => {
    await failed();
    await userEvent.click(screen.getByRole('button', { name: 'Close Fri, Sep 11' }));
    expect(document.querySelector('.dn-detail.is-open')).toBeNull();
    down = false;
    const asked = api.night.mock.calls.length;
    act(() => { window.dispatchEvent(new Event('online')); });
    expect(api.night).toHaveBeenCalledTimes(asked);
  });

  it('beside the calendar, the night before does not stay under the new one’s outline', async () => {
    const original = window.matchMedia;
    window.matchMedia = (query) => ({ matches: query === '(width >= 1200px)', addEventListener() {}, removeEventListener() {} });
    onTestFinished(() => { window.matchMedia = original; });
    await arrive();
    await screen.findByRole('heading', { name: '2026-09-10' });
    down = true;
    await userEvent.click(square(11));
    await screen.findByRole('heading', { name: 'Fri, Sep 11' });
    expect(screen.queryByRole('heading', { name: '2026-09-10' })).toBeNull();
  });

  it('a night already open stays when reading it again fails', async () => {
    await arrive();
    await userEvent.click(square(11));
    await screen.findByRole('heading', { name: '2026-09-11' });
    down = true;
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await screen.findByText(OFFLINE);
    expect(screen.getByRole('heading', { name: '2026-09-11' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
  });
});

describe('choosing a night (review, 2026-11-15)', () => {
  const night = (date, label) => ({
    date, date_label: label, days_out: 10, block: null, plan: null, scans: [], alarm: [], open_now: [], out: [], clashes: [],
  });

  it('a slower answer for a night tapped before is never drawn over the newer one', async () => {
    let release;
    const slow = new Promise((resolve) => { release = resolve; });
    api.night.mockImplementation(async (date) => {
      if (date === '2026-09-11') { await slow; return night(date, 'Fri Sep 11'); }
      return night(date, 'Sat Sep 12');
    });
    const user = userEvent.setup();
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    const grid = () => within(document.querySelector('.dn-grid'));
    await waitFor(() => grid().getByText('11'));
    await user.click(grid().getByText('11').closest('button'));
    await user.click(grid().getByText('12').closest('button'));
    expect(await screen.findByRole('heading', { name: 'Sat Sep 12' })).toBeTruthy();
    await act(async () => { release(); await slow; });
    expect(screen.queryByRole('heading', { name: 'Fri Sep 11' })).toBeNull();
    expect(screen.getByRole('heading', { name: 'Sat Sep 12' })).toBeTruthy();
  });

  it('a check that finishes after another night was tapped does not draw the earlier one', async () => {
    const row = {
      restaurant: {
        id: 7, name: 'Le Bernardin', neighborhood: 'Midtown', borough: 'Manhattan', cuisine: 'French',
        price_tier: '$$$$', difficulty_name: 'Very hard', platform_name: 'Resy', drop_type: 'monthly_1', drop_hour: 9,
        speed_tier: 2, booking_url: 'https://resy.com/cities/new-york-ny/venues/x', link_verified: true, live_check: true, starred: false,
      },
      window: { state: 'open', since_days: 20 }, verdict: { cls: 'cold', head: 'Likely tight', sub: '' },
    };
    api.night.mockImplementation(async (date) => (date === '2026-09-11'
      ? { ...night(date, 'Fri Sep 11'), open_now: [row] } : night(date, 'Sat Sep 12')));
    let answer;
    api.liveCheck.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
    const user = userEvent.setup();
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    const grid = () => within(document.querySelector('.dn-grid'));
    await waitFor(() => grid().getByText('11'));
    await user.click(grid().getByText('11').closest('button'));
    await user.click(await screen.findByRole('button', { name: /mostly gone|you can probably get/i }));
    await user.click(await screen.findByRole('button', { name: /^Le Bernardin/ }));
    await user.click(await screen.findByRole('button', { name: 'Check now' }));
    await user.click(grid().getByText('12').closest('button'));
    expect(await screen.findByRole('heading', { name: 'Sat Sep 12' })).toBeTruthy();
    const asked = api.night.mock.calls.length;
    await act(async () => { answer({ message: 'Le Bernardin: nothing for 2 that night' }); });
    await waitFor(() => expect(api.night.mock.calls.length).toBeGreaterThan(asked));
    await act(async () => {});
    expect(api.night.mock.calls.at(-1)[0]).toBe('2026-09-12');
    expect(screen.getByRole('heading', { name: 'Sat Sep 12' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: 'Fri Sep 11' })).toBeNull();
  });

  it('a night is planned at a restaurant by its id, not its name (two locations)', () => {
    const planned = { plan: { restaurant_id: 1, display_name: 'Joe’s Pizza' } };
    expect(plannedHere(planned, { id: 1, name: 'Joe’s Pizza' })).toBe(true);
    expect(plannedHere(planned, { id: 2, name: 'Joe’s Pizza' })).toBe(false);
    // A surprise she cannot open carries no restaurant at all.
    expect(plannedHere({ plan: { restaurant_id: null, display_name: 'Busy' } }, { id: 3, name: 'Busy' })).toBe(false);
    expect(plannedHere(null, { id: 1 })).toBe(false);
  });
});

describe('the scan queue (review, 2026-11-20)', () => {
  const entry = (date, label) => ({ date, date_label: label, candidates: [], remembered: [] });

  it('a slower answer for dates no longer selected is never drawn', async () => {
    let release;
    const slow = new Promise((resolve) => { release = resolve; });
    api.scanQueue.mockImplementation(async ({ dates }) => {
      if (dates.length === 2) {
        await slow;
        return { entries: [entry(dates[0], 'Fri Sep 11'), entry(dates[1], 'Sat Sep 12')], checklist: '', total_checks: 2, remembered_count: 0 };
      }
      return { entries: dates.map((d) => entry(d, 'Fri Sep 11')), checklist: '', total_checks: 1, remembered_count: 0 };
    });
    const user = userEvent.setup();
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    const grid = () => within(document.querySelector('.dn-grid'));
    await waitFor(() => grid().getByText('11'));
    await user.click(await screen.findByRole('button', { name: /select dates to scan/i }));
    await user.click(grid().getByText('11').closest('button'));
    await user.click(grid().getByText('12').closest('button'));
    await user.click(grid().getByText('12').closest('button'));
    expect(await screen.findByRole('button', { name: /remove fri sep 11 from the scan queue/i })).toBeTruthy();
    await act(async () => { release(); await slow; });
    expect(screen.queryByRole('button', { name: /remove sat sep 12 from the scan queue/i })).toBeNull();
  });
});

describe('the buttons on a planned night', () => {
  const PLAN = {
    id: 5, date: '2026-09-11', date_label: 'Fri Sep 11', display_name: 'Torrisi', status: 'planned',
    calendar_event_id: null, reservation_time: null, surprise: false,
  };
  const arrive = async (over = {}) => {
    api.plans.mockResolvedValue([{ ...PLAN, ...over }]);
    api.plansNow.mockResolvedValue([{ ...PLAN, ...over }]);
    api.syncStatus.mockResolvedValue({ ...SYNC_UNAUTHORIZED, authorized: true });
    for (const write of WRITES) api[write].mockResolvedValue({});
    const user = userEvent.setup();
    render(<MemoryRouter><DiningApp /></MemoryRouter>);
    await ready();
    const row = within(await waitFor(() => {
      const found = document.querySelector('.dn-prow');
      expect(found).toBeTruthy();
      return found;
    }));
    api.plans.mockClear();
    return { user, row };
  };
  const WRITES = ['deletePlan', 'createHold', 'removeHold', 'updatePlan', 'confirmPlan'];
  // What was written, and nothing else was; then the list is read again.
  const wrote = async (name, ...args) => {
    await waitFor(() => expect(api[name]).toHaveBeenCalledTimes(1));
    expect(api[name]).toHaveBeenCalledWith(...args);
    for (const other of WRITES) if (other !== name) expect(api[other]).not.toHaveBeenCalled();
    await waitFor(() => expect(api.plans).toHaveBeenCalled());
  };

  it.each([[null], ['evt']])('remove leaves its calendar hold (%s) to the server, which takes it off', async (event) => {
    const { user, row } = await arrive({ calendar_event_id: event });
    await user.click(row.getByRole('button', { name: 'Remove the plan for 2026-09-11' }));
    await wrote('deletePlan', 5);
  });

  it('adds a hold', async () => {
    const { user, row } = await arrive();
    await user.click(row.getByRole('button', { name: 'Add hold' }));
    await wrote('createHold', 5);
  });

  it('removes a hold, and leaves the night', async () => {
    const { user, row } = await arrive({ calendar_event_id: 'evt' });
    await user.click(row.getByRole('button', { name: 'Remove hold' }));
    await wrote('removeHold', 5);
  });

  it.each([[false, 'Surprise', /is a surprise/], [true, 'Surprise ✓', /no longer a surprise/]])(
    'surprise, when it is %s, is switched the other way', async (surprise, name, said) => {
      const { user, row } = await arrive({ surprise });
      await user.click(row.getByRole('button', { name }));
      await wrote('updatePlan', 5, { surprise: !surprise });
      expect(await screen.findByText(said)).toBeInTheDocument();
    });

  it('records the time you booked', async () => {
    const { user, row } = await arrive({ reservation_time: '20:15' });
    await user.click(row.getByRole('button', { name: 'Change time' }));
    expect(api.confirmPlan).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Confirm time' }));
    await wrote('confirmPlan', 5, { reservation_time: '20:15' });
    expect(await screen.findByRole('button', { name: 'Undo' })).toBeInTheDocument();
  });

  it('says so when a write fails', async () => {
    const { user, row } = await arrive();
    api.createHold.mockRejectedValue(new Error('Google said no'));
    await user.click(row.getByRole('button', { name: 'Add hold' }));
    expect(await screen.findByText(/Google said no/)).toBeInTheDocument();
    expect(screen.queryByText('Hold added to Google Calendar.')).toBeNull();
  });
});

it.each([[false, '☆ Alarm me'], [true, '★ Alarm on']])('a star that is %s is switched the other way', async (starred, name) => {
  api.updateRestaurant.mockResolvedValue({});
  api.night.mockResolvedValue({
    date: '2026-09-11', date_label: 'Fri Sep 11', days_out: 10, block: null, plan: null, scans: [], alarm: [], out: [], clashes: [],
    open_now: [{
      restaurant: { id: 7, name: 'Torrisi', drop_type: 'monthly_1', drop_hour: 9, speed_tier: 2, starred },
      window: { state: 'open', since_days: 20 }, verdict: { cls: 'cold', head: 'Likely tight', sub: '' },
    }],
  });
  const user = userEvent.setup();
  render(<MemoryRouter><DiningApp /></MemoryRouter>);
  await ready();
  await waitFor(() => within(document.querySelector('.dn-grid')).getByText('11'));
  await user.click(within(document.querySelector('.dn-grid')).getByText('11').closest('button'));
  await user.click(await screen.findByRole('button', { name: /mostly gone|you can probably get/i }));
  await user.click(await screen.findByRole('button', { name: /^Torrisi/ }));
  await user.click(await screen.findByRole('button', { name }));
  await waitFor(() => expect(api.updateRestaurant).toHaveBeenCalledExactlyOnceWith(7, { starred: !starred }));
});
