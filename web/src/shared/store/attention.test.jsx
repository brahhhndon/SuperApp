/**
 * Needs-you on the device (phase 2.7): one list from the server and the
 * device, the bell that opens it, the Now banner, and the badge.
 */
import { act as reactAct, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Bell, { NowBanner, NowBannerView } from '../Bell.jsx';
import { NeedsList } from '../NeedsList.jsx';
import { ConnectionBannerView } from '../ConnectionBanner.jsx';
import { __testing, clearLocal, merge, raiseLocal, setBadge } from './attention.js';

const json = (body, status = 200) => ({
  ok: status < 300, status, statusText: '', headers: { get: () => 'application/json' },
  json: async () => body, clone() { return this; },
});

const SERVER = {
  items: [
    { id: 't1', level: 'today', section: 'trip', title: 'Cancel by today: Handshake', detail: '', actions: [{ label: 'Open the trip', href: '/trip#book' }] },
    { id: 'c1', level: 'today', section: 'sync', title: 'Status changed in the app and in Notion', detail: 'In the app: Been. In Notion: Booked.',
      actions: [{ label: 'Keep mine', op: 'conflict', id: 'x', keep: 'ours' }, { label: "Keep Notion's", op: 'conflict', id: 'x', keep: 'theirs' }] },
    { id: 'f1', level: 'fyi', section: 'sync', title: 'An edit did not reach Notion', detail: '', actions: [] },
  ],
};

afterEach(() => { __testing.reset(); });

function shell(path = '/') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Bell />
      <NowBanner />
      <Routes>
        <Route path="/" element={<p>Home</p>} />
        <Route path="/trip" element={<p>The trip</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('the list', () => {
  it('puts Now first and counts the badge from Now only', () => {
    raiseLocal({ id: 'cook-timer', level: 'now', section: 'kitchen', title: 'Timer done' });
    const merged = merge(SERVER, [{ id: 'cook-timer', level: 'now', title: 'Timer done', actions: [] }]);
    expect(merged.items[0].id).toBe('cook-timer');
    expect(merged.counts).toEqual({ now: 1, today: 2, fyi: 1 });
    expect(merged.badge).toBe(1);
  });

  it('sets the app badge to the Now count, and clears it at zero', () => {
    const nav = { setAppBadge: vi.fn(async () => {}), clearAppBadge: vi.fn(async () => {}) };
    setBadge(2, nav);
    expect(nav.setAppBadge).toHaveBeenCalledWith(2);
    setBadge(0, nav);
    expect(nav.clearAppBadge).toHaveBeenCalled();
    expect(() => setBadge(3, {})).not.toThrow();       // no badge API: nothing to do
  });
});

describe('the bell', () => {
  it('counts Now and Today, and opens to the items by level', async () => {
    global.fetch = vi.fn(async () => json(SERVER));
    shell();
    const bell = await screen.findByRole('button', { name: 'Needs you: 2 things' });
    await userEvent.click(bell);
    const panel = screen.getByRole('group', { name: 'Needs you' });
    // The list loads the first time the bell opens (Bell.jsx).
    expect(await within(panel).findByRole('group', { name: 'Today' })).toHaveTextContent('Cancel by today: Handshake');
    expect(within(panel).getByRole('group', { name: 'For your information' })).toBeInTheDocument();
  });

  it('a tapped push opens the bell over its own screen, once (X4)', async () => {
    global.fetch = vi.fn(async () => json(SERVER));
    let seen;
    function Where() { seen = useLocation(); return null; }
    render(
      <MemoryRouter initialEntries={['/trip?needs=1#book']}>
        <Bell />
        <Where />
        <Routes><Route path="/trip" element={<p>The trip</p>} /></Routes>
      </MemoryRouter>,
    );
    const panel = await screen.findByRole('group', { name: 'Needs you' });
    expect(await within(panel).findByRole('group', { name: 'Today' })).toHaveTextContent('Cancel by today: Handshake');
    expect(screen.getByText('The trip')).toBeInTheDocument();
    // The flag leaves the address, the screen and its tab stay.
    await waitFor(() => expect(seen.search).toBe(''));
    expect(seen.pathname).toBe('/trip');
    expect(seen.hash).toBe('#book');
  });

  it('a place to go closes the panel and goes there', async () => {
    global.fetch = vi.fn(async () => json(SERVER));
    shell();
    await userEvent.click(await screen.findByRole('button', { name: /Needs you/ }));
    // The item's title is its way in (Nov 24), in place of an Open button beside it.
    await userEvent.click(await screen.findByRole('button', { name: /Cancel by today: Handshake/ }));
    expect(screen.queryByRole('button', { name: 'Open the trip' })).toBeNull();
    expect(screen.getByText('The trip')).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Needs you' })).toBeNull();
  });

  it('an action done here posts it and shows the list the server sends back', async () => {
    global.fetch = vi.fn(async (url) => (url === '/api/attention/act'
      ? json({ done: 'conflict', attention: { items: SERVER.items.filter((i) => i.id !== 'c1') } })
      : json(SERVER)));
    shell();
    await userEvent.click(await screen.findByRole('button', { name: /Needs you/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'Keep mine' }));
    const sent = global.fetch.mock.calls.find((c) => c[0] === '/api/attention/act');
    expect(JSON.parse(sent[1].body)).toEqual({ op: 'conflict', id: 'x', keep: 'ours' });
    await waitFor(() => expect(screen.queryByText('Status changed in the app and in Notion')).toBeNull());
  });

  it('a Money action that can be undone offers Undo after its item has gone, and Undo sends it back', async () => {
    const bill = { id: 'money:p2p-bill:7', level: 'today', section: 'money', title: 'Rent by Zelle?', detail: '',
      actions: [{ label: 'Count it as a bill', op: 'money-bill', id: 'money:p2p-bill:7' }] };
    const undo = { of: 'bill', stream_id: 7, before: { stream_id: 7 } };
    global.fetch = vi.fn(async (url, init) => {
      if (url !== '/api/attention/act') return json({ items: [bill] });
      const sent = JSON.parse(init.body);
      return sent.op === 'money-undo'
        ? json({ done: 'money-undo', result: { undone: 'bill' }, attention: { items: [bill] } })
        : json({ done: 'money-bill', result: { bill: 'rent', said: 'Counted as a bill (Rent)', undo }, attention: { items: [] } });
    });
    shell();
    await userEvent.click(await screen.findByRole('button', { name: /Needs you/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'Count it as a bill' }));
    expect(await screen.findByText('Counted as a bill (Rent)')).toBeInTheDocument();
    expect(screen.queryByText('Rent by Zelle?')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Undo' }));
    const posts = global.fetch.mock.calls.filter((c) => c[0] === '/api/attention/act').map((c) => JSON.parse(c[1].body));
    expect(posts[1]).toEqual({ op: 'money-undo', undo });
    expect(await screen.findByText('Rent by Zelle?')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull();
  });

  it('an action with nothing to undo offers no Undo', async () => {
    global.fetch = vi.fn(async (url) => (url === '/api/attention/act'
      ? json({ done: 'conflict', result: { kept: 'ours' }, attention: { items: [] } })
      : json(SERVER)));
    shell();
    await userEvent.click(await screen.findByRole('button', { name: /Needs you/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'Keep mine' }));
    await screen.findByText('Nothing needs you.');
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull();
  });

  it('a Now item from this device shows as the banner until it is cleared', async () => {
    global.fetch = vi.fn(async () => json({ items: [] }));
    shell();
    expect(await screen.findByRole('button', { name: 'Needs you: nothing' })).toBeInTheDocument();
    reactAct(() => { raiseLocal({ id: 'cook-timer', level: 'now', section: 'kitchen', title: 'Timer done', detail: 'Rest 5 minutes' }); });
    expect(screen.getByRole('status')).toHaveTextContent('Timer done — Rest 5 minutes');
    reactAct(() => { clearLocal('cook-timer'); });
    expect(screen.queryByRole('status')).toBeNull();
  });
});

describe('the connection notes', () => {
  it('say offline and back once, plainly', () => {
    const { rerender } = render(<ConnectionBannerView network="offline" />);
    expect(screen.getByRole('status')).toHaveTextContent('You’re offline. Changes won’t save until you’re back.');
    rerender(<ConnectionBannerView network="back" />);
    expect(screen.getByRole('status')).toHaveTextContent('Back online.');
    rerender(<ConnectionBannerView network="online" />);
    expect(screen.queryByRole('status')).toBeNull();
  });
});

describe('times in what Notion said', () => {
  it('reads 12-hour in the banner and the list, as everywhere else (Oct 25, from the phone)', () => {
    const item = { id: 'trip:s9', level: 'now', section: 'trip', title: 'Cancel by today: Handshake speakeasy',
      detail: 'Cancel or change by Sun Oct 25 (22:30) to avoid the fee; table held 1h30.', actions: [] };
    const { container } = render(<MemoryRouter><NowBannerView item={item} /><NeedsList items={[item]} /></MemoryRouter>);
    expect(container.textContent).not.toMatch(/22:30/);
    expect(screen.getAllByText(/10:30pm/)).toHaveLength(2);
  });
});


describe('before the first answer (usability review, Dec 27 2026)', () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it('opening the bell asks at once and says it is checking, never "nothing"', async () => {
    let answer;
    const fetch = vi.fn(() => new Promise((done) => { answer = done; }));
    vi.stubGlobal('fetch', fetch);
    shell();
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Needs you: checking' }));
    expect(screen.getByText('Checking…')).toBeInTheDocument();
    expect(fetch).toHaveBeenCalled();
    await reactAct(async () => { answer(json({ items: [] })); });
    expect(await screen.findByText('Nothing needs you.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Needs you: nothing' })).toBeInTheDocument();
  });

  it('says when it could not check', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new Error('offline'); }));
    shell();
    await userEvent.setup().click(screen.getByRole('button', { name: 'Needs you: checking' }));
    expect(await screen.findByText(/Couldn’t check/)).toBeInTheDocument();
  });

  it('counts what is only to look at in words', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => json({ items: [SERVER.items[2]] })));
    shell();
    await userEvent.setup().click(screen.getByRole('button', { name: 'Needs you: checking' }));
    expect(await screen.findByRole('button', { name: 'Needs you: nothing now, 1 to look at' })).toBeInTheDocument();
  });
});
