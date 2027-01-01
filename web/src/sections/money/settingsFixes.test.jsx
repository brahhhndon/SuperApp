/**
 * Settings' saves (review, Nov 15 2026): a category target typed "$600" or
 * "1,200" is an amount, not a cleared target; Sign in again with Plaid's
 * window closed says nothing; a refused heads-up keeps what was typed; and
 * Next payday saves only a change.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import Settings from './Settings.jsx';
import * as link from './plaidLink.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const SET = {
  '/settings': { cushion: '500', payday: 'auto', face_id: 'off' },
  '/overview': { accounts: [] },
  '/status': { plaid: { ready: true }, vault: { ready: true }, logins: [
    { id: 4, institution_name: 'Chase', source: 'plaid', kind: 'bank', status: 'reconnect' }] },
  '/categories': { items: [{ id: 'groceries', name: 'Groceries', kind: 'spend', target: 600, rollover: 1 }] },
  '/heads-up': { items: [] },
  '/private-shops': { locked: true, count: 0, items: [] },
};

beforeEach(() => {
  vi.clearAllMocks();
  money.get.mockImplementation((path) => Promise.resolve(SET[path] ?? { items: [] }));
  money.patch.mockResolvedValue({});
});

const open = async () => {
  render(<MemoryRouter><Settings /></MemoryRouter>);
  return screen.findByLabelText('Groceries');
};

describe('a connection', () => {
  const withLogin = async (login) => {
    money.get.mockImplementation((path) => Promise.resolve(path === '/status'
      ? { ...SET['/status'], logins: [{ id: 4, institution_name: 'Fabrikam', source: 'plaid', kind: 'bank', ...login }] }
      : SET[path] ?? { items: [] }));
    await open();
    return screen.getByText('Fabrikam').closest('li');
  };

  it('that no longer exists offers only Disconnect: a sign-in can’t mend it', async () => {
    const row = await withLogin({ status: 'error', gone: true, status_detail: 'Fabrikam is no longer connected at Plaid.' });
    expect(row.textContent).toContain('no longer connected at Plaid');
    expect([...row.querySelectorAll('button')].map((b) => b.textContent)).toEqual(['Disconnect']);
  });

  it('says when the bank was read, not when Money asked', async () => {
    const row = await withLogin({ status: 'ok', synced_at: '2026-12-20T17:00:00Z', read_at: '2026-12-12T17:00:00Z' });
    expect(row.textContent).toMatch(/Last read .*Dec 12/);
    expect(row.textContent).not.toContain('Dec 20');
  });
});

describe('a category target', () => {
  it('reads "1,200" and "$600" as amounts', async () => {
    const box = await open();
    fireEvent.change(box, { target: { value: '1,200' } });
    fireEvent.blur(box);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/categories/groceries', { target: 1200 }));
    money.patch.mockClear();
    fireEvent.change(box, { target: { value: '$600' } });
    fireEvent.blur(box);
    await new Promise((ok) => { setTimeout(ok, 10); });
    expect(money.patch).not.toHaveBeenCalled();             // $600 is what it already is
  });

  it('refuses words, under the field, rather than clearing the target', async () => {
    const box = await open();
    fireEvent.change(box, { target: { value: 'six hundred' } });
    fireEvent.blur(box);
    expect((await screen.findByRole('alert')).textContent).toMatch(/A target is a dollar amount/);
    expect(money.patch).not.toHaveBeenCalledWith('/categories/groceries', expect.anything());
    expect(screen.queryByText('Groceries: target saved')).toBeNull();
  });

  it('empty still means no target', async () => {
    const box = await open();
    fireEvent.change(box, { target: { value: '' } });
    fireEvent.blur(box);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/categories/groceries', { target: null }));
  });
});

describe('Sign in again', () => {
  it('closing Plaid’s window says nothing', async () => {
    const spy = vi.spyOn(link, 'openLink').mockResolvedValue(false);
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Sign in again' }));
    await waitFor(() => expect(spy).toHaveBeenCalled());
    await new Promise((ok) => { setTimeout(ok, 10); });
    expect(screen.queryByText('Signed in again')).toBeNull();
    expect(screen.queryByRole('alert')).toBeNull();
    spy.mockRestore();
  });
});

describe('Something private coming?', () => {
  it('a refused heads-up keeps what was typed', async () => {
    money.post.mockRejectedValue(new Error('Offline'));
    await open();
    fireEvent.change(screen.getByLabelText('About'), { target: { value: '300' } });
    fireEvent.change(screen.getByLabelText('Shows as'), { target: { value: 'Anniversary dinner' } });
    fireEvent.click(screen.getByRole('button', { name: 'Expect it' }));
    expect(await screen.findByText('Offline')).toBeTruthy();
    expect(screen.getByLabelText('About').value).toBe('300');
    expect(screen.getByLabelText('Shows as').value).toBe('Anniversary dinner');
  });
});

describe('Next payday', () => {
  it('saves only a change', async () => {
    await open();
    const day = screen.getByLabelText(/^Next payday/);
    fireEvent.blur(day);
    await new Promise((ok) => { setTimeout(ok, 10); });
    expect(money.patch).not.toHaveBeenCalledWith('/settings', expect.anything());
    fireEvent.change(day, { target: { value: '2026-11-20' } });
    fireEvent.blur(day);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/settings', { payday: '2026-11-20' }));
  });
});

// Review Nov 20 (L4): "$1,000" was refused by the server, and an emptied field saved a $0 cushion.
describe('the cushion', () => {
  it('reads "$1,000" as an amount', async () => {
    await open();
    const box = screen.getByLabelText('Cushion kept back');
    fireEvent.change(box, { target: { value: '$1,000' } });
    fireEvent.blur(box);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/settings', { cushion: '1000' }));
  });

  it('refuses an emptied field, under it, rather than saving $0', async () => {
    await open();
    const box = screen.getByLabelText('Cushion kept back');
    fireEvent.change(box, { target: { value: '' } });
    fireEvent.blur(box);
    expect((await screen.findByRole('alert')).textContent).toMatch(/The cushion is a dollar amount/);
    expect(money.patch).not.toHaveBeenCalledWith('/settings', expect.objectContaining({ cushion: expect.anything() }));
    expect(screen.queryByText('Cushion saved')).toBeNull();
  });
});
