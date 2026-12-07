/**
 * Ask Money v2 (roadmap X14), against jobs shaped like apps/money/agent.py's
 * `public`: follow-ups in one thread, a screen's context, proposals that are
 * previews through the existing routes, "What was sent", and charts drawn
 * from a tool's numbers.
 */
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import { setViewer } from '../../shared/viewer.js';
import AskMoney, { AnswerChart, AskAbout, Proposal, WhatWasSent } from './AskMoney.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

const HER = { person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] };
const HIM = { person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] };

beforeEach(() => { vi.clearAllMocks(); vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); cleanup(); setViewer(HIM); });

const flush = async (ms = 0) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); };
const done = (id, summary, more = {}) => ({
  id, status: 'done', steps: [], error: null, answer: { summary, figures: [], rows: [] }, proposals: [], charts: [],
  sent: [], turn: 1, fresh: false, ...more,
});
const ask = (words, label = /question/i) => {
  fireEvent.change(screen.getByLabelText(label), { target: { value: words } });
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }));
};

describe('a thread', () => {
  it('sends a follow-up with the answer it follows, and keeps both on screen', async () => {
    money.post.mockResolvedValueOnce({ id: 'j1', status: 'working', steps: [] });
    money.get.mockResolvedValueOnce(done('j1', 'October was $1,200.'));
    render(<AskMoney />);
    ask('What did October cost?');
    await flush(1500);
    expect(screen.getByText('October was $1,200.')).toBeTruthy();
    expect(screen.getByLabelText('A follow-up question').value).toBe('');

    money.post.mockResolvedValueOnce({ id: 'j2', status: 'working', steps: [] });
    money.get.mockResolvedValueOnce(done('j2', 'September was $900.', { turn: 2 }));
    ask('And September?', 'A follow-up question');
    await flush();
    expect(money.post).toHaveBeenLastCalledWith('/ask', { question: 'And September?', thread: 'j1' }, { keep: false });
    await flush(1500);
    expect(screen.getByText('October was $1,200.')).toBeTruthy();
    expect(screen.getByText('September was $900.')).toBeTruthy();
    expect(screen.getByText('And September?')).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'New question' }));
    expect(screen.queryByText('September was $900.')).toBeNull();
    money.post.mockResolvedValueOnce({ id: 'j3', status: 'working', steps: [] });
    ask('Fresh one');
    await flush();
    expect(money.post).toHaveBeenLastCalledWith('/ask', { question: 'Fresh one' }, { keep: false });
  });

  it('says when the earlier answers had expired', async () => {
    money.post.mockResolvedValueOnce({ id: 'j1', status: 'working', steps: [] });
    money.get.mockResolvedValueOnce(done('j1', 'Hi.', { fresh: true }));
    render(<AskMoney />);
    ask('Hello');
    await flush(1500);
    expect(screen.getByText(/had expired/)).toBeTruthy();
  });
});

describe('asked from a screen', () => {
  it('sends the screen with every question and names it', async () => {
    money.post.mockResolvedValue({ id: 'j1', status: 'working', steps: [] });
    money.get.mockResolvedValue({ id: 'j1', status: 'working', steps: [] });
    render(<AskAbout context={{ category: 'coffee', month: '2026-10' }} about="Coffee in October" />);
    fireEvent.click(screen.getByRole('button', { name: /Ask Money about Coffee in October/ }));
    expect(screen.getByPlaceholderText('Ask about Coffee in October')).toBeTruthy();
    expect(screen.queryByRole('group', { name: 'Examples' })).toBeNull();
    ask('Is this a lot?');
    await flush();
    expect(money.post).toHaveBeenCalledWith('/ask', { question: 'Is this a lot?',
      context: { category: 'coffee', month: '2026-10' } }, { keep: false });
  });
});

const RULE = {
  id: 'p1', kind: 'rule', title: 'Always put Blue Bottle in Coffee', category: 'coffee', category_name: 'Coffee',
  shop: 'Blue Bottle', transaction_id: 't1', ids: ['t1', 't2'], count: 2, total: 13,
  examples: [{ date: '2026-10-02', shop: 'Blue Bottle', amount: 6.5, now_in: 'Shopping' }],
};
const MOVE = {
  id: 'p2', kind: 'category', title: 'Move 2 purchases to Gifts', category: 'gifts', category_name: 'Gifts',
  ids: ['t5', 't6'], count: 2, total: 80, examples: [],
};
const ITEM = (id) => ({ id, date: '2026-10-02', amount: 6.5, name: 'Blue Bottle', merchant_name: 'Blue Bottle',
  category_name: 'Shopping', account_name: 'Card', account_mask: '1004' });

