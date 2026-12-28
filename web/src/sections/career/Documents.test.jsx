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

describe('a stored version in the list', () => {
  const list = { '/documents': { documents: DOCUMENTS } };
  const row = async (name) => (await screen.findByText(name)).closest('li');

  it('has its PDF there too, when the server can draw one', async () => {
    stub({ ...list, '/pdf-available': { available: true } });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);
    const link = within(await row(/Globex/)).getByRole('link', { name: 'PDF' });
    expect(link).toHaveAttribute('href', '/api/career/documents/8/pdf');
  });

  it('has no PDF button when the server cannot', async () => {
    stub({ ...list, '/pdf-available': { available: false } });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);
    expect(within(await row(/Globex/)).queryByRole('link', { name: 'PDF' })).toBeNull();
  });

  it('gives the sent date back with Undo', async () => {
    const calls = stub({ '/pdf-available': { available: true } });
    const answer = global.fetch;
    const documents = DOCUMENTS.map((d) => ({ ...d }));
    global.fetch = vi.fn(async (url, options = {}) => {        // the server keeps what it is told
      if (options.method === 'PUT') Object.assign(documents[1], JSON.parse(options.body));
      const said = await answer(url, options);
      return String(url).endsWith('/documents') ? { ...said, json: async () => ({ documents: documents.map((d) => ({ ...d })) }) } : said;
    });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);
    await userEvent.click(within(await row(/Globex/)).getByRole('button', { name: 'Not sent' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(calls.filter(([, o]) => o.method === 'PUT')).toHaveLength(2));
    const [url, options] = calls.filter(([, o]) => o.method === 'PUT')[1];
    expect(url).toBe('/api/career/documents/8');
    expect(JSON.parse(options.body)).toEqual({ sent_at: '2026-08-14' });
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull());
  });

  it('removes a copy only after asking, and never offers it for one that was sent', async () => {
    const calls = stub({ ...list, '/pdf-available': { available: true } });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);
    expect(within(await row(/Globex/)).queryByRole('button', { name: 'Remove' })).toBeNull();
    const draft = await row(/Acme/);
    await userEvent.click(within(draft).getByRole('button', { name: 'Remove' }));
    expect(calls.some(([, o]) => o.method === 'DELETE')).toBe(false);
    await userEvent.click(within(draft).getByRole('button', { name: 'Delete this version' }));
    await waitFor(() => expect(calls.find(([, o]) => o.method === 'DELETE')?.[0]).toBe('/api/career/documents/7'));
  });

  it('keeps one marked sent on another device, and says why', async () => {
    const why = 'This résumé is marked sent, so it can’t be removed.';
    const calls = stub({ '/pdf-available': { available: true } });
    const answer = global.fetch;
    let sent = '';                                             // what the server holds
    global.fetch = vi.fn(async (url, options = {}) => {
      const said = await answer(url, options);
      if (options.method === 'DELETE') {
        return { ok: false, status: 409, statusText: 'Conflict', json: async () => ({ detail: why }) };
      }
      return String(url).endsWith('/documents')
        ? { ...said, json: async () => ({ documents: [{ ...DOCUMENTS[0], sent_at: sent }] }) } : said;
    });
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);
    const draft = await row(/Acme/);
    sent = '2026-09-03';                                       // marked on the phone
    await userEvent.click(within(draft).getByRole('button', { name: 'Remove' }));
    await userEvent.click(within(draft).getByRole('button', { name: 'Delete this version' }));

    expect(await screen.findByText(/^sent Thu Sep 3(, 2026)?$/)).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(why);
    expect(screen.getByRole('button', { name: 'Not sent' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^(Remove|Delete this version)$/ })).toBeNull();
    expect(calls.filter(([, o]) => o.method === 'DELETE')).toHaveLength(1);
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
    // Only the layout: the date this screen holds may be older than the one another device
    // just recorded, and sending it back would un-send the résumé.
    expect(JSON.parse(options.body)).toEqual({ template: 'compact' });
  });
});

describe('generating and saving', () => {
  it('stores one copy until something about it changes', async () => {
    const calls = stub({
      '/documents': { id: 9, verified: true, documents: [{ ...DOCUMENTS[0], id: 9 }] },
      '/pdf-available': { available: false },
      '/templates': { default: 'classic', templates: [] },
      '/tailor': { document: { summary: '', bullets: [] }, problems: [], provider: 'claude', considered: 1, dropped: [] },
    });
    const posts = () => calls.filter(([u, o]) => u.endsWith('/documents') && o.method === 'POST');
    render(<Tailor data={TAILOR_DATA} onChanged={async () => {}} />);
    await userEvent.type(screen.getByPlaceholderText('Paste the job posting…'), 'We need someone to lead our alliances work.');
    await userEvent.click(screen.getByRole('button', { name: 'Tailor' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Save this version' }));

    const saved = await screen.findByRole('button', { name: 'Saved' });
    await waitFor(() => expect(saved).toBeDisabled());
    await userEvent.click(saved);
    expect(posts()).toHaveLength(1);

    await userEvent.type(screen.getByLabelText('Company'), 'Acme');
    await userEvent.click(screen.getByRole('button', { name: 'Save this version' }));
    await waitFor(() => expect(posts()).toHaveLength(2));
    expect(JSON.parse(posts()[1][1].body).company).toBe('Acme');
    await screen.findByRole('button', { name: 'Saved' });

    // Removed from the list below, it is not stored any more.
    await userEvent.click(screen.getByRole('button', { name: 'Remove' }));
    await userEvent.click(screen.getByRole('button', { name: 'Delete this version' }));
    expect(await screen.findByRole('button', { name: 'Save this version' })).toBeEnabled();
  });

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
