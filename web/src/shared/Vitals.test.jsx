import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Vitals from './Vitals.jsx';

const BUDGETS = {
  LCP: { good: 2500, target: 1200, unit: 'ms' }, INP: { good: 200, target: 100, unit: 'ms' },
  CLS: { good: 0.1, target: 0.02, unit: '' }, FCP: { good: 1800, target: 1000, unit: 'ms' },
  TTFB: { good: 800, target: 400, unit: 'ms' }, 'today-ready': { good: 2000, target: 1000, unit: 'ms' },
};
const metric = (name, device, p75, route = 'all', extra = {}) =>
  ({ name, device, route, p75, count: 12, within: p75 <= BUDGETS[name].good, on_target: p75 <= BUDGETS[name].target, ...extra });

function serve(body) {
  const fetchMock = vi.fn(async () => ({ ok: true, status: 200, json: async () => body }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe('the speed page', () => {
  it('shows each measure for phone and computer, in words as well as color', async () => {
    serve({ days: 7, budgets: BUDGETS, friction: [], metrics: [
      metric('LCP', 'phone', 2900), metric('LCP', 'computer', 900), metric('INP', 'phone', 150),
      metric('LCP', 'phone', 3100, '/trip'),
    ] });
    render(<Vitals />);
    const row = (await screen.findByText('Largest paint')).closest('tr');
    expect(within(row).getByText('2.90 s')).toBeTruthy();
    expect(within(row).getByText('Over budget')).toBeTruthy();
    expect(within(row).getByText('On target')).toBeTruthy();
    expect(within(screen.getByText('Response to a tap').closest('tr')).getByText('Within budget')).toBeTruthy();
    expect(screen.getByText('/trip')).toBeTruthy();
  });

  it('says plainly when nothing has been measured yet, and what to do about slowness', async () => {
    serve({ days: 7, budgets: BUDGETS, friction: [], metrics: [] });
    render(<Vitals />);
    expect(await screen.findByText(/Nothing measured yet/)).toBeTruthy();
    expect(screen.getByText(/That felt slow/)).toBeTruthy();
  });

  it('asks again for the longer period', async () => {
    const fetchMock = serve({ days: 30, budgets: BUDGETS, friction: [], metrics: [] });
    render(<Vitals />);
    await screen.findByText(/Nothing measured yet/);
    await userEvent.click(screen.getByRole('radio', { name: 'Last 30 days' }));
    expect(fetchMock.mock.calls.at(-1)[0]).toBe('/api/vitals?days=30');
  });

  it('lists flagged moments with where they happened', async () => {
    serve({ days: 7, budgets: BUDGETS, metrics: [metric('LCP', 'phone', 1000)],
      friction: [{ at: '2026-10-22T18:00:00Z', kind: 'friction', route: '/trip', device: 'phone', detail: 'Explore lagged' }] });
    render(<Vitals />);
    const item = (await screen.findByText('Explore lagged')).closest('li');
    expect(within(item).getByText('/trip')).toBeTruthy();
    expect(within(item).getByText('iPhone')).toBeTruthy();
  });
});
