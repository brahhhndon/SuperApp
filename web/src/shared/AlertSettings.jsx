import { useEffect, useState } from 'react';
import Icon from './Icon.jsx';
import { disable, enable, prefs as loadPrefs, sendTest, support } from './push.js';
import { isPartner } from './viewer.js';

/**
 * Alerts, in the Display menu (phase 2.8; display-and-settings.md): turn
 * them on for this device, choose which kinds come, send a test.
 *
 * The choices live on the server, per subscription, because the server is
 * what sends; this device only says which it wants. Only kinds a job
 * actually sends are offered, and the brief only to the owner, whose it is.
 */
const KINDS = [
  { id: 'brief', label: 'Morning brief', options: [['on', 'On'], ['off', 'Off']], owner: true,
    note: 'One a day, on days with something in it.' },
  { id: 'trip', label: 'Trip days', options: [['on', 'On'], ['off', 'Off']],
    note: 'The morning digest, a stop an hour out, reconfirmations.' },
  { id: 'releases', label: 'Table releases', options: [['both', 'Both'], ['t2', 'T−2 only'], ['off', 'Off']],
    note: '15 minutes and 2 minutes before a restaurant opens its books.' },
  { id: 'timers', label: 'Cook timers', options: [['on', 'On'], ['off', 'Off']],
    note: 'When a timer you started ends, even with the phone locked.' },
  { id: 'follows', label: 'New shows', options: [['on', 'On'], ['off', 'Off']],
    note: 'An artist or venue you follow in NYC Today announcing a show. One a morning at most.' },
];

/*
 * Needs you, pushed (roadmap X4; server/needs_push.py): a new item in the
 * bell, once, by what it is about. Each is a switch; the lock screen says
 * the kind of thing and never a shop, a person or an amount. Quiet hours
 * hold these, not releases or timers, until morning.
 */
const NEEDS = [
  ['needs_bills', 'Bills'], ['needs_charges', 'Charges'], ['needs_recurring', 'Subscriptions'],
  ['needs_pace', 'Spending pace'], ['needs_banks', 'Bank connections'], ['needs_sync', 'Notion sync'],
];
const QUIET = [['22-8', '10pm–8am'], ['23-7', '11pm–7am'], ['21-7', '9pm–7am'], ['off', 'Off']];

export function NeedsAlerts({ values, onChoose, busy = false }) {
  return (
    <>
      <div className="shell-display-group" role="group" aria-label="Needs you">
        <p className="shell-display-label">Needs you</p>
        <div className="shell-display-options">
          {NEEDS.map(([id, label]) => {
            const on = values?.[id] === 'on';
            return (
              <button key={id} type="button" aria-pressed={on} disabled={busy}
                className={`shell-display-option${on ? ' is-on' : ''}`} onClick={() => onChoose(id, on ? 'off' : 'on')}>
                {on && <Icon name="check" />}{label}
              </button>
            );
          })}
        </div>
        <p className="shell-display-note">New items in the bell, once each: what’s due today at once, the rest together each morning. The lock screen names no shop, person or amount.</p>
      </div>
      <div className="shell-display-group" role="radiogroup" aria-label="Quiet hours">
        <p className="shell-display-label">Quiet hours</p>
        <div className="shell-display-options">
          {QUIET.map(([value, label]) => {
            const on = (values?.quiet || '22-8') === value;
            return (
              <button key={value} type="button" role="radio" aria-checked={on} disabled={busy}
                className={`shell-display-option${on ? ' is-on' : ''}`} onClick={() => onChoose('quiet', value)}>
                {label}
              </button>
            );
          })}
        </div>
        <p className="shell-display-note">Needs-you alerts wait until morning. Table releases and timers still ring.</p>
      </div>
    </>
  );
}

export function AlertKinds({ values, onChoose, busy = false }) {
  return KINDS.filter((kind) => !kind.owner || !isPartner()).map((kind) => (
    <div key={kind.id} className="shell-display-group" role="radiogroup" aria-label={kind.label}>
      <p className="shell-display-label">{kind.label}</p>
      <div className="shell-display-options">
        {kind.options.map(([value, label]) => {
          const on = values?.[kind.id] === value;
          return (
            <button key={value} type="button" role="radio" aria-checked={on} disabled={busy}
              className={`shell-display-option${on ? ' is-on' : ''}`} onClick={() => onChoose(kind.id, value)}>
              {label}
            </button>
          );
        })}
      </div>
      <p className="shell-display-note">{kind.note}</p>
    </div>
  ));
}

export default function AlertSettings() {
  const [can] = useState(() => support());
  const [values, setValues] = useState(undefined);   // undefined: reading; null: off here
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');

  useEffect(() => {
    if (!can.ok) return undefined;
    let live = true;
    loadPrefs().then((p) => { if (live) setValues(p); }).catch(() => { if (live) setValues(null); });
    return () => { live = false; };
  }, [can.ok]);

  const run = async (fn, done) => {
    setBusy(true);
    setMessage('');
    try {
      await fn();
      if (done) setMessage(done);
    } catch (err) {
      setMessage(err.message || 'That did not work.');
    } finally {
      setBusy(false);
    }
  };

  // Shown at once; the server's answer replaces it, and a refusal puts back
  // what the server has.
  const choose = (id, value) => run(async () => {
    setValues((prev) => ({ ...prev, [id]: value }));
    try {
      setValues(await loadPrefs({ [id]: value }));
    } catch (err) {
      setValues(await loadPrefs().catch(() => null));
      throw err;
    }
  });

  return (
    <div className="shell-display-group" role="group" aria-label="Alerts">
      <p className="shell-display-label">Alerts on this device</p>
      {!can.ok && <p className="shell-display-note">{can.how}</p>}
      {can.ok && values === null && (
        <div className="shell-display-options">
          <button type="button" className="shell-display-option" disabled={busy}
            onClick={() => run(async () => { await enable(); setValues(await loadPrefs()); }, 'Alerts are on. Send a test to be sure.')}>
            {busy ? 'Turning on…' : 'Turn on alerts'}
          </button>
        </div>
      )}
      {can.ok && values && (
        <>
          <AlertKinds values={values} onChoose={choose} busy={busy} />
          <NeedsAlerts values={values} onChoose={choose} busy={busy} />
          <div className="shell-display-options">
            <button type="button" className="shell-display-option" disabled={busy}
              onClick={() => run(async () => {
                const r = await sendTest();
                if (!r?.sent) throw new Error(r?.skipped || 'The push service did not take it; turn alerts off and on.');
              }, 'Sent. It should arrive in a moment.')}>Send a test</button>
            <button type="button" className="shell-display-option" disabled={busy}
              onClick={() => run(async () => { await disable(); setValues(null); }, 'Alerts are off on this device.')}>Turn off</button>
          </div>
        </>
      )}
      {message && <p className="shell-display-note" role="status">{message}</p>}
    </div>
  );
}
