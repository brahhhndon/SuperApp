/**
 * Ask Money and the subscription check, against answers shaped like
 * apps/money/agent.py's.
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { money } from '../../shared/api.js';
import AskMoney, { EXAMPLES } from './AskMoney.jsx';
import SubscriptionCheck from './SubscriptionCheck.jsx';

vi.mock('../../shared/api.js', async (real) => {
  const actual = await real();
  return { ...actual, money: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), del: vi.fn() } };
});

beforeEach(() => { vi.clearAllMocks(); vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

const flush = async (ms = 0) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); };

describe('Ask Money', () => {
  it('asks in the body, names each step, and shows the answer as Claude’s', async () => {
    money.post.mockResolvedValue({ id: 'j1', status: 'working', steps: [], answer: null, error: null });
    money.get
      .mockResolvedValueOnce({ id: 'j1', status: 'working', steps: ['Adding up spending by category'], answer: null, error: null })
      .mockResolvedValueOnce({
        id: 'j1', status: 'done', steps: ['Adding up spending by category'], error: null,
        answer: { summary: 'You spent $412 eating out in October.', figures: [{ label: 'Eating out', amount: 412 }],
          rows: [{ label: 'Sweetgreen', detail: '6 visits', amount: 82.5 }], caveat: 'Private purchases aren’t included.' },
      });
    render(<AskMoney />);
    fireEvent.click(screen.getByRole('button', { name: EXAMPLES[0] }));
    await flush();
    expect(money.post).toHaveBeenCalledWith('/ask', { question: EXAMPLES[0] }, { keep: false });
    expect(screen.getByRole('button', { name: 'Asking…' })).toBeDisabled();

    await flush(1500);
    expect(screen.getByRole('status').textContent).toBe('Adding up spending by category…');
    expect(money.get).toHaveBeenLastCalledWith('/ask/j1', { keep: false });

    await flush(1500);
    expect(screen.getByText('You spent $412 eating out in October.')).toBeTruthy();
    expect(screen.getByText('AI · Claude, from your Money data')).toBeTruthy();
    expect(screen.getByText('$412.00')).toBeTruthy();
    expect(screen.getByText('Sweetgreen')).toBeTruthy();
    expect(screen.getByText('Private purchases aren’t included.')).toBeTruthy();
    // Ready for a follow-up: the box is empty, so Ask waits for words.
    expect(screen.getByLabelText('A follow-up question').value).toBe('');
    expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled();
  });

  it('says when Claude couldn’t answer, and when the question was refused', async () => {
    money.post.mockResolvedValueOnce({ id: 'j2', status: 'working', steps: [] });
    money.get.mockResolvedValueOnce({ id: 'j2', status: 'failed', steps: [], answer: null, error: 'Anthropic is down' });
    render(<AskMoney />);
    fireEvent.change(screen.getByLabelText('A question about your money'), { target: { value: 'Anything?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }));
    await flush(1500);
    expect(screen.getByRole('alert').textContent).toContain('Anthropic is down');

    money.post.mockRejectedValueOnce(new Error('Keep the question under 500 characters.'));
    fireEvent.change(screen.getByLabelText('A question about your money'), { target: { value: 'Anything else?' } });
    fireEvent.click(screen.getByRole('button', { name: 'Ask' }));
    await flush();
    expect(screen.getAllByRole('alert').at(-1).textContent).toBe('Keep the question under 500 characters.');
  });

  it('stops asking after it leaves the screen', async () => {
    money.post.mockResolvedValue({ id: 'j3', status: 'working', steps: [] });
    money.get.mockResolvedValue({ id: 'j3', status: 'working', steps: [] });
    const { unmount } = render(<AskMoney />);
    fireEvent.click(screen.getByRole('button', { name: EXAMPLES[1] }));
    await flush(1500);
    const calls = money.get.mock.calls.length;
    unmount();
    await flush(6000);
    expect(money.get.mock.calls.length).toBe(calls);
  });
});

describe('the subscription check', () => {
  it('shows what Claude noticed as Claude’s, and checks again on one press', async () => {
    money.get.mockResolvedValue({ month: '2026-11', created_at: 'x', findings: [
      { kind: 'overlap', title: 'Two streaming services', why: 'Netflix $15.49 and Hulu $17.99.', ids: [1, 2],
        names: ['Netflix', 'Hulu'], monthly_saving: 15.49 }] });
    money.post.mockResolvedValue({ month: '2026-11', created_at: 'y', findings: [] });
    render(<SubscriptionCheck />);
    await flush();
    expect(screen.getByText('Two streaming services')).toBeTruthy();
    expect(screen.getByText('AI · Claude noticed')).toBeTruthy();
    expect(screen.getByText(/Overlap · Netflix/)).toBeTruthy();
    expect(screen.getByText('$15/mo')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Check again' }));
    await flush();
    expect(money.post).toHaveBeenCalledWith('/audit', {});
    expect(screen.getByText('Nothing stood out.')).toBeTruthy();
  });

  it('before the first check, says when it runs', async () => {
    money.get.mockResolvedValue({ month: null, created_at: null, findings: [] });
    render(<SubscriptionCheck />);
    await flush();
    expect(screen.getByText(/on the 1st of each month/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Check now' })).toBeTruthy();
  });
});
