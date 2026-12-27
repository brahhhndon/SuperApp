import { useEffect, useRef, useState } from 'react';
import { clientFor } from './api.js';

/**
 * Gmail, in the Display menu (core/mail.py; docs/runbooks/gmail.md): whether
 * the app can read the owner's labeled mail, Connect or Reconnect, and the
 * bookings the model read that wait for a press before anything changes.
 *
 * The owner's only: DisplayMenu does not draw it for his partner, and the
 * server refuses her every /api/mail route besides. Nothing here is kept in
 * the device's saved copy (`keep: false`): it is about his mailbox.
 */
const api = clientFor('mail');
const quiet = { keep: false };

const KIND_LABEL = { reservation: 'Table', flight: 'Flight', lodging: 'Stay', order: 'Order' };

function summary(found) {
  const f = found?.fields || {};
  const what = f.restaurant || f.name || f.merchant || f.flight_number || f.order_number || '';
  const when = f.date || f.check_in || f.departs || '';
  const off = f.status === 'cancelled' ? 'Canceled' : '';
  return [KIND_LABEL[found?.kind] || 'Item', what, when, off].filter(Boolean).join(' · ');
}

export default function MailSettings({ reveal = false }) {
  const [status, setStatus] = useState(undefined);   // undefined: reading; null: could not read
  const [drafts, setDrafts] = useState([]);
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');

  const load = async () => {
    const next = await api.get('/status', quiet);
    setStatus(next);
    if (next?.counts?.draft) setDrafts((await api.get('/items', { ...quiet, params: { status: 'draft' } }))?.items || []);
    else setDrafts([]);
  };

  useEffect(() => {
    let live = true;
    api.get('/status', quiet)
      .then(async (next) => {
        if (!live) return;
        setStatus(next);
        if (next?.counts?.draft) {
          const list = await api.get('/items', { ...quiet, params: { status: 'draft' } });
          if (live) setDrafts(list?.items || []);
        }
      })
      .catch(() => { if (live) setStatus(null); });
    return () => { live = false; };
  }, []);

  // Opened for the bookings that wait (DisplayMenu): they are far down a long menu.
  const waiting = useRef(null);
  const some = drafts.length > 0;
  useEffect(() => { if (reveal && some) waiting.current?.scrollIntoView({ block: 'start' }); }, [reveal, some]);

  const act = async (id, fn, done) => {
    setBusy(id);
    setMessage('');
    try {
      await fn();
      await load();
      if (done) setMessage(done);
    } catch (err) {
      setMessage(err.message || 'That did not work.');
    } finally {
      setBusy('');
    }
  };

  if (status === undefined) return <p className="shell-display-note">Gmail…</p>;
  if (status === null) return null;

  const state = status.state;
  const connectLabel = state === 'expired' ? 'Reconnect Gmail' : 'Connect Gmail';

  return (
    <div className="shell-display-group" role="group" aria-label="Gmail">
      <p className="shell-display-label">Gmail</p>
      <p className="shell-display-note">{status.message}</p>
      <div className="shell-display-options">
        {(state === 'not_connected' || state === 'expired') && (
          // A page load, not a fetch: Google's consent is a full-page round trip.
          <a className="shell-display-option" href="/auth/gmail/start">{connectLabel}</a>
        )}
        {state === 'connected' && status.enabled && (
          <button type="button" className="shell-display-option" disabled={Boolean(busy)}
            onClick={() => act('run', async () => {
              const r = await api.post('/run');
              setMessage(r?.note || '');
            })}>
            {busy === 'run' ? 'Checking…' : 'Check now'}
          </button>
        )}
        {(state === 'connected' || state === 'expired') && (
          <button type="button" className="shell-display-option" disabled={Boolean(busy)}
            onClick={() => act('disconnect', async () => {
              const r = await api.post('/disconnect');
              setMessage(r?.revoked === false && r?.disconnected
                ? 'Disconnected. The app has forgotten its Gmail access. Google still lists it under your account’s connections; removing it there ends the Calendar connection too.'
                : 'Disconnected. The app can no longer read Gmail.');
            })}>
            Disconnect
          </button>
        )}
      </div>
      {drafts.length > 0 && (
        <>
          <p className="shell-display-note" ref={waiting}>Read by the model, or from a sender Gmail couldn’t vouch for. Nothing changes until you apply it.</p>
          <ul className="shell-display-list">
            {drafts.map((d) => (
              <li key={d.id}>
                <span className="shell-display-note">{d.found.map(summary).join('; ')}{d.sender ? `, from ${d.sender}` : ''}</span>
                <div className="shell-display-options">
                  <button type="button" className="shell-display-option" disabled={Boolean(busy)}
                    onClick={() => act(d.id, () => api.post(`/items/${encodeURIComponent(d.id)}/apply`), 'Applied.')}>
                    Apply
                  </button>
                  <button type="button" className="shell-display-option" disabled={Boolean(busy)}
                    onClick={() => act(d.id, () => api.post(`/items/${encodeURIComponent(d.id)}/ignore`), 'Left alone.')}>
                    Ignore
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
      {message && <p className="shell-display-note" role="status">{message}</p>}
    </div>
  );
}
