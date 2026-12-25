import { useState } from 'react';
import { openLink } from './plaidLink.js';
import useSameBank from './SameBank.jsx';

/**
 * Before any bank is connected: what Money will do, what is still needed on the
 * server, and the two ways in (a bank or card, and Robinhood).
 *
 * The settings it names are checked by the server (/api/money/status) by
 * whether they are set, never shown: they are secrets.
 */
export default function Connect({ status, onConnected }) {
  const [busy, setBusy] = useState('');
  const [note, setNote] = useState('');
  const [sameBank, chooseBank] = useSameBank();
  const plaidReady = status.plaid?.ready;
  const vaultReady = status.vault?.ready;
  const ready = plaidReady && vaultReady;

  const connect = async (kind) => {
    setBusy(kind);
    setNote('');
    try {
      const done = await openLink({ kind, onDone: onConnected, onChoose: chooseBank });
      if (done) setNote(typeof done === 'string' ? done : 'Connected. The first two years of history take a few minutes to arrive.');
    } catch (err) {
      setNote(err.message || 'Could not connect.');
    } finally {
      setBusy('');
    }
  };

  return (
    <div className="money-page money-connect">
      <h1 className="money-title">Money</h1>
      <p className="money-lede">
        What is safe to spend before payday, where it went, and what you pay for, from your banks, cards and
        Robinhood. Read-only: nothing here can move money, and your bank sign-in goes to Plaid, never to SuperApp.
      </p>

      <section className="money-card" aria-labelledby="money-setup">
        <h2 className="money-h2" id="money-setup">Before the first bank</h2>
        <ul className="money-checks">
          <li className={plaidReady ? 'is-done' : ''}>
            <span className="money-check-state">{plaidReady ? 'Done' : 'To do'}</span>
            <span>
              Plaid's keys on the server ({status.plaid?.env ? `PLAID_ENV is ${status.plaid.env}` : 'PLAID_CLIENT_ID, PLAID_SECRET, PLAID_ENV'})
              {!plaidReady && status.plaid?.problem ? <span className="money-dim"> · {status.plaid.problem}</span> : null}
            </span>
          </li>
          <li className={vaultReady ? 'is-done' : ''}>
            <span className="money-check-state">{vaultReady ? 'Done' : 'To do'}</span>
            <span>MONEY_TOKEN_KEY, which locks each bank's access in the database</span>
          </li>
        </ul>
        {!ready && (
          <p className="money-dim">
            Set these in the server's .env, then <code>docker compose up -d</code>. The Money doc's Build tab has the steps.
          </p>
        )}
      </section>

      <div className="money-actions">
        <button type="button" className="btn btn-primary" disabled={!ready || !!busy} onClick={() => connect('bank')}>
          {busy === 'bank' ? 'Opening…' : 'Connect a bank or card'}
        </button>
        <button type="button" className="btn" disabled={!ready || !!busy} onClick={() => connect('investments')}>
          {busy === 'investments' ? 'Opening…' : 'Connect a brokerage'}
        </button>
      </div>
      {note && <p className="money-dim" role="status">{note}</p>}
      {sameBank}
    </div>
  );
}
