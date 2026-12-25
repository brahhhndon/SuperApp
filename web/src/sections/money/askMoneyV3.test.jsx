/**
 * Ask Money v3 (2026-12-07): a figure or row that is a sum of purchases links to them in Activity, with
 * the filters the server checked (apps/money/agent.py activity_link); one that isn't has no link; and the
 * sheet it was asked from closes first, as every other link out of a sheet does.
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AnswerView, EXAMPLES, Proposal } from './AskMoney.jsx';
import { fromSearch } from './activityFilters.js';

afterEach(cleanup);

const NOVEMBER = { from: '2026-11-01', to: '2026-11-30', category: 'eating_out', show: 'spending', whose: 'me' };

function Where() {
  const location = useLocation();
  return <output data-testid="where">{`${location.search}${location.hash}`}</output>;
}

const draw = (answer, onLeave = vi.fn()) => render(
  <MemoryRouter initialEntries={['/money#overview']}>
    <Routes><Route path="*" element={<><AnswerView answer={answer} onLeave={onLeave} /><Where /></>} /></Routes>
  </MemoryRouter>,
);

describe('the purchases behind a number', () => {
  it('links a figure to Activity with its filters, closing the sheet first', () => {
    const onLeave = vi.fn();
    draw({ summary: 'You spent $140 eating out.', figures: [
      { label: 'Eating out', amount: 140, activity: NOVEMBER },
      { label: 'Card balance', amount: 900, activity: null },
    ], rows: [] }, onLeave);
    const links = screen.getAllByRole('link', { name: /See the purchases behind/ });
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAccessibleName('See the purchases behind Eating out');
    fireEvent.click(links[0]);
    expect(onLeave).toHaveBeenCalledTimes(1);
    const where = screen.getByTestId('where').textContent;
    expect(where.endsWith('#activity')).toBe(true);
    // What Activity reads back is exactly what the server checked.
    expect(fromSearch(where.replace('#activity', ''))).toMatchObject(NOVEMBER);
  });

  it('links a row the same way, and a shop by its key with its name for the chip', () => {
    draw({ summary: 'S.', figures: [], rows: [
      { label: 'Uniqlo', detail: '3 purchases', amount: 260, activity: { shop: 'uniqlo', shopname: 'Uniqlo', show: 'spending' } },
      { label: 'Rent', detail: null, amount: 2500, activity: null },
    ] });
    const link = screen.getByRole('link', { name: 'See the purchases behind Uniqlo' });
    expect(link.getAttribute('href')).toBe('/money?show=spending&shop=uniqlo&shopname=Uniqlo#activity');
    expect(screen.queryByRole('link', { name: /behind Rent/ })).toBeNull();
  });
});

describe('a number to be careful with', () => {
  it('says which numbers Claude worked out, and when a list comes to another total', () => {
    draw({ summary: 'S.', worked_out: ['A year'], rows: [], figures: [
      { label: 'A year', amount: 1680, activity: { ...NOVEMBER, differs: true } }] });
    expect(screen.getByText('Worked out by Claude, not read from Money: A year.')).toBeTruthy();
    expect(screen.getByText('That list adds up to a different total.')).toBeTruthy();
    expect(screen.getByRole('link').getAttribute('href')).not.toMatch(/differs/);
  });

  it('says how many a proposal moves that you sorted yourself', () => {
    render(<Proposal proposal={{ id: 'p1', kind: 'category', title: 'Move 3 purchases to Gifts', total: 30, by_hand: 2, ids: ['a'] }} />);
    expect(screen.getByText(/\$30.00 in all. You sorted 2 of these yourself./)).toBeTruthy();
  });
});

describe('the examples', () => {
  it('offer the new questions', () => {
    expect(EXAMPLES).toContain('What’s left before payday?');
    expect(EXAMPLES.some((e) => /interest/.test(e))).toBe(true);
  });
});
