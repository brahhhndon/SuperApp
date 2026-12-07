import { OWNERS, monthName, monthShort, partnerName, periodEnds, usd, viewerOwner } from './lib.js';
import { isPartner } from '../../shared/viewer.js';

// Each person's own first (lib.js OWNERS): hers is `partner` on her screen.
export const ORDER = OWNERS.map((o) => o.id);

/** An owner as the shares name them: "My accounts", "Sam’s accounts", "Joint accounts". */
export const ownerName = (id) => OWNERS.find((o) => o.id === id)?.accounts || id;

const pct = (f) => `${Math.round(f * 100)}%`;

/**
 * The shares of a total between whose accounts: Who paid and Who saved
 * (2026-11-10). One bar for the month, a row for each of mine, the partner's
 * and joint with its dollars and percent, and the twelve months to this one,
 * each month a bar of its own shares. A share is of what is positive, so a
 * month of refunds leaves nobody a negative share. Identity is never the
 * color alone: each share is named with its percent beside it.
 *
 * `owners` and `history[].owners`: { me, partner, both }, each the server's
 * entry for that owner; `value(entry)` is the dollars that count here.
 * `intro(total)` is the sentence over the bar; `none` says nothing is there;
 * `sub(entry, id)` is each row's line under its name; `controls` sits under
 * the rows; `extra` is a line under them for this card alone (Who paid's rent); `note` closes the card. While nothing in the twelve months is on
 * the partner's or a joint account the card says how to change that: with every
 * account marked as the owner's, the split is all one share and looks broken.
 */
export default function OwnerSplit({ month, owners, history, value, intro, none, sub, controls, extra, note, label }) {
  const sharesOf = (by) => {
    const vs = ORDER.map((id) => Math.max(0, value(by[id])));
    const sum = vs.reduce((a, b) => a + b, 0);
    return { sum, shares: Object.fromEntries(ORDER.map((id, i) => [id, sum > 0 ? vs[i] / sum : 0])) };
  };
  const total = ORDER.reduce((sum, id) => sum + value(owners[id]), 0);
  const { sum: positive, shares } = sharesOf(owners);
  const said = ORDER.map((id) => `${ownerName(id)} ${pct(shares[id])}`).join(', ');
  const onlyMine = !history.some((h) => ORDER.some((id) => id !== viewerOwner() && (value(h.owners[id]) || 0) !== 0));
  return (
    <>
      <p className="money-dim">
        {intro(total)}
        {positive !== total && positive > 0 ? ' Refunds take some accounts below zero, so the shares are of what was spent.' : ''}
      </p>
      {positive > 0 ? (
        <div className="money-who-bar" role="img" aria-label={`${monthName(month)}, ${label}: ${said}`}>
          {ORDER.filter((id) => shares[id] > 0).map((id) => (
            <span key={id} className={`money-who-seg is-${id}`} style={{ flexGrow: shares[id] }} />
          ))}
        </div>
      ) : <p className="money-dim">{none}</p>}
      <ul className="money-rows">
        {ORDER.map((id) => (
          <li className="money-row money-row-tight" key={id}>
            <span className="money-row-main">
              <span className="money-row-name"><span className={`money-who-dot is-${id}`} aria-hidden="true" />{ownerName(id)}</span>
              <span className="money-row-sub">{sub(owners[id], id)}</span>
            </span>
            <span className="money-row-amount">{usd(value(owners[id]), { whole: true })} · {pct(shares[id])}</span>
          </li>
        ))}
      </ul>
      {onlyMine && (
        <p className="money-dim money-small">
          {isPartner()
            ? 'Only accounts that are yours have anything here yet.'
            : <>Only accounts marked as yours have anything here. In Settings, under Accounts, mark one as {partnerName()}’s
              or joint and it is counted in its own share.</>}
        </p>
      )}
      {controls}
      {extra && <p className="money-dim money-small">{extra}</p>}
      <h3 className="money-h3">The last twelve months</h3>
      <ol className="money-who-year" aria-label={`Each month, ${label}`}>
        {history.map((h) => {
          const { sum, shares: s } = sharesOf(h.owners);
          return (
            <li key={h.month} className={h.month >= periodEnds(month)[0] && h.month <= periodEnds(month)[1] ? 'is-this' : ''}>
              <span className={`money-who-col${sum > 0 ? '' : ' is-empty'}`}>
                {sum > 0 && ORDER.filter((id) => s[id] > 0).map((id) => (
                  <span key={id} className={`money-who-seg is-${id}`} style={{ flexGrow: s[id] }} />
                ))}
              </span>
              <span className="money-history-label">{monthShort(h.month)}</span>
              <span className="money-sr">
                {monthName(h.month)}: {sum > 0 ? ORDER.map((id) => `${ownerName(id)} ${pct(s[id])}`).join(', ') : 'nothing'}
              </span>
            </li>
          );
        })}
      </ol>
      {note && <p className="money-dim money-small">{note}</p>}
    </>
  );
}
