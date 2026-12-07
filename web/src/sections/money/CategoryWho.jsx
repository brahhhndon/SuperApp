import { useState } from 'react';
import { Link } from 'react-router';
import { viewerStorage } from '../../shared/viewer.js';
import { categoryWhoLink } from './activityFilters.js';
import { labelOf, monthName, usd } from './lib.js';
import OwnerSplit, { ORDER, ownerName } from './OwnerSplit.jsx';

/**
 * Who paid, by category (the owner, 2026-11-11: "look at Groceries or Eating
 * Out or another category and see a split of paid by [me] vs paid by [her] vs
 * paid from joint").
 *
 * The server splits each category's money by who paid it (views.spend_by_owner:
 * the owner of the account that pays the card when Paid from says one, else of
 * the account it went on), as Who paid does, so a category's shares add up to
 * Who paid's. Three ways it is drawn:
 *
 *   * `PaidBy`: one slim line under a category's bar in Spending's By category
 *     tile, and under Bills and its types, when the tile's switch is on;
 *   * `CategoryWho`: a section in the category's sheet, the month's shares and the
 *     twelve months to it, each share with a way to the purchases behind it;
 *   * `useSplitByWhoPaid`: the switch's setting, kept on this device per person.
 *
 * Labels are the viewer's own (lib.js OWNERS: hers says "Mine" for her accounts and
 * his name for his). Where only one person paid, it says so in a few words and
 * draws no bar. For the partner, a private purchase is in no share (its category is
 * not hers to learn), and the row says some were left out.
 */

const KEY = 'super-app:money:category-who';

/** [on, set]: whether Spending's categories show who paid; off until switched on. */
export function useSplitByWhoPaid() {
  const [on, setOn] = useState(() => {
    try {
      return viewerStorage()?.getItem(KEY) === 'on';
    } catch {
      return false;
    }
  });
  const set = (next) => {
    setOn(next);
    try {
      viewerStorage()?.setItem(KEY, next ? 'on' : 'off');
    } catch { /* it still applies this visit */ }
  };
  return [on, set];
}

const dollars = (owners, id) => Math.max(0, Number(owners?.[id]?.spent) || 0);

/** The shares of what was spent, each owner's, positive only: a refund can leave no one a negative share. */
export function sharesOf(owners) {
  const vs = ORDER.map((id) => dollars(owners, id));
  const sum = vs.reduce((a, b) => a + b, 0);
  return { sum, shares: Object.fromEntries(ORDER.map((id, i) => [id, sum > 0 ? vs[i] / sum : 0])) };
}

/** Whole percents that add to 100: the largest remainders take what rounding each one left over. */
export function wholePercents(shares, ids) {
  const raw = ids.map((id) => shares[id] * 100);
  const out = raw.map(Math.floor);
  let left = 100 - out.reduce((a, b) => a + b, 0);
  [...raw.keys()].sort((a, b) => (raw[b] - out[b]) - (raw[a] - out[a]) || a - b).forEach((i) => {
    if (left > 0) { out[i] += 1; left -= 1; }
  });
  return Object.fromEntries(ids.map((id, i) => [id, out[i]]));
}

/** "Mine 70% · Jordan’s 20% · Joint 10%", or "All mine" when one paid it all; '' when nothing was spent. */
export function paidByWords(owners) {
  const { sum, shares } = sharesOf(owners);
  if (sum <= 0) return '';
  const present = ORDER.filter((id) => shares[id] > 0);
  if (present.length === 1) return `All ${labelOf(present[0]).toLowerCase()}`;
  const percent = wholePercents(shares, present);
  return present.map((id) => `${labelOf(id)} ${percent[id]}%`).join(' · ');
}

/** One category's slim bar and its words. Draws nothing when nothing was spent. */
export function PaidBy({ owners, label }) {
  const words = paidByWords(owners);
  if (!words) return null;
  const { shares } = sharesOf(owners);
  const present = ORDER.filter((id) => shares[id] > 0);
  return (
    <>
      {present.length > 1 && (
        <div className="money-cat-who" role="img" aria-label={`${label}, paid by: ${words}`}>
          {present.map((id) => <span key={id} className={`money-who-seg is-${id}`} style={{ flexGrow: shares[id] }} />)}
        </div>
      )}
      <p className="money-row-sub money-paid-by">{words}</p>
    </>
  );
}

/** The category sheet's "Who paid": the month and the twelve months to it. */
export function CategoryWho({ name, categoryId, month, owners, history, onGo }) {
  if (!owners || !Array.isArray(history)) return null;
  const everyone = [owners, ...history.map((h) => h.owners)];
  const paying = ORDER.filter((id) => everyone.some((o) => (Number(o?.[id]?.spent) || 0) !== 0));
  if (paying.length === 0) return null;
  if (paying.length === 1) {
    return (
      <>
        <h3 className="money-h3">Who paid</h3>
        <p className="money-dim">All of {name} in the last twelve months was paid from {ownerName(paying[0])}.</p>
      </>
    );
  }
  return (
    <>
      <h3 className="money-h3" id="money-cat-who">Who paid</h3>
      <OwnerSplit month={month} owners={owners} history={history} value={(o) => Number(o?.spent) || 0}
        label={`${name} by who paid`}
        intro={(sum) => `${monthName(month)}: ${usd(sum, { whole: true })} on ${name}.`}
        none={`Nothing on ${name} in ${monthName(month)}.`}
        sub={(o, id) => (
          <>
            {o.count} {o.count === 1 ? 'purchase' : 'purchases'}
            {o.count > 0 && (
              <> · <Link className="money-link" aria-label={`See ${name} paid from ${ownerName(id)}`} onClick={onGo}
                to={{ search: categoryWhoLink(id, categoryId, month), hash: '#activity' }}>See them</Link></>
            )}
          </>
        )}
        note="Counted for whoever paid: the owner of the account that pays the card when the card says which, else the account it went on. So a joint card paid from one person’s account counts for that person, and Joint can read $0." />
    </>
  );
}