describe('a proposal', () => {
  beforeEach(() => { vi.useRealTimers(); });

  it('changes nothing until previewed and saved, then can be undone', async () => {
    money.post.mockImplementation((path) => Promise.resolve(
      path === '/rules/preview' ? { items: [ITEM('t1'), ITEM('t2')], would_change: 2 }
        : path === '/rules' ? { id: 9, changed: 2, undo: 'u1' } : {}));
    render(<ul><Proposal proposal={RULE} /></ul>);
    expect(screen.getByText('Always put Blue Bottle in Coffee')).toBeTruthy();
    expect(money.post).not.toHaveBeenCalled();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Preview' })); });
    expect(money.post).toHaveBeenCalledWith('/rules/preview', { transaction_id: 't1', category: 'coffee' });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Save and move all 2' })); });
    expect(money.post).toHaveBeenCalledWith('/rules', { transaction_id: 't1', category: 'coffee' });
    expect(screen.getByRole('status').textContent).toContain('Rule saved, 2 purchases moved');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Undo' })); });
    expect(money.post).toHaveBeenLastCalledWith('/transactions/batch/undo', { undo: 'u1' });
  });

  it('for her, a rule’s preview keeps only the purchases Claude found on her accounts', async () => {
    setViewer(HER);
    money.post.mockImplementation((path) => Promise.resolve(
      path === '/rules/preview' ? { items: [ITEM('t1'), ITEM('his-1')], would_change: 2 } : { changed: 1, undo: 'u' }));
    render(<ul><Proposal proposal={{ ...RULE, ids: ['t1'] }} /></ul>);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Preview' })); });
    expect(screen.getAllByRole('checkbox')).toHaveLength(1);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Save and move it' })); });
    expect(money.post).toHaveBeenLastCalledWith('/rules', { transaction_id: 't1', category: 'coffee', only: ['t1'] });
  });

  it('a move previews by the batch route and moves only on its button', async () => {
    money.post.mockImplementation((path) => Promise.resolve(
      path === '/transactions/batch/preview' ? { count: 2 } : { changed: 2, undo: 'u2' }));
    render(<ul><Proposal proposal={MOVE} /></ul>);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Preview' })); });
    expect(money.post).toHaveBeenCalledWith('/transactions/batch/preview', { ids: ['t5', 't6'], category: 'gifts' });
    expect(money.post).toHaveBeenCalledTimes(1);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Move 2 purchases' })); });
    expect(money.post).toHaveBeenLastCalledWith('/transactions/batch', { action: 'category', ids: ['t5', 't6'], category: 'gifts' });
    expect(screen.getByRole('status').textContent).toContain('2 purchases moved to Gifts');
  });

  it('says when the preview fails', async () => {
    money.post.mockRejectedValue(new Error('That rule is not shared with you.'));
    render(<ul><Proposal proposal={RULE} /></ul>);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Preview' })); });
    expect(screen.getByRole('alert').textContent).toBe('That rule is not shared with you.');
  });
});

describe('what was sent, and charts', () => {
  it('lists every lookup and the data it returned', () => {
    render(<WhatWasSent sent={[
      { kind: 'question', label: 'Your question', data: 'Where did it go?' },
      { kind: 'tool', tool: 'top_shops', label: 'Top shops, 2026-10-01 to 2026-10-31', data: '{"shops": []}' },
    ]} />);
    expect(screen.getByText('What was sent to Claude · 1 lookup')).toBeTruthy();
    expect(screen.getByText('Top shops, 2026-10-01 to 2026-10-31')).toBeTruthy();
    expect(screen.getByText('{"shops": []}')).toBeTruthy();
  });

  it('draws a series with each amount in words and a key for two', () => {
    render(<AnswerChart chart={{ kind: 'bars', title: 'Money in and out, by month', labels: ['2026-10', '2026-11'],
      series: [{ name: 'Came in', values: [3000, 1000] }, { name: 'Spent', values: [2000, 500] }], partial_last: true }} />);
    const fig = screen.getByRole('figure', { name: 'Money in and out, by month' });
    expect(within(fig).getByText('2026-11 (so far)')).toBeTruthy();
    expect(within(fig).getByText('$3,000')).toBeTruthy();
    expect(within(fig).getAllByText('Came in').length).toBeGreaterThan(0);
  });

  it('shows an answer’s chart, proposals and disclosure together', async () => {
    money.post.mockResolvedValueOnce({ id: 'j1', status: 'working', steps: [] });
    money.get.mockResolvedValueOnce(done('j1', 'I drafted a rule.', {
      proposals: [RULE],
      charts: [{ kind: 'bars', title: 'Top shops', labels: ['A', 'B'], series: [{ name: 'Spent', values: [5, 3] }] }],
      sent: [{ kind: 'question', label: 'Your question', data: 'Fix coffee' }],
    }));
    render(<AskMoney />);
    ask('Fix coffee');
    await flush(1500);
    expect(screen.getByRole('list', { name: 'Claude’s proposals' })).toBeTruthy();
    expect(screen.getByRole('figure', { name: 'Top shops' })).toBeTruthy();
    expect(screen.getByText('What was sent to Claude')).toBeTruthy();
  });
});
