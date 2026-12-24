/**
 * Drop mode and the board (docs/specs/date-night.md, "Phone"): the countdown
 * opens the filled-in booking page at the release second, once; after T0,
 * Booked asks the time and Missed shows the Missed flow, at most three steps;
 * the board opens Drop mode from the push's link and by itself at T−2.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api.js', () => ({
  default: { board: vi.fn(), boardHistory: vi.fn(), editTarget: vi.fn(), recordOutcome: vi.fn(), setNotify: vi.fn() },
}));
vi.mock('../../../shared/store/clock.js', () => ({
  noteServerTime: vi.fn(),
  now: () => globalThis.__now,
  useNow: () => globalThis.__now,
}));

import api from '../api.js';
import AirportBoard from './AirportBoard.jsx';
import DropMode, { MissedFlow } from './DropMode.jsx';

const DROP = Date.parse('2026-11-20T15:00:00.000Z');          // Fri 10:00am ET
const URL = 'https://resy.com/cities/new-york-ny/venues/torrisi?date=2026-12-20&seats=2';

const target = (over = {}) => ({
  key: '1-20261120T1000', restaurant_id: 1, restaurant_name: 'Torrisi', status: 'be_ready', status_label: 'Be ready',
  answered: false, outcome: null, drop_at: '2026-11-20T10:00:00', drop_at_utc: new Date(DROP).toISOString(),
  drop_label: 'Fri Nov 20 at 10:00am', party: 2, window_start: '18:00', window_end: '20:00', window_label: '6:00–8:00pm',
  night: '2026-12-20', nights: [{ date: '2026-12-20', label: 'Sun Dec 20' }],
  link: { date: '2026-12-20', url: URL, filled: true }, links: [{ date: '2026-12-20', url: URL, filled: true }],
  open_label: 'Open in Resy', next_steps: [], platform_name: 'Resy', speed_label: 'Gone in seconds',
  seconds_until: 60, ...over,
});

let href;
const realLocation = window.location;

beforeEach(() => {
  href = null;
  delete window.location;
  window.location = { hash: '', pathname: '/dining', search: '', get href() { return href; }, set href(v) { href = v; } };
  sessionStorage.clear();
});

afterEach(() => {
  window.location = realLocation;
  vi.clearAllMocks();
});

describe('Drop mode', () => {
  it('counts down, then opens the filled-in page at the release second, once', async () => {
    globalThis.__now = DROP - 90000;
    const view = render(<DropMode target={target()} onClose={() => {}} onOutcome={vi.fn()} onNotify={vi.fn()} />);
    expect(screen.getByRole('timer').textContent).toContain('01:30');
    expect(screen.getByRole('link', { name: 'Open in Resy' }).getAttribute('href')).toBe(URL);
    expect(href).toBe(null);
    globalThis.__now = DROP + 400;
    view.rerender(<DropMode target={target()} onClose={() => {}} onOutcome={vi.fn()} onNotify={vi.fn()} />);
    expect(href).toBe(URL);
    href = null;
    view.unmount();
    // Coming Back to Drop mode after the drop asks how it went; it does not leave again.
    render(<DropMode target={target({ status: 'live' })} onClose={() => {}} onOutcome={vi.fn()} onNotify={vi.fn()} />);
    expect(href).toBe(null);
    expect(screen.getByRole('button', { name: 'Booked' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Missed' })).toBeTruthy();
  });

  it('never opens the page long after the drop', () => {
    globalThis.__now = DROP + 60000;
    render(<DropMode target={target({ status: 'live' })} onClose={() => {}} onOutcome={vi.fn()} onNotify={vi.fn()} />);
    expect(href).toBe(null);
  });

  it('opens on time in a hidden tab, where the clock on screen stops', () => {
    vi.useFakeTimers();
    try {
      globalThis.__now = DROP - 90000;
      render(<DropMode target={target()} onClose={() => {}} onOutcome={vi.fn()} onNotify={vi.fn()} />);
      globalThis.__now = DROP;                     // no tick is drawn: only the timer runs
      act(() => { vi.advanceTimersByTime(90000); });
      expect(href).toBe(URL);
    } finally {
      vi.useRealTimers();
    }
  });

  it('a tab that slept through the drop says so instead of jumping, and opens one only just late', () => {
    const wake = () => act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    globalThis.__now = DROP - 90000;
    const first = render(<DropMode target={target()} onClose={() => {}} onOutcome={vi.fn()} onNotify={vi.fn()} />);
    globalThis.__now = DROP + 10 * 60000;
    wake();
    expect(href).toBe(null);
    expect(screen.getByText(/Tables opened while this tab was asleep/)).toBeInTheDocument();
    first.unmount();
    globalThis.__now = DROP - 90000;
    render(<DropMode target={target({ key: '2-x' })} onClose={() => {}} onOutcome={vi.fn()} onNotify={vi.fn()} />);
    globalThis.__now = DROP + 20000;
    wake();
    expect(href).toBe(URL);
  });

  it('has no Booked or Missed before T0', () => {
    globalThis.__now = DROP - 60000;
    render(<DropMode target={target()} onClose={() => {}} onOutcome={vi.fn()} onNotify={vi.fn()} />);
    expect(screen.queryByRole('button', { name: 'Booked' })).toBe(null);
  });

  it('Booked asks the time', async () => {
    globalThis.__now = DROP + 30000;
    const onOutcome = vi.fn().mockResolvedValue({ next_steps: [] });
    render(<DropMode target={target({ status: 'live' })} onClose={() => {}} onOutcome={onOutcome} onNotify={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'Booked' }));
    fireEvent.change(screen.getByLabelText('What time is the table?'), { target: { value: '19:30' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Save as booked' })); });
    expect(onOutcome).toHaveBeenCalledWith(expect.objectContaining({ key: '1-20261120T1000' }),
      { outcome: 'booked', night: '2026-12-20', booked_time: '19:30' });
  });

  it('Missed records when it was seen gone', async () => {
    globalThis.__now = DROP + 41000;
    const onOutcome = vi.fn().mockResolvedValue({ next_steps: [] });
    render(<DropMode target={target({ status: 'live' })} onClose={() => {}} onOutcome={onOutcome} onNotify={vi.fn()} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Missed' })); });
    expect(onOutcome.mock.calls[0][1]).toEqual({ outcome: 'missed', night: '2026-12-20', gone_at: '10:00:41' });
  });

  it('lists the backups for the same minute', () => {
    globalThis.__now = DROP - 60000;
    const onSwitch = vi.fn();
    const other = target({ key: '2-x', restaurant_id: 2, restaurant_name: 'Carbone' });
    render(<DropMode target={target()} backups={[other]} onClose={() => {}} onOutcome={vi.fn()} onNotify={vi.fn()} onSwitch={onSwitch} />);
    fireEvent.click(screen.getByRole('button', { name: /Carbone/ }));
    expect(onSwitch).toHaveBeenCalledWith(other);
  });
});

describe('the Missed flow', () => {
  const steps = [
    { kind: 'notify', url: URL, label: 'Turn on Resy Notify for Sun Dec 20, 6:00–8:00pm', detail: 'Tap Notify.' },
    { kind: 'next_drop', label: 'Next drop for Sun Dec 20: Carbone, Tue Nov 24 at 10:00am' },
    { kind: 'fallback', label: 'Call Torrisi on the day about cancellations, or try the bar early.' },
    { kind: 'extra', label: 'A fourth step never shows' },
  ];

  it('says the fact, then at most three steps, the first a link out', () => {
    const onNotify = vi.fn();
    render(<MissedFlow target={target({ outcome: 'missed', gone_at: '10:00:41' })} steps={steps} onNotify={onNotify} />);
    expect(screen.getByText(/Gone at 10:00:41\./)).toBeTruthy();
    expect(screen.getAllByRole('listitem')).toHaveLength(3);
    expect(screen.getByRole('link', { name: /Turn on Resy Notify/ }).getAttribute('href')).toBe(URL);
    fireEvent.click(screen.getByRole('button', { name: 'I turned Notify on' }));
    expect(onNotify).toHaveBeenCalledWith(true);
  });

  it('keeps all input: Undo takes the answer back', async () => {
    globalThis.__now = DROP + 60000;
    const onOutcome = vi.fn().mockResolvedValue({});
    render(<DropMode target={target({ status: 'missed', answered: true, outcome: 'missed', next_steps: steps.slice(0, 3) })}
      onClose={() => {}} onOutcome={onOutcome} onNotify={vi.fn()} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /wasn.t missed/ })); });
    expect(onOutcome.mock.calls[0][1]).toEqual({ outcome: null });
  });
});

describe('the board', () => {
  const body = (targets, over = {}) => ({
    server_now: new Date(globalThis.__now).toISOString(), drop_mode_lead_seconds: 120, next: targets[0] || null,
    targets, skipped: [], metrics: { date_nights_line: '2 date nights this month', tables_line: 'Tables booked this fall: 3' },
    nights: [{ date: '2026-12-20', label: 'Sun Dec 20', week_of: '2026-12-20', free: true, winnable: 1, booked: false, targets: [targets[0]?.key] },
      { date: '2026-12-26', label: 'Sat Dec 26', week_of: '2026-12-20', free: false, winnable: 0, booked: false, targets: [] }],
    ...over,
  });

  it('says which places have no alarm because the release rule is unknown', async () => {
    api.board.mockResolvedValue(body([target()], {
      unknown_rules: [{ restaurant_id: 9, restaurant_name: 'Fabrikam', problem: 'No days out on file.' }] }));
    await act(async () => { render(<AirportBoard route="#board" go={vi.fn()} say={vi.fn()} />); });
    const rules = screen.getByRole('region', { name: 'No alarm until the rule is known' });
    expect(within(rules).getByText('Fabrikam · No days out on file.')).toBeTruthy();
    expect(within(rules).getByText('Check rule')).toBeTruthy();
  });

  it('draws a line per target with its status in words, and the numbers', async () => {
    globalThis.__now = DROP - 3 * 3600 * 1000;
    api.board.mockResolvedValue(body([target({ status: 'upcoming', status_label: 'Upcoming' })]));
    await act(async () => { render(<AirportBoard route="#board" go={vi.fn()} say={vi.fn()} />); });
    const today = screen.getByRole('region', { name: 'Today' });
    expect(within(today).getByText('Upcoming')).toBeTruthy();
    expect(within(today).getByText('Sun 12/20 · 2 · 6:00–8:00pm')).toBeTruthy();
    // In New York the line is "10:00am · 3h 00m"; anywhere else the device's own
    // clock is added ("10:00am ET · 3:00pm UTC · 3h 00m", board.js), which is
    // what CI's UTC runners and anyone outside ET see.
    expect(within(today).getByText(/^10:00am(?: ET · .+)? · 3h 00m$/)).toBeTruthy();
    expect(screen.getByText('2 date nights this month')).toBeTruthy();
    expect(screen.getByText('Tables booked this fall: 3')).toBeTruthy();
    expect(screen.queryByRole('dialog')).toBe(null);
  });

  it('opens Drop mode by itself at T−2', async () => {
    globalThis.__now = DROP - 100000;
    api.board.mockResolvedValue(body([target()]));
    await act(async () => { render(<AirportBoard route="#board" go={vi.fn()} say={vi.fn()} />); });
    expect(screen.getByRole('dialog', { name: 'Torrisi' })).toBeTruthy();
  });

  it('opens Drop mode from the push link', async () => {
    globalThis.__now = DROP - 3600 * 1000 * 5;
    api.board.mockResolvedValue(body([target({ status: 'upcoming' })]));
    await act(async () => { render(<AirportBoard route="#board?drop=1" go={vi.fn()} say={vi.fn()} />); });
    expect(screen.getByRole('dialog', { name: 'Torrisi' })).toBeTruthy();
  });

  it('the Nights view and Winnable only live in the address', async () => {
    globalThis.__now = DROP - 3 * 3600 * 1000;
    api.board.mockResolvedValue(body([target({ status: 'upcoming' })]));
    const go = vi.fn();
    const view = await act(async () => render(<AirportBoard route="#board?view=nights" go={go} say={vi.fn()} />));
    expect(screen.getByText('Week of Sun Dec 20')).toBeTruthy();
    expect(screen.getByText('Sat Dec 26')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Winnable only' }));
    expect(go).toHaveBeenCalledWith('#board?view=nights&winnable=1');
    await act(async () => { view.rerender(<AirportBoard route="#board?view=nights&winnable=1" go={go} say={vi.fn()} />); });
    expect(screen.queryByText('Sat Dec 26')).toBe(null);
  });

  it('a switch to a same-minute backup answers for the backup’s own night', async () => {
    // One Drop mode drawn for both, and its night set once: B was answered for A's
    // night, which the server refused with nothing on screen to correct (review, 2026-11-15).
    globalThis.__now = DROP + 20000;
    const a = target();
    const b = target({ key: '2-20261120T1000', restaurant_id: 2, restaurant_name: 'Carbone',
      night: '2026-12-26', nights: [{ date: '2026-12-26', label: 'Sat Dec 26' }],
      link: { date: '2026-12-26', url: URL, filled: true }, links: [{ date: '2026-12-26', url: URL, filled: true }] });
    api.board.mockResolvedValue(body([a, b]));
    api.recordOutcome.mockResolvedValue({ target: { ...b, answered: true }, next_steps: [], message: 'Saved' });
    const view = await act(async () => render(<AirportBoard route={`#board?drop=${a.key}`} go={vi.fn()} say={vi.fn()} />));
    expect(screen.getByRole('dialog', { name: 'Torrisi' })).toBeTruthy();
    await act(async () => { view.rerender(<AirportBoard route={`#board?drop=${b.key}`} go={vi.fn()} say={vi.fn()} />); });
    expect(screen.getByRole('dialog', { name: 'Carbone' })).toBeTruthy();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Missed' })); });
    expect(api.recordOutcome.mock.calls[0][0]).toMatchObject({ restaurant_id: 2, night: '2026-12-26', outcome: 'missed' });
  });

  it('skips with the menu, a tap alternative to the swipe', async () => {
    globalThis.__now = DROP - 3 * 3600 * 1000;
    api.board.mockResolvedValue(body([target({ status: 'upcoming' })]));
    api.editTarget.mockResolvedValue({});
    await act(async () => { render(<AirportBoard route="#board" go={vi.fn()} say={vi.fn()} />); });
    fireEvent.click(screen.getByRole('button', { name: 'More actions for Torrisi' }));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Skip this drop' })); });
    expect(api.editTarget).toHaveBeenCalledWith({ restaurant_id: 1, drop_at: '2026-11-20T10:00:00', skipped: true });
    expect(screen.getByText('Skipped (1)')).toBeTruthy();
  });
});

describe('/__states', () => {
  it('shows every board status as the board draws it', async () => {
    const { BOARD_STATUSES } = await import('../../../shared/States.jsx');
    const { STATUS_LOOK } = await import('../board.js');
    expect(BOARD_STATUSES).toEqual(Object.values(STATUS_LOOK).map((l) => [l.label, l.tone, l.look, l.icon]));
  });
});
