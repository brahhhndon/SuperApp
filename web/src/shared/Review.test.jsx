/**
 * The weekly review (docs/specs/today.md): it walks its four steps, a skip
 * is sent so Monday can bring it back, Monday walks only what was skipped,
 * and the goals say "2 of 3" and "Goal met", never "behind".
 */
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { GoalsStrip } from './Goals.jsx';
import Review from './Review.jsx';
import { review } from './api.js';

vi.mock('./api.js', async (real) => ({
  ...(await real()),
  review: { get: vi.fn(), finish: vi.fn(), setGoal: vi.fn() },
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
  steps: {
    inbox: { captures: [{ id: 'c1', kind: 'draft', title: 'Ask about the mole recipe' }], needs: { now: 1, today: 1 } },
    back: [{ date: '2026-11-05', day: 'Thu Nov 5', section: 'dining', title: 'Torrisi', detail: 'Canceled' }],
    ahead: { trip: { name: 'Kyoto', when: 'in 23 days' }, nights: [{ date: '2026-11-20', day: 'Fri Nov 20', name: 'Lilia', status: 'confirmed' }], events: [] },
    someday: { recipes: ['Pozole'], recipes_total: 4, restaurants: [], restaurants_total: 0 },
  },
  ...over,
});

const paint = () => render(<MemoryRouter><Review /></MemoryRouter>);
const next = () => userEvent.click(screen.getByRole('button', { name: /^(Next|Finish review)$/ }));

beforeEach(() => {
  vi.clearAllMocks();
  globalThis.history.replaceState(null, '', '/review');
});

describe('the weekly review', () => {
  it('walks its four steps in order and finishes with nothing skipped', async () => {
    review.get.mockResolvedValue(answer());
    review.finish.mockResolvedValue(answer({ due: false, done: { at: 'x', skipped: [] } }));
    paint();
    expect(await screen.findByRole('heading', { name: 'Empty the inbox' })).toBeInTheDocument();
    expect(screen.getByText('Ask about the mole recipe')).toBeInTheDocument();
    expect(screen.getByText(/2 things need you on Today/)).toBeInTheDocument();
    await next();
    expect(screen.getByRole('heading', { name: 'Look back' })).toBeInTheDocument();
    expect(screen.getByText('Thu Nov 5 · Canceled')).toBeInTheDocument();
    await next();
    expect(screen.getByText('Kyoto in 23 days')).toBeInTheDocument();
    await next();
    expect(screen.getByRole('heading', { name: 'Someday' })).toBeInTheDocument();
    expect(screen.getByText('Every starred restaurant has a night planned.')).toBeInTheDocument();
    await next();
    expect(review.finish).toHaveBeenCalledWith([]);
    expect(await screen.findByRole('status')).toHaveTextContent('Review done');
  });

  it('sends what was skipped, so Monday can bring it back', async () => {
    review.get.mockResolvedValue(answer());
    review.finish.mockResolvedValue(answer({ due: false, done: { at: 'x', skipped: ['ahead'] } }));
    paint();
    await screen.findByRole('heading', { name: 'Empty the inbox' });
    await next();
    await next();
    await userEvent.click(screen.getByRole('button', { name: 'Skip for now' }));
    await next();
    expect(review.finish).toHaveBeenCalledWith(['ahead']);
    expect(await screen.findByRole('status')).toHaveTextContent('Look ahead five weeks');
  });

  it('on Monday walks only the skipped steps', async () => {
    review.get.mockResolvedValue(answer({ today: '2026-11-09', done: { at: 'x', skipped: ['ahead', 'someday'] } }));
    review.finish.mockResolvedValue(answer({ due: false, done: { at: 'y', skipped: [] } }));
    paint();
    expect(await screen.findByRole('heading', { name: 'Look ahead five weeks' })).toBeInTheDocument();
    expect(screen.getByText(/Carried from Sunday · Step 1 of 2/)).toBeInTheDocument();
    await next();
    await next();
    expect(review.finish).toHaveBeenCalledWith([]);
  });

  it('keeps the step in the address', async () => {
    review.get.mockResolvedValue(answer());
    paint();
    await screen.findByRole('heading', { name: 'Empty the inbox' });
    await next();
    expect(globalThis.location.hash).toBe('#back');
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

  it('change their targets from the review, at once and saved', async () => {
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


describe('what the review gathers', () => {
  it('looks back with that week’s goals, and ahead at every trip', async () => {
    const base = answer();
    review.get.mockResolvedValue(answer({
      week_goals: [{ id: 'cooked', label: 'Cooked at home', count: 3, target: 3, period: 'that week', line: 'Cooked at home 3 of 3 that week' }],
      steps: { ...base.steps, ahead: { ...base.steps.ahead, trips: [
        { name: 'Kyoto', start: '2026-12-01', when: 'in 23 days' }, { name: 'Lisbon', start: '2026-12-11', when: 'in 33 days' }] } },
    }));
    paint();
    await screen.findByRole('heading', { name: 'Empty the inbox' });
    await next();
    expect(screen.getByRole('list', { name: 'Goals for Nov 2–8' })).toHaveTextContent('3 of 3 that week');
    await next();
    expect(screen.getByText('Kyoto in 23 days')).toBeInTheDocument();
    expect(screen.getByText('Lisbon in 33 days')).toBeInTheDocument();
  });
});
