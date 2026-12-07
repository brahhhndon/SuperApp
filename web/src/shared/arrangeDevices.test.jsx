/**
 * Sending an arrangement to the other devices: each device keeps its own,
 * "Send this order to my other devices" keeps a copy on the server, and the
 * other devices' Arrange sheets offer it, never taking it by themselves.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { arranged, resetArrangements, resetSentLayouts, sameLayout, useArrangement } from './arrange.js';
import { OtherDevices } from './ArrangeSheet.jsx';
import ArrangeButton from './ArrangeButton.jsx';

const ITEMS = [{ id: 'a', name: 'A' }, { id: 'b', name: 'B' }, { id: 'c', name: 'C' }];
const json = (body, status = 200) => ({ ok: status < 400, status, statusText: 'OK', json: () => Promise.resolve(body) });

let server;
beforeEach(() => {
  resetArrangements();
  resetSentLayouts();
  server = {};
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    if ((init.method || 'GET') === 'GET') return json({ layouts: server });
    const scope = decodeURIComponent(url.split('/').pop());
    const body = JSON.parse(init.body);
    server[scope] = { ...body, from: 'Mac', at: '2026-11-02T09:00:00+00:00' };
    return json({ layout: server[scope] });
  });
});
afterEach(() => {
  resetArrangements();
  resetSentLayouts();
  vi.restoreAllMocks();
});

function Screen({ scope = 'test' }) {
  const arrangement = useArrangement(scope, ITEMS);
  return (
    <>
      <ol aria-label="shown">{arrangement.shown.map((i) => <li key={i.id}>{i.name}</li>)}</ol>
      <OtherDevices arrangement={arrangement} />
    </>
  );
}
const shown = () => screen.getAllByRole('listitem').map((li) => li.textContent);

describe('sameLayout', () => {
  it('compares order and what is hidden, against what the code has now', () => {
    const list = arranged(ITEMS, { order: ['b', 'a', 'c'], hidden: ['c'] });
    expect(sameLayout(list, { order: ['b', 'a', 'c'], hidden: ['c'] })).toBe(true);
    expect(sameLayout(list, { order: ['b', 'a', 'c'], hidden: [] })).toBe(false);
    expect(sameLayout(list, { order: ['a', 'b', 'c'], hidden: ['c'] })).toBe(false);
    expect(sameLayout(list, null)).toBe(false);
  });
});

describe('the other devices', () => {
  it('sends this order, and does not offer it back to the device that sent it', async () => {
    render(<Screen />);
    fireEvent.click(screen.getByRole('button', { name: 'Send this order to my other devices' }));
    await screen.findByText(/Sent\./);
    const call = globalThis.fetch.mock.calls.find(([, init]) => init?.method === 'PUT');
    expect(call[0]).toBe('/api/prefs/layouts/test');
    expect(JSON.parse(call[1].body)).toEqual({ order: ['a', 'b', 'c'], hidden: [] });
    expect(screen.queryByRole('button', { name: 'Use it here' })).toBeNull();
  });

  it('offers another device’s order, and takes it only on the tap', async () => {
    server.test = { order: ['c', 'b', 'a'], hidden: ['a'], from: 'iPhone', at: '2026-11-02T09:00:00+00:00' };
    render(<Screen />);
    await screen.findByText(/Your iPhone’s order/);
    expect(shown()).toEqual(['A', 'B', 'C']);
    fireEvent.click(screen.getByRole('button', { name: 'Use it here' }));
    await waitFor(() => expect(shown()).toEqual(['C', 'B']));
    expect(screen.queryByRole('button', { name: 'Use it here' })).toBeNull();
  });

  it('says so when the server cannot be reached', async () => {
    render(<Screen />);
    globalThis.fetch = vi.fn(async () => json({ detail: 'Busy' }, 503));
    fireEvent.click(screen.getByRole('button', { name: 'Send this order to my other devices' }));
    await waitFor(() => expect(screen.getByRole('status').textContent).not.toBe(''));
    expect(screen.getByRole('status').textContent).not.toMatch(/^Sent/);
  });
});

function Arrangeable() {
  const arrangement = useArrangement('button', ITEMS);
  return <ArrangeButton arrangement={arrangement} title="Arrange it" label="Its parts" />;
}

describe('ArrangeButton', () => {
  it('says how many are hidden and opens the sheet', async () => {
    // Read on first use after the reset in beforeEach.
    localStorage.setItem('superapp.arrange.v1', JSON.stringify({ button: { order: ['a', 'b', 'c'], hidden: ['b'] } }));
    render(<Arrangeable />);
    fireEvent.click(screen.getByRole('button', { name: 'Arrange · 1 hidden' }));
    expect(await screen.findByRole('list', { name: 'Its parts' })).toBeInTheDocument();
  });
});
