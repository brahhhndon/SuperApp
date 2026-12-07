import { useId, useState } from 'react';
import { money } from '../../shared/api.js';

/**
 * "Stop keeping it private" for a shop kept private (2026-11-09: "Let's add
 * the functionality [to un-private a shop]"), wherever the shop is named:
 * Settings' always-private shops and Your changes' Private, both behind Face
 * ID. A shop is kept private by the private list or by a private rule.
 *
 * The choice it offers: also show its purchases that were private only
 * because of the shop (on unless turned off); purchases made private one at
 * a time stay private either way, as each was its own choice. Its next
 * purchases arrive ordinary. The caller runs Face ID first, then
 * `stopPrivate`, and offers its `undo` (POST /transactions/batch/undo,
 * which keeps it private again and needs no Face ID: hiding shows nothing).
 *
 * `shop`: { shop, label, count, because } as GET /private-shops (or GET
 * /changes, opened) names it. `onStop(ordinary)`; `busy` while it waits.
 */

const purchases = (n) => (n === 1 ? '1 purchase' : `${n.toLocaleString('en-US')} purchases`);

export default function StopPrivate({ shop, busy = false, onStop, onCancel }) {
  const id = useId();
  const [ordinary, setOrdinary] = useState(true);
  const because = shop?.because || 0;
  return (
    <div className="money-offer money-stop-private" role="group" aria-labelledby={id}>
      <p id={id}>Stop keeping {shop?.shop || 'this shop'} private?</p>
      {because > 0 && (
        <label className="money-switch">
          <input type="checkbox" role="switch" checked={ordinary} onChange={(e) => setOrdinary(e.target.checked)} />
          <span>Also show its {purchases(because)} private only because of the shop</span>
        </label>
      )}
      <p className="money-why">
        Its next purchases arrive ordinary. Purchases you made private one at a time stay private. Undo keeps it private
        again.
      </p>
      <div className="money-actions">
        <button type="button" className="btn btn-primary" disabled={busy} aria-busy={busy || undefined}
          onClick={() => onStop(ordinary && because > 0)}>{busy ? 'Saving…' : 'Stop keeping it private'}</button>
        <button type="button" className="btn btn-ghost" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

/** The request, by the shop's key (in the body, never the address: it can be the shop's name). */
export function stopPrivate(merchantKey, ordinary, headers) {
  return money.post('/private-shops/stop', { merchant_key: merchantKey, ordinary }, { headers });
}

/** "Catbird isn't kept private any more; 3 purchases show it again". */
export function stoppedWords(name, answer) {
  const n = answer?.made_ordinary || 0;
  const shows = n ? `; ${purchases(n)} ${n === 1 ? 'shows' : 'show'} it again` : '';
  return `${name || 'The shop'} isn’t kept private any more${shows}`;
}
