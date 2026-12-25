import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import Settings from './Settings.jsx';

/** What Settings says of a bank Plaid still has, and of an account two people linked (relink.py). */

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const SET = {
  '/settings': { cushion: '500', payday: 'auto', face_id: 'off' },
  '/overview': { accounts: [{ id: 'a', name: 'Everyday', mask: '1234', role: 'checking', owner: 'me', hidden: 0,
    institution_name: 'Coastal', may_be: { name: 'Joint checking', institution_name: 'Coastal' } }] },
  '/status': { plaid: { ready: true }, vault: { ready: true },
    logins: [{ id: 4, institution_name: 'Coastal', source: 'plaid', kind: 'bank', status: 'ok' }],
    ending: [{ id: 9, name: 'Harbor', unreadable: true }, { id: 10, name: 'Rowan', unreadable: false }] },
  '/categories': { items: [] }, '/heads-up': { items: [] }, '/private-shops': { locked: true, count: 0, items: [] },
};

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  money.get.mockImplementation((path) => Promise.resolve(SET[path] ?? { items: [] }));
  money.patch.mockResolvedValue({});
  money.post.mockResolvedValue({});
  render(<MemoryRouter><Settings /></MemoryRouter>);
});

it('says when Plaid was not told of a disconnect', async () => {
  globalThis.confirm = () => true;
  money.del.mockResolvedValue({ ok: true, plaid: 'later', message: 'Plaid could not be told yet.' });
  fireEvent.click(await screen.findByRole('button', { name: 'Disconnect' }));
  expect(await screen.findByText('Plaid could not be told yet.')).toBeTruthy();
});

it('lists the ones Plaid still has, and only the one he must end himself has a button', async () => {
  expect(await screen.findByText(/until you end it at my.plaid.com/)).toBeTruthy();
  expect(screen.getByText(/tries again with every sync/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'I ended it' }));
  await waitFor(() => expect(money.post).toHaveBeenCalledWith('/ending/9/done', {}));
});

it('lets him count an account linked by both once', async () => {
  const fold = await screen.findByRole('button', { name: /^Accounts/ });
  if (fold.getAttribute('aria-expanded') === 'false') fireEvent.click(fold);
  fireEvent.click(await screen.findByRole('button', { name: 'Count it once' }));
  await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/accounts/a', { same_account: true }));
});
