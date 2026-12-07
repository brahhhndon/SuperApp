import { useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';

/**
 * Settings' list of tags (roadmap X7): each with how many purchases have it,
 * renamed where it stands (a name another tag has makes the two one) or
 * removed from every purchase, each with Undo where one can put it back.
 * Folded, it says how many and their names.
 */
export default function TagSettings() {
  const [items, setItems] = useState(null);
  const [said, setSaid] = useState(null);       // { text, undo }
  const [error, setError] = useState('');
  const [version, setVersion] = useState(0);     // bumped to read the list again
  useEffect(() => {
    let live = true;
    money.get('/tags').then((r) => { if (live) setItems(r?.items || []); }).catch(() => {});
    return () => { live = false; };
  }, [version]);
  if (!items) return null;

  const act = async (fn) => {
    setError('');
    try {
      await fn();
      setVersion((v) => v + 1);
    } catch (err) {
      setError(err.message || 'Could not change that.');
    }
  };
  const rename = (tag, value) => {
    const name = value.trim().replace(/\s+/g, ' ');
    if (!name || name === tag.name) return;
    act(async () => {
      const r = await money.patch(`/tags/${tag.id}`, { name });
      setSaid(r.merged
        ? { text: `${r.was} is now part of ${r.name}`, undo: null }
        : { text: `${r.was} is now ${r.name}`, undo: () => money.patch(`/tags/${tag.id}`, { name: r.was }) });
    });
  };
  const remove = (tag) => act(async () => {
    const r = await money.del(`/tags/${tag.id}`);
    setSaid({ text: `Removed ${r.removed} from ${r.purchases} ${r.purchases === 1 ? 'purchase' : 'purchases'}`,
      undo: () => money.post('/transactions/batch/undo', { undo: r.undo }) });
  });
  const undo = () => said?.undo && act(async () => { await said.undo(); setSaid({ text: 'Undone', undo: null }); });

  const shown = items.slice(0, 4).map((t) => t.name).join(', ');
  return (
    <Fold id="money:settings-tags" title="Tags" count={items.length || null} defaultOpen={false}
      summary={items.length ? `${shown}${items.length > 4 ? ` and ${items.length - 4} more` : ''}` : 'None yet'}
      className="money-card" titleClassName="money-h2" headingId="money-tags-h" region>
      <p className="money-dim">
        Your own words on a purchase, like trip, reimbursable or work: add them on a purchase or a selection, and
        Activity filters and adds up by them. Claude never sees them.
      </p>
      {said && (
        <p className="money-said" role="status">
          {said.text}
          {said.undo && <button type="button" className="btn" onClick={undo}>Undo</button>}
        </p>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      {items.length === 0 ? <p className="money-dim">No tags yet.</p> : (
        <ul className="money-rows">
          {items.map((t) => (
            <li className="money-row money-row-wrap" key={t.id}>
              <label className="money-row-main">
                <span className="money-sr">Rename {t.name}</span>
                <input className="money-input" defaultValue={t.name} key={t.name} maxLength={40} autoComplete="off"
                  onBlur={(e) => rename(t, e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }} />
              </label>
              <span className="money-actions">
                <span className="money-dim">{t.count} {t.count === 1 ? 'purchase' : 'purchases'}</span>
                <button type="button" className="btn money-quiet" aria-label={`Remove ${t.name}`} onClick={() => remove(t)}>Remove</button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </Fold>
  );
}
