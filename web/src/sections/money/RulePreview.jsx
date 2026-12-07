import { useId, useState } from 'react';
import { accountLine, shortDate, txAmount, txName } from './lib.js';

/**
 * Before a rule moves purchases already here (roadmap X8; Lunch Money's
 * rules preview): each one it would move, ticked, to untick any that should
 * stay as they are. Then the rule is saved with the ticks (`only`), or with
 * none of them, or not at all. Nothing moves until a button says so.
 *
 * `preview`: the server's answer ({ items, would_change, left_in_groceries }), each item named
 * as Money's screens name it (a private one by its label).
 * `onSave(only)`: `only` is null for every one, else the ids kept ticked.
 */
export default function RulePreview({ preview, to, onSave, onCancel, busy = false }) {
  const items = preview?.items || [];
  const all = preview?.would_change ?? items.length;
  // Amazon's grocery deliveries and tips a shop rule leaves alone (sorting.rule_preview).
  const kept = preview?.left_in_groceries ?? 0;
  const [ticked, setTicked] = useState(() => new Set(items.map((t) => t.id)));
  const head = useId();
  const n = ticked.size;
  const every = n === items.length && all <= items.length;
  const flip = (id) => setTicked((was) => {
    const now = new Set(was);
    if (now.has(id)) now.delete(id); else now.add(id);
    return now;
  });
  const purchases = (k) => (k === 1 ? '1 purchase' : `${k.toLocaleString('en-US')} purchases`);

  return (
    <div className="money-rule-preview" role="group" aria-labelledby={head}>
      <p id={head}>
        {purchases(all)} you didn’t sort by hand would move to {to}.
        {' '}Untick any to leave as they are.
      </p>
      {kept > 0 && (
        <p className="money-dim money-small">
          {kept === 1 ? '1 Amazon grocery delivery or tip stays' : `${kept.toLocaleString('en-US')} Amazon grocery deliveries and tips stay`}
          {' '}in Groceries.
        </p>
      )}
      {all > items.length && (
        <p className="money-dim money-small">The newest {items.length.toLocaleString('en-US')} are here; only ticked ones move.</p>
      )}
      <ul className="money-rows money-rule-picks">
        {items.map((t) => (
          <li key={t.id}>
            <label className="money-rule-pick">
              <input type="checkbox" checked={ticked.has(t.id)} onChange={() => flip(t.id)} />
              <span className="money-row-main">
                <span className="money-row-name">{txName(t)}</span>
                <span className="money-row-sub">
                  {shortDate(t.date)} · {t.category_name || 'Not sorted'} · {accountLine(t.account_name, t.account_mask, t.account_owner)}
                </span>
              </span>
              <span className="money-row-amount">{txAmount(t.amount)}</span>
            </label>
          </li>
        ))}
      </ul>
      <div className="money-actions">
        <button type="button" className="btn btn-primary" disabled={busy || n === 0}
          onClick={() => onSave(every ? null : [...ticked])}>
          {every ? (all === 1 ? 'Save and move it' : `Save and move all ${all.toLocaleString('en-US')}`)
            : `Save and move ${n.toLocaleString('en-US')}`}
        </button>
        <button type="button" className="btn" disabled={busy} onClick={() => onSave([])}>Save, move none</button>
        <button type="button" className="btn" disabled={busy} onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}
