import { useState } from 'react';
import { money } from '../../shared/api.js';
import { InsetGroup, InsetRow } from '../../shared/InsetList.jsx';
import { isPartner } from '../../shared/viewer.js';
import { OWNERS } from './lib.js';
import TypedSelect from './TypedSelect.jsx';

const OTHER = '__other';
const NONE = '';

// What the partner may note Paid from on, and choose for it: an account of hers or a joint one (his
// card's Paid from decides his Safe to spend, so the server refuses her that: review, Nov 15).
const hersOrJoint = (a) => ['partner', 'both'].includes(a?.owner || 'me');

// An account as the list reads it: "Example Credit Union · Checking ••1234".
export const accountWords = (a) => [a.institution_name, `${a.name || ''}${a.mask ? ` ••${a.mask}` : ''}`.trim()]
  .filter(Boolean).join(' · ');

/**
 * Which account pays this card (the owner, 2026-11-10: "note which bank
 * account different cards get paid out of"). A note he keeps, on the card's
 * sheet: one of his accounts, or, for a bank Money isn't connected to, its
 * name typed in. A choice saves as it is made (PATCH /accounts/{id}); "Not
 * noted" takes it off again.
 *
 * A card paid from one of his accounts counts in Who paid under whose that
 * account is (2026-11-11: a joint card paid from his account is his), and the
 * row's line under it says which share that is.
 *
 * When nothing is noted and the card's payments mostly came from one account,
 * that is offered in a line under the row, to use with a tap.
 *
 * card: one of GET /cards' items; accounts: GET /overview's `accounts`;
 * onSaved: read the cards again.
 */
export default function PaidFrom({ card, accounts, onSaved }) {
  const [open, setOpen] = useState(false);
  const [typing, setTyping] = useState(false);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const partner = isPartner();
  const sources = (accounts || []).filter((a) => !a.hidden && a.role !== 'card' && a.role !== 'loan' && a.id !== card.id
    && (!partner || hersOrJoint(a)));
  const chosen = card.paid_from ? card.paid_from.id : card.paid_from_name ? OTHER : NONE;
  const shown = card.paid_from ? accountWords(card.paid_from) : card.paid_from_name || 'Not noted';
  const mayChange = !partner || hersOrJoint(card);
  const offered = !card.paid_from && !card.paid_from_name ? card.paid_from_suggestion : null;
  const hint = mayChange && (!partner || hersOrJoint(offered)) ? offered : null;

  const save = async (body) => {
    setBusy(true);
    setError('');
    try {
      await money.patch(`/accounts/${encodeURIComponent(card.id)}`, body);
      setTyping(false);
      await onSaved?.();
      return true;
    } catch (err) {
      setError(err.message || 'Could not save that.');
      return false;
    } finally {
      setBusy(false);
    }
  };
  const pick = (value) => {
    if (value === OTHER) { setName(card.paid_from_name || ''); setTyping(true); return true; }
    setTyping(false);
    return save(value === NONE ? { paid_from: null, paid_from_name: '' } : { paid_from: value });
  };
  const typed = name.trim();

  if (!mayChange) {
    return (
      <InsetGroup>
        <InsetRow label="Paid from" value={shown} />
      </InsetGroup>
    );
  }

  return (
    <>
      <InsetGroup>
        <InsetRow label="Paid from" value={shown} open={open} onToggle={() => setOpen((on) => !on)} error={error}>
          <TypedSelect id="money-paid-from" label="Paid from" value={typing ? OTHER : chosen} saving={busy} onSave={pick}
            saveAs={(id) => (id === OTHER ? 'Write its name' : id === NONE ? 'Save as Not noted' : 'Save')}>
            <option value={NONE}>Not noted</option>
            {sources.map((a) => <option key={a.id} value={a.id}>{accountWords(a)}</option>)}
            <option value={OTHER}>A bank that isn’t connected…</option>
          </TypedSelect>
          {(typing || chosen === OTHER) && (
            <div className="money-actions">
              <label htmlFor="money-paid-from-name" className="money-sr">Bank’s name</label>
              <input id="money-paid-from-name" className="money-input" type="text" maxLength={60} value={name}
                placeholder="Bank’s name" onChange={(e) => setName(e.target.value)} />
              <button type="button" className="btn btn-primary" disabled={busy || !typed || typed === card.paid_from_name}
                onClick={() => save({ paid_from_name: typed })}>
                {busy ? 'Saving…' : 'Save'}
              </button>
            </div>
          )}
        </InsetRow>
      </InsetGroup>
      {card.paid_from && (
        <p className="money-dim money-small">
          In Who paid, this card’s purchases count under{' '}
          {OWNERS.find((o) => o.id === (card.paid_from.owner || 'me'))?.accounts || 'My accounts'}.
        </p>
      )}
      {hint && (
        <p className="money-dim money-small" role="status">
          Looks like {accountWords(hint)}: {hint.payments} of the last {hint.of} payments came from it.{' '}
          <button type="button" className="money-link" disabled={busy} onClick={() => save({ paid_from: hint.id })}>
            Use it
          </button>
        </p>
      )}
    </>
  );
}
