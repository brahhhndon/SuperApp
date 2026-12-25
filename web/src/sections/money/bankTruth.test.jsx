import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { openLink } from './plaidLink.js';
import useSameBank from './SameBank.jsx';
import NetWorthSheet from './NetWorthSheet.jsx';
import Reconnected from './Reconnected.jsx';

/** A bank connected again (apps/money/relink.py): the question when it can't be told, and what was held. */

const ASK = {
  message: 'This looks like a bank you connected before.',
  options: [{ login_id: 7, name: 'Coastal', accounts: [{ name: 'Everyday', mask: '1234' }], purchases: 12, last: '2026-11-02' }],
};

let opened;
beforeEach(() => {
  globalThis.Plaid = { create: (options) => { opened = options; return { open: () => {}, destroy: () => {} }; } };
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); delete globalThis.Plaid; });

function Page({ onEnd }) {
  const [sheet, choose] = useSameBank();
  return <>{sheet}<button type="button" onClick={() => openLink({ onChoose: choose }).then(onEnd)}>Go</button></>;
}

async function signIn(onEnd) {
  vi.spyOn(money, 'post').mockImplementation(async (path, body) => {
    if (path === '/link/token') return { link_token: 't' };
    return body.choice ? { ok: true, message: 'Connected again.' } : { ok: false, ask: ASK };
  });
  render(<Page onEnd={onEnd} />);
  fireEvent.click(screen.getByText('Go'));
  await waitFor(() => expect(opened).toBeTruthy());
  act(() => {
    opened.onSuccess('public-x', { institution: { name: 'Coastal' },
      accounts: [{ id: 'a', name: 'Everyday', mask: '1234', type: 'depository', subtype: 'checking', extra: 1 }] });
  });
  await screen.findByText('Carry on this one');
}

describe('a bank that may be one connected before', () => {
  it('asks, and carries on the one chosen', async () => {
    const end = vi.fn();
    await signIn(end);
    fireEvent.click(screen.getByText('Carry on this one'));
    await waitFor(() => expect(end).toHaveBeenCalledWith('Connected again.'));
    expect(money.post).toHaveBeenLastCalledWith('/link/exchange', expect.objectContaining({ public_token: 'public-x', choice: 7,
      accounts: [{ id: 'a', name: 'Everyday', mask: '1234', type: 'depository', subtype: 'checking' }] }));
  });

  it('connects nothing when the question is closed', async () => {
    const end = vi.fn();
    await signIn(end);
    fireEvent.keyDown(document.activeElement || document.body, { key: 'Escape' });
    const close = screen.queryByRole('button', { name: /close/i });
    if (close) fireEvent.click(close);
    await waitFor(() => expect(end).toHaveBeenCalledWith(false));
    expect(money.post.mock.calls.filter(([path]) => path === '/link/exchange')).toHaveLength(1);
  });
});

it('shows a held purchase beside the one here, and sends the answer', async () => {
  vi.spyOn(money, 'get').mockResolvedValue({ items: [{ id: 3, date: '2026-11-04', amount: 40, name: 'Corner Books',
    ours: { date: '2026-11-02', amount: 40, name: 'Corner Books', private: false } }] });
  const post = vi.spyOn(money, 'post').mockResolvedValue({ items: [] });
  render(<Reconnected login={{ id: 7, institution_name: 'Coastal', health: { unsure: 1 } }} />);
  fireEvent.click(await screen.findByText('The same one'));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/logins/7/matches/3', { same: true }));
  await waitFor(() => expect(screen.queryByText('The same one')).toBeNull());
});

it('net worth over time does not call a linked account a rise', async () => {
  vi.spyOn(money, 'get').mockResolvedValue({ days: [
    { day: '2026-11-01', total: 5000, me: 5000, new: { total: 5000, me: 5000 }, added: 1 },
    { day: '2026-11-05', total: 25100, me: 25100, new: { total: 20000, me: 20000 }, added: 1 }] });
  render(<NetWorthSheet open onClose={() => {}} />);
  expect(await screen.findByText(/up \$100 since .*not counting accounts added/)).toBeTruthy();
});
