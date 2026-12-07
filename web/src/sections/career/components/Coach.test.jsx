import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import Coach from './Coach.jsx';
import { career } from '../../../shared/api.js';

vi.mock('../../../shared/api.js', async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    career: {
      get: vi.fn(),
      post: vi.fn(),
    },
  };
});

const COACH_DATA = {
  reading: { achievements: 6, metrics: 4, gaps: 3, notes: 0 },
  arc: [],
  coverage: [],
  facets: [],
  questions: [
    { id: 'q1', body: 'What was the measurable impact of the migration?', role_id: 'r1' },
    { id: 'q2', body: 'How many engineers did you coordinate across teams?', role_id: 'r1' },
    { id: 'q3', body: 'Which latency bottleneck did you fix first?', role_id: 'r2' },
  ],
  notes: [],
  stale: [],
  unshaped: 0,
};

const PROFILE = {
  roles: [
    { id: 'r1', company: 'Acme Corp' },
    { id: 'r2', company: 'Beta Labs' },
  ],
};

describe('Career Coach 1-at-a-time triage queue', () => {
  beforeEach(() => {
    career.get.mockResolvedValue(COACH_DATA);
    career.post.mockResolvedValue({ note_id: 'n1', follow_ups: [] });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it('shows only one open question at a time and preserves drafts when stepping', async () => {
    render(<Coach data={PROFILE} onChanged={vi.fn()} />);

    expect(await screen.findByText('Question 1 of 3')).toBeInTheDocument();
    expect(screen.getByText(COACH_DATA.questions[0].body)).toBeInTheDocument();
    expect(screen.queryByText(COACH_DATA.questions[1].body)).toBeNull();
    expect(screen.getAllByRole('textbox', { name: 'Your answer' })).toHaveLength(1);

    // Type a draft on question 1, skip to question 2, then step back and confirm draft persists.
    const box = screen.getByRole('textbox', { name: 'Your answer' });
    fireEvent.change(box, { target: { value: 'Cut p99 by 40%' } });

    fireEvent.click(screen.getByRole('button', { name: 'Skip to next question' }));
    expect(screen.getByText('Question 2 of 3')).toBeInTheDocument();
    expect(screen.getByText(COACH_DATA.questions[1].body)).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Your answer' })).toHaveValue('');

    fireEvent.click(screen.getByRole('button', { name: 'Previous question' }));
    expect(screen.getByText('Question 1 of 3')).toBeInTheDocument();
    expect(screen.getByRole('textbox', { name: 'Your answer' })).toHaveValue('Cut p99 by 40%');
  });

  it('saves an answer in place and advances on Next question', async () => {
    const onChanged = vi.fn();
    render(<Coach data={PROFILE} onChanged={onChanged} />);

    const box = await screen.findByRole('textbox', { name: 'Your answer' });
    fireEvent.change(box, { target: { value: 'Reduced deploy time from 45m to 6m.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save answer' }));

    await waitFor(() => {
      expect(career.post).toHaveBeenCalledWith('/coach/questions/q1/answer', {
        body: 'Reduced deploy time from 45m to 6m.',
        role_id: 'r1',
      });
    });

    const nextBtn = await screen.findByRole('button', { name: 'Next question' });
    career.get.mockResolvedValueOnce({ ...COACH_DATA, questions: COACH_DATA.questions.slice(1) });
    fireEvent.click(nextBtn);

    expect(await screen.findByText('Question 1 of 2')).toBeInTheDocument();
    expect(screen.getByText(COACH_DATA.questions[1].body)).toBeInTheDocument();
    expect(onChanged).toHaveBeenCalled();
  });

  it('dismisses the active question via Not this one', async () => {
    const onChanged = vi.fn();
    render(<Coach data={PROFILE} onChanged={onChanged} />);

    await screen.findByText('Question 1 of 3');
    career.get.mockResolvedValueOnce({ ...COACH_DATA, questions: COACH_DATA.questions.slice(1) });
    fireEvent.click(screen.getByRole('button', { name: 'Not this one' }));

    await waitFor(() => {
      expect(career.post).toHaveBeenCalledWith('/coach/questions/q1/dismiss', {});
    });
    expect(await screen.findByText('Question 1 of 2')).toBeInTheDocument();
    expect(onChanged).toHaveBeenCalled();
  });
  it('keeps a saved answer saved when you step away and back', async () => {
    // Review, 2026-11-23: Question held the follow-ups and remounts on every step, so
    // Skip then Previous reopened the answered question empty, ready to answer twice.
    career.post.mockResolvedValue({ note_id: 'n1', follow_ups: [{ id: 'f1', body: 'And how long did it take?' }] });
    render(<Coach data={PROFILE} onChanged={vi.fn()} />);
    const box = await screen.findByRole('textbox', { name: 'Your answer' });
    fireEvent.change(box, { target: { value: 'Cut p99 by 40%' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save answer' }));
    await screen.findByText(/Saved\./);
    fireEvent.click(screen.getByRole('button', { name: 'Skip to next question' }));
    expect(screen.getByText('Question 2 of 3')).toBeInTheDocument();
    expect(screen.queryByText(/Saved\./)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Previous question' }));
    expect(screen.getByText(/Saved\./)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save answer' })).toBeNull();
    expect(career.post).toHaveBeenCalledTimes(1);
  });

  it('has one Skip, in the header', async () => {
    render(<Coach data={PROFILE} onChanged={vi.fn()} />);
    await screen.findByText('Question 1 of 3');
    expect(screen.queryByRole('button', { name: 'Skip for now' })).toBeNull();
    expect(screen.getAllByRole('button', { name: /skip/i })).toHaveLength(1);
  });
});
