/**
 * Activity's CSV export (roadmap X15): the list as filtered goes to the
 * server by POST, words and all, and comes back as a file to keep.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';
import Activity from './Activity.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const PAGE = { items: [], next: null, sort: 'newest', summary: { count: 0, spent: 0, income: 0, net: 0, unreviewed: 0 } };
const REVIEW = { need_you: [], need_count: 0, need_next: null, sorted: [], sorted_count: 0, auto: null };
let made;
let clicked;

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  made = [];
  clicked = [];
  money.get.mockImplementation((path) => Promise.resolve(
    path === '/activity' ? PAGE : path === '/review' ? REVIEW
      : path === '/overview' ? { accounts: [] } : path === '/categories' ? { items: [] } : {}));
  money.post.mockImplementation((path) => Promise.resolve(path === '/activity/export'
    ? { filename: 'money-activity-2026-11-07.csv', csv: 'date,name\r\n', count: 1204 } : { items: [], summary: PAGE.summary }));
  globalThis.URL.createObjectURL = vi.fn((blob) => { made.push(blob); return 'blob:x'; });
  globalThis.URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function click() { clicked.push(this.download); });
});
afterEach(() => vi.restoreAllMocks());

const open = (search = '') => render(
  <MemoryRouter initialEntries={[`/money${search}#activity`]}><Activity /></MemoryRouter>);

describe('download as CSV', () => {
  it('asks for the filtered list by POST and saves the file it gets back', async () => {
    open('?when=month&show=spending');
    fireEvent.click(await screen.findByRole('button', { name: 'Download this list as a spreadsheet (CSV)' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/activity/export',
      expect.objectContaining({ kind: 'spend,refund', sort: 'newest', start: expect.any(String) })));
    expect(await screen.findByText('Saved 1,204 purchases as money-activity-2026-11-07.csv')).toBeTruthy();
    expect(clicked).toEqual(['money-activity-2026-11-07.csv']);
    expect(made[0].type).toBe('text/csv;charset=utf-8');
  });

  it('words go in the body with the rest, never the address', async () => {
    open();
    fireEvent.change(await screen.findByRole('searchbox'), { target: { value: 'Uniqlo' } });
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/search', expect.objectContaining({ q: 'Uniqlo' })));
    fireEvent.click(screen.getByRole('button', { name: 'Download this list as a spreadsheet (CSV)' }));
    await waitFor(() => expect(money.post).toHaveBeenCalledWith('/activity/export', expect.objectContaining({ q: 'Uniqlo' })));
    expect(money.get.mock.calls.some(([, opts]) => JSON.stringify(opts || {}).includes('Uniqlo'))).toBe(false);
  });

  it('says so when it fails', async () => {
    money.post.mockImplementation(() => Promise.reject(new Error('Money is busy')));
    open();
    fireEvent.click(await screen.findByRole('button', { name: 'Download this list as a spreadsheet (CSV)' }));
    expect(await screen.findByText('Money is busy')).toBeTruthy();
  });
});
