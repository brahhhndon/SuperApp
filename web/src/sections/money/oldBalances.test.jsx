/**
 * An old balance says so (usability review, Dec 27 2026): one bank waiting for
 * a new sign-in left every total looking as fresh as "Updated today".
 */
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetArrangements } from '../../shared/arrange.js';
import { asOfDay, asOfList } from '../../shared/asOf.js';
import App from './App.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const OLD = '2026-12-12T17:00:00Z';
const ACCOUNT = (over) => ({ id: 'a', name: 'Everyday', mask: '0001', role: 'checking', current: 100, institution_name: 'Fabrikam',
  hidden: 0, owner: 'me', as_of: null, ...over });
const show = (old, login = {}) => {
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/status' ? { connected: true, synced_at: '2026-12-20T17:00:00Z', behind: old ? [{ name: 'Fabrikam', since: OLD }] : [],
      logins: [{ id: 1, institution_name: 'Fabrikam', source: 'plaid', status: old ? 'reconnect' : 'ok', status_detail: '', ...login }] }
      : path === '/overview' ? {
        today: '2026-12-20', coming: [], new: 0, settings: {}, month: { total: 0, usual: 0, categories: [] },
        pace: { days: 31, today: 20, spent: [], usual: [], total: 0, usual_by_now: 0, usual_total: 0 },
        safe: { safe: 40, checking_total: 100, per_day: 10, payday: { date: '2026-12-24' }, short: 0, low: { date: '2026-12-22', balance: 40 },
          leaving_total: 60, cushion: 0, leaving: [], days: [], checking: [{ name: 'Everyday', amount: 100, as_of: old ? OLD : null }] },
        accounts: [ACCOUNT({ as_of: old ? OLD : null }), ACCOUNT({ id: 'b', name: 'Rainy day', role: 'savings', institution_name: 'Contoso' }),
          // Not in net worth's total (Other), so not in its count of old balances.
          ACCOUNT({ id: 'c', name: 'Prepaid', role: 'other', as_of: old ? OLD : null })],
        net_worth: { total: 200, by_owner: {}, history: [] },
      } : { items: [] }));
  render(<MemoryRouter><App /></MemoryRouter>);
};

// The clock stands on Dec 20 2026, or from January these days would carry their year.
beforeEach(() => {
  vi.clearAllMocks();
  resetArrangements();
  vi.useFakeTimers({ toFake: ['Date'], now: new Date(2026, 11, 20, 18) });
});
afterEach(() => { vi.useRealTimers(); });

describe('with a bank not read since Dec 12', () => {
  it('names it under Updated, under Safe to spend, and on its account', async () => {
    show(true);
    expect(await screen.findByText('Not updated: Fabrikam (Dec 12)')).toBeTruthy();
    expect(await screen.findByText(/Starts from an old balance: Everyday \(Dec 12\)/)).toBeTruthy();
    const worth = screen.getByRole('heading', { name: 'Net worth' }).closest('section');
    expect(within(worth).getByText('Counts 1 older balance, dated below')).toBeTruthy();
    expect(within(worth).getByRole('button', { name: /Everyday.*as of Dec 12/ })).toBeTruthy();
    expect(within(worth).getByRole('button', { name: /Rainy day/ }).textContent).not.toMatch(/as of/);
    expect(screen.getByRole('button', { name: 'Sign in' })).toBeTruthy();
  });

  it('a refused Coinbase key goes to Settings, not to a bank’s sign-in', async () => {
    show(true, { source: 'coinbase' });
    expect((await screen.findByRole('link', { name: 'Open Settings' })).getAttribute('href')).toBe('#settings');
    expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull();
  });
});

it('a connection that is gone goes to Settings, where Disconnect is', async () => {
  show(true, { status: 'error', gone: true, status_detail: 'Fabrikam is no longer connected at Plaid.' });
  expect(await screen.findByText('Fabrikam is no longer connected at Plaid.')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Open Settings' }).getAttribute('href')).toBe('#settings');
  expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull();
});

it('says nothing while every bank is current', async () => {
  show(false);
  await screen.findByRole('heading', { name: 'Net worth' });
  expect(screen.queryByText(/Not updated|old balance|older balance|as of/)).toBeNull();
});

it('writes the days', () => {
  expect(asOfDay(OLD)).toBe('Dec 12');
  expect(asOfDay(OLD, new Date(2027, 0, 3))).toBe('Dec 12, 2026');
  expect(asOfDay(null)).toBe('');
  const at = (d) => new Date(2026, 11, d, 12).toISOString();
  expect(asOfList([{ name: 'A', since: at(1) }, { name: 'B', since: at(2) }, { name: 'C', since: at(3) }]))
    .toBe('A (Dec 1), B (Dec 2) and C (Dec 3)');
});
