import { useEffect, useState } from 'react';
import Icon from '../../shared/Icon.jsx';
import { api, current, disable, enable, sendTest, support } from '../../shared/push.js';
import { Chip, Fold } from './parts.jsx';

/**
 * Alerts on this phone: the morning digest, "Em in an hour", "Reconfirm by
 * 21:30", as notifications — the app added to the Home Screen receives them
 * closed. One button to turn on, one to prove it works, one to turn off.
 */
export default function PushCard() {
  const [can, setCan] = useState(() => support());
  const [on, setOn] = useState(null);
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');
  const [phones, setPhones] = useState(null);

  useEffect(() => {
    let live = true;
    setCan(support());
    if (!support().ok) { setOn(false); return undefined; }
    current().then((sub) => { if (live) setOn(Boolean(sub)); }).catch(() => { if (live) setOn(false); });
    api.get('/status').then((s) => { if (live) setPhones(s); }).catch(() => {});
    return () => { live = false; };
  }, []);

  const run = async (what, fn, done) => {
    setBusy(what);
    setMessage('');
    try {
      await fn();
      setMessage(done);
      setCan(support());
      api.get('/status').then(setPhones).catch(() => {});
    } catch (err) {
      setMessage(err.message || 'That did not work.');
    } finally {
      setBusy('');
    }
  };

  return (
    <Fold id="push" headingId="trip-push-title" title="Alerts on this phone" className="trip-push"
      aside={on ? <Chip tone="positive">On</Chip> : null}>
      <p>
        The morning digest, a booked stop an hour and fifteen minutes out, and each reconfirmation, as
        notifications — delivered with the app closed, to this phone and your watch.
      </p>
      {!can.ok && (
        <p className="trip-banner" role="status">{can.how}</p>
      )}
      {can.ok && on === false && (
        <div className="trip-actions">
          <button type="button" className="btn btn-primary" disabled={Boolean(busy)}
            onClick={() => run('on', () => enable().then(() => setOn(true)), 'Alerts are on. Send a test to be sure.')}>
            <Icon name="calendar" /> {busy === 'on' ? 'Turning on…' : 'Turn on alerts'}
          </button>
        </div>
      )}
      {can.ok && on && (
        <div className="trip-actions">
          <button type="button" className="btn btn-primary" disabled={Boolean(busy)}
            onClick={() => run('test', async () => {
              const r = await sendTest();
              if (!r?.sent) throw new Error(r?.skipped || 'The push service did not take it; try turning alerts off and on.');
            }, 'Sent. It should arrive in a moment.')}>
            {busy === 'test' ? 'Sending…' : 'Send a test'}
          </button>
          <button type="button" className="btn" disabled={Boolean(busy)}
            onClick={() => run('off', () => disable().then(() => setOn(false)), 'Alerts are off on this phone.')}>
            {busy === 'off' ? 'Turning off…' : 'Turn off'}
          </button>
        </div>
      )}
      {message && <p className="trip-meta" role="status">{message}</p>}
      {phones?.subscriptions > 0 && (
        <p className="trip-meta">
          {phones.subscriptions} {phones.subscriptions === 1 ? 'device gets' : 'devices get'} alerts
          {phones.phones?.length ? `: ${phones.phones.map((p) => p.label || 'a browser').join(', ')}` : ''}.
        </p>
      )}
      {phones && !phones.configured && (
        <p className="trip-meta">The server has no contact address for the push services: set PUSH_CONTACT in .env.</p>
      )}
    </Fold>
  );
}
