/**
 * Gmail in the Display menu (core/mail.py): the status said plainly, Connect
 * as a page load, the drafts the model read, and nothing for the partner.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const replies = vi.hoisted(() => ({ status: {}, items: [], disconnect: {} }));

function answer(url, init = {}) {
  const u = String(url);
  let body = {};
  if (u.startsWith('/api/mail/status')) body = replies.status;
  else if (u.startsWith('/api/mail/items?')) body = { items: replies.items };
  else if (u.includes('/apply')) body = { status: 'applied' };
  else if (u.startsWith('/api/mail/run')) body = { note: 'label “SuperApp”: nothing new' };
  else if (u.startsWith('/api/mail/disconnect')) body = replies.disconnect;
  return Promise.resolve({
    ok: true, status: 200, json: async () => body, text: async () => JSON.stringify(body), headers: new Headers(),
    method: init.method,
  });
}

beforeEach(() => {
  vi.stubGlobal('fetch', vi.fn(answer));
  replies.items = [];
});

const { default: MailSettings } = await import('./MailSettings.jsx');

const asked = () => fetch.mock.calls.map(([url, init]) => `${init?.method || 'GET'} ${String(url)}`);

describe('Gmail in the Display menu', () => {
  it('offers Connect Gmail as a link to the consent when not connected', async () => {
    replies.status = { state: 'not_connected', enabled: true, message: 'Not connected.', counts: {} };
    render(<MailSettings />);
    const link = await screen.findByRole('link', { name: 'Connect Gmail' });
    expect(link.getAttribute('href')).toBe('/auth/gmail/start');
    expect(screen.getByText('Not connected.')).toBeInTheDocument();
  });

  it('says an expired connection plainly and offers Reconnect', async () => {
    replies.status = {
      state: 'expired', enabled: true, counts: {},
      message: 'The Gmail connection has ended. While the Google project is in Testing, Google ends it 7 days after you connect.',
    };
    render(<MailSettings />);
    expect(await screen.findByRole('link', { name: 'Reconnect Gmail' })).toBeInTheDocument();
    expect(screen.getByText(/7 days after you connect/)).toBeInTheDocument();
  });

  it('connected: Check now runs a pass and says what it found', async () => {
    replies.status = { state: 'connected', enabled: true, message: 'Connected as me.', counts: {} };
    const user = userEvent.setup();
    render(<MailSettings />);
    await user.click(await screen.findByRole('button', { name: 'Check now' }));
    expect(await screen.findByRole('status')).toHaveTextContent('nothing new');
    expect(asked()).toContain('POST /api/mail/run');
    expect(screen.queryByRole('link', { name: /Connect/ })).toBeNull();
  });

  it.each([
    [{ disconnected: true, revoked: true }, /can no longer read Gmail/],
    [{ disconnected: true, revoked: false }, /Google still lists it.*ends the Calendar connection too/],
  ])('Disconnect says whether Google was told: %o', async (reply, said) => {
    replies.status = { state: 'connected', enabled: true, message: 'Connected as me.', counts: {} };
    replies.disconnect = reply;
    const user = userEvent.setup();
    render(<MailSettings />);
    await user.click(await screen.findByRole('button', { name: 'Disconnect' }));
    expect(await screen.findByRole('status')).toHaveTextContent(said);
  });

  it('lists the model’s drafts and applies one only on a press', async () => {
    replies.status = { state: 'connected', enabled: true, message: 'Connected.', counts: { draft: 1 } };
    replies.items = [{ id: 'm1', found: [{ kind: 'reservation', fields: { restaurant: 'Via Carota', date: '2026-11-30' } }] }];
    const user = userEvent.setup();
    render(<MailSettings />);
    expect(await screen.findByText('Table · Via Carota · 2026-11-30')).toBeInTheDocument();
    expect(asked().some((c) => c.startsWith('POST'))).toBe(false);
    await user.click(screen.getByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(asked()).toContain('POST /api/mail/items/m1/apply'));
  });

  it('says a draft is a cancellation', async () => {
    replies.status = { state: 'connected', enabled: true, message: 'Connected.', counts: { draft: 1 } };
    replies.items = [{ id: 'm1', found: [{ kind: 'reservation',
      fields: { restaurant: 'Via Carota', date: '2026-11-30', status: 'cancelled' } }] }];
    render(<MailSettings />);
    expect(await screen.findByText('Table · Via Carota · 2026-11-30 · Canceled')).toBeInTheDocument();
  });

  it('names the sender of a draft held back because Gmail could not vouch for it', async () => {
    replies.status = { state: 'connected', enabled: true, message: 'Connected.', counts: { draft: 1 } };
    replies.items = [{ id: 'm2', sender: 'notify@resy.com', source: 'jsonld',
      found: [{ kind: 'reservation', fields: { restaurant: 'Lilia', date: '2026-11-21' } }] }];
    render(<MailSettings />);
    expect(await screen.findByText('Table · Lilia · 2026-11-21, from notify@resy.com')).toBeInTheDocument();
    expect(screen.getByText(/couldn’t vouch for/)).toBeInTheDocument();
  });

  it('draws nothing when the status cannot be read', async () => {
    fetch.mockImplementation(() => Promise.resolve({ ok: false, status: 403, json: async () => ({}), headers: new Headers() }));
    const { container } = render(<MailSettings />);
    await waitFor(() => expect(container.textContent).toBe(''));
  });
});


describe('from Needs you', () => {
  it('the menu opens at Gmail, and the address drops the flag', async () => {
    const { MemoryRouter, useLocation } = await import('react-router');
    const { default: DisplayMenu } = await import('./DisplayMenu.jsx');
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    replies.status = { state: 'connected', enabled: true, message: 'Connected as me.', counts: { draft: 1 } };
    replies.items = [{ id: 'm1', sender: 'x@y.com', found: [{ kind: 'reservation', fields: { restaurant: 'Lilia' } }] }];
    const Where = () => <output data-testid="where">{useLocation().search}</output>;
    render(<MemoryRouter initialEntries={['/today?display=mail']}><DisplayMenu /><Where /></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'Apply' })).toBeInTheDocument();
    expect(screen.getByTestId('where')).toHaveTextContent('');
    await waitFor(() => expect(scrolled).toHaveBeenCalled());
  });

  // Dec 28 2026: with the sheet's code already loaded, the address was cleaned on the sheet's own
  // history entry, and Back after closing it with its button opened it again.
  it('opened again on a phone and closed, Back does not reopen it', async () => {
    const { BrowserRouter, Link } = await import('react-router');
    const { default: DisplayMenu } = await import('./DisplayMenu.jsx');
    await import('./Sheet.jsx');
    window.history.replaceState(null, '', '/kitchen');
    render(<BrowserRouter><DisplayMenu /><Link to="/today?display=mail">Check them</Link></BrowserRouter>);
    const menu = () => screen.queryByRole('dialog', { name: 'Display' });
    const closed = () => waitFor(() => expect(menu()).toBeNull());
    fireEvent.click(screen.getByRole('button', { name: 'Display' }));
    fireEvent.click(await screen.findByRole('button', { name: /^close/i }));
    await closed();
    fireEvent.click(screen.getByText('Check them'));
    await waitFor(() => expect(menu()).toBeTruthy());
    expect(window.location.search).toBe('');
    await waitFor(() => expect(window.history.state.sheet).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /^close/i }));
    await closed();
    await waitFor(() => expect(window.history.state.sheet).toBeUndefined());
    window.history.back();
    await waitFor(() => expect(window.location.pathname).toBe('/kitchen'));
    expect(menu()).toBeNull();
    window.history.replaceState(null, '', '/');
  });
});
