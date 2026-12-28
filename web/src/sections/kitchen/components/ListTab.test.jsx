/**
 * The List: one shopping list on two phones. What is asserted is what a person
 * in a shop sees and does: by aisle, the meals each line is for, a check that
 * fades and sinks at once and is sent item by item, the other phone's checks
 * arriving, a line added by hand, Clear checked with an Undo, and the list
 * taken out of the app as text.
 */
import { act, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { __testing as copies } from '../../../shared/store/copies.js';
import ListTab, { POLL_MS, listAsText } from './ListTab.jsx';
import { addDays, iso, midday, weekWindow } from '../week.js';

const AISLES = ['Produce', 'Meat & seafood', 'Dairy & eggs', 'Baking', 'Household', 'Other'];

function item(over) {
  return {
    id: over.name, source: 'plan', amount: '', aisle: 'Produce', forMeals: [], lines: [],
    checked: false, checkedBy: null, addedBy: 'me', version: 1, text: over.name, ...over,
  };
}

let server;
let calls;

function listing() {
  return { ...server, items: server.items.map((i) => ({ ...i })) };
}

function stub(items, extra = {}) {
  const win = weekWindow(0);
  server = {
    window: { start: win.start, end: win.end }, stale: false, meals: 2, alreadyHave: 0,
    withoutRecipe: [], scaled: [], aisles: AISLES, items, ...extra,
  };
  calls = [];
  globalThis.fetch = vi.fn(async (url, options = {}) => {
    const u = String(url);
    const method = options.method || 'GET';
    const body = options.body ? JSON.parse(options.body) : null;
    calls.push({ method, url: u, body });
    const ok = (payload, status = 200) => ({ ok: status < 300, status, json: async () => payload });
    if (u.endsWith('/api/kitchen/shopping') && method === 'GET') return ok(listing());
    if (u.endsWith('/shopping/build')) {
      // As the server: days added to it carry it on; another week only with `replace`.
      const w = server.window;
      if (w && !(body.start <= w.end && w.end <= body.end) && !body.replace) {
        return ok({ error: 'another week', list: listing() }, 409);
      }
      server.window = { start: body.start, end: body.end };
      server.stale = false;
      return ok(listing());
    }
    const one = /\/shopping\/items\/([^/?]+)$/.exec(u);
    if (one && method === 'PATCH') {
      const id = decodeURIComponent(one[1]);
      const found = server.items.find((i) => i.id === id);
      if (!found) return ok({ error: 'gone', list: listing() }, 404);
      Object.assign(found, body.checked !== undefined ? { checked: body.checked, checkedBy: body.checked ? 'me' : null } : {},
        body.aisle ? { aisle: body.aisle } : {});
      return ok(listing());
    }
    if (one && method === 'DELETE') {
      server.items = server.items.filter((i) => i.id !== decodeURIComponent(one[1]));
      return ok(listing());
    }
    if (u.endsWith('/shopping/items') && method === 'POST') {
      const made = item({ name: body.text, text: body.text, source: 'manual', aisle: 'Household' });
      server.items.push(made);
      return ok({ ...listing(), item: made }, 201);
    }
    if (u.endsWith('/shopping/clear-checked')) {
      const before = server.items.length;
      server.items = server.items.filter((i) => !(i.checked && body.ids.includes(i.id)));
      return ok({ ...listing(), cleared: before - server.items.length });
    }
    if (u.endsWith('/shopping/restore')) return ok({ ...listing(), restored: body.ids.length });
    throw new Error(`unexpected fetch: ${method} ${u}`);
  });
}

beforeEach(() => stub([
  item({ name: 'onions', text: '2 onions', forMeals: ['Tacos', 'Chili'], lines: [{ line: '1 onion', meal: 'Tacos' }] }),
  item({ name: 'garlic', text: '5 cloves garlic', forMeals: ['Tacos'] }),
  item({ name: 'ground beef', text: '2 lb ground beef', aisle: 'Meat & seafood', forMeals: ['Tacos', 'Chili'] }),
  item({ name: 'flour', text: 'flour (3 cups + 200 g)', aisle: 'Baking', forMeals: ['Bread'] }),
]));
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

const rows = () => screen.getAllByRole('checkbox').map((b) => b.querySelector('.listname').textContent);

describe('reading the list', () => {
  it('groups by aisle in store order and says which meals each line is for', async () => {
    render(<ListTab toast={vi.fn()} />);
    const produce = await screen.findByRole('region', { name: 'Produce' });
    expect(within(produce).getByText('2 onions')).toBeTruthy();
    expect(within(produce).getByText('For Tacos · Chili')).toBeTruthy();
    expect(screen.getAllByRole('heading', { level: 3 }).map((h) => h.textContent))
      .toEqual(['Produce', 'Meat & seafood', 'Baking']);
    expect(screen.getByText('flour (3 cups + 200 g)')).toBeTruthy();       // units that cannot meet, side by side
  });

  it('builds this week the first time, with nothing to lose', async () => {
    stub([], { window: null, stale: true, meals: 0 });
    render(<ListTab toast={vi.fn()} />);
    await waitFor(() => expect(calls.some((c) => c.url.endsWith('/shopping/build'))).toBe(true));
    expect(calls.find((c) => c.url.endsWith('/shopping/build')).body).toEqual(weekWindow(0));
    expect(await screen.findByText(/nothing planned for this week yet/i)).toBeTruthy();
  });

  it('builds the week the Week tab was showing, when there is no list yet', async () => {
    stub([], { window: null, stale: true, meals: 0 });
    render(<ListTab toast={vi.fn()} weekOffset={1} />);
    await waitFor(() => expect(calls.find((c) => c.url.endsWith('/shopping/build'))?.body).toEqual(weekWindow(1)));
    expect(await screen.findByRole('button', { name: 'Next week', pressed: true })).toBeTruthy();
  });

  // Review (Nov 15): opening the List for next week on one phone rebuilt the
  // shared list and took away the checks the other phone was making.
  it('opened for another week, shows the list as it is and only offers to replace it', async () => {
    const user = userEvent.setup();
    server.items.find((i) => i.id === 'garlic').checked = true;      // the other phone, in the shop
    render(<ListTab toast={vi.fn()} weekOffset={1} />);
    expect(await screen.findByRole('checkbox', { name: /5 cloves garlic/ })).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByRole('button', { name: 'This week', pressed: true })).toBeTruthy();
    expect(await screen.findByText(/replaces it on both phones/)).toBeTruthy();
    await act(async () => { await new Promise((r) => setTimeout(r, 30)); });
    expect(calls.some((c) => c.url.endsWith('/shopping/build'))).toBe(false);

    await user.click(screen.getByRole('button', { name: 'Replace the list' }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith('/shopping/build'))?.body)
      .toEqual({ ...weekWindow(1), replace: true }));
    expect(await screen.findByRole('button', { name: 'Next week', pressed: true })).toBeTruthy();
    expect(screen.queryByText(/replaces it on both phones/)).toBeNull();
  });

  it('a week chip asks before it replaces the list, and Keep this list builds nothing', async () => {
    const user = userEvent.setup();
    render(<ListTab toast={vi.fn()} />);
    await user.click(await screen.findByRole('button', { name: 'Next week' }));
    expect(calls.some((c) => c.url.endsWith('/shopping/build'))).toBe(false);
    await user.click(screen.getByRole('button', { name: 'Keep this list' }));
    expect(screen.queryByText(/replaces it on both phones/)).toBeNull();
    await user.click(screen.getByRole('button', { name: 'This week' }));          // the list's own week
    expect(screen.queryByText(/replaces it on both phones/)).toBeNull();
    expect(calls.some((c) => c.url.endsWith('/shopping/build'))).toBe(false);
  });

  // This week starts today, so the list made on Sunday stops short of it by Wednesday.
  describe('a list made some days ago', () => {
    const day = (n) => iso(addDays(midday(weekWindow(0).start), n));
    const builds = () => calls.filter((c) => c.url.endsWith('/shopping/build')).map((c) => c.body);

    it('gets the days it lacks when This week opens it, without replacing it', async () => {
      stub(server.items, { window: { start: day(-3), end: day(3) } });
      server.items[0].checked = true;
      render(<ListTab toast={vi.fn()} weekOffset={0} />);
      await waitFor(() => expect(builds()).toEqual([{ start: day(0), end: day(6) }]));
      expect(await screen.findByRole('button', { name: 'This week', pressed: true })).toBeTruthy();
      expect(screen.getByRole('checkbox', { name: /2 onions/ })).toHaveAttribute('aria-checked', 'true');
      expect(screen.queryByText(/replaces it on both phones/)).toBeNull();
    });

    it('is left alone when only looked at, and gets them from the This week chip', async () => {
      const user = userEvent.setup();
      stub(server.items, { window: { start: day(-9), end: day(3) } });
      render(<ListTab toast={vi.fn()} />);
      await screen.findByRole('checkbox', { name: /2 onions/ });
      expect(builds()).toEqual([]);
      await user.click(screen.getByRole('button', { name: 'This week', pressed: true }));
      await waitFor(() => expect(builds()).toEqual([{ start: day(0), end: day(6) }]));
    });

    it('gets the days it lacks of next week too, and of this week the day before it starts', async () => {
      stub(server.items, { window: { start: day(5), end: day(11) } });
      const { unmount } = render(<ListTab toast={vi.fn()} weekOffset={1} />);
      await waitFor(() => expect(builds()).toEqual([{ start: day(5), end: day(13) }]));
      expect(screen.queryByText(/replaces it on both phones/)).toBeNull();
      unmount();
      render(<ListTab toast={vi.fn()} weekOffset={0} />);
      await waitFor(() => expect(builds().at(-1)).toEqual({ start: day(0), end: day(13) }));
      expect(screen.queryByText(/replaces it on both phones/)).toBeNull();
    });

    it('left open past midnight, offers the day it lacks and not to replace it', async () => {
      const user = userEvent.setup();
      vi.setSystemTime(new Date('2031-09-17T22:00:00'));
      try {
        stub(server.items, { window: { start: '2031-09-16', end: '2031-09-22' } });    // as Tuesday's week, opened by a tap on the tab
        calls.length = 0;
        const { rerender } = render(<ListTab toast={vi.fn()} />);
        await screen.findByRole('checkbox', { name: /2 onions/ });
        rerender(<ListTab toast={vi.fn()} weekOffset={0} />);
        expect(await screen.findByText(/This list stops at/)).toBeTruthy();
        expect(screen.queryByText(/replaces it on both phones/)).toBeNull();
        await user.click(screen.getByRole('button', { name: 'Add the missing days' }));
        await waitFor(() => expect(builds()).toEqual([{ start: '2031-09-17', end: '2031-09-23' }]));
        expect(screen.queryByText(/This list stops at/)).toBeNull();
      } finally {
        vi.useRealTimers();
      }
    });

    it('is offered for replacing once all of its days are over', async () => {
      stub(server.items, { window: { start: day(-7), end: day(-1) } });
      render(<ListTab toast={vi.fn()} weekOffset={0} />);
      expect(await screen.findByRole('button', { name: 'Replace the list' })).toBeTruthy();
      expect(screen.queryByRole('button', { pressed: true })).toBeNull();
      expect(builds()).toEqual([]);
    });
  });

  it('offers to update when the week changed since the list was made', async () => {
    const user = userEvent.setup();
    stub(server.items, { stale: true });
    render(<ListTab toast={vi.fn()} />);
    await user.click(await screen.findByRole('button', { name: 'Update the list' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Update the list' })).toBeNull());
  });

  it("updates the list's own week, not this week", async () => {
    const user = userEvent.setup();
    const old = weekWindow(-2);
    stub(server.items, { stale: true, window: old });
    render(<ListTab toast={vi.fn()} />);
    await user.click(await screen.findByRole('button', { name: 'Update the list' }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith('/shopping/build'))?.body).toEqual(old));
  });
});

describe('checking things off', () => {
  it('fades and sinks a checked line at once, and sends only that line', async () => {
    const user = userEvent.setup();
    render(<ListTab toast={vi.fn()} />);
    const onions = await screen.findByRole('checkbox', { name: /2 onions/ });
    await user.click(onions);
    expect(screen.getByRole('checkbox', { name: /2 onions/ })).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByRole('checkbox', { name: /2 onions/ }).closest('li')).toHaveClass('done');
    expect(rows().slice(0, 2)).toEqual(['5 cloves garlic', '2 onions']);    // sank below garlic
    const patch = calls.find((c) => c.method === 'PATCH');
    expect(patch.url).toMatch(/\/shopping\/items\/onions$/);
    expect(patch.body).toEqual({ checked: true, was: { checked: false } });
    expect(screen.getByText(/3 to get, 1 checked/)).toBeTruthy();
  });

  it("shows the other phone's checks when it reads again", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<ListTab toast={vi.fn()} />);
    await screen.findByRole('checkbox', { name: /5 cloves garlic/ });
    server.items.find((i) => i.id === 'garlic').checked = true;
    server.items.find((i) => i.id === 'garlic').checkedBy = 'partner';
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS + 10); });
    await waitFor(() => expect(screen.getByRole('checkbox', { name: /5 cloves garlic/ }))
      .toHaveAttribute('aria-checked', 'true'));
    expect(screen.getByText(/Checked by Partner/)).toBeTruthy();
  });

  it('a poll that answers after a newer check does not undo it (review, Nov 15)', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<ListTab toast={vi.fn()} />);
    const garlic = await screen.findByRole('checkbox', { name: /5 cloves garlic/ });
    const served = globalThis.fetch;
    let release;
    globalThis.fetch = vi.fn(async (url, options = {}) => {
      if (String(url).endsWith('/api/kitchen/shopping') && !options.method) {
        const old = listing();                    // the list as it was when the poll left
        await new Promise((resolve) => { release = resolve; });
        return { ok: true, status: 200, json: async () => old };
      }
      return served(url, options);
    });
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS + 10); });
    expect(release).toBeTypeOf('function');
    await user.click(garlic);
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true));
    await act(async () => { release(); await vi.advanceTimersByTimeAsync(10); });
    expect(screen.getByRole('checkbox', { name: /5 cloves garlic/ })).toHaveAttribute('aria-checked', 'true');
  });

  describe('when the signal drops', () => {
    const drop = () => { globalThis.fetch = vi.fn(async () => { throw new TypeError('Load failed'); }); };
    afterEach(() => copies.reset());

    it('keeps a tick the server has, though the last read is older', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      render(<ListTab toast={vi.fn()} />);
      await user.click(await screen.findByRole('checkbox', { name: /2 onions/ }));
      await waitFor(() => expect(server.items[0].checked).toBe(true));
      drop();
      await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS + 50); });
      expect(globalThis.fetch).toHaveBeenCalled();
      expect(screen.getByRole('checkbox', { name: /2 onions/ })).toHaveAttribute('aria-checked', 'true');
    });

    it('keeps the list just built, and a read that left before a tick does not replace it', async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const { items } = server;
      stub([], { window: null });
      const answer = globalThis.fetch;
      globalThis.fetch = vi.fn(async (url, options) => {
        if (String(url).endsWith('/shopping/build')) server.items = items;
        return answer(url, options);
      });
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      render(<ListTab toast={vi.fn()} />);
      const onions = await screen.findByRole('checkbox', { name: /2 onions/ });
      let release;
      const before = listing();
      const usual = globalThis.fetch;
      globalThis.fetch = vi.fn((url, options) => (options?.method === 'PATCH' ? usual(url, options)
        : new Promise((done) => { release = () => done({ ok: true, status: 200, json: async () => before }); })));
      await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS + 50); });
      await user.click(onions);
      await act(async () => { release(); });
      drop();
      await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS + 50); });
      expect(screen.getByRole('checkbox', { name: /2 onions/ })).toHaveAttribute('aria-checked', 'true');
      expect(screen.getAllByRole('checkbox')).toHaveLength(items.length);
    });
  });

  it('a line already taken off on the other phone is said, not an error', async () => {
    const user = userEvent.setup();
    const toast = vi.fn();
    render(<ListTab toast={toast} />);
    const garlic = await screen.findByRole('checkbox', { name: /5 cloves garlic/ });
    server.items = server.items.filter((i) => i.id !== 'garlic');
    await user.click(garlic);
    await waitFor(() => expect(toast).toHaveBeenCalledWith('That was already taken off the list.'));
    // The toast is said before the list draws without the line: wait for the screen, not the call.
    await waitFor(() => expect(screen.queryByRole('checkbox', { name: /5 cloves garlic/ })).toBeNull());
  });

  it('clears what this phone saw checked, with an Undo', async () => {
    const user = userEvent.setup();
    const toast = vi.fn();
    render(<ListTab toast={toast} />);
    await user.click(await screen.findByRole('checkbox', { name: /2 onions/ }));
    await user.click(screen.getByRole('button', { name: 'Clear checked (1)' }));
    expect(calls.find((c) => c.url.endsWith('/clear-checked')).body).toEqual({ ids: ['onions'] });
    await waitFor(() => expect(toast).toHaveBeenCalledWith('Cleared 1 checked item', expect.objectContaining({ label: 'Undo' })));
    toast.mock.calls.at(-1)[1].run();
    await waitFor(() => expect(calls.find((c) => c.url.endsWith('/shopping/restore'))?.body).toEqual({ ids: ['onions'] }));
  });
});

