import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { EMPTY, toSearch } from './activityFilters.js';
import { isPartner } from '../../shared/viewer.js';
import { monthName, partnerName, usd } from './lib.js';

/**
 * A month with the partner (roadmap N19, Nov 7). The owner pays his half of the rent
 * to her by Venmo in two payments (Venmo's limits) and she pays the whole by
 * Zelle: what he owes her each month, against what went, settled or not. And
 * what was marked "Shared with the partner", halved when he turns that on (his
 * choice: "give me the option"). Nothing moves money.
 *
 * From the side of whoever is looking (2026-11-11): on her screen it is "With
 * <owner>", what he has sent her, and her half; she cannot change the 50/50
 * switch, which is his setting.
 */
export default function WithPartner({ month }) {
  const headingId = useId();
  // The answer with the month it was for: { month, data }. Only this month's is drawn, and only
  // the latest read lands: stepping through two months fast let the earlier one's owed amounts
  // land last and stay under the later month (review Nov 20, M4).
  const [got, setGot] = useState(null);
  const data = got?.month === month ? got.data : null;
  const [failed, setFailed] = useState('');
  const asked = useRef(0);
  const load = useCallback(async () => {
    const mine = ++asked.current;
    let answer;
    try {
      answer = (await money.get('/with-partner', { params: { month } })) || null;
    } catch {
      answer = null;                    // the card simply isn't drawn
    }
    if (mine === asked.current) setGot({ month, data: answer });
  }, [month]);
  useEffect(() => {
    load();
    // A read still out when the month changes (or the card goes) never lands.
    return () => { asked.current += 1; };
  }, [load]);
  if (!data?.owed || !data.shared || (!data.owed.length && !data.shared.count)) return null;
  const { owed, shared } = data;
  const unsettled = owed.filter((o) => !o.settled).length;
  const her = isPartner();
  const split = async (on) => {
    setFailed('');
    try {
      await money.patch('/settings', { split_shared: on ? 'on' : 'off' });
      await load();
    } catch (err) {
      setFailed(err.message || 'Could not change that.');
    }
  };
  const [y, m] = month.split('-').map(Number);
  const sharedLink = toSearch({ ...EMPTY, show: 'shared', from: `${month}-01`,
    to: `${month}-${String(new Date(y, m, 0).getDate()).padStart(2, '0')}` });
  return (
    <Fold id="money:spending-partner" title={`With ${partnerName()}`} count={unsettled || null}
      summary={owed.length ? owed.map((o) => (o.settled ? `${o.name}: settled` : `${o.name}: ${usd(o.left, { whole: true })} to go`)).join(' · ')
        : `${usd(shared.total, { whole: true })} shared`}
      className="money-card" titleClassName="money-h2" headingId={headingId} region>
      {owed.length > 0 && (
        <ul className="money-rows">
          {owed.map((o) => (
            <li className="money-row money-row-tight" key={o.id}>
              <span className="money-row-main">
                <span className="money-row-name">{o.name}</span>
                <span className={`money-row-sub${o.settled ? '' : ' money-up'}`}>
                  {o.payments ? `${usd(o.paid)} ${her ? 'received' : 'sent'} in ${o.payments} ${o.payments === 1 ? 'payment' : 'payments'}` : `Nothing ${her ? 'received' : 'sent'} yet`}
                  {' · '}{o.settled ? 'settled' : `${usd(o.left)} to go`}
                </span>
              </span>
              <span className="money-row-amount">{usd(o.amount)}</span>
            </li>
          ))}
        </ul>
      )}
      <dl className="money-sum">
        <div><dt>Shared in {monthName(month)}</dt><dd>{usd(shared.total)} · {shared.count} {shared.count === 1 ? 'purchase' : 'purchases'}</dd></div>
        {shared.split && <div><dt>{her ? 'Your half' : `${partnerName()}’s half`}</dt><dd>{usd(shared.half)}</dd></div>}
      </dl>
      {!her && (
        <label className="money-switch">
          <input type="checkbox" role="switch" checked={shared.split} onChange={(e) => split(e.target.checked)} />
          <span>Split shared purchases 50/50</span>
        </label>
      )}
      {failed && <p className="money-error" role="alert">{failed}</p>}
      {shared.count > 0 && (
        <Link className="money-link" to={{ search: sharedLink, hash: '#activity' }}>See the shared purchases</Link>
      )}
    </Fold>
  );
}
