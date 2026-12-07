/**
 * The talks tab, in jsdom.
 *
 * These are the first tests this screen has had, and they exist because the
 * three things they cover all failed silently at some point: a transcript
 * quietly erased by an editor that never loaded it, a reorder sent as five
 * requests, and a literal route swallowed by a parameter. Two of those are
 * caught server-side now; this is the half that lives in the browser.
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Talks from './components/Talks.jsx';

const DATA = {
  roles: [{ id: 1, company: 'Northwind', title: 'Global Field Architect', archived: 0 }],
  talks: [
    { id: 10, title: 'Unstoppable Business', venue: 'Northwind Connections',
      kind: 'keynote', happened_on: '2026-03', through: '', times: 1,
      regions: 0, url: '', archived: 0, transcript_chars: 0 },
    { id: 11, title: 'The Converge World Tour', venue: 'Northwind',
      kind: 'talk', happened_on: '2024', through: '2026', times: 15,
      regions: 5, url: '', archived: 0, transcript_chars: 41200 },
  ],
};

function mockFetch(handler) {
  global.fetch = vi.fn(async (url, options = {}) => {
    const body = handler(url, options);
    return {
      ok: true, status: 200,
      json: async () => (body === undefined ? {} : body),
    };
  });
  return global.fetch;
}

beforeEach(() => { vi.restoreAllMocks(); });

describe('reordering', () => {
  it('sends the whole new order in one request', async () => {
    const fetched = mockFetch(() => ({}));
    render(<Talks data={DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getAllByLabelText('Move this talk down')[0]);

    await waitFor(() => expect(fetched).toHaveBeenCalled());
    const [url, options] = fetched.mock.calls[0];
    expect(url).toBe('/api/career/talks/order');
    expect(options.method).toBe('PUT');
    // One request, not one per row — and the ids are the *new* order.
    expect(JSON.parse(options.body)).toEqual({ ids: [11, 10] });
    expect(fetched).toHaveBeenCalledTimes(1);
  });

  it('does not offer to move the row that cannot move', () => {
    render(<Talks data={DATA} onChanged={async () => {}} />);
    const up = screen.getAllByLabelText('Move this talk up');
    // Disabled rather than absent: a control that vanishes at the boundary
    // makes the row jump under your thumb.
    expect(up[0]).toBeDisabled();
    expect(up[1]).not.toBeDisabled();
  });
});

describe('transcripts', () => {
  it('marks which rows have one, without fetching any of them', () => {
    const fetched = mockFetch(() => ({}));
    render(<Talks data={DATA} onChanged={async () => {}} />);

    // One badge, on the one row that has a transcript — otherwise you open
    // each of thirty talks to find out which are worth re-reading.
    expect(screen.getAllByText('transcript')).toHaveLength(1);
    expect(fetched).not.toHaveBeenCalled();
  });

  it('says how much is stored before it loads any of it', async () => {
    const fetched = mockFetch(() => ({}));
    render(<Talks data={DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getByRole('button', { name: /2024–2026/ }));

    expect(screen.getByText(/41,200 characters/)).toBeInTheDocument();
    expect(fetched).not.toHaveBeenCalled();
  });

  it('fetches the words only when the box is opened', async () => {
    const fetched = mockFetch((url) =>
      url.includes('/transcript') ? { transcript: 'Every word of it.' } : {});
    render(<Talks data={DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getByRole('button', { name: /2024–2026/ }));
    await userEvent.click(screen.getByText(/41,200 characters/));

    await waitFor(() =>
      expect(screen.getByDisplayValue('Every word of it.')).toBeInTheDocument());
    expect(fetched.mock.calls[0][0]).toBe('/api/career/talks/11/transcript');
  });

  it('does not send a transcript it never loaded', async () => {
    /* The bug this guards. The editor opens on a row from /profile, which
       carries a length and not the words. If an unopened box sent an empty
       string, fixing a typo in a title would erase the hour of speech behind
       it — and nothing on screen would say so. */
    const fetched = mockFetch(() => ({}));
    render(<Talks data={DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getByRole('button', { name: /2024–2026/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(fetched).toHaveBeenCalled());
    const put = fetched.mock.calls.find(([, o]) => o?.method === 'PUT');
    expect(Object.keys(JSON.parse(put[1].body))).not.toContain('transcript');
  });

  it('opens an empty box with no round trip when there is nothing stored', async () => {
    const fetched = mockFetch(() => ({}));
    render(<Talks data={DATA} onChanged={async () => {}} />);

    await userEvent.click(screen.getByRole('button', { name: '2026-03' }));
    await userEvent.click(screen.getByRole('button', { name: 'Add a transcript' }));

    expect(screen.getByPlaceholderText('Paste what was said…')).toBeInTheDocument();
    expect(fetched).not.toHaveBeenCalled();
  });
});