describe('the rest of a line', () => {
  it('adds a line typed in', async () => {
    const user = userEvent.setup();
    render(<ListTab toast={vi.fn()} />);
    await user.type(await screen.findByPlaceholderText(/add something/i), 'paper towels{Enter}');
    expect(await screen.findByRole('checkbox', { name: /paper towels/ })).toBeTruthy();
    expect(calls.find((c) => c.url.endsWith('/shopping/items')).body).toEqual({ text: 'paper towels' });
    expect(screen.getByPlaceholderText(/add something/i).value).toBe('');
  });

  it('moves a line to another aisle and says what each recipe asked for', async () => {
    const user = userEvent.setup();
    render(<ListTab toast={vi.fn()} />);
    await user.click(await screen.findByRole('button', { name: 'Show details for 2 onions' }));
    expect(screen.getByText('1 onion')).toBeTruthy();
    await user.selectOptions(screen.getByLabelText('Aisle'), 'Other');
    expect(calls.find((c) => c.method === 'PATCH').body).toEqual({ aisle: 'Other', was: { aisle: 'Produce' } });
    expect(await screen.findByRole('region', { name: 'Other' })).toBeTruthy();
  });

  it('"Have it" takes a planned line off, with an Undo', async () => {
    const user = userEvent.setup();
    const toast = vi.fn();
    render(<ListTab toast={toast} />);
    await user.click(await screen.findByRole('button', { name: 'Show details for 2 onions' }));
    await user.click(within(screen.getByRole('checkbox', { name: /2 onions/ }).closest('li'))
      .getAllByRole('button', { name: 'Have it' })[0]);
    await waitFor(() => expect(toast).toHaveBeenCalledWith('onions: you have it', expect.objectContaining({ label: 'Undo' })));
    expect(screen.queryByRole('checkbox', { name: /2 onions/ })).toBeNull();
  });
});

