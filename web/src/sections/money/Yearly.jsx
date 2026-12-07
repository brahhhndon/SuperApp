import { useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { shortDate, usd } from './lib.js';
import { isPartner } from '../../shared/viewer.js';
import StreamSheet from './StreamSheet.jsx';

/**
 * Yearly bills, put aside (YNAB's "true expenses", the owner's pick on
 * 2026-11-05): each yearly charge the detector found, what it costs a month,
 * and what it takes a month from now to have it ready by its date
 * (apps/money/insights.py `yearly`). The switch keeps that monthly cost back
 * from Safe to spend for the days until payday, so a $600 renewal is never a
 * surprise; it's off until you turn it on. Folded (Fold.jsx, Nov 7), it says
 * what to put aside and whether it is kept back.
 */
export default function Yearly() {
  const [open, setOpen] = useState(null);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let live = true;
    money.get('/yearly').then((d) => { if (live) setData(d); })
      .catch((err) => { if (live) setError(err.message || 'Could not read yearly bills.'); });
    return () => { live = false; };
  }, [version]);

  const turn = async (on) => {
    try {
      await money.patch('/settings', { set_aside_yearly: on ? 'on' : 'off' });
      setVersion((v) => v + 1);
    } catch (err) {
      setError(err.message || 'Could not save that.');
    }
  };

  if (!data?.items?.length) return error ? <p className="money-error" role="alert">{error}</p> : null;
  return (
    <Fold id="money:recurring-yearly" title="Once a year" count={data.items.length}
      summary={`${usd(data.monthly, { whole: true })} a month to put aside${data.setting === 'on' ? ', kept back from Safe to spend' : ''}`}
      className="money-card" titleClassName="money-h2" headingId="money-yearly" region
      aside={<span className="money-dim">{usd(data.yearly_total, { whole: true })} a year</span>}>
      <p className="money-dim">Put aside {usd(data.monthly, { whole: true })} a month and each is ready when it comes.</p>
      <ul className="money-rows">
        {data.items.map((s) => (
          <li className="money-row" key={s.id}>
            <span className="money-row-main">
              {/* Its sheet: every charge, its prices (roadmap N11/N14). */}
              <span className="money-row-name"><button type="button" className="money-name-open" onClick={() => setOpen(s)}>{s.name}</button></span>
              <span className="money-row-sub">
                {s.next_date ? `Next ${shortDate(s.next_date)}` : 'Date unknown'} · {usd(s.monthly)} a month
                {s.to_be_ready > s.monthly + 0.5 ? ` · ${usd(s.to_be_ready, { whole: true })} a month to be ready by then` : ''}
              </span>
            </span>
            <span className="money-row-amount">{usd(s.amount)}</span>
          </li>
        ))}
      </ul>
      {/* His Safe to spend's setting (the server refuses it to her). */}
      {!isPartner() && (
        <label className="money-switch">
          <input type="checkbox" role="switch" checked={data.setting === 'on'} onChange={(e) => turn(e.target.checked)} />
          <span>Keep it back from Safe to spend</span>
        </label>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      <StreamSheet stream={open} onClose={() => setOpen(null)} onChanged={() => setVersion((v) => v + 1)} />
    </Fold>
  );
}
