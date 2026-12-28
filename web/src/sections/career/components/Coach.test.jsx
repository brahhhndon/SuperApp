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

describe('a note becoming a line in the record', () => {
  const NOTE = { id: 7, body: 'I ran the Globex launch.', role_id: null };

  beforeEach(() => {
    career.get.mockResolvedValue({ ...COACH_DATA, questions: [], notes: [NOTE] });
    career.post.mockImplementation(async (path) => (path.endsWith('/propose')
      ? { candidates: ['Launched Globex.', 'Ran the Globex launch.'], rejected: [], cut: '' } : { id: 1 }));
  });
  afterEach(() => { cleanup(); vi.clearAllMocks(); });

  const box = () => screen.getByRole('textbox', { name: 'The sentence that will be stored' });
  const type = (value) => fireEvent.change(box(), { target: { value } });
  const roles = { roles: [{ id: 1, company: 'Acme Corp' }] };

  async function open() {
    render(<Coach data={roles} onChanged={vi.fn()} />);
    await screen.findByText('I ran the Globex launch.', { selector: 'p' });
  }
  async function add() {
    const card = box().closest('.career-note-card');
    fireEvent.change(card.querySelector('[aria-label="Which role this is about"]'), { target: { value: '1' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add to record' }));
    await waitFor(() => expect(career.post).toHaveBeenCalledWith('/notes/7/promote', expect.anything()));
    return career.post.mock.calls.find(([path]) => path === '/notes/7/promote')[1];
  }

  it('needs no model: the box starts with your words', async () => {
    await open();
    expect(box()).toHaveValue(NOTE.body);
    type('Ran the Globex launch in May.');
    expect(await add()).toEqual({
      body: 'Ran the Globex launch in May.', role_id: 1, origin: 'typed', confidence: 'remembered' });
    expect(career.post).not.toHaveBeenCalledWith('/notes/7/propose', expect.anything());
  });

  it('says a suggestion you edited came from one', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Suggest bullets' }));
    await screen.findByText('Launched Globex.', { selector: 'span' });
    expect(box()).toHaveValue('Launched Globex.');
    type('Launched Globex in May.');
    fireEvent.change(screen.getByRole('combobox', { name: 'What backs it up' }), { target: { value: 'documented' } });
    expect(await add()).toMatchObject({ origin: 'accepted', confidence: 'documented' });
  });

  it('so does a note drawn out of a document, kept as it is', async () => {
    career.get.mockResolvedValue({ ...COACH_DATA, questions: [], notes: [{ ...NOTE, words_from: 'document' }] });
    await open();
    expect(await add()).toMatchObject({ body: NOTE.body, origin: 'accepted' });
  });

  it('and one you went back on did not', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Suggest bullets' }));
    fireEvent.click(await screen.findByRole('radio', { name: 'The note as it is' }));
    expect(box()).toHaveValue(NOTE.body);
    expect(await add()).toMatchObject({ body: NOTE.body, origin: 'typed' });
  });
});

describe('a note stays a note until you add it', () => {
  const NOTE = { id: 7, body: 'I ran the Globex launch.', role_id: 1 };
  const propose = { candidates: ['Launched Globex.'], cut: '', rejected: [{ text: 'Grew Globex 40%.', reason: 'no 40% in the note' }] };

  beforeEach(() => {
    career.get.mockResolvedValue({ ...COACH_DATA, questions: [], notes: [NOTE] });
    career.post.mockImplementation(async (path) => (path.endsWith('/propose') ? propose : { id: 1 }));
  });
  afterEach(() => { cleanup(); vi.clearAllMocks(); });

  const box = () => screen.getByRole('textbox', { name: 'The sentence that will be stored' });
  const role = () => box().closest('.career-note-card').querySelector('[aria-label="Which role this is about"]');
  const addIt = () => screen.getByRole('button', { name: 'Add to record' });
  const open = async (props = {}) => {
    render(<Coach data={{ roles: [{ id: 1, company: 'Acme Corp' }] }} onChanged={vi.fn()} {...props} />);
    await screen.findByText(NOTE.body, { selector: 'p' });
  };

  it('a suggestion is asked for with its role, shows what was refused and why, and stores nothing', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Suggest bullets' }));
    expect(await screen.findByText('1 rejected for inventing something')).toBeInTheDocument();
    expect(screen.getByText(/Grew Globex 40%.*no 40% in the note/)).toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: /40%/ })).toBeNull();
    expect(career.post.mock.calls).toEqual([['/notes/7/propose', { role_id: 1 }]]);
  });

  it('needs a role and some words', async () => {
    await open();
    expect(addIt()).toBeEnabled();
    fireEvent.change(role(), { target: { value: '' } });
    expect(addIt()).toBeDisabled();
    fireEvent.change(role(), { target: { value: '1' } });
    fireEvent.change(box(), { target: { value: '  ' } });
    expect(addIt()).toBeDisabled();
  });

  it('a suggestion emptied and written over is your own words', async () => {
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Suggest bullets' }));
    await waitFor(() => expect(box()).toHaveValue('Launched Globex.'));
    fireEvent.change(box(), { target: { value: '' } });
    fireEvent.change(box(), { target: { value: 'Led the launch.' } });
    fireEvent.click(addIt());
    await waitFor(() => expect(career.post).toHaveBeenLastCalledWith('/notes/7/promote', {
      body: 'Led the launch.', role_id: 1, origin: 'typed', confidence: 'remembered' }));
  });

  it('says so when it could not be added, and keeps the words', async () => {
    career.post.mockRejectedValue(new Error('That role is archived.'));
    await open();
    fireEvent.click(addIt());
    expect(await screen.findByText('That role is archived.')).toBeInTheDocument();
    expect(box()).toHaveValue(NOTE.body);
    expect(addIt()).toBeEnabled();
  });
});

describe('filing a link as a talk', () => {
  const FOUND = { url: 'https://example.com/v', title: 'A chat', venue: 'Expo', kind: 'interview',
    happened_on: '2024-05', text: 'What was said.', note: '', starts_at: '' };

  beforeEach(() => {
    career.get.mockResolvedValue({ ...COACH_DATA, questions: [] });
    career.post.mockImplementation(async (path) => (path === '/sources/read' ? FOUND : { id: 1 }));
  });
  afterEach(() => { cleanup(); vi.clearAllMocks(); });

  it('opens it to correct first, and says which parts are guesses', async () => {
    render(<Coach data={PROFILE} onChanged={vi.fn()} />);
    fireEvent.change(await screen.findByLabelText('A link to read'), { target: { value: FOUND.url } });
    fireEvent.click(screen.getByRole('button', { name: 'Read link' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Add to talks' }));
    expect(career.post).not.toHaveBeenCalledWith('/talks', expect.anything());

    expect(screen.getAllByText(/from the page, check it/)).toHaveLength(2);
    fireEvent.change(screen.getByLabelText(/^Kind/), { target: { value: 'keynote' } });
    expect(screen.getAllByText(/from the page, check it/)).toHaveLength(1);

    fireEvent.click(screen.getByRole('button', { name: 'Add it' }));
    await screen.findByRole('button', { name: 'Filed' });
    expect(career.post).toHaveBeenCalledWith('/talks', expect.objectContaining({
      title: 'A chat', kind: 'keynote', happened_on: '2024-05', transcript: 'What was said.' }));
  });
});
