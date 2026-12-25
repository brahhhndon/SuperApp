/**
 * Face ID for private purchases, in the browser (faceid.js).
 *
 * The passkey call is stubbed (jsdom has none); what is checked is what the
 * app owns: the server's options become the bytes WebAuthn wants, the answer
 * goes back as base64url, the unlock rides on the next request as a header,
 * and, the rule Safari enforces, the passkey call happens inside the tap
 * itself, before anything is awaited.
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds, setFolded } from '../../shared/folds.js';
import TransactionSheet from './TransactionSheet.jsx';
import Settings from './Settings.jsx';
import { creationOptions, forgetUnlock, requestOptions, toBytes, toText } from './faceid.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const bytes = (...b) => new Uint8Array(b).buffer;

const UNLOCK = {
  mode: 'unlock',
  options: { challenge: 'AAEC', rpId: 'money.example', userVerification: 'required', timeout: 60000,
    allowCredentials: [{ id: 'AQID', type: 'public-key', transports: ['internal'] }] },
};
const SETUP = {
  mode: 'setup',
  options: { challenge: 'BAUG', rp: { id: 'money.example', name: 'SuperApp' },
    user: { id: 'c3VwZXI', name: 'Money', displayName: 'SuperApp Money' }, pubKeyCredParams: [{ type: 'public-key', alg: -7 }],
    excludeCredentials: [], authenticatorSelection: { userVerification: 'required' } },
};

const asserted = {
  id: 'AQID', rawId: bytes(1, 2, 3), type: 'public-key', authenticatorAttachment: 'platform',
  response: { clientDataJSON: bytes(123, 125), authenticatorData: bytes(9, 9), signature: bytes(255, 254, 253), userHandle: null },
  getClientExtensionResults: () => ({}),
};
const created = {
  id: 'BwgJ', rawId: bytes(7, 8, 9), type: 'public-key', authenticatorAttachment: 'platform',
  response: { clientDataJSON: bytes(123, 125), attestationObject: bytes(161, 0), getTransports: () => ['internal', 'hybrid'] },
  getClientExtensionResults: () => ({}),
};

const PRIVATE_TX = {
  id: 't2', date: '2026-10-21', amount: 186, name: 'Christmas present', private: true, private_label: 'Christmas present',
  kind: 'spend', category: 'gifts', category_name: 'Gifts', category_source: 'you', account_name: 'Card', account_mask: '1004',
  pending: 0, note: '', shared: 0,
};

let get;
let create;

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  forgetUnlock();
  get = vi.fn().mockResolvedValue(asserted);
  create = vi.fn().mockResolvedValue(created);
  vi.stubGlobal('PublicKeyCredential', function PublicKeyCredential() {});
  Object.defineProperty(window, 'isSecureContext', { value: true, configurable: true });
  Object.defineProperty(navigator, 'credentials', { value: { get, create }, configurable: true });
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/categories' ? { items: [] } : path === '/labels' ? { items: [] } : { id: 't2', merchant_name: 'Catbird', note: '' }));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('bytes', () => {
  it('turns base64url into bytes and back, at every padding', () => {
    for (let n = 0; n < 7; n += 1) {
      const raw = Uint8Array.from({ length: n }, (_, i) => 250 - i * 3);
      expect(Array.from(toBytes(toText(raw.buffer)))).toEqual(Array.from(raw));
      expect(toText(raw.buffer)).not.toMatch(/[+/=]/);
    }
    expect(Array.from(toBytes('-_8'))).toEqual([251, 255]);
  });

  it('gives WebAuthn bytes where the server sent text', () => {
    const req = requestOptions(UNLOCK.options);
    expect(Array.from(req.challenge)).toEqual([0, 1, 2]);
    expect(Array.from(req.allowCredentials[0].id)).toEqual([1, 2, 3]);
    expect(req.userVerification).toBe('required');
    const make = creationOptions(SETUP.options);
    expect(Array.from(make.challenge)).toEqual([4, 5, 6]);
    expect(new TextDecoder().decode(make.user.id)).toBe('super');
  });
});

describe('Show the shop', () => {
  const open = async (ready) => {
    money.post.mockImplementation((path) => Promise.resolve(
      path === '/face-id/begin' ? ready : { token: 'tok-1', seconds: 300 }));
    render(<MemoryRouter><TransactionSheet tx={PRIVATE_TX} onClose={() => {}} onChanged={() => {}} /></MemoryRouter>);
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/face-id/begin', {}));
    await act(async () => {});
  };

  it('goes to Face ID in the tap itself, then sends the unlock with the request', async () => {
    await open(UNLOCK);
    fireEvent.click(screen.getByRole('button', { name: 'Show the shop' }));
    // Nothing awaited first: Safari refuses a passkey call that comes later.
    expect(get).toHaveBeenCalledTimes(1);
    expect(Array.from(get.mock.calls[0][0].publicKey.challenge)).toEqual([0, 1, 2]);
    await screen.findByText('Catbird');
    const [, answer] = money.post.mock.calls.find(([path]) => path === '/face-id/unlock');
    expect(answer.credential).toMatchObject({ id: 'AQID', rawId: 'AQID', type: 'public-key',
      response: { signature: '__79', authenticatorData: 'CQk', clientDataJSON: 'e30', userHandle: null } });
    expect(money.get).toHaveBeenCalledWith('/transactions/t2/unlocked', { keep: false, headers: { 'X-Money-Unlock': 'tok-1' } });
  });

  it('takes the name off the screen when the unlock ends', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      await open(UNLOCK);
      fireEvent.click(screen.getByRole('button', { name: 'Show the shop' }));
      await screen.findByText('Catbird');
      await act(async () => {});
      act(() => { vi.advanceTimersByTime(296000); });
      await waitFor(() => expect(screen.queryByText('Catbird')).toBeNull());
    } finally {
      vi.useRealTimers();
    }
  });

  it('and when the app leaves the screen', async () => {
    const state = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
    try {
      await open(UNLOCK);
      fireEvent.click(screen.getByRole('button', { name: 'Show the shop' }));
      await screen.findByText('Catbird');
      await act(async () => {});
      state.mockReturnValue('hidden');
      act(() => { document.dispatchEvent(new Event('visibilitychange')); });
      await waitFor(() => expect(screen.queryByText('Catbird')).toBeNull());
    } finally {
      state.mockRestore();
    }
  });

  it('at another address, does not say to add this device from one that has it', async () => {
    await open({ mode: 'elsewhere', hosts: ['money.example'], devices: [{ name: 'iPhone', created_at: '2026-11-01T15:00:00Z' }] });
    expect(screen.queryByText(/add this one from a device that has it/)).toBeNull();
  });

  it('the first time, sets Face ID up in the same tap', async () => {
    await open(SETUP);
    // Found before the tap, not read at once: the line is drawn a render after the options arrive
    // (the late-effects run, Nov 20). The tap itself stays synchronous, for Safari's gesture rule.
    expect(await screen.findByText(/The first time, this sets up Face ID/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Show the shop' }));
    expect(create).toHaveBeenCalledTimes(1);
    expect(get).not.toHaveBeenCalled();
    await screen.findByText('Catbird');
    const [, answer] = money.post.mock.calls.find(([path]) => path === '/face-id/register');
    expect(answer.credential.response).toMatchObject({ attestationObject: 'oQA', transports: ['internal', 'hybrid'] });
  });

  it('says so when Face ID is cancelled, and shows nothing', async () => {
    get.mockRejectedValue(Object.assign(new Error('cancelled'), { name: 'NotAllowedError' }));
    await open(UNLOCK);
    fireEvent.click(screen.getByRole('button', { name: 'Show the shop' }));
    expect(await screen.findByText(/Face ID didn’t finish/)).toBeTruthy();
    expect(money.get).not.toHaveBeenCalledWith('/transactions/t2/unlocked', expect.anything());
  });

  it('making it ordinary takes Face ID too', async () => {
    money.del.mockResolvedValue({ ...PRIVATE_TX, private: false });
    await open(UNLOCK);
    fireEvent.click(screen.getByRole('button', { name: 'Make it ordinary' }));
    expect(get).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(money.del).toHaveBeenCalledWith('/transactions/t2/private',
      { headers: { 'X-Money-Unlock': 'tok-1' } }));
  });

  it('shows the server’s reason when a passkey answered without Face ID', async () => {
    const { ApiError } = await import('../../shared/api.js');
    const why = 'That passkey answered without Face ID or a fingerprint, so Money can’t use it.';
    await open(UNLOCK);
    money.post.mockImplementation((path) => (path === '/face-id/unlock'
      ? Promise.reject(new ApiError(why, 400, { detail: why })) : Promise.resolve(UNLOCK)));
    fireEvent.click(screen.getByRole('button', { name: 'Show the shop' }));
    expect(await screen.findByText(why)).toBeTruthy();
  });

  it('names the address Face ID was set up at, when this is another', async () => {
    await open({ mode: 'elsewhere', hosts: ['money.example'] });
    fireEvent.click(screen.getByRole('button', { name: 'Show the shop' }));
    expect(await screen.findByText(/set up at money.example/)).toBeTruthy();
    expect(get).not.toHaveBeenCalled();
  });
});

describe('Settings', () => {
  const SET = {
    '/settings': { cushion: '500', payday: 'auto', face_id: 'on', claude_joint: 'off' },
    '/overview': { accounts: [] },
    '/status': { logins: [] },
    '/categories': { items: [] },
    '/heads-up': { items: [] },
    '/private-shops': { locked: true, count: 1, items: [] },
    '/face-id': { on: true, devices: [{ id: 'AQID', name: 'iPhone', rp_id: 'money.example', backed_up: 1,
      created_at: '2026-11-01T15:00:00Z', used_at: null }] },
  };

  beforeEach(() => {
    money.get.mockImplementation((path, opts) => Promise.resolve(
      path === '/private-shops' && opts?.headers
        ? { locked: false, count: 1, items: [{ merchant_key: 'n:catbird', shop: 'Catbird', label: 'Christmas present' }] }
        : SET[path]));
    money.post.mockImplementation((path) => Promise.resolve(
      path === '/face-id/begin' ? UNLOCK : { token: 'tok-2', seconds: 300 }));
    money.patch.mockResolvedValue({});
  });

  it('says what removing the only device leaves open', async () => {
    render(<MemoryRouter><Settings /></MemoryRouter>);
    expect(await screen.findByText(/This is the only one. Remove it and private shops aren’t protected/)).toBeTruthy();
  });

  it('lists the device, and turning Face ID off takes Face ID', async () => {
    render(<MemoryRouter><Settings /></MemoryRouter>);
    expect(await screen.findByText('iPhone')).toBeTruthy();
    expect(screen.getByText(/synced to your other devices/)).toBeTruthy();
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/face-id/begin', {}));
    await act(async () => {});
    fireEvent.click(screen.getByRole('switch', { name: /Face ID to show/ }));
    expect(get).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(money.patch).toHaveBeenCalledWith('/settings', { face_id: 'off' },
      { headers: { 'X-Money-Unlock': 'tok-2' } }));
  });

  it('asks the server for Face ID once as Settings opens, however many buttons may need it (Nov 9)', async () => {
    setFolded('money:changes-private', false);
    money.get.mockImplementation((path) => Promise.resolve(path === '/changes'
      ? { locked: true, count: 1, groups: [{ id: 'private', title: 'Private', count: 1,
        parts: [{ id: 'shops', title: 'Every purchase from this shop', count: 1, items: [], hidden: 0 }] }] }
      : SET[path]));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    expect(await screen.findByText('iPhone')).toBeTruthy();
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/face-id/begin', {}));
    await act(async () => { await new Promise((r) => { setTimeout(r, 50); }); });
    expect(money.post.mock.calls.filter(([path]) => path === '/face-id/begin')).toHaveLength(1);
  });

  it('stops keeping a shop private from the list: Face ID first, the choice, then Undo', async () => {
    money.post.mockImplementation((path) => Promise.resolve(
      path === '/face-id/begin' ? { ...UNLOCK, devices: [{ name: 'iPhone', created_at: '2026-11-01T15:00:00Z', backed_up: 1 }] }
        : path === '/private-shops/stop' ? { ok: true, made_ordinary: 2, still_private: 0, undo: 90 }
          : { token: 'tok-2', seconds: 300 }));
    money.get.mockImplementation((path, opts) => Promise.resolve(
      path === '/private-shops' && opts?.headers
        ? { locked: false, count: 1, items: [{ merchant_key: 'n:catbird', shop: 'Catbird', label: 'Christmas present',
          count: 3, because: 2, on_list: true, rule_id: null }] }
        : SET[path]));
    render(<MemoryRouter><Settings /></MemoryRouter>);
    expect(await screen.findByText(/Face ID for Money is set up on: iPhone/)).toBeTruthy();
    fireEvent.click(await screen.findByRole('button', { name: 'Always-private shops 1' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Show their names' }, { timeout: 5000 }));
    fireEvent.click(await screen.findByRole('button', { name: 'Stop keeping Catbird private' }));
    const ask = screen.getByRole('group', { name: 'Stop keeping Catbird private?' });
    const both = within(ask).getByRole('switch', { name: 'Also show its 2 purchases private only because of the shop' });
    expect(both.checked).toBe(true);
    fireEvent.click(within(ask).getByRole('button', { name: 'Stop keeping it private' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/private-shops/stop',
      { merchant_key: 'n:catbird', ordinary: true }, { headers: { 'X-Money-Unlock': 'tok-2' } }));
    expect(await screen.findByText('Catbird isn’t kept private any more; 2 purchases show it again')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/transactions/batch/undo', { undo: 90 }));
    expect(await screen.findByText('Kept private again: shows as “Christmas present”')).toBeTruthy();
    expect(screen.queryByText('Catbird')).toBeNull();
  });

  it('names the always-private shops only after Face ID', async () => {
    render(<MemoryRouter><Settings /></MemoryRouter>);
    expect(await screen.findByText(/1 shop is always private, named behind Face ID/)).toBeTruthy();
    expect(screen.queryByText('Catbird')).toBeNull();
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/face-id/begin', {}));
    await act(async () => {});
    // The list starts folded, saying how many and no name.
    const shops = screen.getByRole('button', { name: 'Always-private shops 1' });
    expect(shops.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByRole('button', { name: 'Show their names' })).toBeNull();
    fireEvent.click(shops);
    fireEvent.click(await screen.findByRole('button', { name: 'Show their names' }, { timeout: 5000 }));
    expect(get).toHaveBeenCalledTimes(1);
    expect(await screen.findByText('Catbird')).toBeTruthy();
    expect(screen.getByText('Shows as “Christmas present”')).toBeTruthy();
    // Folded again, the names are forgotten: the next look takes Face ID.
    fireEvent.click(shops);
    expect(screen.queryByText('Catbird')).toBeNull();
    fireEvent.click(shops);
    expect(screen.queryByText('Catbird')).toBeNull();
    expect(screen.getByRole('button', { name: 'Show their names' })).toBeTruthy();
  });
});
