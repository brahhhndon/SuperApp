/**
 * The identity tab, in jsdom.
 *
 * Focused on the never-emit list, because that is the one control on this
 * screen whose failure is silent: a rule that stops applying without saying so
 * lets a phrase you added on purpose reach a document, and nothing tells you.
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Identity from './components/Identity.jsx';

const DATA = {
  profile: { full_name: 'Alex Rivera' },
  summaries: [],
  targets: [],
  education: [],
  exclusions: [
    { id: 1, phrase: 'Acme', reason: 'under NDA until 2027', active: 1 },
    { id: 2, phrase: 'the 2019 restructure', reason: '', active: 0 },
  ],
};

function mockFetch() {
  global.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({}) }));
  return global.fetch;
}

beforeEach(() => { vi.restoreAllMocks(); });

describe('pausing a never-emit phrase', () => {
  it('pauses without deleting, so the reason survives', async () => {
    const fetched = mockFetch();
    render(<Identity data={DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getByRole('button', { name: 'Pause' }));

    await waitFor(() => expect(fetched).toHaveBeenCalled());
    const [url, options] = fetched.mock.calls[0];
    expect(url).toBe('/api/career/exclusions/1');
    expect(options.method).toBe('PUT');
    expect(JSON.parse(options.body)).toEqual({ active: false });
    // The reason is still on screen — that is the whole point of pausing.
    expect(screen.getByText('under NDA until 2027')).toBeInTheDocument();
  });

  it('says a paused rule is not being checked, rather than just dimming it', () => {
    render(<Identity data={DATA} onChanged={async () => {}} />);
    expect(screen.getByText('paused')).toBeInTheDocument();
    expect(screen.getByText(/Not checked against anything/)).toBeInTheDocument();
  });

  it('offers resume on the paused one and pause on the live one', () => {
    render(<Identity data={DATA} onChanged={async () => {}} />);
    expect(screen.getByRole('button', { name: 'Pause' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Resume' })).toBeInTheDocument();
  });

  it('still offers remove, because pausing is not the only thing you may want', async () => {
    const fetched = mockFetch();
    render(<Identity data={DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getAllByRole('button', { name: 'Remove' })[0]);

    await waitFor(() => expect(fetched).toHaveBeenCalled());
    expect(fetched.mock.calls[0][1].method).toBe('DELETE');
  });

  it('removing one offers Undo, which puts the phrase and its reason back', async () => {
    const fetched = mockFetch();
    render(<Identity data={DATA} onChanged={async () => {}} />);
    await userEvent.click(screen.getAllByRole('button', { name: 'Remove' })[0]);
    await userEvent.click(await screen.findByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(fetched).toHaveBeenCalledTimes(2));
    const [url, options] = fetched.mock.calls[1];
    expect([options.method, url]).toEqual(['POST', '/api/career/exclusions']);
    expect(JSON.parse(options.body)).toEqual({ phrase: 'Acme', reason: 'under NDA until 2027', active: 1 });
    await waitFor(() => expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull());
  });

  it('treats a row with no active column as active', () => {
    /* Rows written before the column had a UI come back as 1, but a payload
       from an older client may omit it entirely — and defaulting to paused
       would silently switch every rule off. */
    render(<Identity
      data={{ ...DATA, exclusions: [{ id: 3, phrase: 'Acme' }] }}
      onChanged={async () => {}}
    />);
    expect(screen.getByRole('button', { name: 'Pause' })).toBeInTheDocument();
  });
});
