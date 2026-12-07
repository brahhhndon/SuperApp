import { useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';

/**
 * Settings' renamed shops (roadmap X5): each name you gave a shop beside
 * the bank's text, with Edit and Remove, each with Undo. A name is made from
 * any of the shop's purchases (its sheet's Rename). A shop kept private is
 * never listed here, only counted: the list would name it.
 */
export default function RenamedShops({ onChanged }) {
  const [data, setData] = useState(null);
  const [editing, setEditing] = useState(null);      // { id, name }
  const [said, setSaid] = useState(null);            // { text, undo }
  const [error, setError] = useState('');

  // Read again after each change.
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let live = true;
    money.get('/shop-names', { keep: false })
      .then((d) => { if (live) setData(d); })
      .catch((err) => { if (live) setError(err.message || 'Could not read the renamed shops.'); });
    return () => { live = false; };
  }, [version]);
  const load = () => setVersion((v) => v + 1);

  // Each change says so, with an Undo that puts the name back.
  const run = async (fn, text) => {
    setError('');
    setSaid(null);
    try {
      const r = await fn();
      setEditing(null);
      setSaid({ text, undo: r?.undo ? () => money.post('/shop-names', r.undo) : null });
      load();
      onChanged?.();
    } catch (err) {
      setError(err.message || 'Could not save that.');
    }
  };
  const undo = async () => {
    const back = said?.undo;
    if (!back) return;
    setError('');
    try {
      await back();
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
  const summary = n ? `${n} ${n === 1 ? 'shop' : 'shops'} with a name of yours` : 'None yet';
  const save = () => {
    const name = (editing?.name || '').trim();
    const id = editing?.id;
    return run(() => money.patch(`/shop-names/${id}`, { name }), `Renamed to “${name}”`);
  };

  return (
    <Fold id="money:settings-names" title="Renamed shops" count={n || null} summary={summary} defaultOpen={false}
      className="money-card" titleClassName="money-h2" headingId="money-names" region>
      <p className="money-dim">
        A shop shows by the name you gave it on every purchase from it, past and future. Rename one from any of its
        purchases. Sorting and Claude still read the bank’s text.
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
        <ul className="money-rows" aria-label="Renamed shops">
          {items.map((s) => (
            <li className="money-row money-row-wrap" key={s.id}>
              {editing?.id === s.id ? (
                <form className="money-field money-rename-edit" onSubmit={(e) => { e.preventDefault(); save(); }}>
                  <label className="money-label" htmlFor={`money-name-${s.id}`}>Name for {s.bank_name || s.name}</label>
                  <input id={`money-name-${s.id}`} className="money-input" value={editing.name} maxLength={80}
                    autoComplete="off" autoCapitalize="words"
                    onChange={(e) => setEditing({ ...editing, name: e.target.value })} />
                  <span className="money-actions">
                    <button type="submit" className="btn btn-primary" disabled={!editing.name.trim()}>Save</button>
                    <button type="button" className="btn" onClick={() => setEditing(null)}>Cancel</button>
                  </span>
                </form>
              ) : (
                <>
                  <span className="money-row-main">
                    <span className="money-row-name">{s.name}</span>
                    <span className="money-row-sub">
                      Bank’s text: {s.bank_name || 'none'} · {s.count} {s.count === 1 ? 'purchase' : 'purchases'}
                    </span>
                  </span>
                  <span className="money-actions">
                    <button type="button" className="btn" aria-label={`Edit ${s.name}`}
                      onClick={() => setEditing({ id: s.id, name: s.name })}>Edit</button>
                    <button type="button" className="btn" aria-label={`Remove ${s.name}`}
                      onClick={() => run(() => money.del(`/shop-names/${s.id}`), `${s.bank_name || 'The shop'} shows by the bank’s name again`)}>
                      Remove
                    </button>
                  </span>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      {hidden > 0 && (
        <p className="money-dim">{hidden === 1 ? '1 more is at a shop' : `${hidden} more are at shops`} kept private.</p>
      )}
    </Fold>
  );
}
