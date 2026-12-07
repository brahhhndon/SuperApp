import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AiLogView } from './AiLog.jsx';

describe('the AI log', () => {
  it('a week per feature, then the last calls, in plain words and 12-hour time', () => {
    render(<AiLogView
      summary={[{ feature: 'capture', calls: 24, failed: 1, typical_ms: 1840, last: '2026-10-26T22:15:00Z' }]}
      calls={[{ feature: 'capture', model: 'claude-haiku-5-5', latency_ms: 640, outcome: 'ok', at: '2026-10-26T22:15:00Z' },
        { feature: 'gist', model: 'claude-haiku-5-5', latency_ms: 2100, outcome: 'error', at: '2026-10-26T21:00:00Z' }]} />);
    const week = screen.getByRole('region', { name: 'This week' });
    expect(within(week).getByText('Add (filing)')).toBeTruthy();
    expect(within(week).getByText('1.8 s')).toBeTruthy();
    const last = screen.getByRole('region', { name: 'Last calls' });
    expect(within(last).getByText('Answered')).toBeTruthy();
    expect(within(last).getByText('error')).toBeTruthy();
    expect(within(last).getByText('640 ms')).toBeTruthy();
    expect(document.body.textContent).not.toMatch(/\b(?:[01]\d|2[0-3]):[0-5]\d\b/);
  });

  it('shows the tokens a provider reported, and a dash where it reported none (#32)', () => {
    render(<AiLogView
      summary={[{ feature: 'city', calls: 3, failed: 0, typical_ms: 900, last: '2026-11-14T10:00:00Z',
        tokens_in: 12400, tokens_out: 1830 }]}
      calls={[{ feature: 'city', model: 'groq:openai/gpt-oss-120b', latency_ms: 900, outcome: 'ok',
        at: '2026-11-14T10:00:00Z', tokens_in: 4100, tokens_out: 610, cost_usd: 0 },
      { feature: 'city', model: 'cloudflare:@cf/qwen/qwen3.8-27b', latency_ms: 30000, outcome: 'error',
        at: '2026-11-14T09:59:00Z', tokens_in: 0, tokens_out: 0, cost_usd: 0 }]} />);
    const week = screen.getByRole('region', { name: 'This week' });
    expect(within(week).getByText('12k in · 1.8k out')).toBeTruthy();
    const last = screen.getByRole('region', { name: 'Last calls' });
    expect(within(last).getByText('4.1k in · 610 out')).toBeTruthy();
    expect(within(last).getByText('—')).toBeTruthy();
  });

  it('shows dollars per call, per feature and per day against the cap (AI review Nov 19)', () => {
    render(<AiLogView
      summary={[{ feature: 'money-ask', calls: 2, failed: 0, typical_ms: 9000, last: '2026-11-19T15:00:00Z',
        tokens_in: 40000, tokens_out: 3000, cost_usd: 1.234 }]}
      calls={[{ feature: 'gist', model: 'claude-haiku-5-5', latency_ms: 700, outcome: 'ok',
        at: '2026-11-19T15:00:00Z', tokens_in: 900, tokens_out: 120, cost_usd: 0.00031 },
      { feature: 'city', model: 'groq:openai/gpt-oss-120b', latency_ms: 900, outcome: 'ok',
        at: '2026-11-19T14:00:00Z', tokens_in: 4100, tokens_out: 610, cost_usd: 0 },
      { feature: 'gist', model: 'claude-haiku-5-5', latency_ms: 2, outcome: 'refused',
        at: '2026-11-19T13:00:00Z', tokens_in: 0, tokens_out: 0, cost_usd: 0 }]}
      days={[{ day: '2026-11-19', calls: 3, paid_calls: 2, cost_usd: 1.24 },
        { day: '2026-11-18', calls: 0, paid_calls: 0, cost_usd: 0 }]}
      cap={{ daily_usd: 3, spent_today_usd: 1.24 }} />);
    const byDay = screen.getByRole('region', { name: 'Dollars by day' });
    expect(within(byDay).getByText('Today $1.24 of the $3.00 daily cap. Past it, paid calls are refused until midnight.')).toBeTruthy();
    expect(within(byDay).getByText('Thu, Nov 19')).toBeTruthy();
    const week = screen.getByRole('region', { name: 'This week' });
    expect(within(week).getByText('$1.23')).toBeTruthy();
    const last = screen.getByRole('region', { name: 'Last calls' });
    expect(within(last).getByText('$0.0003')).toBeTruthy();
    expect(within(last).getAllByText('$0')).toHaveLength(2);
    expect(within(last).getByText('Refused (daily cap)')).toBeTruthy();
  });

  it('says when the cap is off', () => {
    render(<AiLogView summary={[]} calls={[]} days={[{ day: '2026-11-19', calls: 1, paid_calls: 1, cost_usd: 4.5 }]}
      cap={{ daily_usd: null, spent_today_usd: 4.5 }} />);
    expect(screen.getByText('Today $4.50. The daily cap is off.')).toBeTruthy();
  });

  it('says so when there is nothing yet', () => {
    render(<AiLogView summary={[]} calls={[]} />);
    expect(screen.getByText('No model calls this week.')).toBeTruthy();
  });
});
