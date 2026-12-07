import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import SavedSearches from './SavedSearches.jsx';
import { resetSavedSearches, sameSearch, syncSearches } from './savedSearches.js';
import { rememberCopy } from './store/copies.js';

const json = (body, status = 200) => ({
  ok: status < 400, status, headers: new Headers({ 'Content-Type': 'application/json' }),
  json: async () => body, text: async () => JSON.stringify(body),
});

let server;
beforeEach(() => {
  resetSavedSearches();
  server = { dining: [] };
  globalThis.fetch = vi.fn(async (url, init = {}) => {
    if ((init.method || 'GET') === 'GET') return json({ searches: server });
    const section = url.split('/').pop();
    server[section] = JSON.parse(init.body).searches;
    return json({ searches: server[section] });
  });
});
afterEach(() => {
  vi.restoreAllMocks();
});

const thai = { cuisine: 'Thai', occasion: 'casual', price: [] };

describe('the server’s lists', () => {
  it('are never taken from a replayed copy when the server cannot be reached', async () => {
    // A copy saved earlier is the server's lists as they were: taking it for the
    // server's answer replaced this device's newer ones (review, 2026-11-15).
    rememberCopy('/api/prefs/searches', { searches: { dining: [{ id: 'old', name: 'Old', value: thai }] } });
    globalThis.fetch = vi.fn(async () => { throw new TypeError('Load failed'); });
    await expect(syncSearches()).rejects.toThrow();
  });
});

describe('SavedSearches', () => {
  it('shows nothing until something is saved or there is a search to save', () => {
    const { container } = render(<SavedSearches section="dining" value={{}} canSave={false} onApply={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it('saves a search under the name offered, and shows it chosen', async () => {
    render(<SavedSearches section="dining" value={thai} canSave suggest="Casual Thai" onApply={() => {}} />);
    fireEvent.click(screen.getByRole('button', { name: '+ Save this search' }));
    expect(screen.getByRole('textbox', { name: 'Name this search' })).toHaveValue('Casual Thai');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText('Saved “Casual Thai”.');
    expect(screen.getByRole('button', { name: 'Casual Thai' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByRole('button', { name: '+ Save this search' })).toBeNull();
    expect(server.dining).toEqual([expect.objectContaining({ name: 'Casual Thai', value: thai })]);
  });

  it('offers suggestions while nothing is saved, saves one under its own name, then steps aside', async () => {
    const month = { when: 'month', show: 'spending' };
    const suggestions = [{ name: 'This month, spending', value: month }];
    const onApply = vi.fn();
    const { rerender } = render(<SavedSearches section="dining" value={{}} canSave={false} onApply={onApply}
      suggestions={suggestions} />);
    expect(screen.getByText('Suggested')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'This month, spending' }));
    expect(onApply).toHaveBeenCalledWith(month);
    rerender(<SavedSearches section="dining" value={{ ...month, q: '' }} canSave suggest="This month, Spending"
      onApply={onApply} suggestions={suggestions} />);
    expect(screen.getByRole('button', { name: 'This month, spending' })).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(screen.getByRole('button', { name: '+ Save this search' }));
    expect(screen.getByRole('textbox', { name: 'Name this search' })).toHaveValue('This month, spending');
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText('Saved “This month, spending”.');
    expect(screen.getByText('Saved searches')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'This month, spending' })).toHaveLength(1);
  });

  it('applies a saved search with one tap', async () => {
    server.dining = [{ id: 'a', name: 'Weeknight casual', value: { occasion: 'casual' } }];
    const onApply = vi.fn();
    render(<SavedSearches section="dining" value={{}} canSave={false} onApply={onApply} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Weeknight casual' }));
    expect(onApply).toHaveBeenCalledWith({ occasion: 'casual' });
  });

  it('removes one with Undo', async () => {
    server.dining = [{ id: 'a', name: 'Anniversary', value: { occasion: 'special' } }];
    render(<SavedSearches section="dining" value={{}} canSave={false} onApply={() => {}} />);
    await screen.findByRole('button', { name: 'Anniversary' });
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    fireEvent.click(screen.getByRole('button', { name: 'Remove Anniversary' }));
    await screen.findByText(/Removed “Anniversary”/);
    expect(server.dining).toEqual([]);
    fireEvent.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(server.dining).toHaveLength(1));
    expect(await screen.findByRole('button', { name: 'Anniversary' })).toBeInTheDocument();
  });

  it('puts the list back and says so when the server refuses', async () => {
    render(<SavedSearches section="dining" value={thai} canSave suggest="Casual Thai" onApply={() => {}} />);
    await act(async () => {});
    globalThis.fetch = vi.fn(async () => json({ detail: 'Busy' }, 503));
    fireEvent.click(screen.getByRole('button', { name: '+ Save this search' }));
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByRole('status');
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Casual Thai' })).toBeNull());
    expect(screen.getByRole('status').textContent).not.toBe('');
  });
});

describe('sameSearch', () => {
  it('ignores key order, list order and empty values', () => {
    expect(sameSearch({ price: ['$$', '$'], cuisine: 'Thai', q: '' }, { cuisine: 'Thai', price: ['$', '$$'] })).toBe(true);
    expect(sameSearch({ cuisine: 'Thai' }, { cuisine: 'Thai', day: '3' })).toBe(false);
  });
});
