import { useEffect, useId, useState } from 'react';
import { Link } from 'react-router';
import { money } from '../../shared/api.js';
import Fold from '../../shared/Fold.jsx';
import { whoPaidLink } from './activityFilters.js';
import { monthName, partnerName, usd } from './lib.js';
import { isPartner } from '../../shared/viewer.js';
import OwnerSplit, { ORDER, ownerName } from './OwnerSplit.jsx';

/**
 * Who paid (the owner, 2026-11-10: "of the total purchases made each month,
 * how many were paid out of accounts that I own, that [the partner] owns, or
 * that we jointly own ... what proportion of expenses we are each paying").
 *
 * The month's purchases by whose they are (GET /who-paid), as
 * OwnerSplit draws shares, each row with a way to the purchases behind it in
 * Activity. A purchase counts for whoever paid it: the owner of the account
 * that pays the card when the card's "Paid from" names one (2026-11-11: a
 * joint card paid from his account is his), else the owner of the account it
 * went on. The count and the list behind a share use the same rule. Bills
 * (rent) count unless left out here.
 *
 * Always drawn once Money answers: with every purchase on the owner's own
 * accounts it says so and how to mark one as the partner's or joint (it was
 * hidden then, 2026-11-10, and read as missing); a failed answer is said in the card.
 */
/**
 * What to say about rent (the owner, 2026-11-11: he sends the partner half by
 * Venmo and she pays the landlord the whole), from the server's `rent`
 * (apps/money/rent.py): the rent counted once and how it was shared, and his
 * payments to her that no landlord payment accounts for, which count as his.
 * Said from the viewer's side. Null when there is nothing to say.
 */
export function rentNote(rent) {
  if (!rent || (!rent.events && !rent.alone)) return null;
  const other = partnerName();
  const parts = [];
  if (rent.events) {
    const from = isPartner() ? 'your account' : `${other}’s account`;
    const by = isPartner() ? other : 'you';
    parts.push(rent.his > 0
      ? `Rent counted once: ${usd(rent.landlord, { whole: true })} from ${from}, ${usd(rent.his, { whole: true })} of it reimbursed by ${by}.`
      : `Rent counted once: ${usd(rent.landlord, { whole: true })} from ${from}. No payment toward it from ${by} was found.`);
  }
  if (rent.alone) {
    const who = isPartner() ? `${other}’s` : 'Your';
    const to = isPartner() ? 'you' : other;
    parts.push(rent.events
      ? `${who} rent payments to ${to} with no landlord payment to match (${usd(rent.alone, { whole: true })}) count as ${isPartner() ? 'his' : 'yours'}.`
      : `${who} rent payments to ${to} (${usd(rent.alone, { whole: true })}) count as ${isPartner() ? 'his' : 'yours'}. The landlord’s payment is not on an account here, so the rest of the rent is not counted.`);
  }
  return parts.join(' ');
}

export default function WhoPaid({ month }) {
  const headingId = useId();
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState('');    // the month whose answer failed
  const [bills, setBills] = useState(true);
  // The answer for this month only: a slower one for the month before must not
  // be drawn under this month's name.
  useEffect(() => {
    let live = true;
    money.get('/who-paid', { params: { month } })
      .then((d) => { if (live) setData(d || null); })
      // Said in the card: a card that vanishes on an error reads as one that was never built (2026-11-10).
      .catch(() => { if (live) { setData(null); setFailed(month); } });
    return () => { live = false; };
  }, [month]);
  // Only this month's answer: until it comes, the last month's is not drawn under this one's name.
  if (failed === month) {
    return (
      <Fold id="money:spending-who-paid" title="Who paid" summary="" className="money-card" titleClassName="money-h2" headingId={headingId} region>
        <p className="money-dim">Couldn’t load this just now. It will try again when you open the month again.</p>
      </Fold>
    );
  }
  if (!data?.owners || !data.history || data.month !== month) return null;

  const value = (o) => (bills ? o.spent : o.spent - o.bills);
  const total = ORDER.reduce((sum, id) => sum + value(data.owners[id]), 0);
  const positive = ORDER.reduce((sum, id) => sum + Math.max(0, value(data.owners[id])), 0);
  const summary = total > 0
    ? ORDER.map((id) => `${ownerName(id)} ${Math.round((Math.max(0, value(data.owners[id])) / positive) * 100)}%`).join(' · ') : '';

  return (
    <Fold id="money:spending-who-paid" title="Who paid" summary={summary}
      className="money-card" titleClassName="money-h2" headingId={headingId} region>
      <OwnerSplit month={month} owners={data.owners} history={data.history} value={value} label="purchases by account"
        intro={(sum) => `${data.current ? 'So far in ' : ''}${monthName(month)}: ${usd(sum, { whole: true })} on purchases${bills ? '' : ', without bills'}.`}
        none="Nothing on any account this month yet."
        // The count and the way to the purchases are of every purchase, bills
        // included: with bills left out they would say more than the dollars.
        sub={(o, id) => (bills ? (
          <>
            {o.count} {o.count === 1 ? 'purchase' : 'purchases'}
            {o.count > 0 && (
              <> · <Link className="money-link" aria-label={`See purchases on ${ownerName(id)}`}
                to={{ search: whoPaidLink(id, month), hash: '#activity' }}>See them</Link></>
            )}
          </>
        ) : 'Without bills')}
        controls={(
          <label className="money-switch money-switch-small">
            <input type="checkbox" role="switch" checked={!bills} onChange={(e) => setBills(!e.target.checked)} />
            <span>Leave out bills (rent, internet, phone)</span>
          </label>
        )}
        extra={rentNote(data.rent)}
        note="A purchase counts for whoever paid it: the owner of the account that pays the card, when you have noted which on the card, and otherwise the owner of the account it went on. So a joint card paid from one person’s account counts for that person, and Joint can read $0." />
    </Fold>
  );
}
