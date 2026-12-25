import { Link } from 'react-router';
import Sheet from '../../shared/Sheet.jsx';
import { toSearch, EMPTY } from './activityFilters.js';
import { ownerLabel, shortDate, share, usd } from './lib.js';
import { Sparkline } from './Pace.jsx';
import PaidFrom from './PaidFrom.jsx';
import { Term } from './terms.jsx';

/**
 * One card, opened from Overview's Cards (roadmap N12, Nov 7): what's owed
 * and when, how much of the limit is used, the rate and the interest paid
 * this year and last, and every statement the bank has shared (24 at most). The rows
 * were a dead end; everything here was already synced (`statements`, read
 * daily from Plaid's Liabilities) and never shown.
 *
 * "Paid from" (2026-11-10) notes which account pays the card (PaidFrom.jsx).
 *
 * card: one of GET /cards' items; accounts: GET /overview's `accounts`, to
 * choose the paying one from; onSaved: read the cards again.
 */
export default function CardSheet({ card: c, accounts = [], onClose, onSaved }) {
  const open = Boolean(c);
  const s = c?.statement;
  const pct = (v) => `${Math.round(v * 100)}%`;
  const rate = (apr) => (apr == null ? null : `${Number(apr).toFixed(2).replace(/\.00$/, '')}%`);
  return (
    <Sheet open={open} onClose={onClose} title={c ? `${c.name}${c.mask ? ` ••${c.mask}` : ''}` : ''}
      titleId="money-card-sheet" scope="section-money">
      {c && (
        <div className="money-stack">
          <div className="money-stat">
            <p className="money-big-2">{usd(c.balance)}</p>
            <p className="money-stat-note">
              {c.limit ? `${c.used != null ? pct(c.used) : '0%'} of a ${usd(c.limit, { whole: true })} limit` : 'Balance now'}
              {ownerLabel(c.owner) ? ` · ${ownerLabel(c.owner)}` : ''}
            </p>
            {c.limit ? (
              <div className="money-cat-bar" aria-hidden="true">
                <span className={`money-cat-fill${c.used > 0.3 ? ' is-over' : ''}`} style={{ width: `${Math.min(100, share(c.balance, c.limit) * 100)}%` }} />
              </div>
            ) : null}
            {/* Share of the limit used each day this past year (N12). */}
            {c.usage?.length >= 2 && (
              <figure className="money-account-line">
                <Sparkline values={c.usage.map((u) => u.used * 100)}
                  label={`Limit used, ${c.usage.length} days from ${shortDate(c.usage[0].day)}: ${pct(c.usage[0].used)} then, ${pct(c.usage.at(-1).used)} now; highest ${pct(Math.max(...c.usage.map((u) => u.used)))}`} />
                <figcaption className="money-dim money-small">
                  Limit used since {shortDate(c.usage[0].day)} · highest {pct(Math.max(...c.usage.map((u) => u.used)))}
                </figcaption>
              </figure>
            )}
          </div>

          <dl className="money-sum">
            {s ? (
              <>
                <div><dt><Term id="statement">Statement</Term></dt><dd>{usd(s.balance)} on {shortDate(s.issued)}</dd></div>
                <div><dt><Term id="minimum">Due</Term></dt><dd>{s.due ? shortDate(s.due) : 'Not shared'}{s.minimum != null ? ` · ${usd(s.minimum)} minimum` : ''}</dd></div>
                <div><dt>Paid since</dt><dd>{usd(c.paid_since_statement)}{c.left_to_pay > 0 ? ` · ${usd(c.left_to_pay)} left to pay` : ' · paid'}</dd></div>
              </>
            ) : (
              <div><dt>Statement</dt><dd>None shared yet</dd></div>
            )}
            <div><dt><Term id="apr">Rate (APR)</Term></dt><dd>{rate(c.apr) || 'Not shared by the bank'}</dd></div>
            <div><dt><Term id="interest">Interest this year</Term></dt><dd>{c.interest_ytd > 0 ? usd(c.interest_ytd) : 'None'}</dd></div>
            {/* Kept past January: last year is the one being filed. */}
            {c.interest_last_year != null && (
              <div><dt>Interest in {c.last_year}</dt><dd>{c.interest_last_year > 0 ? usd(c.interest_last_year) : 'None'}</dd></div>
            )}
            {c.paid_in_full_streak > 0 && (
              <div><dt>Paid in full</dt><dd>{c.paid_in_full_streak} {c.paid_in_full_streak === 1 ? 'month' : 'months'} running</dd></div>
            )}
          </dl>

          <PaidFrom key={c.id} card={c} accounts={accounts} onSaved={onSaved} />

          <Link className="btn money-explain" to={{ search: toSearch({ ...EMPTY, account: c.id }), hash: '#activity' }} onClick={onClose}>
            See this card’s purchases
          </Link>

          {c.statements?.length > 0 && (
            <>
              <h3 className="money-h3">Statements</h3>
              <ul className="money-rows" aria-label={`${c.name} statements`}>
                {c.statements.map((st) => (
                  <li className="money-row money-row-tight" key={st.issued}>
                    <span className="money-row-main">
                      <span className="money-row-name">{shortDate(st.issued)}</span>
                      <span className="money-row-sub">
                        {[st.due ? `due ${shortDate(st.due)}` : '', st.interest > 0 ? `${usd(st.interest)} interest` : '',
                          st.apr != null ? `${rate(st.apr)} APR` : ''].filter(Boolean).join(' · ')}
                      </span>
                    </span>
                    <span className="money-row-amount">{st.balance != null ? usd(st.balance) : '—'}</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </Sheet>
  );
}
