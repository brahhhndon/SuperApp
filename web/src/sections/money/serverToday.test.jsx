/**
 * "Today" is New York's, as the server's dates are, wherever the device is (review Nov 20 2026,
 * L3). The device here is in Lisbon at 1am on Nov 1, which is 9pm on Oct 31 in New York.
 */
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import { range, request } from './activityFilters.js';
import { newYorkDay, serverToday } from './lib.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const LISBON_NIGHT = new Date('2026-11-01T01:00:00Z');
let zone;
beforeAll(() => { zone = process.env.TZ; process.env.TZ = 'Europe/Lisbon'; });
afterAll(() => { if (zone === undefined) delete process.env.TZ; else process.env.TZ = zone; });

describe('the server’s day', () => {
  it('is New York’s date, not the device’s', () => {
    expect(new Date(LISBON_NIGHT).getDate()).toBe(1);          // the device says Nov 1
    expect(serverToday(LISBON_NIGHT)).toBe('2026-10-31');
    expect(newYorkDay(LISBON_NIGHT).getMonth()).toBe(9);
  });

  it('is what "When: this month" asks for by default', () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(LISBON_NIGHT);
    try {
      expect(range('month')).toEqual({ start: '2026-10-01', end: '2026-10-31' });
      expect(request({ when: 'month' })).toMatchObject({ start: '2026-10-01', end: '2026-10-31' });
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('Spending', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    resetFolds();
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(LISBON_NIGHT);
    money.get.mockImplementation((path, opts) => Promise.resolve(path === '/spending'
      ? { month: opts?.params?.month, current: true, total: 100, usual: null, history: [], bills: null, categories: [] }
      : path === '/trips' ? { items: [] } : null));
  });
  afterEach(() => vi.useRealTimers());

  it('opens on New York’s month', async () => {
    const Spending = (await import('./Spending.jsx')).default;
    render(<MemoryRouter initialEntries={['/money#spending']}><Spending /></MemoryRouter>);
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending', expect.anything()));
    expect(money.get.mock.calls.find(([p]) => p === '/spending')[1].params.month).toBe('2026-10');
    expect((await screen.findByRole('button', { name: 'The month after' })).disabled).toBe(true);
  });
});
