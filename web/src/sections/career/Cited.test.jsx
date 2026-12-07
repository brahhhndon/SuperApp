/**
 * Two Claude features on Career's screens (Nov 19):
 *
 *   * Tailor's cited pass: after a tailoring, "Write cited lines" asks for the
 *     chosen lines said for the posting, and each shows the sentence of the
 *     record it cites; dropped lines are listed, not hidden.
 *   * Facts from a PDF: a PDF read into the box goes on to Claude as the PDF
 *     itself (/sources/extract-file), and a paste still goes as text.
 *
 * Phone width (430pt): the source sentence is its own block that wraps
 * (`overflow-wrap: anywhere` on .career-cited-source), inside the Selected
 * card's existing column, so it never widens the card. jsdom has no layout,
 * so that is checked by the class here and by reading the CSS.
 */

import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Tailor from './components/Tailor.jsx';
import FactsFrom from './components/FactsFrom.jsx';

const B10 = 'Owns go-to-market strategy across four alliances.';
const TAILORED = {
  document: { kind: 'resume', target: null, summary: '', bullets: [{ achievement_id: 10, text: B10 }] },
  problems: [], provider: 'claude-haiku-5-5', dropped: [], considered: 3,
};
const CITED = {
  provider: 'claude-haiku-5-5',
  claims: [{ text: 'Set go-to-market strategy for four alliances',
    citations: [{ achievement_id: 10, cited_text: B10 }], verbatim: false }],
  rejected: [{ text: 'A natural fit for this role', reason: 'cites nothing in your record' }],
};

function stub(routes) {
  const calls = [];
  global.fetch = vi.fn(async (url, options = {}) => {
    calls.push([String(url), options]);
    const key = Object.keys(routes).sort((a, b) => b.length - a.length).find((k) => String(url).includes(k));
    return { ok: true, status: 200, json: async () => (key ? routes[key] : {}) };
  });
  return calls;
}

beforeEach(() => { vi.restoreAllMocks(); });

describe('the cited pass', () => {
  it('shows each tailored line under the record sentence it cites', async () => {
    const calls = stub({ '/documents': { documents: [] }, '/tailor/cited': CITED, '/tailor': TAILORED });
    const user = userEvent.setup();
    render(<Tailor data={{ targets: [], roles: [] }} />);
    await user.type(screen.getByPlaceholderText('Paste the job posting…'),
      'Field CTO for a partner ecosystem, go-to-market strategy and alliances.');
    await user.click(screen.getByRole('button', { name: 'Tailor' }));
    await user.click(await screen.findByRole('button', { name: 'Write cited lines' }));

    const cited = await screen.findByRole('region', { name: 'Said for this posting' });
    // The region is drawn before its lines (a later render): found, not read at once (the
    // late-effects run, Nov 20).
    expect(await within(cited).findByText('Set go-to-market strategy for four alliances')).toBeInTheDocument();
    const source = within(cited).getByText(`From your record: “${B10}”`);
    expect(source).toHaveClass('career-cited-source');          // wraps at 430pt
    expect(within(cited).getByText('1 dropped')).toBeInTheDocument();
    expect(within(cited).getByText(/Not saved or exported/)).toBeInTheDocument();

    const [url, options] = calls.find(([u]) => u.includes('/tailor/cited'));
    expect(url).toBe('/api/career/tailor/cited');
    expect(JSON.parse(options.body)).toEqual({
      job_text: 'Field CTO for a partner ecosystem, go-to-market strategy and alliances.',
      ids: [10], allow_internal: false });
  });
});

describe('facts from a PDF', () => {
  const BODY = 'Annual review. '.repeat(10);

  it('sends the PDF itself when the box came from one', async () => {
    const calls = stub({ '/sources/extract-file': { provider: 'claude-haiku-5-5', facts: [], rejected: [] } });
    const pdf = new File(['%PDF-1.4'], 'review.pdf', { type: 'application/pdf' });
    render(<FactsFrom body={BODY} roles={[]} pdf={pdf} />);
    expect(screen.getByText('Reads review.pdf as the PDF itself.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Find the facts' }));
    await waitFor(() => expect(calls).toHaveLength(1));
    const [url, options] = calls[0];
    expect(url).toBe('/api/career/sources/extract-file');
    expect(options.body).toBeInstanceOf(FormData);
    expect(options.body.get('upload')).toBe(pdf);
  });

  it('sends a paste as text, as before', async () => {
    const calls = stub({ '/sources/extract': { provider: 'claude-haiku-5-5', facts: [], rejected: [] } });
    render(<FactsFrom body={BODY} roles={[]} />);
    await userEvent.click(screen.getByRole('button', { name: 'Find the facts' }));
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0][0]).toBe('/api/career/sources/extract');
    expect(JSON.parse(calls[0][1].body)).toEqual({ body: BODY });
  });
});
