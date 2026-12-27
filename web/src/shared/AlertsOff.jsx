import { useEffect, useRef, useState } from 'react';
import { deviceClass } from './device.js';
import { api, enable, sendTest, support } from './push.js';
import { isPartner, viewerStorage } from './viewer.js';
import './alerts-off.css';

/**
 * "No phone gets your alerts", on Today, with the button that fixes it.
 *
 * A release, a finished cook timer and the morning brief have nowhere to go
 * until a phone turns alerts on, and only the Display menu said so (usability
 * review, Dec 27 2026). Drawn on a phone that could take them, when the server says none does. "Not now" hides
 * it for two weeks on this phone. The owner's only: his partner turns hers on
 * in the Display menu.
 */
const KEY = 'today.alerts-off.later';
const LATER_MS = 14 * 24 * 60 * 60 * 1000;

function putOff(now, storage = viewerStorage()) {
  try { return now - Number(storage?.getItem(KEY) || 0) < LATER_MS; } catch { return false; }
}

export function AlertsOffView({ state = 'off', how = '', message = '', busy = false, onEnable, onTest, onLater }) {
  const on = state === 'on';
  return (
    <div className="alerts-off">
      <h2 className="alerts-off-title">{on ? 'Alerts are on for this phone' : 'No phone gets your alerts'}</h2>
      {!on && <p className="alerts-off-text">Table releases, cook timers and the morning brief can’t reach you.{how ? ` ${how}` : ''}</p>}
      {message && <p className="alerts-off-text" role="status">{message}</p>}
      <div className="alerts-off-actions">
        {on
          ? <button type="button" className="btn btn-primary" disabled={busy} onClick={onTest}>Send a test</button>
          : !how && (
            <button type="button" className="btn btn-primary" disabled={busy} aria-busy={busy || undefined} onClick={onEnable}>
              {busy ? 'Turning on…' : 'Turn on alerts'}
            </button>
          )}
        <button type="button" className="btn btn-ghost" disabled={busy} onClick={onLater}>{on ? 'Done' : 'Not now'}</button>
      </div>
    </div>
  );
}

export default function AlertsOff() {
  const [state, setState] = useState('');            // '' is not drawn; 'off'; 'on' once turned on here
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const can = support();
  // Blocked in Settings can be fixed there. A browser tab, or a browser without push, can't take
  // alerts, and the Display menu says what to do about that.
  const able = !isPartner() && deviceClass() === 'phone' && (can.ok || can.reason === 'denied');
  const asked = useRef(false);

  useEffect(() => {
    if (!able || asked.current || putOff(Date.now())) return;
    asked.current = true;
    api.get('/status').then(
      (status) => { if (status?.configured && status.subscriptions === 0) setState('off'); },
      () => { /* not known: say nothing */ },
    );
  }, [able]);

  const run = async (fn) => {
    setBusy(true);
    setMessage('');
    try {
      await fn();
    } catch (err) {
      setMessage(err?.message || 'That did not work.');
    } finally {
      setBusy(false);
    }
  };
  const later = () => {
    if (state === 'off') {
      try { viewerStorage()?.setItem(KEY, String(Date.now())); } catch { /* it comes back next time */ }
    }
    setState('');
  };

  if (!state) return null;
  return (
    <AlertsOffView state={state} how={state === 'off' && !can.ok ? can.how : ''} message={message} busy={busy} onLater={later}
      onEnable={() => run(async () => { await enable(); setState('on'); })}
      onTest={() => run(async () => {
        const answer = await sendTest();
        if (!answer?.sent) throw new Error(answer?.skipped || 'The push service did not take it. Try again in a minute.');
        setMessage('Sent. It should arrive in a moment.');
      })} />
  );
}
