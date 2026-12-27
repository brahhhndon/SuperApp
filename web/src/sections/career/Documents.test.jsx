/**
 * The audit trail: which résumés went out, and what they said.
 *
 * `sent_at` and the citing-documents view were both in the schema and the repo
 * for weeks with nothing reaching them — `edit_document` had no route at all.
 * These are the tests that make the round trip real rather than nominal.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Tailor from './components/Tailor.jsx';
import History from './components/History.jsx';

const DOCUMENTS = [
  { id: 7, company: 'Acme', role_title: 'Field CTO', target_key: 'field-cto',
    verified: 1, sent_at: '', created_at: '2026-09-01 10:00:00' },
  { id: 8, company: 'Globex', role_title: 'VP Solutions', target_key: 'solutions',
    verified: 1, sent_at: '2026-08-14', created_at: '2026-08-10 10:00:00' },
];

const TAILOR_DATA = { targets: [{ key: 'field-cto', label: 'Field CTO' }], roles: [] };

function stub(routes) {
  const calls = [];
  global.fetch = vi.fn(async (url, options = {}) => {
    calls.push([String(url), options]);
    const key = Object.keys(routes).find((k) => String(url).includes(k));
    return { ok: true, status: 200, json: async () => (key ? routes[key] : {}) };
  });
  return calls;
}

beforeEach(() => { vi.restoreAllMocks(); });

describe('recording that a document went out', () => {
  it('says which of them have been sent', async () => {
    stub({ '/documents': { documents: DOCUMENTS }, '/pdf-available': { available: true } });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);

    expect(await screen.findByText(/^sent Fri Aug 14(, 2026)?$/)).toBeInTheDocument();
    // Six drafts for one company and no way to tell which one they have is
    // the state this replaces.
    expect(screen.getByText('not sent')).toBeInTheDocument();
  });

  it('records a date against the right document', async () => {
    const calls = stub({ '/documents': { documents: DOCUMENTS },
                         '/pdf-available': { available: true } });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);

    await userEvent.click(await screen.findByRole('button', { name: 'Mark sent' }));
    await userEvent.click(screen.getByRole('button', { name: 'Record it' }));

    await waitFor(() => expect(calls.some(([, o]) => o.method === 'PUT')).toBe(true));
    const [url, options] = calls.find(([, o]) => o.method === 'PUT');
    expect(url).toBe('/api/career/documents/7');
    // Local date, not toISOString() — at 8pm in New York that is tomorrow, and
    // this repo has shipped that bug three times now.
    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    expect(JSON.parse(options.body)).toEqual({
      sent_at: `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`,
    });
  });

  it('can take it back, because marking the wrong row is the likely mistake', async () => {
    const calls = stub({ '/documents': { documents: DOCUMENTS },
                         '/pdf-available': { available: true } });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);

    await userEvent.click(await screen.findByRole('button', { name: 'Not sent' }));

    await waitFor(() => expect(calls.some(([, o]) => o.method === 'PUT')).toBe(true));
    const [url, options] = calls.find(([, o]) => o.method === 'PUT');
    expect(url).toBe('/api/career/documents/8');
    expect(JSON.parse(options.body)).toEqual({ sent_at: '' });
  });
});

const HISTORY_DATA = {
  targets: [{ key: 'field-cto', label: 'Field CTO' }],
  roles: [{
    id: 1, company: 'Northwind', title: 'Global Field Architect', presented_as: '',
    started_on: '2026-01', ended_on: '', archived: 0, achievements: [
      { id: 55, body: 'Grew the alliance pipeline 35%.', confidence: 'documented',
        sensitivity: 'public', as_of: '', archived: 0, targets: {} },
    ],
  }],
};

describe('where a claim has already been asserted', () => {
  it('warns before you retype a figure that has already gone out', async () => {
    stub({ '/achievements/55/documents': { documents: [DOCUMENTS[1]] } });
    render(<History data={HISTORY_DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getByRole('button', { name: 'edit' }));

    // The distinction that matters: sent, not merely generated.
    expect(await screen.findByText(/Already sent/)).toBeInTheDocument();
    expect(screen.getByText(/Globex/)).toBeInTheDocument();
  });

  it('says so more quietly when nothing has been sent', async () => {
    stub({ '/achievements/55/documents': { documents: [DOCUMENTS[0]] } });
    render(<History data={HISTORY_DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getByRole('button', { name: 'edit' }));

    expect(await screen.findByText(/none sent/)).toBeInTheDocument();
    expect(screen.queryByText(/Already sent/)).not.toBeInTheDocument();
  });

  it('shows nothing at all for a claim that has never been used', async () => {
    stub({ '/achievements/55/documents': { documents: [] } });
    render(<History data={HISTORY_DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getByRole('button', { name: 'edit' }));

    await waitFor(() => expect(global.fetch).toHaveBeenCalled());
    expect(screen.queryByText(/generated document/)).not.toBeInTheDocument();
  });

  it('stays silent when the lookup fails, rather than making a save look broken', async () => {
    global.fetch = vi.fn(async () => ({
      ok: false, status: 500, statusText: 'Server Error', json: async () => ({}),
    }));
    render(<History data={HISTORY_DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getByRole('button', { name: 'edit' }));

    await waitFor(() => expect(global.fetch).toHaveBeenCalled());
    expect(screen.getByLabelText('What you did')).toBeInTheDocument();
    expect(screen.queryByText(/generated document/)).not.toBeInTheDocument();
  });
});

describe('choosing a layout', () => {
  const TEMPLATES = {
    default: 'classic',
    templates: [
      { key: 'classic', label: 'Classic', blurb: 'Serif, ruled headings.' },
      { key: 'compact', label: 'Compact', blurb: 'Smaller and tighter.' },
      { key: 'modern', label: 'Modern', blurb: 'Sans throughout.' },
    ],
  };

  it('previews without generating anything', async () => {
    const calls = stub({ '/templates': TEMPLATES, '/documents': { documents: DOCUMENTS },
                         '/pdf-available': { available: true } });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);

    await userEvent.click(await screen.findByRole('button', { name: 'Modern' }));
    const link = screen.getByRole('link', { name: 'Preview it' });
    expect(link).toHaveAttribute('href', '/api/career/preview?template=modern');
    // The point of the preview: no POST, no model call, nothing stored.
    expect(calls.every(([, o]) => (o.method || 'GET') === 'GET')).toBe(true);
  });

  it('describes what the chosen layout does', async () => {
    stub({ '/templates': TEMPLATES, '/documents': { documents: DOCUMENTS },
           '/pdf-available': { available: true } });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);

    expect(await screen.findByText('Serif, ruled headings.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Compact' }));
    expect(screen.getByText('Smaller and tighter.')).toBeInTheDocument();
  });

  it('re-renders a stored document in another layout without touching its date', async () => {
    const calls = stub({ '/templates': TEMPLATES, '/documents': { documents: DOCUMENTS },
                         '/pdf-available': { available: true } });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);

    const sent = (await screen.findByText(/^sent Fri Aug 14(, 2026)?$/)).closest('li');
    await userEvent.selectOptions(within(sent).getByLabelText('Layout'), 'compact');

    await waitFor(() => expect(calls.some(([, o]) => o.method === 'PUT')).toBe(true));
    const [url, options] = calls.find(([, o]) => o.method === 'PUT');
    expect(url).toBe('/api/career/documents/8');
    // The sent date has to ride along unchanged — changing a layout is not
    // un-sending a résumé.
    expect(JSON.parse(options.body)).toEqual({ sent_at: '2026-08-14', template: 'compact' });
  });
});

describe('generating and saving', () => {
  it('keeps the layout you chose, and says when a posting was cut', async () => {
    const calls = stub({
      '/documents': { id: 9, verified: true, documents: [] },
      '/pdf-available': { available: false },
      '/templates': { default: 'classic', templates: [
        { key: 'classic', label: 'Classic', blurb: 'c' }, { key: 'modern', label: 'Modern', blurb: 'm' }] },
      '/tailor': { document: { summary: '', bullets: [] }, problems: [], provider: 'claude', considered: 1,
        dropped: [], cut: 'Only the first 20,000 of this posting’s 30,000 characters were read.' },
    });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Modern' }));
    await userEvent.type(screen.getByPlaceholderText('Paste the job posting…'), 'We need someone to lead our alliances work.');
    await userEvent.click(screen.getByRole('button', { name: 'Tailor' }));
    expect(await screen.findByText(/Only the first 20,000/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Save this version' }));
    await screen.findByRole('button', { name: 'Saved' });
    const saved = calls.find(([u, o]) => u.endsWith('/documents') && o.method === 'POST');
    expect(JSON.parse(saved[1].body).template).toBe('modern');
    await waitFor(() => expect(calls.filter(([u, o]) => u.endsWith('/documents') && o.method !== 'POST')).toHaveLength(2));
    expect(screen.getByRole('button', { name: 'Modern' })).toHaveAttribute('aria-pressed', 'true');
  });
});
