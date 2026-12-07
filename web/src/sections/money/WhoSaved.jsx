import { useEffect, useId, useState } from 'react';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { monthName, usd } from './lib.js';
import OwnerSplit, { ORDER, ownerName } from './OwnerSplit.jsx';

/**
 * Who saved (the owner, 2026-11-10: "how much each of us are contributing
 * towards our investments/savings based on transfers between different
 * accounts"): the month's transfers into savings and investment accounts
 * (GET /who-saved), by whose account the money left, as OwnerSplit draws
 * shares. Each row says where it went.
 *
 * A transfer counts when Money paired it between two of your accounts or the
 * bank labels it as money out to savings or investments; what is taken back out
 * is not taken off, and the card says so. There is no list behind a share in
 * Activity: it cannot show only the leg that left, so a count there would
 * differ from the card's. Always drawn once Money answers; a failed answer is said in the card.
 */
export default function WhoSaved({ month }) {
  const headingId = useId();
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState('');    // the month whose answer failed
  // The answer for this month only: a slower one for the month before must not
  // be drawn under this month's name.
  useEffect(() => {
    let live = true;
    money.get('/who-saved', { params: { month } })
      .then((d) => { if (live) setData(d || null); })
      // Said in the card: a card that vanishes on an error reads as one that was never built (2026-11-10).
      .catch(() => { if (live) { setData(null); setFailed(month); } });
    return () => { live = false; };
  }, [month]);
  // Only this month's answer: until it comes, the last month's is not drawn under this one's name.
  if (failed === month) {
    return (
      <Fold id="money:spending-who-saved" title="Who saved" summary="" className="money-card" titleClassName="money-h2" headingId={headingId} region>
        <p className="money-dim">Couldn’t load this just now. It will try again when you open the month again.</p>
      </Fold>
    );
  }
  if (!data?.owners || !data.history || data.month !== month) return null;

  const value = (o) => o.saved;
  const total = ORDER.reduce((sum, id) => sum + data.owners[id].saved, 0);
  const summary = total > 0
    ? ORDER.map((id) => `${ownerName(id)} ${Math.round((data.owners[id].saved / total) * 100)}%`).join(' · ') : '';

  return (
    <Fold id="money:spending-who-saved" title="Who saved" summary={summary}
      className="money-card" titleClassName="money-h2" headingId={headingId} region>
      <OwnerSplit month={month} owners={data.owners} history={data.history} value={value} label="savings by account"
        intro={(sum) => `${data.current ? 'So far in ' : ''}${monthName(month)}: ${usd(sum, { whole: true })} moved into savings and investments.`}
        none="Nothing moved into savings or investments this month yet."
        sub={(o) => (
          <>
            {o.count} {o.count === 1 ? 'transfer' : 'transfers'}
            {o.savings > 0 && ` · ${usd(o.savings, { whole: true })} to savings`}
            {o.investments > 0 && ` · ${usd(o.investments, { whole: true })} to investments`}
            {o.elsewhere > 0 && ` · ${usd(o.elsewhere, { whole: true })} not matched to an account`}
          </>
        )}
        note="Counted for whoever owns the account the money left. A transfer counts when Money paired it between two of your accounts or your bank labels it as money out to savings or investments. Money taken back out is not subtracted." />
    </Fold>
  );
}
