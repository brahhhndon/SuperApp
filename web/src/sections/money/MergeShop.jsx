import { useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import { haptic } from '../../shared/haptic.js';

/**
 * "Merge with…" (roadmap X5): one shop the bank names two ways ("SQ *BLUE
 * BOTTLE" and "Blue Bottle Coffee") made one. Find the other shop by typing
 * (the words go in the request's body, never the address: P6), pick it, then
 * choose which name the one shop keeps. Their purchases then count as one
 * shop in Top shops, its sheet and its rule; Undo, or Unmerge in Settings,
 * parts them again (apps/money/merges.py). Never offered for a private
 * purchase or shop, and a shop kept private is never offered (P1).
 *
 * shopKey:  this shop's key
 * name:     this shop's name as shown
 * onMerged({ into, name, undo }): done; `undo` is POST /shop-merges/undo's body
 * onCancel: closed without merging
 */
const PAUSE_MS = 250;

export default function MergeShop({ shopKey, name, onMerged, onCancel }) {
  const [words, setWords] = useState('');
  const [found, setFound] = useState({ asked: null, items: null });
  const [picked, setPicked] = useState(null);       // { key, name }
  const [error, setError] = useState('');
  const [busy, setBusy] = useState('');             // the name being kept, while it merges
  const asked = `${shopKey}|${words.trim()}`;

  useEffect(() => {
    let live = true;
    const t = setTimeout(() => {
      money.post('/shops/find', { q: words.trim(), not: shopKey })
        .then((r) => { if (live) setFound({ asked, items: r.items || [] }); })
        .catch((err) => { if (live) setError(err.message || 'Could not find shops.'); });
    }, PAUSE_MS);
    return () => { live = false; clearTimeout(t); };
  }, [asked, shopKey, words]);
  const items = found.asked === asked ? found.items : null;

  // `keep`: whose name the one shop shows by; the other merges into it.
  const merge = async (keep) => {
    haptic();
    setBusy(keep);
    setError('');
    const [from, into] = keep === 'this' ? [picked?.key, shopKey] : [shopKey, picked?.key];
    try {
      const r = await money.post('/shop-merges', { merchant_key: from, into });
      onMerged({ into: r.into, name: r.name, undo: r.undo, other: picked?.name });
    } catch (err) {
      setError(err.message || 'Could not merge them.');
    } finally {
      setBusy('');
    }
  };

  return (
    <div className="money-field" role="group" aria-labelledby="money-merge-h">
      <p className="money-label" id="money-merge-h">Merge with another shop</p>
      {picked ? (
        <>
          <p className="money-why">
            “{name}” and “{picked.name}” become one shop: one row in Top shops, one sheet, one rule. Which name?
          </p>
          <div className="money-actions">
            <button type="button" className="btn btn-primary" disabled={Boolean(busy)} aria-busy={busy === 'this' || undefined}
              onClick={() => merge('this')}>{busy === 'this' ? 'Merging…' : `Keep “${name}”`}</button>
            <button type="button" className="btn" disabled={Boolean(busy)} aria-busy={busy === 'other' || undefined}
              onClick={() => merge('other')}>{busy === 'other' ? 'Merging…' : `Keep “${picked.name}”`}</button>
            <button type="button" className="btn" disabled={Boolean(busy)} onClick={() => setPicked(null)}>Back</button>
          </div>
        </>
      ) : (
        <>
          <label className="money-sr" htmlFor="money-merge-find">Find the other shop</label>
          <input id="money-merge-find" type="search" className="money-input" value={words} maxLength={60}
            placeholder="Find the other shop" autoComplete="off" enterKeyHint="search"
            onChange={(e) => setWords(e.target.value)} />
          {items && items.length === 0 && <p className="money-dim">No other shop matches.</p>}
          {items && items.length > 0 && (
            <ul className="money-rows" aria-label="Shops to merge with">
              {items.map((s) => (
                <li key={s.key}>
                  <button type="button" className="money-tx" onClick={() => setPicked(s)}>
                    <span className="money-row-main">
                      <span className="money-row-name">{s.name}</span>
                      <span className="money-row-sub">{s.count} {s.count === 1 ? 'purchase' : 'purchases'}</span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="money-actions">
            <button type="button" className="btn" onClick={onCancel}>Cancel</button>
          </div>
        </>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
    </div>
  );
}
