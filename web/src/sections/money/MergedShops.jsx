import { useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';

/**
 * Settings' merged shops (roadmap X5): each shop merged into another, by the
 * bank's name and the name it shows by now, with Unmerge and its Undo. A
 * merge is made from a shop's sheet or a purchase's ("Merge with…"). A merge
 * with a shop kept private is never listed, only counted: the list would
 * name it.
 */
export default function MergedShops({ onChanged }) {
  const [data, setData] = useState(null);
  const [said, setSaid] = useState(null);            // { text, undo }
  const [error, setError] = useState('');
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let live = true;
    money.get('/shop-merges', { keep: false })
      .then((d) => { if (live) setData(d); })
      .catch((err) => { if (live) setError(err.message || 'Could not read the merged shops.'); });
    return () => { live = false; };
  }, [version]);
  const load = () => setVersion((v) => v + 1);

  const unmerge = async (s) => {
    setError('');
    try {
      const r = await money.post('/shop-merges/unmerge', { merchant_key: s.key });
      setSaid({ text: `${s.bank_name || 'The shop'} is its own shop again`, undo: r.undo });
      load();
      onChanged?.();
    } catch (err) {
      setError(err.message || 'Could not unmerge it.');
    }
  };
  const undo = async () => {
    const back = said?.undo;
    if (!back) return;
    setError('');
    try {
      await money.post('/shop-merges/undo', { before: back });
      setSaid({ text: 'Undone', undo: null });
      load();
      onChanged?.();
    } catch (err) {
      setError(err.message || 'Could not undo that.');
    }
  };

  const items = data?.items || [];
  const hidden = data?.hidden || 0;
  const n = items.length;
  return (
    <Fold id="money:settings-merges" title="Merged shops" count={n || null}
      summary={n ? `${n} ${n === 1 ? 'shop counts' : 'shops count'} as another` : 'None yet'} defaultOpen={false}
      className="money-card" titleClassName="money-h2" headingId="money-merges" region>
      <p className="money-dim">
        A shop the bank names two ways, made one: its purchases show under one name and count as one shop. Merge one
        from a shop’s sheet or any of its purchases.
      </p>
      {said && (
        <p className="money-said" role="status">
          {said.text}
          {said.undo && <button type="button" className="btn" onClick={undo}>Undo</button>}
        </p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      {data && !n && <p className="money-dim">None yet.</p>}
      {n > 0 && (
        <ul className="money-rows" aria-label="Merged shops">
          {items.map((s) => (
            <li className="money-row money-row-wrap" key={s.key}>
              <span className="money-row-main">
                <span className="money-row-name">{s.bank_name || 'A shop'}</span>
                <span className="money-row-sub">
                  Counts as {s.name} · {s.count} {s.count === 1 ? 'purchase' : 'purchases'}
                </span>
              </span>
              <button type="button" className="btn" aria-label={`Unmerge ${s.bank_name || 'this shop'}`}
                onClick={() => unmerge(s)}>Unmerge</button>
            </li>
          ))}
        </ul>
      )}
      {hidden > 0 && (
        <p className="money-dim">{hidden === 1 ? '1 more involves a shop' : `${hidden} more involve shops`} kept private.</p>
      )}
    </Fold>
  );
}
