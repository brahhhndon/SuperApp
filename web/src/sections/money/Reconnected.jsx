import { useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import { shortDate, usd } from './lib.js';

/**
 * After a bank is connected again: each purchase it sent that may be one already here, beside the one it
 * may be. It counts nowhere until answered (relink.py), so nothing is in twice meanwhile. The owner's.
 */
export default function Reconnected({ login, onChanged }) {
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    money.get(`/logins/${login.id}/matches`).then((d) => { if (live) setItems(d.items); })
      .catch((err) => { if (live) setError(err.message || 'Could not read them.'); });
    return () => { live = false; };
  }, [login.id, login.health?.unsure]);
  const say = async (item, same) => {
    setBusy(item.id);
    setError('');
    try {
      setItems((await money.post(`/logins/${login.id}/matches/${item.id}`, { same })).items);
      onChanged?.();
    } catch (err) {
      setError(err.message || 'Could not save that.');
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="money-stack">
      <p className="money-dim">{login.institution_name} sent {items.length === 1 ? 'a purchase' : 'purchases'} that may be here already. Not counted until you say.</p>
      <ul className="money-rows">
        {items.map((i) => (
          <li className="money-row money-row-wrap" key={i.id}>
            <span className="money-row-main">
              <span className="money-row-name">{i.name}</span>
              <span className="money-row-sub">Sent: {shortDate(i.date)}, {usd(i.amount)}</span>
              <span className="money-row-sub">Here: {i.ours.name}, {shortDate(i.ours.date)}, {usd(i.ours.amount)}</span>
            </span>
            <span className="money-actions">
              <button type="button" className="btn" disabled={busy != null} onClick={() => say(i, true)}>The same one</button>
              <button type="button" className="btn" disabled={busy != null} onClick={() => say(i, false)}>Another purchase</button>
            </span>
          </li>
        ))}
      </ul>
      {error && <p className="money-error" role="alert">{error}</p>}
    </div>
  );
}
