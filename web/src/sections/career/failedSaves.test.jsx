/**
 * A save that failed says so (review, 2026-12-28). These had no catch: the
 * screen went back to how it was and nothing said why.
 */

import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, expect, it, vi } from 'vitest';
import Coach from './components/Coach.jsx';
import Compare from './components/Compare.jsx';
import History from './components/History.jsx';
import Identity from './components/Identity.jsx';
import Talks from './components/Talks.jsx';

const ROLE = {
  id: 1, company: 'Northwind', title: 'Architect', presented_as: '', started_on: '2026-01', ended_on: '', archived: 0,
  achievements: ['Grew it.', 'Built it.'].map((body, i) => ({
    id: 50 + i, body, confidence: 'documented', sensitivity: 'public', as_of: '', archived: 0, targets: {},
  })),
};
const talk = (id, title) => ({ id, title, venue: 'V', kind: 'talk', happened_on: '2026', through: '', times: 1,
  regions: 0, url: '', archived: 0, transcript_chars: 0 });
const DATA = { profile: {}, roles: [ROLE], targets: [], summaries: [], education: [], exclusions: [],
  talks: [talk(10, 'One'), talk(11, 'Two')] };
const RUNS = { imports: [{ id: 3, label: 'Old', created_at: '2026-09-08 10:00:00', claims: 3, pending: 2, conflicts: 0 }] };

const COACH = { reading: {}, arc: [], coverage: [], facets: [], questions: [], notes: [], stale: [], unshaped: 0 };
const ANSWERS = { '/compare': RUNS, '/coach': COACH };

const press = (name) => userEvent.click(screen.getAllByRole('button', { name })[0]);
const show = (Screen) => render(<Screen data={DATA} onChanged={async () => {}} />);

beforeEach(() => {
  global.fetch = vi.fn(async (url, options = {}) => {
    const read = !options.method || options.method === 'GET';
    return read
      ? { ok: true, status: 200, json: async () => ANSWERS[String(url).replace('/api/career', '')] || {} }
      : { ok: false, status: 500, statusText: 'Server Error', json: async () => ({ detail: 'The disk is full.' }) };
  });
});

it.each([
  ['reordering talks', Talks, () => press('Move this talk down')],
  ['reordering achievements', History, () => press('Move this bullet down')],
  ['deleting a role', History, async () => {
    await press('Details');
    await press('Delete role');
    await press(/^Delete Northwind/);
  }],
  ['saving an opening', Identity, async () => {
    const box = screen.getByLabelText('Default');
    await userEvent.type(box, 'Hello');
    await userEvent.click(within(box.closest('.career-summary')).getByRole('button', { name: 'Save' }));
    expect(box).toHaveValue('Hello');               // what was typed is kept
  }],
  ['adding education', Identity, async () => {
    const card = screen.getByText('Education').closest('.career-card');
    await userEvent.click(within(card).getByRole('button', { name: 'Add' }));
    await press('Add it');
  }],
  ['deleting a comparison', Compare, async () => {
    await userEvent.click(await screen.findByRole('button', { name: 'Remove' }));
    await press('Delete the review');
  }],
  ['adding a note', Coach, async () => {
    const card = (await screen.findByText('Something to add')).closest('.career-card');
    await userEvent.type(within(card).getByRole('textbox'), 'A win');
    await userEvent.click(within(card).getAllByRole('button').at(-1));
  }],
])('%s says why it failed', async (_what, Screen, act) => {
  show(Screen);
  await act();
  expect(await screen.findByText('The disk is full.')).toBeInTheDocument();
});
