/**
 * Spending's tiles, arranged by the reader (2026-11-11: "resize and re-arrange
 * the tiles, especially on desktop ... a lot of the tiles are half size and
 * all stacked on the left, so there's empty space on the right").
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { resetFolds } from '../../shared/folds.js';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const answer = (path, opts) => {
  if (path === '/spending') {
    return { month: opts?.params?.month || '2026-10', current: false, total: 900, usual: null, history: [], bills: null,
      categories: [{ id: 'groceries', name: 'Groceries', spent: 900, usual: null, target: null, private: 0 }] };
  }
  if (path === '/spending/shops') return { items: [{ name: 'Costco', key: 'costco', spent: 400, count: 3, private: false }] };
  return path === '/trips' ? { items: [] } : null;
};

const screenIs = (wide) => {
  window.matchMedia = vi.fn().mockImplementation((query) => ({
    matches: wide && /1200px/.test(query), media: query, addEventListener: () => {}, removeEventListener: () => {},
    addListener: () => {}, removeListener: () => {},
  }));
};

const show = async () => {
  const Spending = (await import('./Spending.jsx')).default;
  return render(<MemoryRouter initialEntries={['/money?month=2026-10#spending']}><Spending /></MemoryRouter>);
};
const board = () => waitFor(() => expect(document.querySelector('.board[aria-label="Spending tiles"]')).toBeTruthy());
const cells = () => [...document.querySelectorAll('.board-cell')].map((c) => c.getAttribute('data-panel'));
const cell = (id) => document.querySelector(`[data-panel="${id}"]`);

beforeEach(() => {
  vi.clearAllMocks();
  resetFolds();
  localStorage.clear();
  money.get.mockImplementation((path, opts) => Promise.resolve(answer(path, opts)));
});
afterEach(() => { cleanup(); delete window.matchMedia; });

describe('on a wide screen', () => {
  beforeEach(() => screenIs(true));

  it('lays the tiles on a board, the wide ones full and the rest half, in the order they start in', async () => {
    await show();
    await board();
    expect(cells()).toEqual(['summary', 'cashflow', 'where', 'categories', 'bills', 'calendar', 'shops', 'whopaid', 'whosaved', 'partner', 'spendandwork', 'work']);
    expect(cell('summary').style.gridColumn).toBe('span 12');
    expect(cell('categories').style.gridColumn).toBe('span 6');
    expect(cell('shops').style.gridColumn).toBe('span 6');
    expect(within(cell('categories')).getByText('Groceries')).toBeTruthy();
  });

  it('resizes a tile, and keeps it on this device', async () => {
    await show();
    await board();
    fireEvent.click(screen.getByRole('button', { name: 'Arrange' }));
    fireEvent.click(screen.getByRole('radio', { name: 'By category: two-thirds' }));
    expect(cell('categories').style.gridColumn).toBe('span 8');
    cleanup();
    await show();
    await board();
    expect(cell('categories').style.gridColumn).toBe('span 8');
  });

  it('moves a tile with its buttons, as the tap alternative to a drag', async () => {
    await show();
    await board();
    fireEvent.click(screen.getByRole('button', { name: 'Arrange' }));
    fireEvent.click(screen.getByRole('button', { name: 'Move Top shops earlier' }));
    expect(cells().indexOf('shops')).toBeLessThan(cells().indexOf('calendar'));
  });

  it('hides a tile and brings it back', async () => {
    await show();
    await board();
    fireEvent.click(screen.getByRole('button', { name: 'Arrange' }));
    fireEvent.click(screen.getByRole('button', { name: 'Hide Top shops' }));
    expect(cell('shops')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '+ Top shops' }));
    expect(cell('shops')).toBeTruthy();
  });

  it('names the partner on the partner’s tile', async () => {
    await show();
    await board();
    expect(cell('partner').getAttribute('aria-label')).toMatch(/^With /);
  });

  it('still leaves a run’s one-month tiles empty, and asks the server for none of them', async () => {
    const Spending = (await import('./Spending.jsx')).default;
    render(<MemoryRouter initialEntries={['/money?month=2026-07..2026-09#spending']}><Spending /></MemoryRouter>);
    await board();
    expect(cell('calendar').querySelector('.board-cell-body').childElementCount).toBe(0);
    await waitFor(() => expect(money.get).toHaveBeenCalledWith('/spending/shops', { params: { month: '2026-07..2026-09' } }));
    expect(money.get).not.toHaveBeenCalledWith('/spending/days', expect.anything());
  });
});

describe('on a phone', () => {
  beforeEach(() => screenIs(false));

  it('keeps its one column, in its own order, with Arrange under it and no board', async () => {
    await show();
    expect(await screen.findByRole('button', { name: /^Arrange/ })).toBeTruthy();
    expect(document.querySelector('.board')).toBeNull();
    expect(document.querySelector('.board')).toBeNull();
    const [cats, shops] = [screen.getByText('By category'), await screen.findByText('Top shops')];
    expect(cats.compareDocumentPosition(shops) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});
