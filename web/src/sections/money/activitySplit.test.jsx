import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import Activity from './Activity.jsx';
import { money } from '../../shared/api.js';

vi.mock('../../shared/api.js', async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    money: {
      get: vi.fn(),
      patch: vi.fn(),
      post: vi.fn(),
      del: vi.fn(),
    },
  };
});

const TXS = [
  {
    id: 'tx-1',
    name: 'Blue Bottle Coffee',
    merchant_name: 'Blue Bottle',
    merchant_key: 'blue-bottle',
    amount: 6.5,
    date: '2026-11-22',
    kind: 'spend',
    category: 'dining',
    category_name: 'Dining',
    looked_at: '2026-11-22T12:00:00Z',
    account_name: 'Sapphire',
    account_mask: '1234',
  },
  {
    id: 'tx-2',
    name: 'Trader Joes',
    merchant_name: "Trader Joe's",
    merchant_key: 'trader-joes',
    amount: 84.2,
    date: '2026-11-22',
    kind: 'spend',
    category: 'groceries',
    category_name: 'Groceries',
    looked_at: '2026-11-22T12:00:00Z',
    account_name: 'Sapphire',
    account_mask: '1234',
  },
];

describe('Money Activity desktop ListDetail inspector', () => {
  const realMatchMedia = window.matchMedia;

  beforeEach(() => {
    window.matchMedia = vi.fn((query) => ({
      matches: query.includes('1200') || query.includes('600'),
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
    }));
    money.get.mockImplementation((path) => {
      if (path.includes('/rule')) return Promise.resolve({ rule: null });
      if (path.includes('/repeats')) return Promise.resolve({ stream: null });
      if (path === '/activity' || path.startsWith('/transactions')) {
        return Promise.resolve({ items: TXS, summary: { count: 2, spent: 90.7, unreviewed: 0 }, next: null });
      }
      if (path === '/overview') return Promise.resolve({ accounts: [] });
      if (path.startsWith('/review')) {
        return Promise.resolve({ need: [], need_count: 0, sorted: [], sorted_count: 0 });
      }
      if (path === '/categories') return Promise.resolve({ items: [{ id: 'dining', name: 'Dining' }, { id: 'groceries', name: 'Groceries' }] });
      if (path === '/tags') return Promise.resolve({ items: [] });
      if (path === '/labels') return Promise.resolve({ items: [] });
      return Promise.resolve({});
    });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
    window.matchMedia = realMatchMedia;
  });

  it('opens the selected purchase inline inside the sticky inspector at --large', async () => {
    render(
      <MemoryRouter initialEntries={['/money#activity']}>
        <div className="section-money">
          <Activity />
        </div>
      </MemoryRouter>,
    );

    const pane = await screen.findByRole('complementary', { name: 'Purchase details' });
    expect(pane).toHaveTextContent('Select a purchase to inspect or edit it here.');

    const row1 = await screen.findByRole('button', { name: /Blue Bottle/i });
    fireEvent.click(row1);

    expect(row1).toHaveAttribute('aria-current', 'true');
    expect(pane).toHaveTextContent('Blue Bottle');
    expect(pane).toHaveTextContent('$6.50');
    expect(screen.queryByRole('dialog')).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Close purchase' }));
    expect(pane).toHaveTextContent('Select a purchase to inspect or edit it here.');
  });
  const openInspector = async () => {
    render(
      <MemoryRouter initialEntries={['/money#activity']}>
        <div className="section-money">
          <Activity />
        </div>
      </MemoryRouter>,
    );
    const pane = await screen.findByRole('complementary', { name: 'Purchase details' });
    fireEvent.click(await screen.findByRole('button', { name: /Blue Bottle/i }));
    return pane;
  };
  const startRename = async () => {
    const rows = await screen.findAllByRole('button', { name: /Name/ });
    fireEvent.click(rows[rows.length - 1]);
    fireEvent.change(await screen.findByRole('textbox', { name: 'Name' }), { target: { value: 'Coffee habit' } });
  };

  // Review, 2026-11-23: the side panel is not modal, so the list beside it is live. Showing
  // another purchase replaced the open one, unsaved edits and all, without asking.
  it('asks before another purchase replaces one with an unsaved change', async () => {
    const pane = await openInspector();
    await startRename();
    fireEvent.click(screen.getByRole('button', { name: /Trader Joe/i }));
    expect(screen.getByRole('alertdialog', { name: 'Discard changes?' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Keep editing' }));
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveValue('Coffee habit');
    expect(pane).toHaveTextContent('$6.50');

    fireEvent.click(screen.getByRole('button', { name: /Trader Joe/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }));
    expect(pane).toHaveTextContent('$84.20');
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('switches straight to another purchase when nothing is unsaved', async () => {
    const pane = await openInspector();
    fireEvent.click(screen.getByRole('button', { name: /Trader Joe/i }));
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(pane).toHaveTextContent('$84.20');
  });

  it('closes on Escape, asking first if a change is unsaved', async () => {
    const pane = await openInspector();
    fireEvent.keyDown(screen.getByRole('button', { name: 'Close purchase' }), { key: 'Escape' });
    expect(pane).toHaveTextContent('Select a purchase to inspect or edit it here.');

    fireEvent.click(screen.getByRole('button', { name: /Blue Bottle/i }));
    await startRename();
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'Name' }), { key: 'Escape' });
    expect(screen.getByRole('alertdialog', { name: 'Discard changes?' })).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole('button', { name: 'Keep editing' }), { key: 'Escape' });
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveValue('Coffee habit');
  });
});
