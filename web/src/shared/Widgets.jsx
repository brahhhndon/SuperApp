import { useEffect, useState } from 'react';
import { clientFor } from './api.js';
import './widgets.css';

/**
 * Widgets for the iPhone's Home Screen.
 *
 * iOS gives a web app no widgets of its own (an installed web app is a Safari
 * page), so the widget is drawn by Scriptable, a free app that runs a script
 * in a widget, from GET /api/widgets (server/widgets.py). This page shows what
 * each size would say right now, and how to add one.
 *
 * Kept off a widget, because a Home Screen is seen by whoever is nearby:
 * Money and Career, and where a surprise night is.
 *
 * A widget can't sign in, so it reaches the server over the tailnet, which
 * the app lets in, or from anywhere with a Cloudflare Access service token,
 * which the gate lets read /api/widgets and nothing else (core/access.py
 * SERVICE_TOKEN_PATHS; Nov 2).
 */
const widgets = clientFor('widgets');
const SCRIPT = '/widgets/superapp-widget.js';
const NAMES = { today: 'Today', dining: 'Date Night', kitchen: 'Recipe Box', city: 'NYC', trip: 'Trip' };
const SIZES = [
  { id: 'small', name: 'Small', rows: [] },
  { id: 'medium', name: 'Medium', rows: ['dining', 'kitchen'] },
  { id: 'large', name: 'Large', rows: ['today', 'dining', 'kitchen', 'city', 'trip'] },
];

export function WidgetPreview({ data, size }) {
  const hero = data?.hero || {};
  const sub = [hero.time, hero.detail].filter(Boolean).join(' · ');
  return (
    <figure className={`widget-preview is-${size.id}`}>
      <div className="widget-face">
        <p className="widget-label">{hero.label || 'Up next'}</p>
        <p className="widget-title">{hero.title || 'Nothing planned'}</p>
        {sub && <p className="widget-sub">{sub}</p>}
        {size.rows.filter((id) => data?.tiles?.[id]).map((id) => (
          <p key={id} className={`widget-row${data.tiles[id].quiet ? ' is-quiet' : ''}`}>
            <span className="widget-row-name">{NAMES[id]}</span> {data.tiles[id].line}
          </p>
        ))}
      </div>
      <figcaption>{size.name}</figcaption>
    </figure>
  );
}

export default function Widgets() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');

  useEffect(() => {
    widgets.get('').then(setData).catch((err) => setError(err.message || 'Couldn’t read what the widgets would say.'));
  }, []);

  const copyScript = async () => {
    try {
      const response = await fetch(SCRIPT, { credentials: 'same-origin' });
      if (!response.ok) throw new Error(`The script didn’t load (${response.status}).`);
      await navigator.clipboard.writeText(await response.text());
      setNote('Copied. In Scriptable, tap +, paste, and name it SuperApp.');
    } catch (err) {
      setNote(err?.message || 'Couldn’t copy. Open the script and copy it from there.');
    }
  };

  return (
    <div className="widgets-page">
      <h1>Home Screen widgets</h1>
      <p className="widgets-sub">
        What’s up next, and a line each for Today, Date Night, Recipe Box, NYC and the trip, on your iPhone’s
        Home Screen. Money and Career stay in the app, and a surprise night says only “A surprise”.
      </p>

      <h2>Right now they’d say</h2>
      {error && <p className="widgets-error" role="alert">{error}</p>}
      {!data && !error && <p className="widgets-sub">Loading…</p>}
      {data && (
        <div className="widgets-previews">
          {SIZES.map((size) => <WidgetPreview key={size.id} data={data} size={size} />)}
        </div>
      )}

      <h2>Add one</h2>
      <ol className="widgets-steps">
        <li>Install <strong>Scriptable</strong> from the App Store (free). iOS doesn’t let a web app draw a widget itself; Scriptable draws this one.</li>
        <li>
          Copy the script, then in Scriptable tap <strong>+</strong>, paste it, and name it <strong>SuperApp</strong>.
          <span className="widgets-actions">
            <button type="button" className="btn" onClick={copyScript}>Copy the script</button>
            <a className="btn" href={SCRIPT} target="_blank" rel="noreferrer">Open it</a>
          </span>
          <span className="widgets-note" role="status">{note}</span>
        </li>
        <li>Long-press the Home Screen, tap <strong>Edit</strong>, then <strong>Add Widget</strong>, and choose Scriptable in the size you want.</li>
        <li>Long-press the new widget, tap <strong>Edit Widget</strong>: Script <strong>SuperApp</strong>, and Parameter the server’s address: the app’s own <code>https://</code> address to work anywhere, or its tailnet address, such as <code>http://100.101.102.103:8090</code>, for Tailscale only.</li>
      </ol>

      <h2>Away from Tailscale</h2>
      <p className="widgets-note">A widget can’t sign in, so away from Tailscale it uses a Cloudflare service token, which the app lets read the widget’s summary and nothing else.</p>
      <ol className="widgets-steps">
        <li>In Cloudflare Zero Trust, create a <strong>service token</strong>, and add a policy to the app’s Access application with the action <strong>Service Auth</strong> that includes it.</li>
        <li>Add its Client ID to the server’s <code>.env</code> as <code>CF_ACCESS_SERVICE_TOKENS</code>, then run <code>docker compose up -d</code>.</li>
        <li>Run the SuperApp script once in Scriptable and paste the Client ID and Client Secret when it asks. Scriptable keeps them in its Keychain, not in the script.</li>
      </ol>
    </div>
  );
}
