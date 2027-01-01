/**
 * A bank that signs in with OAuth leaves the app and comes back to Money at
 * PLAID_REDIRECT_URI with ?oauth_state_id= (review, Nov 15 2026): the link
 * token is kept across the trip, and Money's start finishes the connection
 * with Plaid's receivedRedirectUri.
 */
import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { viewerStorage } from '../../shared/viewer.js';
import MoneyApp from './App.jsx';
import { openLink, resumeLink, returningFromBank } from './plaidLink.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const BACK = 'https://app.example/money?oauth_state_id=st-1';
const REFUSED = [{ error_code: 'X', error_message: 'the bank said no' }, { link_session_id: 'session-1', request_id: 'req-1' }];
let made;
let finish;

beforeEach(() => {
  vi.clearAllMocks();
  made = [];
  finish = 'success';
  globalThis.Plaid = {
    create: (o) => {
      made.push(o);
      return {
        // The first window leaves for the bank and never answers; a resumed one finishes.
        open: () => { if (o.receivedRedirectUri) (finish === 'success' ? o.onSuccess('public-x', { institution: { name: 'Amex' } }) : o.onExit(...(finish === 'refused' ? REFUSED : [null]))); },
        destroy: () => {},
      };
    },
  };
  money.post.mockImplementation((path) => Promise.resolve(path === '/link/token' ? { link_token: 'link-1' } : { ok: true }));
});
afterEach(() => {
  delete globalThis.Plaid;
  viewerStorage()?.removeItem('money.plaid-return');
});

describe('the OAuth return', () => {
  it('knows a return by its oauth_state_id', () => {
    expect(returningFromBank('?oauth_state_id=st-1')).toBe(true);
    expect(returningFromBank('?month=2026-11')).toBe(false);
  });

  it('keeps the link token across the redirect and finishes a new connection with it', async () => {
    openLink({ kind: 'bank' });                      // the page leaves for the bank here
    await waitFor(() => expect(made).toHaveLength(1));
    const onDone = vi.fn();
    expect(await resumeLink({ href: BACK, onDone })).toBe(true);
    expect(made[1]).toMatchObject({ token: 'link-1', receivedRedirectUri: BACK });
    expect(money.post).toHaveBeenCalledWith('/link/exchange', { public_token: 'public-x', kind: 'bank', institution: { name: 'Amex' }, accounts: [] });
    expect(onDone).toHaveBeenCalled();
    // Used once: a reload of the same address has nothing to finish.
    await expect(resumeLink({ href: BACK })).rejects.toThrow(/no longer has the connection/);
  });

  it('a sign-in again is marked reconnected, Choose accounts included, and exchanges no token', async () => {
    openLink({ loginId: 4, chooseAccounts: true });
    await waitFor(() => expect(made).toHaveLength(1));
    expect(await resumeLink({ href: BACK })).toBe(true);
    expect(money.post).toHaveBeenCalledWith('/logins/4/reconnected', { choose_accounts: true });
    expect(money.post).not.toHaveBeenCalledWith('/link/exchange', expect.anything());
  });

  it('a refusal keeps the number Plaid’s support asks for', async () => {
    openLink({ kind: 'bank' });
    await waitFor(() => expect(made).toHaveLength(1));
    finish = 'refused';
    await expect(resumeLink({ href: BACK })).rejects.toThrow('the bank said no (Plaid reference session-1)');
  });

  it('an address that is not a return does nothing', async () => {
    expect(await resumeLink({ href: 'https://app.example/money' })).toBeNull();
    expect(made).toHaveLength(0);
  });
});

describe('Money, opened at the return address', () => {
  const Where = () => { const l = useLocation(); return <output data-testid="where">{l.search}</output>; };

  it('finishes the connection, reads again and takes the query off the address', async () => {
    openLink({ kind: 'bank' });
    await waitFor(() => expect(made).toHaveLength(1));
    money.get.mockImplementation((path) => (path === '/status'
      ? Promise.resolve({ plaid: { ready: true }, vault: { ready: true }, logins: [], connected: false })
      : new Promise(() => {})));
    render(<MemoryRouter initialEntries={['/money?oauth_state_id=st-1']}><MoneyApp /><Where /></MemoryRouter>);
    await waitFor(() => expect(made).toHaveLength(2));
    expect(made[1].token).toBe('link-1');
    expect(made[1].receivedRedirectUri).toContain('oauth_state_id=st-1');
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/link/exchange', expect.anything()));
    expect(await screen.findByText('Connected')).toBeTruthy();
    expect(screen.getByTestId('where').textContent).toBe('');
  });
});
