/**
 * Measure all (2026-11-05): one press, the list comes back to review, and
 * only the ticked numbers are saved.
 */
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import MeasureAll from './MeasureAll.jsx';
import api from '../api.js';

vi.mock('../api.js', () => ({
  default: { measureAll: vi.fn(), measureAllProgress: vi.fn(), updateRestaurant: vi.fn() },
}));

const RESULTS = [
  { id: 1, name: 'Atoboy', days_out: 30, measured: 28, last_day: '2026-12-03', ok: true,
    message: 'Resy has tables through Thu Dec 3: 28 days ahead.' },
  { id: 2, name: 'Carne Mare', days_out: 28, measured: 28, last_day: '2026-12-03', ok: true,
    message: 'Resy has tables through Thu Dec 3: 28 days ahead.' },
  { id: 3, name: 'Odd Page', days_out: 30, measured: null, last_day: null, ok: false,
    message: "That isn't a Resy venue page." },
];
const DONE = { running: false, done: 3, total: 3, results: RESULTS, stopped: null, error: null };

function show(props = {}) {
  const onSaved = vi.fn();
  const say = vi.fn();
  render(<MeasureAll waiting={3} onSaved={onSaved} say={say} {...props} />);
  return { onSaved, say };
}

beforeEach(() => {
  vi.clearAllMocks();
  api.measureAllProgress.mockResolvedValue({ running: false, done: 0, total: 0, results: [] });
  api.updateRestaurant.mockImplementation(async (id, patch) => ({ id, ...patch }));
});

afterEach(() => {
  vi.useRealTimers();
});

describe('Measure all', () => {
  it('one press reads them all; only the ticked numbers are saved', async () => {
    api.measureAll.mockResolvedValue(DONE);
    const { onSaved } = show();
    await userEvent.click(await screen.findByRole('button', { name: 'Measure all (3)' }));

    expect(await screen.findByText("Measured 3 of 3: 1 to change, 1 already right, 1 couldn't be read.")).toBeInTheDocument();
    expect(screen.getByText('30 → 28 days')).toBeInTheDocument();
    expect(screen.getByText('28 days, as now')).toBeInTheDocument();
    // A place with no number says why and has nothing to tick.
    expect(screen.getByText("That isn't a Resy venue page.")).toBeInTheDocument();
    expect(screen.getAllByRole('checkbox')).toHaveLength(2);

    // Unchanged numbers are ticked too: saving them is what marks them measured.
    await userEvent.click(screen.getByRole('checkbox', { name: /Carne Mare/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Save 1 ticked' }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(api.updateRestaurant.mock.calls).toEqual([[1, { days_out: 28 }]]);
    // Waited for: the save's answer draws after onSaved is called, and on a busy machine that is a
    // later turn (Nov 21, the pre-push run).
    expect(await screen.findByText('Saved')).toBeInTheDocument();
    expect(await screen.findByRole('button', { name: 'Save 0 ticked' })).toBeDisabled();
  });

  it('follows a run until it finishes, and an untick survives the next poll', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    api.measureAll.mockResolvedValue({ running: true, done: 0, total: 3, results: [] });
    api.measureAllProgress
      .mockResolvedValueOnce({ running: false, done: 0, total: 0, results: [] })
      .mockResolvedValueOnce({ running: true, done: 1, total: 3, results: RESULTS.slice(0, 1) })
      .mockResolvedValueOnce({ running: true, done: 1, total: 3, results: RESULTS.slice(0, 1) })
      .mockResolvedValue(DONE);
    show();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    await user.click(await screen.findByRole('button', { name: 'Measure all (3)' }));
    expect(await screen.findByText('Measuring 1 of 3…')).toBeInTheDocument();
    await user.click(screen.getByRole('checkbox', { name: /Atoboy/ }));
    await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
    expect(await screen.findByText(/Measured 3 of 3/)).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /Atoboy/ })).not.toBeChecked();
    const polls = api.measureAllProgress.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(6000); });
    expect(api.measureAllProgress.mock.calls.length).toBe(polls);
  });

  it('re-measuring sets each place beside its last measure; a disagreement waits for a decision', async () => {
    api.measureAll.mockResolvedValue({ running: false, scope: 'resy', done: 2, total: 2, stopped: null, error: null,
      results: [
        { ...RESULTS[0], days_out: 28, measured: 28, before: 28, before_at: '2026-11-05T09:30:00' },
        { ...RESULTS[1], days_out: 28, measured: 29, before: 28, before_at: '2026-11-05T09:31:00',
          message: "Resy has tables through Fri Dec 4. Today's 10:00pm release hasn't happened yet, so that's 29 days ahead." },
      ] });
    show({ waiting: 0, resy: 2, latest: '10:00pm' });
    expect(screen.queryByRole('button', { name: /^Measure all/ })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Re-measure every Resy place (2)' }));
    expect(api.measureAll).toHaveBeenCalledWith('resy');
    expect(await screen.findByText(
      'Measured 2 of 2: 1 to change, 1 already right, 1 disagree with their last measure.')).toBeInTheDocument();
    expect(screen.getByText('28 days, as measured Nov 5, 9:30am')).toBeInTheDocument();
    expect(screen.getByRole('checkbox', { name: /Atoboy/ })).toBeChecked();
    // The day-off one is left unticked, and says why and how to settle it.
    expect(screen.getByRole('checkbox', { name: /Carne Mare/ })).not.toBeChecked();
    expect(screen.getByText(/The Nov 5, 9:31am measure said 28/)).toHaveTextContent(
      'measure again late in the evening, after 10:00pm to settle it');
  });

  it('a finished run from earlier is still there to save', async () => {
    api.measureAllProgress.mockResolvedValue(DONE);
    show();
    expect(await screen.findByRole('button', { name: 'Save 2 ticked' })).toBeEnabled();
    expect(api.measureAll).not.toHaveBeenCalled();
  });
});
