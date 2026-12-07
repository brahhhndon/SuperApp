/**
 * A file, turned into text you can see before anything happens to it.
 *
 * The assertion that carries the design is `puts the text in the box rather
 * than importing anything`. Taking a file is only safe because what comes
 * back is editable and the ordinary accept step runs afterwards — an
 * "import" button that wrote straight to the record would be the one thing
 * this whole section is built to avoid.
 */

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import DropFile from './components/DropFile.jsx';
import Compare from './components/Compare.jsx';

function upload(body, ok = true) {
  return vi.fn(async () => ({
    ok,
    status: ok ? 200 : 400,
    statusText: ok ? 'OK' : 'Bad Request',
    json: async () => body,
  }));
}

const FILE = () =>
  new File(['Grew the pipeline 35%.'], 'resume-2019.docx', { type: 'application/x' });

beforeEach(() => { vi.restoreAllMocks(); });

describe('reading a file', () => {
  it('hands back the text and says how much came out', async () => {
    global.fetch = upload({
      filename: 'resume-2019.docx', kind: 'docx',
      text: 'Grew the pipeline 35%.', chars: 22, note: '',
    });
    const got = vi.fn();
    render(<DropFile onText={got} />);

    await userEvent.upload(screen.getByLabelText('Read a file'), FILE());

    await waitFor(() => expect(got).toHaveBeenCalled());
    expect(got.mock.calls[0][0]).toBe('Grew the pipeline 35%.');
    // Found, not read at once: the line is drawn a render after onText (the late-effects run, Nov 20).
    expect(await screen.findByText(/resume-2019.docx — 22 characters/)).toBeInTheDocument();
  });

  it('sends multipart, not JSON', async () => {
    /* Stringifying FormData produces the literal "[object FormData]", and
       setting a Content-Type stops the browser writing its own boundary — so
       the request arrives well-formed by its headers and empty by its body. */
    global.fetch = upload({ filename: 'a.txt', kind: 'txt', text: 'x', chars: 1, note: '' });
    render(<DropFile onText={() => {}} />);

    await userEvent.upload(screen.getByLabelText('Read a file'), FILE());

    await waitFor(() => expect(global.fetch).toHaveBeenCalled());
    const [url, options] = global.fetch.mock.calls[0];
    expect(url).toBe('/api/career/files/read');
    expect(options.body).toBeInstanceOf(FormData);
    expect(options.headers).not.toHaveProperty('Content-Type');
  });

  it('shows the server’s explanation rather than a status code', async () => {
    /* "Save As .docx" is the whole value of the message. "400 Bad Request"
       sends you looking for a setting. */
    global.fetch = upload({ detail: 'that is the pre-2007 Word format — Save As .docx' }, false);
    render(<DropFile onText={() => {}} />);

    await userEvent.upload(screen.getByLabelText('Read a file'), FILE());

    expect(await screen.findByText(/Save As .docx/)).toBeInTheDocument();
  });

  it('surfaces the note when almost nothing came out', async () => {
    global.fetch = upload({
      filename: 'scan.pdf', kind: 'pdf', text: '', chars: 0,
      note: 'That file is 900KB and almost no text came out of it.',
    });
    render(<DropFile onText={() => {}} />);

    await userEvent.upload(screen.getByLabelText('Read a file'), FILE());

    expect(await screen.findByText(/almost no text came out/)).toBeInTheDocument();
  });

  it('lets the same file be tried again after a failure', async () => {
    /* An input keeps its value, so re-picking the file that just failed fires
       no change event and the retry silently does nothing. */
    global.fetch = upload({ detail: 'could not be read' }, false);
    render(<DropFile onText={() => {}} />);
    const input = screen.getByLabelText('Read a file');

    await userEvent.upload(input, FILE());
    await screen.findByText(/could not be read/);
    expect(input.value).toBe('');
  });
});

describe('a résumé file feeding the comparison', () => {
  it('puts the text in the box rather than importing anything', async () => {
    const calls = [];
    global.fetch = vi.fn(async (url, options = {}) => {
      calls.push([String(url), options]);
      if (String(url).includes('/files/read')) {
        return {
          ok: true, status: 200, statusText: 'OK',
          json: async () => ({
            filename: 'resume-2019.docx', kind: 'docx', chars: 40, note: '',
            text: 'Grew the alliance pipeline by 35% across four ecosystems.',
          }),
        };
      }
      return { ok: true, status: 200, statusText: 'OK', json: async () => ({ imports: [] }) };
    });
    render(<Compare data={{ roles: [] }} onChanged={async () => {}} />);

    await userEvent.upload(
      await screen.findByLabelText('Read a résumé file'), FILE());

    // Visible and editable, and nothing was compared or stored on its own.
    await waitFor(() => expect(
      screen.getByPlaceholderText('Paste the whole thing…'),
    ).toHaveValue('Grew the alliance pipeline by 35% across four ecosystems.'));
    // Exactly one POST — reading the file — and nothing compared or stored.
    const posts = calls.filter(([, o]) => o.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(posts[0][0]).toContain('/files/read');
  });

  it('names the comparison after the file when you have not', async () => {
    global.fetch = vi.fn(async (url) =>
      String(url).includes('/files/read')
        ? { ok: true, status: 200, statusText: 'OK',
            json: async () => ({ filename: 'resume-2019.docx', kind: 'docx',
                                 text: 'Some text.', chars: 10, note: '' }) }
        : { ok: true, status: 200, statusText: 'OK', json: async () => ({ imports: [] }) });
    render(<Compare data={{ roles: [] }} onChanged={async () => {}} />);

    await userEvent.upload(await screen.findByLabelText('Read a résumé file'), FILE());

    await waitFor(() =>
      expect(screen.getByPlaceholderText('2019 résumé')).toHaveValue('resume-2019'));
  });
});
