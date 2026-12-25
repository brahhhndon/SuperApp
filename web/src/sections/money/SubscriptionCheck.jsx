import { useEffect, useState } from 'react';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { isPartner } from '../../shared/viewer.js';
import { monthName, namesWords, usd } from './lib.js';

/**
 * The monthly subscription check (apps/money/agent.py audit; the owner's pick
 * on 2026-11-05). On the 1st, Claude looks over the subscriptions and bills
 * (never a private shop's, never the partner's own accounts', a joint account's only
 * with "Let Claude see joint accounts" on) and says what's worth a look: an overlap, a price that rose, a trial
 * that turned paid, a small charge that may be forgotten. Suggestions only:
 * nothing here cancels anything. "Check again" is one press. It folds to its
 * title, what it found and their names (Fold.jsx, Nov 7).
 */

const KIND = {
  overlap: 'Overlap', price_rise: 'Price rose', trial: 'Trial turned paid', forgotten: 'Maybe forgotten',
  duplicate: 'Charged twice', yearly_soon: 'Yearly charge soon', other: 'Worth a look',
};

export default function SubscriptionCheck() {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (isPartner()) return undefined;               // the owner's own check: refused her (core/access.py)
    let live = true;
    money.get('/audit').then((d) => { if (live) setData(d); }).catch(() => {});
    return () => { live = false; };
  }, []);

  const check = async () => {
    setBusy(true);
    setError('');
    try {
      setData(await money.post('/audit', {}));
    } catch (err) {
      setError(err?.message || 'Could not check just now. Try again later.');
    } finally {
      setBusy(false);
    }
  };

  if (!data) return null;
  const findings = data.findings || [];
  const folded = findings.length ? namesWords(findings.map((f) => f.title))
    : data.month ? `Nothing stood out in ${monthName(data.month)}` : '';
  return (
    <Fold id="money:recurring-check" title="Subscription check" count={findings.length || null} summary={folded}
      className="money-card" titleClassName="money-h2" headingId="money-check" region
      aside={data.month && <span className="money-dim">{monthName(data.month)}</span>}>
      {!data.month && <p className="money-dim">Claude looks over your subscriptions on the 1st of each month.</p>}
      {data.month && findings.length === 0 && <p className="money-dim">Nothing stood out.</p>}
      {findings.length > 0 && (
        <div className="money-ai-block">
          <p className="money-ai-label">AI · Claude noticed</p>
          <ul className="money-rows">
            {findings.map((f, i) => (
              <li className="money-row money-row-wrap" key={`${f.title}-${i}`}>
                <span className="money-row-main">
                  <span className="money-row-name">{f.title}</span>
                  <span className="money-row-sub">{KIND[f.kind] || KIND.other} · {f.why}</span>
                </span>
                {f.monthly_saving ? <span className="money-row-amount">{usd(f.monthly_saving, { whole: true })}/mo</span> : null}
              </li>
            ))}
          </ul>
        </div>
      )}
      {error && <p className="money-error" role="alert">{error}</p>}
      <div className="money-actions">
        <button type="button" className="btn" disabled={busy} onClick={check}>
          {busy ? 'Checking…' : data.month ? 'Check again' : 'Check now'}
        </button>
      </div>
      <p className="money-dim money-small">Suggestions only: nothing here cancels anything. Private shops are never sent.</p>
    </Fold>
  );
}