describe('taking the list out of the app', () => {
  it('writes what is left, by aisle, as plain text', () => {
    const text = listAsText({
      window: { start: '2031-09-15', end: '2031-09-21' }, aisles: AISLES,
      items: [item({ name: 'milk', text: '1 cup milk', aisle: 'Dairy & eggs' }), item({ name: 'onions', text: '2 onions' }),
        item({ name: 'lime', text: '1 lime', checked: true })],
    });
    expect(text).toMatch(/^Shopping list, /);
    expect(text).toContain('Produce\n- 2 onions\n\nDairy & eggs\n- 1 cup milk');
    expect(text).not.toContain('lime');
  });

  it('copies when the phone has no share sheet, and falls back to a prompt', async () => {
    const user = userEvent.setup();
    const written = [];
    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (t) => { written.push(t); } }, configurable: true });
    render(<ListTab toast={vi.fn()} />);
    await user.click(await screen.findByRole('button', { name: 'Copy' }));
    expect(written[0]).toContain('- 2 onions');
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeTruthy();

    Object.defineProperty(navigator, 'clipboard', { value: { writeText: async () => { throw new Error('no'); } }, configurable: true });
    const prompt = vi.fn();
    vi.stubGlobal('prompt', prompt);
    await user.click(screen.getByRole('button', { name: /^(Copy|Copied)$/ }));
    await waitFor(() => expect(prompt).toHaveBeenCalled());
    expect(prompt.mock.calls[0][1]).toContain('- 5 cloves garlic');
  });

  it('uses the share sheet where there is one', async () => {
    const user = userEvent.setup();
    const share = vi.fn(async () => {});
    Object.defineProperty(navigator, 'share', { value: share, configurable: true });
    try {
      render(<ListTab toast={vi.fn()} />);
      await user.click(await screen.findByRole('button', { name: 'Share' }));
      expect(share.mock.calls[0][0].text).toContain('- 2 lb ground beef');
    } finally {
      delete navigator.share;
    }
  });
});
