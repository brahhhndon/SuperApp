/**
 * Reviewing an old résumé against the record.
 *
 * The assertion that matters is `sends the text in the box, not the text on
 * the paper`. "What you accept is stored as written" is the rule the whole
 * section is built on, and a review queue is where it would be easiest to
 * quietly break — the obvious implementation posts the row's own text back.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Compare from './components/Compare.jsx';

const DATA = {
  roles: [
    { id: 1, company: 'Northwind', title: 'Global Field Architect', presented_as: '', archived: 0 },
    { id: 2, company: 'Contoso', title: 'Enterprise Solution Architect', archived: 0 },
  ],
};

const RUN = {
  id: 3,
  label: '2019 résumé',
  body: 'the whole document',
  claims: [
    { id: 10, import_id: 3, text: 'Grew the alliance pipeline by 35% across four ecosystems.',
      verdict: 'conflict', matched_id: 99, score: 81, status: 'pending', promoted_to: '',
      matched_body: 'Grew the alliance pipeline 28% across four partner ecosystems.' },
    { id: 11, import_id: 3, text: 'Built the partner certification program from nothing.',
      verdict: 'missing', matched_id: null, matched_body: '', score: 12,
      status: 'pending', promoted_to: '' },
    { id: 12, import_id: 3, text: 'Closed 1.2 million in expansion revenue.',
      verdict: 'present', matched_id: 98, matched_body: 'Closed $1.2M in expansion revenue.',
      score: 88, status: 'dismissed', promoted_to: '' },
  ],
};

const LIST = {
  imports: [{ id: 3, label: '2019 résumé', created_at: '2026-09-08 10:00:00',
              claims: 3, pending: 2, accepted: 0, conflicts: 1 }],
};

function stub(routes = {}) {
  const calls = [];
  global.fetch = vi.fn(async (url, options = {}) => {
    calls.push([String(url), options]);
    const key = Object.keys(routes).sort((a, b) => b.length - a.length)
      .find((k) => String(url).includes(k));
    return { ok: true, status: 200, json: async () => (key ? routes[key] : {}) };
  });
  return calls;
}

const ROUTES = { '/compare/3': RUN, '/compare': LIST };

beforeEach(() => { vi.restoreAllMocks(); });

async function openReview() {
  const calls = stub(ROUTES);
  render(<Compare data={DATA} onChanged={async () => {}} />);
  await userEvent.click(await screen.findByRole('button', { name: 'Review' }));
  await screen.findByText(/still to review/);
  return calls;
}

describe('the list of runs', () => {
  it('says where to pick up', async () => {
    stub(ROUTES);
    render(<Compare data={DATA} onChanged={async () => {}} />);

    expect(await screen.findByText(/2 of 3 left to review/)).toBeInTheDocument();
    expect(screen.getByText('1 disagree')).toBeInTheDocument();
  });

  it('does not compare anything until there is something to compare', async () => {
    stub(ROUTES);
    render(<Compare data={DATA} onChanged={async () => {}} />);

    const button = await screen.findByRole('button', { name: 'Compare it' });
    expect(button).toBeDisabled();

    await userEvent.type(screen.getByPlaceholderText('Paste the whole thing…'), 'too short');
    expect(button).toBeDisabled();
  });
});

describe('reviewing', () => {
  it('shows what disagrees, and what it disagrees with', async () => {
    await openReview();
    const row = screen.getByText(/Grew the alliance pipeline by 35%/).closest('li');
    expect(within(row).getByText('Disagrees')).toBeInTheDocument();
    expect(within(row).getByText(/28% across four partner ecosystems/)).toBeInTheDocument();
    expect(within(row).getByText(/81%/)).toBeInTheDocument();
  });

  it('hides the reviewed ones until asked', async () => {
    await openReview();
    expect(screen.queryByText(/Closed 1.2 million/)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Reviewed \(1\)/ }));
    expect(screen.getByText(/Closed 1.2 million/)).toBeInTheDocument();
  });

  it('sends the text in the box, not the text on the paper', async () => {
    const calls = await openReview();
    const row = screen.getByText(/Built the partner certification program/).closest('li');

    await userEvent.click(within(row).getByRole('button', { name: 'Keep it' }));
    const box = within(row).getByRole('textbox');
    await userEvent.clear(box);
    await userEvent.type(box, 'Built the partner certification program, now 40 partners.');
    await userEvent.click(within(row).getByRole('button', { name: 'Add as a new claim' }));

    await waitFor(() => expect(calls.some(([u]) => u.includes('/accept'))).toBe(true));
    const [url, options] = calls.find(([u]) => u.includes('/accept'));
    expect(url).toBe('/api/career/compare/claims/11/accept');
    expect(JSON.parse(options.body)).toEqual({
      body: 'Built the partner certification program, now 40 partners.',
      role_id: 1,
    });
  });

  it('offers to replace only where there is something to replace', async () => {
    await openReview();

    const missing = screen.getByText(/Built the partner certification/).closest('li');
    await userEvent.click(within(missing).getByRole('button', { name: 'Keep it' }));
    expect(within(missing).queryByRole('button', { name: /Replace/ })).not.toBeInTheDocument();

    const conflict = screen.getByText(/Grew the alliance pipeline by 35%/).closest('li');
    await userEvent.click(within(conflict).getByRole('button', { name: 'Keep it' }));
    expect(within(conflict).getByRole('button', { name: /Replace/ })).toBeInTheDocument();
  });

  it('resolves a conflict over the claim it matched', async () => {
    const calls = await openReview();
    const row = screen.getByText(/Grew the alliance pipeline by 35%/).closest('li');

    await userEvent.click(within(row).getByRole('button', { name: 'Keep it' }));
    await userEvent.click(within(row).getByRole('button', { name: /Replace/ }));

    await waitFor(() => expect(calls.some(([u]) => u.includes('/accept'))).toBe(true));
    const [, options] = calls.find(([u]) => u.includes('/accept'));
    const sent = JSON.parse(options.body);
    expect(sent.replace_id).toBe(99);
    expect(sent.role_id).toBeUndefined();
  });

  it('can put back something it set aside', async () => {
    const calls = await openReview();
    await userEvent.click(screen.getByRole('button', { name: /Reviewed \(1\)/ }));
    const row = screen.getByText(/Closed 1.2 million/).closest('li');

    await userEvent.click(within(row).getByRole('button', { name: 'Reopen' }));

    await waitFor(() => expect(calls.some(([, o]) => o.method === 'PUT')).toBe(true));
    const [url, options] = calls.find(([, o]) => o.method === 'PUT');
    expect(url).toBe('/api/career/compare/claims/12');
    expect(JSON.parse(options.body)).toEqual({ status: 'pending' });
  });

  it('lets a claim be filed under a role other than the first', async () => {
    const calls = await openReview();
    const row = screen.getByText(/Built the partner certification/).closest('li');

    await userEvent.click(within(row).getByRole('button', { name: 'Keep it' }));
    await userEvent.selectOptions(within(row).getByRole('combobox'), '2');
    await userEvent.click(within(row).getByRole('button', { name: 'Add as a new claim' }));

    await waitFor(() => expect(calls.some(([u]) => u.includes('/accept'))).toBe(true));
    expect(JSON.parse(calls.find(([u]) => u.includes('/accept'))[1].body).role_id).toBe(2);
  });

  it('will not accept an emptied box', async () => {
    await openReview();
    const row = screen.getByText(/Built the partner certification/).closest('li');

    await userEvent.click(within(row).getByRole('button', { name: 'Keep it' }));
    await userEvent.clear(within(row).getByRole('textbox'));

    expect(within(row).getByRole('button', { name: 'Add as a new claim' })).toBeDisabled();
  });
});
