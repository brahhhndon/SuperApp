import { useId, useState } from 'react';
import { money } from '../../shared/api.js';

/**
 * Connect Coinbase with a view-only API key (apps/money/coinbase.py).
 *
 * Plaid can't reach Coinbase, and Coinbase's sign-in for apps is for its
 * approved partners, so a key the owner makes in Coinbase's developer portal is
 * the way in (decided 2026-11-05). The steps say exactly which boxes to tick.
 * The server asks Coinbase what the key can do before keeping it, and refuses
 * one that can trade or move money with words that say what to make instead.
 *
 * The key goes in one POST body and nowhere else: not the address, not the
 * remembered copy (`keep: false`), not the page after it's sent (the fields
 * clear). Browsers and password managers are asked not to save it.
 */

export const PORTAL = 'https://portal.cdp.coinbase.com/api-keys/secret';

const HUSH = { autoComplete: 'off', autoCorrect: 'off', autoCapitalize: 'off', spellCheck: false };

export default function CoinbaseKey({ replacing = false, onConnected, onCancel }) {
  const [name, setName] = useState('');
  const [secret, setSecret] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const headingId = useId();

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      await money.post('/coinbase', { name, private_key: secret }, { keep: false });
      setName('');
      setSecret('');
      onConnected?.();
    } catch (err) {
      setError(err?.message || 'Could not check the key. Try again.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="money-form money-coinbase" onSubmit={submit} aria-labelledby={headingId}>
      <h3 className="money-h3" id={headingId}>{replacing ? 'Paste a new Coinbase key' : 'Connect Coinbase'}</h3>
      <ol className="money-steps">
        <li>
          Open <a href={PORTAL} target="_blank" rel="noreferrer">Coinbase’s developer portal</a>, sign in with
          your Coinbase account, and choose <strong>Create API key</strong>.
        </li>
        <li>Name it “SuperApp”. Under <strong>API restrictions</strong>, turn on <strong>View</strong> only. Leave Trade and Transfer off.</li>
        <li>Under <strong>Advanced settings</strong>, choose <strong>ECDSA</strong>, not Ed25519.</li>
        <li>Create it, then paste its key name and private key here.</li>
      </ol>
      <label className="money-field"><span className="money-label">Key name</span>
        <input className="money-input" required placeholder="organizations/…/apiKeys/…" value={name}
          onChange={(e) => setName(e.target.value)} {...HUSH} />
      </label>
      <label className="money-field"><span className="money-label">Private key</span>
        <textarea className="money-input money-keybox" required rows={5}
          placeholder="-----BEGIN EC PRIVATE KEY-----" value={secret}
          onChange={(e) => setSecret(e.target.value)} {...HUSH} />
      </label>
      {error && <p className="money-error" role="alert">{error}</p>}
      <p className="money-dim">
        Money asks Coinbase what the key can do first, and won’t keep one that can trade or move money.
        It’s stored encrypted on your server and never shown again.
      </p>
      <div className="money-actions">
        <button type="submit" className="btn btn-primary" disabled={busy || !name.trim() || !secret.trim()}>
          {busy ? 'Checking with Coinbase…' : 'Connect'}
        </button>
        {onCancel && <button type="button" className="btn" onClick={onCancel} disabled={busy}>Cancel</button>}
      </div>
    </form>
  );
}
