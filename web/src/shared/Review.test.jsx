/**
 * The weekly check-in (docs/specs/today.md): one Money card that ends with
 * Done, the goals under it, and the two lists kept from the weekly review.
 */
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { GoalsStrip } from './Goals.jsx';
import Review from './Review.jsx';
import { ApiError, money, review } from './api.js';

vi.mock('./api.js', async (real) => ({
  ...(await real()),
  review: { get: vi.fn(), finish: vi.fn(), setGoal: vi.fn() },
  money: { get: vi.fn() },
}));

const answer = (over = {}) => ({
  today: '2026-11-08',
  week: { key: '2026-11-08', from: '2026-11-02', to: '2026-11-08', label: 'Nov 2–8' },
  due: true,
  done: null,
  goals: [
    { id: 'cooked', label: 'Cooked at home', period: 'this week', count: 3, target: 3, met: true, line: '' },
    { id: 'dates', label: 'Date nights', period: 'this month', count: 1, target: 2, met: false, line: '' },
  ],
  ahead: { trips: [{ name: 'Kyoto', start: '2026-12-01', when: 'in 23 days' }, { name: 'Lisbon', start: '2026-12-11', when: 'in 33 days' }],
    nights: [{ date: '2026-11-20', day: 'Fri Nov 20', name: 'Lilia', status: 'confirmed' }], events: [] },
  someday: { recipes: ['Pozole'], recipes_total: 4, restaurants: [], restaurants_total: 0 },
  ...over,
});

const figures = (over = {}) => ({
  connected: true, spent: 412.4, to_sort: 12, bill_days: 7, bills_total: 92, behind: [],
  bills: [{ date: '2026-11-09', name: 'Power', amount: 80, variable: true }, { date: '2026-11-12', name: 'Tunewave', amount: 12, variable: false }],
  ...over,
});

const paint = () => render(<MemoryRouter><Review /></MemoryRouter>);
const card = () => screen.findByRole('region', { name: 'Your money' });

beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  review.get.mockResolvedValue(answer());
  money.get.mockResolvedValue(figures());
});

describe('the weekly check-in', () => {
  it('says what was spent, what to sort and what is due, and ends with Done', async () => {
    review.finish.mockResolvedValue(answer({ due: false, done: { at: 'x' } }));
    paint();
    expect(await screen.findByText('$412')).toBeInTheDocument();
    expect(screen.getByText('Spent this week')).toBeInTheDocument();
    expect(money.get).toHaveBeenCalledWith('/check-in?start=2026-11-02&end=2026-11-08');
    expect(screen.getByRole('link', { name: /12 purchases to sort/ })).toHaveAttribute('href', '/money?show=need-you#activity');
    expect(screen.getByRole('heading', { name: '2 bills due in the next 7 days · $92.00' })).toBeInTheDocument();
    expect(screen.getByText('about $80.00')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Done for Nov 2–8');
    expect(screen.queryByRole('button', { name: 'Done' })).toBeNull();
  });

  it('after the week has ended names its days, and says so when there is nothing', async () => {
    review.get.mockResolvedValue(answer({ today: '2026-11-09' }));
    money.get.mockResolvedValue(figures({ to_sort: 0, bills: [], bills_total: 0, behind: ['Coastal'] }));
    paint();
    expect(await screen.findByText('Spent Nov 2–8')).toBeInTheDocument();
    expect(screen.getByText('Nothing to sort')).toBeInTheDocument();
    expect(screen.getByText('No bills due in the next 7 days')).toBeInTheDocument();
    expect(screen.getByText(/Coastal hasn’t been read lately/)).toBeInTheDocument();
  });

  it('with Money unreadable shows no figure and no Done, and can try again', async () => {
    money.get.mockRejectedValueOnce(new ApiError('Money is busy', 500));
    paint();
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Money couldn’t be read');
    expect(screen.queryByText(/\$/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Done' })).toBeNull();
    expect(screen.getByRole('button', { name: /Look ahead five weeks/ })).toBeInTheDocument();
    await userEvent.click(within(alert).getByRole('button', { name: 'Try again' }));
    expect(await screen.findByText('$412')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('hides every amount where Money hides them', async () => {
    localStorage.setItem('super-app:money-hide-amounts', 'on');
    paint();
    expect(await screen.findByText('Tunewave')).toBeInTheDocument();
    expect((await card()).textContent).not.toMatch(/\$|\d{2}\.\d{2}/);
  });
});

describe('the two lists it kept', () => {
  it('are folded, and open to the next five weeks and the someday lists', async () => {
    paint();
    const ahead = await screen.findByRole('button', { name: /Look ahead five weeks/ });
    expect(screen.queryByText('Lilia')).toBeNull();
    await userEvent.click(ahead);
    expect(screen.getByText('Kyoto in 23 days')).toBeInTheDocument();
    expect(screen.getByText('Lisbon in 33 days')).toBeInTheDocument();
    expect(screen.getByText('Lilia')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Someday/ }));
    expect(screen.getByText('Recipes to try · 4')).toBeInTheDocument();
    expect(screen.getByText('Every starred restaurant has a night planned.')).toBeInTheDocument();
  });

  it('say when a section behind them could not be read', async () => {
    review.get.mockResolvedValue(answer({ errors: { dining: 'x' } }));
    paint();
    expect(await screen.findByText(/Date Night couldn’t be read/)).toBeInTheDocument();
  });
});

describe('the goals', () => {
  it('say how many of how many, and a goal met in words', () => {
    render(<GoalsStrip goals={answer().goals} />);
    const [cooked, dates] = within(screen.getByRole('list', { name: 'Goals' })).getAllByRole('listitem');
    expect(cooked).toHaveTextContent('3 of 3 this week');
    expect(cooked).toHaveTextContent('Goal met');
    expect(dates).toHaveTextContent('1 of 2 this month');
    expect(dates).not.toHaveTextContent('Goal met');
    expect(screen.queryByText(/behind/i)).toBeNull();
  });

  it('change their targets from the page, at once and saved', async () => {
    review.get.mockResolvedValue(answer());
    review.setGoal.mockResolvedValue(answer());
    paint();
    expect(await screen.findByRole('list', { name: 'Goals' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Raise/ })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Change goals' }));
    await userEvent.click(screen.getByRole('button', { name: 'Raise the date nights goal' }));
    expect(review.setGoal).toHaveBeenCalledWith('dates', 3);
    expect(screen.getByRole('button', { name: 'Lower the cooked at home goal' })).toBeEnabled();
  });
});
