/**
 * "This repeats" on a purchase (2026-11-06: "How can I easily mark
 * an Activity entry as recurring?"), and several a shop (gameplan item 15:
 * Amazon Prime beside ordinary Amazon orders, with a range and a window).
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import TransactionSheet from './TransactionSheet.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const TX = {
  id: 't1', date: '2026-10-28', amount: 185, name: 'EQUINOX', merchant_name: 'Equinox', kind: 'spend',
  category: 'personal_care', category_name: 'Personal care', category_source: 'bank', category_reason: '',
  guess: 0, account_name: 'Amex', account_mask: '1004', private: false, pending: 0, note: '', shared: 0,
};
const STREAM = { id: 7, cadence: 'monthly', kind: 'subscription', next_date: '2026-11-28', status: 'established',
  answer: 'yes', average: 185, source: 'you' };

let repeats;
beforeEach(() => {
  vi.clearAllMocks();
  repeats = { stream: null, suggested: 'semimonthly' };
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: [{ id: 'personal_care', name: 'Personal care', kind: 'spend' },
      { id: 'bills', name: 'Bills', kind: 'bills' }, { id: 'phone', name: 'Phone', kind: 'bills', parent: 'bills' }] }
      : path === '/labels' ? { items: [] }
        : path.endsWith('/repeats') ? repeats : path.endsWith('/rule') ? { rule: null } : {}));
});

const sheet = (tx = TX) => render(<MemoryRouter><TransactionSheet tx={tx} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);
// The Repeats row (2026-11-08): "No" or how often, and it opens in place.
const row = (value) => screen.findByRole('button', { name: `Repeats, ${value}` });

describe('This repeats', () => {
  it('adds the shop to Recurring as often as it seems to come, and Undo sends back what was there', async () => {
    const UNDO = { stream_id: 7, created: true, before: null };
    money.post.mockImplementation((path) => Promise.resolve(path.endsWith('/undo')
      ? { stream: null, others: [], suggested: 'semimonthly' }
      : { stream: { ...STREAM, cadence: 'semimonthly', next_date: '2026-11-15' }, suggested: 'semimonthly', undo: UNDO }));
    sheet();
    fireEvent.click(await row('No'));
    expect(screen.getByLabelText('How often').value).toBe('semimonthly');
    fireEvent.change(screen.getByLabelText('How often'), { target: { value: 'monthly' } });
    fireEvent.click(screen.getByRole('button', { name: 'Bill' }));
    expect(screen.getByRole('button', { name: 'Bill' }).getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/t1/repeats', { cadence: 'monthly', kind: 'bill' }));
    expect((await screen.findByText(/^Added to Recurring/)).textContent).toContain('Added to Recurring: twice a month, next about Sun Nov 15');
    // Saved, the row closes and says how often.
    expect(await row('Twice a month')).toBeTruthy();
    expect(screen.queryByLabelText('How often')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenLastCalledWith('/transactions/t1/repeats/undo', UNDO));
    expect(money.del).not.toHaveBeenCalled();
    expect(await row('No')).toBeTruthy();
  });

  it('says how often one in Recurring comes, and Not recurring takes it out with an Undo', async () => {
    repeats = { stream: STREAM, suggested: 'monthly' };
    money.del.mockResolvedValue({ stream: { ...STREAM, answer: 'not_one' }, suggested: 'monthly' });
    money.patch.mockResolvedValue({ ok: true });
    sheet();
    fireEvent.click(await row('Every month'));
    expect(await screen.findByText('Every month, next about Sat Nov 28, in Recurring as a subscription.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Not recurring' }));
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/transactions/t1/repeats'));
    expect(await row('No')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/recurring/7', { answer: 'yes' }));
  });

  it('a bill by its category starts as a bill; money coming in has no Repeats', async () => {
    sheet({ ...TX, category: 'bills' });
    await screen.findByRole('button', { name: /^Category, Bills/ });
    fireEvent.click(await row('No'));
    expect(screen.getByRole('button', { name: 'Bill' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('a purchase filed under one of Bills’ types starts as a bill too', async () => {
    sheet({ ...TX, category: 'phone' });
    await screen.findByRole('button', { name: 'Category, Bills › Phone' });
    fireEvent.click(await row('No'));
    expect(screen.getByRole('button', { name: 'Bill' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('is not offered on a refund', async () => {
    sheet({ ...TX, kind: 'refund', amount: -40 });
    await screen.findByText('Category');
    expect(screen.queryByRole('button', { name: /^Repeats/ })).toBeNull();
    expect(money.get).not.toHaveBeenCalledWith('/transactions/t1/repeats');
  });
});

const WINDOWS = { weekly: 1, biweekly: 2, semimonthly: 3, monthly: 5, yearly: 12 };
const ORDER = { ...TX, id: 't2', amount: 20, name: 'AMZN MKTP US*7Y1', merchant_name: 'Amazon', category: 'shopping' };
const PRIME = { ...STREAM, id: 8, average: 14.99, last_amount: 14.99, variable: 0, next_date: '2026-11-23' };

describe('Several a shop', () => {
  it('an order at a shop with a stream offers another one, with a range and a window under More', async () => {
    repeats = { stream: null, others: [PRIME], suggested: 'monthly', windows: WINDOWS };
    money.post.mockResolvedValue({ stream: { ...STREAM, id: 9, average: 20, last_amount: 20 }, others: [PRIME],
      suggested: 'monthly', windows: WINDOWS });
    sheet(ORDER);
    fireEvent.click(await row('No'));
    expect(await screen.findByText('From this shop, already in Recurring: $14.99 every month.')).toBeTruthy();
    expect(screen.getByText('Another one from this shop')).toBeTruthy();

    const more = screen.getByRole('button', { name: 'More' });
    expect(more.getAttribute('aria-expanded')).toBe('false');
    fireEvent.click(more);
    expect(screen.getByRole('button', { name: 'Less' }).getAttribute('aria-expanded')).toBe('true');
    expect(screen.getByLabelText('Amount from ($)').value).toBe('19.00');
    expect(screen.getByLabelText('Amount to ($)').value).toBe('21.00');
    const within = screen.getByLabelText('Within how many days of its date');
    expect(within.value).toBe('5');
    // The window follows the rhythm until you set it yourself.
    fireEvent.change(screen.getByLabelText('How often'), { target: { value: 'weekly' } });
    expect(within.value).toBe('1');
    fireEvent.change(within, { target: { value: '2' } });
    fireEvent.change(screen.getByLabelText('How often'), { target: { value: 'monthly' } });
    expect(within.value).toBe('2');
    fireEvent.change(screen.getByLabelText('Amount from ($)'), { target: { value: '$18.50' } });

    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/t2/repeats', {
      cadence: 'monthly', kind: 'subscription', amount_min: 18.5, amount_max: 21, day_window: 2 }));
    expect((await screen.findByText(/^Added to Recurring/)).textContent).toContain('every month');
    fireEvent.click(await row('Every month'));
    expect(screen.getByText('Also from this shop: $14.99 every month.')).toBeTruthy();
  });

  it('a field emptied under More means the usual, not 0', async () => {
    repeats = { stream: null, others: [], suggested: 'monthly', windows: WINDOWS };
    money.post.mockResolvedValue({ stream: { ...STREAM, id: 9 }, others: [], suggested: 'monthly', windows: WINDOWS });
    sheet(ORDER);
    fireEvent.click(await row('No'));
    fireEvent.click(screen.getByRole('button', { name: 'More' }));
    fireEvent.change(screen.getByLabelText('Within how many days of its date'), { target: { value: '' } });
    fireEvent.change(screen.getByLabelText('Amount from ($)'), { target: { value: ' ' } });
    fireEvent.change(screen.getByLabelText('Amount to ($)'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/t2/repeats', {
      cadence: 'monthly', kind: 'subscription', amount_min: null, amount_max: null, day_window: null }));
  });

  it('a charge of one stream says so and names the shop’s others by amount, without offering another', async () => {
    const music = { ...PRIME, id: 10, average: 10.99, last_amount: 10.99 };
    const gone = { ...PRIME, id: 11, answer: 'not_one' };
    repeats = { stream: PRIME, others: [music, gone], suggested: 'monthly', windows: WINDOWS };
    sheet({ ...ORDER, amount: 14.99 });
    fireEvent.click(await row('Every month'));
    expect(await screen.findByText('Every month, next about Mon Nov 23, in Recurring as a subscription.')).toBeTruthy();
    expect(screen.getByText('Also from this shop: $10.99 every month.')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Not recurring' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Another one from this shop' })).toBeNull();
  });

  it('a found one you had called not recurring: This repeats changes it, and Undo puts it back as it was', async () => {
    const found = { ...PRIME, source: 'found', answer: 'not_one' };
    const UNDO = { stream_id: 8, created: false, before: { source: 'found', answer: 'not_one', cadence: 'monthly' } };
    repeats = { stream: found, others: [], suggested: 'monthly', windows: WINDOWS };
    money.post.mockImplementation((path) => Promise.resolve(path.endsWith('/undo')
      ? { stream: found, others: [], suggested: 'monthly', windows: WINDOWS }
      : { stream: { ...found, source: 'you', answer: 'yes', kind: 'bill' }, others: [], suggested: 'monthly',
        windows: WINDOWS, undo: UNDO }));
    sheet({ ...ORDER, amount: 14.99 });
    fireEvent.click(await row('No'));
    fireEvent.click(screen.getByRole('button', { name: 'Bill' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    fireEvent.click(await row('Every month'));
    expect(screen.getByRole('button', { name: 'Not recurring' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenLastCalledWith('/transactions/t2/repeats/undo', UNDO));
    expect(await row('No')).toBeTruthy();
    expect(money.del).not.toHaveBeenCalled();
  });
});
