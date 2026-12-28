import { Fragment, useCallback, useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { money } from '../../shared/api.js';
import { useMoneyHidden } from '../../shared/moneyPrivacy.js';
import Sheet from '../../shared/Sheet.jsx';
import Icon from '../../shared/Icon.jsx';
import ArrangeButton from '../../shared/ArrangeButton.jsx';
import { useArrangement } from '../../shared/arrange.js';
import { atLeast, useMediaQuery } from '../../shared/breakpoints.js';
import { openLink } from './plaidLink.js';
import Forecast from './Forecast.jsx';
import AskMoney from './AskMoney.jsx';
import InvestmentsSheet, { HoldingRow, TotalGain } from './Investments.jsx';
import { DayChange } from './Portfolio.jsx';
import MonthReviewCard from './MonthReview.jsx';
import LeftToSpend from './LeftToSpend.jsx';
import Goals from './Goals.jsx';
import { filingYear } from './periods.js';
import { TaxLink } from './TaxYear.jsx';
import { PaceChart, Sparkline } from './Pace.jsx';
import { asOfDay, asOfList, cardDue, dayHeading, daysBetween, inDays, isoDay, labelOf, monthShort, otherOwner, ownerLabel, parseDay, shortDate, share, usd, viewerOwner } from './lib.js';
import Pending, { usePending } from '../../shared/Pending.jsx';
import { EMPTY, spendingLink, toSearch } from './activityFilters.js';
import CardSheet from './CardSheet.jsx';
import Debts from './Debts.jsx';
import AccountSheet from './AccountSheet.jsx';
import NetWorthSheet from './NetWorthSheet.jsx';
import NeedsActions, { NeedsTitle, UndoNotice } from '../../shared/NeedsActions.jsx';
import { refreshAttention, useAttention } from '../../shared/store/attention.js';
import { isPartner } from '../../shared/viewer.js';

/**
 * Overview: am I OK until payday? Safe to spend first, as one bar, then what
 * needs you, what leaves in the next ten days, the month so far against a
 * usual month, and what you have.
 *
 * The bar, not a line: the Common Cents Lab test of three "left to spend"
 * pictures found the stacked bar read most accurately (Money doc, "Ways to
 * see it", decided Nov 1). The day-by-day line is in the sheet behind it.
 *
 * Three kinds of card, so they stop reading as one wall of equal boxes
 * (2026-11-06: "almost unreadable with the disorganized boxes that
 * are all the same color"): the hero (Safe to spend, tinted, the biggest
 * number on the page), the things to act on (Needs you: an icon in the
 * status's own color and words), and charts in plain cards; what you have
 * (cards, accounts, investments, Coming up) is a quieter list without a box.
 * Copilot and Simplifi order their home screens the same way: one hero, the
 * actions, then summaries. On a wide screen the page is two columns, the
 * questions on the left and the balances in a rail on the right, instead of
 * an auto-fit grid that left holes beside every short card. Every amount is
 * whole dollars except single charges and statements.
 */

function SafeBar({ safe }) {
  const total = Math.max(safe.checking_total, safe.leaving_total + safe.cushion + Math.max(0, safe.safe));
  const bills = share(safe.leaving_total, total);
  const cushion = share(safe.cushion, total);
  const left = Math.max(0, 1 - bills - cushion);
  return (
    <div className="money-bar" role="img"
      aria-label={`Checking ${usd(safe.checking_total)}: ${usd(safe.leaving_total)} to bills before payday, `
        + `${usd(safe.cushion)} cushion, ${usd(Math.max(0, safe.safe))} safe to spend`}>
      {bills > 0 && <span className="money-bar-bills" style={{ flexGrow: bills }} />}
      {cushion > 0 && <span className="money-bar-cushion" style={{ flexGrow: cushion }} />}
      {left > 0 && <span className="money-bar-left" style={{ flexGrow: left }} />}
    </div>
  );
}

/* `money-swatch`, not `money-key`: that name is the Coinbase key's textarea,
   whose 132px min-height turned these into tall bars (audit, 2026-11-06). */
function Legend({ safe }) {
  return (
    <ul className="money-legend">
      <li><span className="money-swatch money-bar-bills" aria-hidden="true" />Bills before payday <strong>{usd(safe.leaving_total, { whole: true })}</strong></li>
      <li><span className="money-swatch money-bar-cushion" aria-hidden="true" />Cushion <strong>{usd(safe.cushion, { whole: true })}</strong></li>
      <li><span className="money-swatch money-bar-left" aria-hidden="true" />Safe to spend <strong>{usd(Math.max(0, safe.safe), { whole: true })}</strong></li>
    </ul>
  );
}

function WorkedOut({ safe, open, onClose }) {
  const lowest = Math.min(...safe.days.map((d) => d.balance), safe.checking_total);
  const highest = Math.max(...safe.days.map((d) => d.balance), safe.checking_total);
  const span = highest - Math.min(lowest, 0) || 1;
  return (
    <Sheet open={open} onClose={onClose} title="How it's worked out" titleId="money-safe-title" scope="section-money">
      <dl className="money-sum">
        {safe.checking.map((a) => (
          <div key={a.name + a.mask}><dt>{a.name}{a.mask ? ` ••${a.mask}` : ''}</dt><dd>{usd(a.amount)}</dd></div>
        ))}
        {/* Two private charges share a name ("A private purchase") and can share
            a day, so the key carries where each came from and its place. */}
        {safe.leaving.map((x, i) => (
          <div key={`${x.source}-${x.id ?? x.name}-${x.date}-${i}`}>
            <dt>{x.name} <span className="money-dim">· {shortDate(x.date)}{x.variable ? ' · about' : ''}</span></dt>
            <dd>−{usd(x.amount)}</dd>
          </div>
        ))}
        <div><dt>Cushion</dt><dd>−{usd(safe.cushion)}</dd></div>
        {safe.set_aside && (
          <div>
            <dt>Yearly bills, put aside <span className="money-dim">· {safe.set_aside.days} {safe.set_aside.days === 1 ? 'day' : 'days'} of {usd(safe.set_aside.monthly)} a month</span></dt>
            <dd>−{usd(safe.set_aside.amount)}</dd>
          </div>
        )}
        <div className="money-sum-total"><dt>Safe to spend</dt><dd>{safe.safe < 0 ? '−' : ''}{usd(safe.safe)}</dd></div>
      </dl>
      <h3 className="money-h3">Checking, day by day</h3>
      <ol className="money-days" aria-label="Checking balance each day until payday">
        {safe.days.map((d) => (
          <li key={d.date} className={d.date === safe.low.date ? 'is-low' : ''}>
            <span className="money-days-date">{shortDate(d.date)}</span>
            <span className="money-days-track" aria-hidden="true">
              <span style={{ width: `${share(d.balance - Math.min(lowest, 0), span) * 100}%` }} />
            </span>
            <span className="money-days-amount">{usd(d.balance, { whole: true })}{d.date === safe.low.date ? ' · lowest' : ''}</span>
          </li>
        ))}
      </ol>
      <p className="money-dim">
        Payday is {safe.payday.how === 'set' ? 'the date you set' : safe.payday.how === 'found'
          ? `found from ${safe.payday.name || 'your deposits'}` : 'the end of the month, until a paycheck shows a rhythm'}.
      </p>
    </Sheet>
  );
}

/**
 * One card: its name and balance, then where its statement stands, said
 * first and in words with an icon (paid, due soon, past due), then the
 * quieter detail. Due within a week or past due is amber; paid is green.
 */
function CardRow({ card: c, today, onOpen }) {
  const due = cardDue(c, today);
  const statusIcon = { paid: 'check', zero: 'check', soon: 'clock', late: 'clock' }[due.tone];
  return (
    <li className="money-cardrow">
      {/* The row opens the card's sheet: rate, interest, statements (roadmap N12). These rows are named
          by their own words plus what they open: a label that said it another way broke "tap <what I
          see>" in Voice Control (WCAG 2.5.3). */}
      <button type="button" className="money-cardrow-top money-cat-open" onClick={() => onOpen(c)}>
        <span className="money-row-name">
          {c.name}{c.mask ? <span className="money-dim"> ••{c.mask}</span> : null}
          {ownerLabel(c.owner) ? <span className="money-dim"> · {ownerLabel(c.owner)}</span> : null}
        </span>
        <span className="money-cardrow-balance">{usd(c.balance)}</span>
        <span className="visually-hidden">, open the card</span>
      </button>
      <p className={`money-cardrow-due is-${due.tone}`}>
        {statusIcon && <Icon name={statusIcon} />}
        {due.tone === 'none' && <span>No statement yet</span>}
        {due.tone === 'zero' && <span>Nothing due</span>}
        {due.tone === 'paid' && <span><strong>Paid</strong> · {usd(due.amount)} statement</span>}
        {['soon', 'late', 'due'].includes(due.tone) && (
          <span>
            <strong>{usd(due.amount)}</strong> {due.tone === 'late' ? 'was due' : 'due'}
            {due.date ? <> <strong>{shortDate(due.date)}</strong> · {inDays(due.days)}</> : null}
          </span>
        )}
      </p>
      <p className="money-cardrow-meta">
        {[
          due.paidSoFar > 0 ? `${usd(due.paidSoFar)} paid so far` : '',
          `${usd(c.spent_since_statement, { whole: true })} spent since the statement`,
          c.used != null ? `${Math.round(c.used * 100)}% of the limit` : '',
          c.paid_in_full_streak > 1 ? `paid in full ${c.paid_in_full_streak} months running` : '',
          c.statement?.interest > 0 ? `${usd(c.statement.interest)} interest` : '',
          c.paid_from || c.paid_from_name ? `paid from ${c.paid_from ? c.paid_from.institution_name || c.paid_from.name : c.paid_from_name}` : '',
        ].filter(Boolean).join(' · ')}
      </p>
    </li>
  );
}

/* The cards in their usual order: the phone's column, top to bottom (decided
   Nov 1, Needs you and Coming up moved up Nov 6). On a wide screen `zone`
   puts each in the left column or the right rail, still in your order. Each
   can be moved or hidden on this device (arrange.js). A card with nothing to
   show (no cards linked, no investments) draws nothing wherever it sits. */
const CARDS = [
  { id: 'safe', name: 'Safe to spend', zone: 'main' },
  { id: 'left', name: 'Left to spend this month', zone: 'main' },
  { id: 'review', name: 'Needs you', zone: 'main' },
  { id: 'coming', name: 'Coming up', zone: 'rail' },
  { id: 'month', name: 'This month so far', zone: 'main' },
  { id: 'forecast', name: 'Checking, next 90 days', zone: 'main' },
  { id: 'lastmonth', name: 'Last month in review', zone: 'main' },
  { id: 'goals', name: 'Goals', zone: 'main' },
  { id: 'accounts', name: 'Net worth and accounts', zone: 'rail' },
  { id: 'cards', name: 'Cards', zone: 'rail' },
  { id: 'debts', name: 'Debts', zone: 'rail' },
  { id: 'holdings', name: 'Investments', zone: 'rail' },
  // Each person's questions are answered from their own accounts (2026-11-14: hers too, never his).
  { id: 'ask', name: 'Ask Money', zone: 'rail' },
];
const ZONE = Object.fromEntries(CARDS.map((c) => [c.id, c.zone]));

const count = (n) => Number(n || 0).toLocaleString('en-US');

/** A card's heading with its mark: what the card is about, at a glance. */
function Head({ id, icon, children, aside }) {
  return (
    <div className="money-card-head">
      <h2 className="money-h2" id={id}>{icon && <Icon name={icon} className="money-h2-icon" />}{children}</h2>
      {aside}
    </div>
  );
}

/**
 * What wants you, each as a sentence with an icon in the status's color:
 * purchases to look over, a card statement due within a week or past due,
 * checking running short before payday. "Nothing needs you" when there is
 * nothing, so an empty card still says something true. The partner's own card is
 * hers to pay, so it raises nothing here (apps/money/signals.py agrees).
 */
/* Needs you reads the bell's own list (apps/money/signals.py, through
   /api/attention): it built three of its own before, so Overview and the
   bell could disagree (roadmap N8, Nov 7). Each item has the bell's buttons
   too: Open, and its own answer (Yes, Not a mistake, I paid it …). The count
   of purchases to look over is Activity's, and stays here. */
const LEVEL_TONE = { now: 'critical', today: 'warning', fyi: 'accent' };
const LEVEL_ICON = { now: 'bell', today: 'clock', fyi: 'spark' };

function NeedsYou({ data }) {
  const { items, loaded } = useAttention();
  // The store reads on its own a moment after the app opens; Overview asks
  // now, so its card is current when it draws.
  useEffect(() => { refreshAttention(); }, []);
  const mine = items.filter((i) => i.section === 'money');
  const quiet = loaded && mine.length === 0 && !(data.new > 0);
  return (
    <section className="money-card" aria-labelledby="money-needs">
      <Head id="money-needs" icon="bell">Needs you</Head>
      <UndoNotice />
      {quiet ? (
        <p className="money-needs-row is-good"><span className="money-needs-icon"><Icon name="check" /></span>Nothing needs you</p>
      ) : (
        <ul className="money-rows">
          {mine.map((item) => (
            <li key={item.id}>
              {/* The icon beside the title rather than a column of its own, the title the
                  way in, and only the answers under it, at full width (Nov 24). */}
              <div className={`money-needs-row is-item is-${LEVEL_TONE[item.level] || 'accent'}`}>
                <span className="money-needs-head">
                  <span className="money-needs-icon"><Icon name={LEVEL_ICON[item.level] || 'bell'} /></span>
                  <NeedsTitle item={item} className="money-needs-title">{item.title}</NeedsTitle>
                </span>
                {item.detail && <span className="money-row-sub">{item.detail}</span>}
                <NeedsActions item={item} answersOnly />
              </div>
            </li>
          ))}
          {data.new > 0 && (
            <li>
              {/* With no filters, so Activity shows To look over, which is every
                  new purchase: a bare #activity kept the address's own filters
                  (an October Spending view, 161 purchases of the 1,863). */}
              <Link className="money-needs-row is-accent" to={{ search: toSearch(EMPTY), hash: '#activity' }}>
                <span className="money-needs-icon"><Icon name="search" /></span>
                <span className="money-grow">{count(data.new)} new {data.new === 1 ? 'purchase' : 'purchases'} to look over</span>
                <Icon name="forward" />
              </Link>
            </li>
          )}
        </ul>
      )}
    </section>
  );
}

/** This month: the total and how it stands against usual, the pace line,
    and the biggest categories as bars on one scale with usual ticked. */
function MonthCard({ data }) {
  const location = useLocation();
  const navigate = useNavigate();
  const moneyHidden = useMoneyHidden();
  const { month, pace } = data;
  const monthKey = String(data.today).slice(0, 7);
  const dayParam = new URLSearchParams(location.search).get('day') || '';
  const selectedDay = /^\d{4}-\d{2}-\d{2}$/.test(dayParam) && dayParam.startsWith(`${monthKey}-`)
    ? Number(dayParam.slice(8, 10))
    : null;
  const onSelectDay = (dayNum) => {
    const nextParams = new URLSearchParams(location.search);
    if (dayNum == null) nextParams.delete('day');
    else nextParams.set('day', `${monthKey}-${String(dayNum).padStart(2, '0')}`);
    const qs = nextParams.toString();
    navigate({ search: qs ? `?${qs}` : '', hash: location.hash || '#overview' }, { replace: true });
  };
  const top = month.categories.slice(0, 5);
  const widest = Math.max(1, ...top.map((c) => Math.max(c.spent, c.usual || 0)));
  // Usual by now from the pace line's own curve when there is one, so the
  // sentence and the dashed line under it say the same number (Spending's
  // usual is scaled by the day instead: a straight line, not the curve).
  const usualNow = pace?.usual?.length && pace.spent?.length ? pace.usual[pace.spent.length - 1] : month.usual;
  const over = usualNow != null && month.total > usualNow;
  return (
    <section className="money-card" aria-labelledby="money-month">
      <Head id="money-month" icon="money" aside={<a className="money-link" href="#spending">Spending</a>}>This month so far</Head>
      <div className="money-stat">
        <p className="money-big-2">{usd(month.total, { whole: true })}</p>
        {usualNow != null && (
          <p className={`money-stat-note${over ? ' money-up' : ''}`}>
            {over
              ? `${usd(month.total - usualNow, { whole: true })} over a usual month by now`
              : `${usd(usualNow - month.total, { whole: true })} under a usual month by now`}
          </p>
        )}
      </div>
      <PaceChart
        pace={pace}
        monthLabel={monthShort(monthKey)}
        month={monthKey}
        selectedDay={selectedDay}
        onSelectDay={onSelectDay}
        moneyHidden={moneyHidden}
      />
      {top.length > 0 && (
        <ul className="money-cats money-cats-tight" aria-label="Biggest categories this month">
          {top.map((c) => (
            <li key={c.id || 'unsorted'}>
              {/* Each opens its month's purchases (roadmap N11). */}
              <Link className="money-cat-top money-cat-open" aria-label={`${c.name}: ${usd(c.spent, { whole: true })}, see its purchases`}
                to={{ search: spendingLink(c.id, String(data.today).slice(0, 7)), hash: '#activity' }}>
                <span className="money-row-name">{c.name}</span>
                <span className="money-row-amount">{usd(c.spent, { whole: true })}</span>
              </Link>
              <div className="money-cat-bar" aria-hidden="true">
                <span className={`money-cat-fill${c.usual != null && c.spent > c.usual * 1.15 ? ' is-over' : ''}`}
                  style={{ width: `${share(c.spent, widest) * 100}%` }} />
                {c.usual != null && <span className="money-cat-usual" style={{ left: `${share(c.usual, widest) * 100}%` }} />}
              </div>
              {c.usual != null && (
                <p className={`money-row-sub${c.spent > c.usual * 1.15 ? ' money-up' : ''}`}>
                  {c.spent > c.usual ? `${usd(c.spent - c.usual, { whole: true })} above usual` : `${usd(c.usual - c.spent, { whole: true })} below usual`}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
      {top.length > 0 && <p className="money-dim money-small">The tick on each bar is a usual month by now.</p>}
    </section>
  );
}

// What net worth adds up, as the server's (apps/money/views.py NET_ROLES): not "Other".
const NET_ROLES = ['checking', 'savings', 'card', 'loan', 'investment'];

const ROLE_GROUPS = [
  ['Cash', (a) => a.role === 'checking' || a.role === 'savings'],
  ['Cards and loans', (a) => a.role === 'card' || a.role === 'loan'],
  ['Investments', (a) => a.role === 'investment'],
  ['Other', (a) => !NET_ROLES.includes(a.role)],
];

/**
 * Net worth with its last 90 days as a line, then the accounts by kind. Once
 * any account is the partner's or joint, one quiet line splits the total by whose
 * it is ("Yours $41,200 · Joint $3,100 · the partner’s $8,000"), and each such row
 * says so; the owner's own rows stay unlabeled.
 */
function Accounts({ data }) {
  const [opened, setOpened] = useState(null);
  const [worthOpen, setWorthOpen] = useState(false);
  const nw = data.net_worth || {};
  const since = parseDay(data.today);
  since.setDate(since.getDate() - 90);
  const from = isoDay(since);
  const points = (nw.history || []).filter((h) => h.day >= from);
  const recent = points.map((h) => h.total);
  // Days from the first point to the last, not the number of points: a
  // balance is kept only on the days a sync ran, so days can be missing.
  const span = points.length > 1 ? daysBetween(points[0].day, points.at(-1).day) : 0;
  // An account linked since then is not a rise: what it brought is left out, and said.
  const later = points.slice(1);
  const change = span > 0 ? recent.at(-1) - recent[0] - later.reduce((sum, p) => sum + (p.new?.total || 0), 0) : null;
  const added = later.reduce((sum, p) => sum + (p.added || 0), 0);
  const shown = (data.accounts || []).filter((a) => !a.hidden);
  const old = shown.filter((a) => a.as_of && !a.counted_once && NET_ROLES.includes(a.role));
  const byOwner = nw.by_owner || {};
  // Yours, joint, then the other person's: from the side of whoever is looking (lib.js).
  const split = shown.some((a) => a.owner && a.owner !== viewerOwner())
    ? [[viewerOwner(), 'Yours'], ['both', 'Joint'], [otherOwner(), labelOf(otherOwner())]]
      .filter(([id]) => shown.some((a) => (a.owner || 'me') === id))
      .map(([id, word]) => `${word} ${usd(byOwner[id] || 0, { whole: true })}`)
    : [];
  return (
    <section className="money-panel" aria-labelledby="money-accounts">
      <Head id="money-accounts" icon="wallet">Net worth</Head>
      {/* The number and its line open net worth over time (roadmap N16). */}
      <button type="button" className="money-stat money-stat-spark money-row-open" onClick={() => setWorthOpen(true)}>
        <div>
          <span className="visually-hidden">Net worth</span>
          <p className="money-big-2">{usd(nw.total || 0, { whole: true })}</p>
          {change != null && Math.abs(change) >= 1 && (
            <p className="money-stat-note">{change >= 0 ? 'Up' : 'Down'} {usd(Math.abs(change), { whole: true })} in {span} {span === 1 ? 'day' : 'days'}{added ? `, not counting ${added} ${added === 1 ? 'account' : 'accounts'} added` : ''}</p>
          )}
          {split.length > 1 && <p className="money-stat-note">{split.join(' · ')}</p>}
          {old.length > 0 && (
            <p className="money-stat-note">Counts {old.length} older {old.length === 1 ? 'balance' : 'balances'}, dated below</p>
          )}
        </div>
        <Sparkline values={recent} label={`Net worth over the last ${span} ${span === 1 ? 'day' : 'days'}`} />
        <span className="visually-hidden">, see it over time</span>
      </button>
      <NetWorthSheet open={worthOpen} onClose={() => setWorthOpen(false)} />
      {ROLE_GROUPS.map(([label, test]) => {
        const group = shown.filter(test);
        if (!group.length) return null;
        return (
          <div key={label} className="money-group">
            <h3 className="money-group-head">{label}</h3>
            <ul className="money-rows">
              {group.map((a) => (
                <li key={a.id}>
                  {/* Each opens its sheet: the balance over time, its age, its purchases (roadmap N13). */}
                  <button type="button" className="money-row money-row-tight money-row-open" onClick={() => setOpened(a)}>
                    <span className="money-row-main">
                      <span className="money-row-name">{a.name}</span>
                      <span className="money-row-sub">
                        {a.institution_name}{a.mask ? ` ••${a.mask}` : ''}{a.role === 'card' ? ' · owed' : ''}
                        {ownerLabel(a.owner) ? ` · ${ownerLabel(a.owner)}` : ''}
                        {a.as_of ? ` · as of ${asOfDay(a.as_of)}` : ''}
                      </span>
                    </span>
                    <span className="money-row-amount">{usd(a.current, { whole: true })}</span>
                    <span className="visually-hidden">, open the account</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
      <AccountSheet account={opened} pays={(data.cards || []).filter((c) => c.paid_from?.id === opened?.id)}
        onClose={() => setOpened(null)} />
    </section>
  );
}

export default function Overview({ status, onReconnected }) {
  const layout = useArrangement('money:overview', CARDS);
  const wide = useMediaQuery(atLeast('large'));
  const [data, setData] = useState(null);
  // A wait shows after 200ms and stays 400ms once shown (Pending.jsx).
  const waiting = usePending(!data);
  const [error, setError] = useState('');
  const [explain, setExplain] = useState(false);
  // The card open, by id, so its sheet reads the fresh card after a change.
  const [cardOpen, setCardOpen] = useState(null);
  const [note, setNote] = useState('');
  // The Investments sheet: null, every holding, or one ({ id, back }).
  const [investing, setInvesting] = useState(null);

  const load = useCallback(async () => {
    try {
      const [overview, cards, holdings, summary] = await Promise.all([
        money.get('/overview'),
        money.get('/cards').catch(() => ({ items: [] })),
        money.get('/holdings').catch(() => null),
        // Investments, version 2 (X12): the day's change here, the rest in
        // the sheet. Kept data only; a failure leaves the card as it was.
        money.get('/holdings/summary').catch(() => null),
      ]);
      setData({ ...overview, cards: cards.items || [], holdings, holdingsSummary: summary });
      setError('');
    } catch (err) {
      setError(err.message || 'Could not read Money.');
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const reconnect = async (login) => {
    try {
      await openLink({ loginId: login.id, onDone: async () => {
        await money.post(`/logins/${login.id}/reconnected`, {});
        onReconnected?.();
      } });
    } catch (err) {
      setNote(err.message || 'Could not open the bank’s sign-in.');
    }
  };

  if (error) {
    return (
      <div className="money-stack">
        <p className="money-error" role="alert">{error}</p>
        <button type="button" className="btn money-explain" onClick={load}>Try again</button>
      </div>
    );
  }
  if (!data || waiting) return waiting ? <Pending label="Reading Money" /> : null;

  const { safe } = data;
  const days = Math.max(1, daysBetween(data.today, safe.payday.date));
  const oldChecking = (safe.checking || []).filter((a) => a.as_of).map((a) => ({ name: a.name, since: a.as_of }));
  const broken = (status.logins || []).filter((l) => l.status === 'reconnect' || l.status === 'error');

  const cards = {
    safe: safe.connected === false ? (
      <section className="money-card" aria-labelledby="money-safe">
        <h2 className="money-h2" id="money-safe">Safe to spend</h2>
        <p className="money-dim">It starts from what is in checking. Connect a checking account in Settings to see it.</p>
      </section>
    ) : (
      <>
        <section className="money-card money-hero" aria-labelledby="money-safe">
          <p className="money-label" id="money-safe">Safe to spend until payday, {shortDate(safe.payday.date)}</p>
          <p className="money-big">{safe.safe < 0 ? '−' : ''}{usd(safe.safe, { whole: true })}</p>
          <p className="money-dim">
            About {usd(safe.per_day, { whole: true })} a day for {days} {days === 1 ? 'day' : 'days'} · checking {usd(safe.checking_total, { whole: true })}
          </p>
          {oldChecking.length > 0 && (
            <p className="money-warn">
              <Icon name="clock" /> Starts from an old balance: {asOfList(oldChecking)}
            </p>
          )}
          {safe.short > 0 && (
            <p className="money-warn" role="status">
              <Icon name="clock" /> {usd(safe.short, { whole: true })} short on {shortDate(safe.low.date)}
            </p>
          )}
          <SafeBar safe={safe} />
          <Legend safe={safe} />
          <button type="button" className="btn money-explain" onClick={() => setExplain(true)}>How it's worked out</button>
        </section>
        <WorkedOut safe={safe} open={explain} onClose={() => setExplain(false)} />
      </>
    ),
    review: (
      <>
        <NeedsYou data={data} />
        {/* While the forms arrive and are filed, the year they are for. */}
        {filingYear(data.today) && <TaxLink year={filingYear(data.today)} />}
      </>
    ),
    left: <LeftToSpend />,
    coming: (
      <section className="money-panel" aria-labelledby="money-coming">
        <Head id="money-coming" icon="repeat" aside={<a className="money-link" href="#recurring">Recurring</a>}>Coming up</Head>
        {data.coming.length === 0 && <p className="money-dim">Nothing leaving in the next ten days.</p>}
        <ul className="money-rows">
          {data.coming.map((x, i) => (
            <li key={`${x.source}-${x.id ?? x.name}-${x.date}-${i}`}>
              {/* Each opens Recurring, where it can be changed (roadmap N11). */}
              <a className="money-row money-row-tight money-row-open" href="#recurring">
                <span className="money-row-main">
                  <span className="money-row-name">{x.name}</span>
                  <span className="money-row-sub">{dayHeading(x.date, data.today)}{x.on_card && x.account ? ` · on ${x.account}` : ''}{x.variable ? ' · varies' : ''}</span>
                </span>
                <span className="money-row-amount">{x.variable ? 'about ' : ''}{usd(x.amount)}</span>
                <span className="visually-hidden">, open Recurring</span>
              </a>
            </li>
          ))}
        </ul>
      </section>
    ),
    month: <MonthCard data={data} />,
    lastmonth: <MonthReviewCard today={data.today} />,
    goals: <Goals />,
    ask: <AskMoney />,
    forecast: <Forecast />,
    cards: (
      <>
        {data.cards.length > 0 && (
          <section className="money-panel" aria-labelledby="money-cards">
            <Head id="money-cards" icon="card">Cards</Head>
            <ul className="money-rows">
              {data.cards.map((c) => <CardRow key={c.id} card={c} today={data.today} onOpen={(card) => setCardOpen(card.id)} />)}
            </ul>
            <p className="money-dim money-small">Statements come from the bank once a day.</p>
            <CardSheet card={data.cards.find((c) => c.id === cardOpen) || null} accounts={data.accounts} onSaved={load}
              onClose={() => setCardOpen(null)} />
          </section>
        )}
      </>
    ),
    // Every card and loan, and the payoff planner (roadmap X11). Reads its
    // own list, so a failure leaves the rest of Overview as it was.
    debts: <Debts />,
    holdings: (
      <>
        {data.holdings?.items?.length > 0 && (
          <section className="money-panel" aria-labelledby="money-holdings">
            <Head id="money-holdings" icon="trend" aside={<span className="money-dim money-small">As of {shortDate(data.holdings.day)}</span>}>Investments</Head>
            <p className="money-big-2">{usd(data.holdings.value, { whole: true })}</p>
            <TotalGain holdings={data.holdings} />
            <DayChange change={data.holdingsSummary?.day_change} />
            {/* The glance: the five largest. Every one is behind See all, and
                each opens its cost, gain and activity (Nov 6). */}
            <ul className="money-rows">
              {data.holdings.items.slice(0, 5).map((h) => (
                <HoldingRow key={`${h.account_id}-${h.security_id}`} h={h}
                  onOpen={(id) => setInvesting({ id, back: false })} />
              ))}
            </ul>
            {/* Always: allocation, gains and the tax year are only in the sheet, however few the holdings. */}
            <button type="button" className="money-link money-hold-more" onClick={() => setInvesting({ all: true })}>
              {data.holdings.items.length > 5 ? `See all ${data.holdings.items.length}` : isPartner() ? 'Gains and allocation' : 'Gains, allocation and tax year'}<Icon name="forward" />
            </button>
            <p className="money-dim money-small">Read-only: nothing here can buy or sell.</p>
          </section>
        )}
        {data.holdings?.items?.length > 0 && (
          <InvestmentsSheet holdings={data.holdings} summary={data.holdingsSummary} view={investing} onView={setInvesting}
            onClose={() => setInvesting(null)} />
        )}
      </>
    ),
    accounts: <Accounts data={data} />,
  };

  const draw = (list) => list.map(({ id }) => <Fragment key={id}>{cards[id]}</Fragment>);
  const main = layout.shown.filter(({ id }) => ZONE[id] !== 'rail');
  const rail = layout.shown.filter(({ id }) => ZONE[id] === 'rail');

  return (
    <div className="money-stack">
      {broken.map((l) => (
        <div className="money-banner" key={l.id} role="status">
          <Icon name="sync" />
          <span className="money-grow">{l.status_detail || `${l.institution_name} needs you to sign in again`}</span>
          {/* Coinbase takes a new key, in Settings; Plaid's sign-in refused it here. */}
          {l.status === 'reconnect' && l.source === 'coinbase' && <a className="btn" href="#settings">Open Settings</a>}
          {l.status === 'reconnect' && l.source !== 'coinbase' && (
            <button type="button" className="btn" onClick={() => reconnect(l)}>Sign in</button>
          )}
        </div>
      ))}
      {note && <p className="money-error" role="alert">{note}</p>}

      {wide ? (
        <div className="money-columns">
          <div className="money-stack money-main">{draw(main)}</div>
          <div className="money-stack money-rail">
            {draw(rail)}
            <ArrangeButton arrangement={layout} title="Arrange Overview" label="Overview's cards" />
          </div>
        </div>
      ) : (
        <>
          {draw(layout.shown)}
          <ArrangeButton arrangement={layout} title="Arrange Overview" label="Overview's cards" />
        </>
      )}
    </div>
  );
}
