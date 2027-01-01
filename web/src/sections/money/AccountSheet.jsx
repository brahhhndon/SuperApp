import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { money } from '../../shared/api.js';
import Sheet from '../../shared/Sheet.jsx';
import { Sparkline } from './Pace.jsx';
import { EMPTY, toSearch } from './activityFilters.js';
import { ownerLabel, shortDate, usd, whenLocal } from './lib.js';

const ROLE_WORDS = { checking: 'Checking', savings: 'Savings', card: 'Card', loan: 'Loan', investment: 'Investments',
  other: 'Other' };

/**
 * One account, opened from Overview's Accounts (roadmap N13, Nov 7): its
 * balance over the last year from the daily snapshots (GET
 * /accounts/{id}/balances), what's available, whose it is, the bank and
 * when it last heard from it, and its purchases in Activity. The rows were a
 * dead end, and a balance's age was nowhere: Schwab sat silent for days.
 *
 * `pays`: the cards noted as paid from this account (2026-11-10), by name.
 *
 * account: one of GET /overview's `accounts`
 */
export default function AccountSheet({ account: a, pays = [], onClose }) {
  const open = Boolean(a);
  const asked = a?.id || null;
  const [answer, setAnswer] = useState({ asked: null, balances: null });
  useEffect(() => {
    if (!asked) return undefined;
    let live = true;
    money.get(`/accounts/${encodeURIComponent(asked)}/balances`)
      .then((d) => { if (live) setAnswer({ asked, balances: d.balances || [] }); })
      .catch(() => { if (live) setAnswer({ asked, balances: [] }); });
    return () => { live = false; };
  }, [asked]);
  const balances = answer.asked === asked ? answer.balances : null;
  const owed = a?.role === 'card' || a?.role === 'loan';
  const values = (balances || []).map((b) => Number(b.current || 0));
  const first = balances?.[0];
  return (
    <Sheet open={open} onClose={onClose} title={a ? `${a.name}${a.mask ? ` ••${a.mask}` : ''}` : ''}
      titleId="money-account-sheet" scope="section-money">
      {a && (
        <div className="money-stack">
          <div className="money-stat">
            <p className="money-big-2">{usd(a.current)}</p>
            <p className="money-stat-note">
              {owed ? 'Owed now' : 'Balance now'}
              {a.available != null && !owed && Number(a.available) !== Number(a.current) ? ` · ${usd(a.available)} available` : ''}
            </p>
          </div>
          {values.length >= 2 ? (
            <figure className="money-account-line">
              <Sparkline values={values}
                label={`${a.name}, ${values.length} days from ${shortDate(first.day)}: ${usd(values[0], { whole: true })} then, ${usd(values.at(-1), { whole: true })} now`} />
              <figcaption className="money-dim money-small">Since {shortDate(first.day)}, one reading a day</figcaption>
            </figure>
          ) : balances && (
            <p className="money-dim">The balance line starts once a few days of readings are in.</p>
          )}
          <dl className="money-sum">
            <div><dt>Kind</dt><dd>{ROLE_WORDS[a.role] || a.role}{ownerLabel(a.owner) ? ` · ${ownerLabel(a.owner)}` : ''}</dd></div>
            <div><dt>Bank</dt><dd>{a.institution_name || '—'}</dd></div>
            {pays.length > 0 && <div><dt>Pays</dt><dd>{pays.map((c) => `${c.name}${c.mask ? ` ••${c.mask}` : ''}`).join(', ')}</dd></div>}
            {/* The server sends these to whoever is told how that bank is doing (freshness.py). */}
            {a.balance_at !== undefined && <div><dt>Balance as of</dt><dd>{a.balance_at ? whenLocal(a.balance_at) : 'Not yet'}</dd></div>}
            {a.synced_at !== undefined && <div><dt>Money last asked</dt><dd>{a.synced_at ? whenLocal(a.synced_at) : 'Not yet'}</dd></div>}
          </dl>
          <Link className="btn money-explain" to={{ search: toSearch({ ...EMPTY, account: a.id }), hash: '#activity' }} onClick={onClose}>
            See its purchases
          </Link>
        </div>
      )}
    </Sheet>
  );
}
