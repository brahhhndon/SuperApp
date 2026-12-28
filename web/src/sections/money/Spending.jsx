import { Fragment, useCallback, useEffect, useMemo, useState } from 'react';
import { useLocation, useNavigate } from 'react-router';
import { money } from '../../shared/api.js';
import Sheet from '../../shared/Sheet.jsx';
import Fold from '../../shared/Fold.jsx';
import ArrangeButton from '../../shared/ArrangeButton.jsx';
import { useArrangement } from '../../shared/arrange.js';
import { SpendingAndWork, WorkExpenses, useIncludeWork, workParams } from './WorkExpenses.jsx';
import Board, { useWideScreen } from '../../shared/Board.jsx';
import CashFlow from './CashFlow.jsx';
import { ReviewBody, useMonthReview } from './MonthReview.jsx';
import Trips from './Trips.jsx';
import { TaxLink } from './TaxYear.jsx';
import WhoPaid from './WhoPaid.jsx';
import WhoSaved from './WhoSaved.jsx';
import WithPartner from './WithPartner.jsx';
import { CategorySheet, DayCalendar, TopShops, WhereItWent } from './SpendingCharts.jsx';
import { spendingLink } from './activityFilters.js';
import { PaidBy, useSplitByWhoPaid } from './CategoryWho.jsx';
import { isRun, isoDay, monthName, monthShort, parseDay, partnerName, periodEnds, serverToday, share, usd } from './lib.js';
import { isWhole, periodChoices, reachesNow, stepPeriod, yearOf } from './periods.js';
import Pending, { usePending } from '../../shared/Pending.jsx';
import { DayTxDrawer } from './Pace.jsx';
import Problem from './Problem.jsx';
import './chart-scrub.css';

/**
 * Spending: a month by category, each against your usual month.
 *
 * "Usual" is the average of the three full months before, scaled to the day
 * partway through a month, so October is compared with your recent normal and
 * not with a goal (apps/money/views.py). The tick on each bar is usual; a
 * target, where you set one, is the end of the bar. Private purchases count
 * here and are said to be there ("1 private"), so the totals stay true.
 *
 * The month is in the address (?month=2026-10), as filters are (CLAUDE.md
 * rule 7). A category opens its year, its shops and a way to its purchases
 * in Activity, filtered to it and the month, which add up to the same total
 * (SpendingCharts.jsx, activityFilters.spendingLink). Under the categories:
 * the month's top shops and the month day by day (Nov 6), and who paid
 * and who saved: the month by whose account each purchase went on, and by whose
 * account the money left for savings and investments (WhoPaid.jsx, WhoSaved.jsx, Nov 10).
 */

/* Spending's tiles, in the order they start in, and how wide each starts on a
   wide screen (Board: third, half, two-thirds, full). A tile with nothing to
   say (no bills, no shared month) draws nothing wherever it sits. */
const TILES = [
  { id: 'summary', name: 'The period’s total', size: 'full' },
  { id: 'cashflow', name: 'Cash flow', size: 'full' },
  { id: 'where', name: 'Where it went', size: 'full' },
  { id: 'categories', name: 'By category', size: 'half' },
  { id: 'bills', name: 'Bills', size: 'half' },
  { id: 'calendar', name: 'Day by day', size: 'half' },
  { id: 'shops', name: 'Top shops', size: 'half' },
  { id: 'whopaid', name: 'Who paid', size: 'half' },
  { id: 'whosaved', name: 'Who saved', size: 'half' },
  { id: 'partner', name: 'With your partner', size: 'half' },
  { id: 'spendandwork', name: 'Spending and work', size: 'full' },
  { id: 'work', name: 'Work expenses', size: 'half' },
];

export default function Spending() {
  const location = useLocation();
  const navigate = useNavigate();
  const thisMonth = serverToday().slice(0, 7);
  const urlParams = new URLSearchParams(location.search);
  const month = urlParams.get('month') || thisMonth;
  const run = isRun(month);
  const [pStart, pEnd] = periodEnds(month);
  const rawDay = urlParams.get('day') || '';
  const parsedDay = /^\d{4}-\d{2}-\d{2}$/.test(rawDay) ? parseDay(rawDay) : null;
  let validDay = false;
  if (parsedDay && isoDay(parsedDay) === rawDay) {
    if (!run) {
      validDay = rawDay.startsWith(`${month}-`);
    } else if (pStart && pEnd) {
      const [y, m] = pEnd.split('-').map(Number);
      const endIso = y && m ? isoDay(new Date(y, m, 0)) : `${pEnd}-31`;
      validDay = rawDay >= `${pStart}-01` && rawDay <= endIso;
    }
  }
  const selectedDay = validDay ? rawDay : null;
  const selectedCat = urlParams.get('cat') || null;
  // The last answer and the period it was for: { month, data }. Another period's is not drawn
  // under this one's heading while this one is read: ‹ from November drew November's total,
  // categories and bills under "October 2026" until October's came (review Nov 20, M4).
  const [got, setGot] = useState(null);
  const data = got?.month === month ? got.data : null;
  // A wait shows after 200ms and stays 400ms once shown (Pending.jsx).
  const waiting = usePending(!data);
  // The same for a failed read: { month, text }.
  const [failed, setFailed] = useState(null);
  const error = failed?.month === month ? failed.text : '';
  // Whether a review is open, and whose: this page's month, or one from
  // Past reviews (kept as the sheet closes, so its title doesn't change).
  const [reviewing, setReviewing] = useState(false);
  const [reviewMonth, setReviewMonth] = useState(null);
  const review = (m) => { setReviewMonth(m); setReviewing(true); };
  const [opened, setOpened] = useState(null);
  // A sheet is one month's: when the period becomes a run it is closed for good, not just hidden
  // (hidden, it opened again on Groceries when he went back to a month: second review, M2).
  const [wasRun, setWasRun] = useState(isRun(month));
  if (isRun(month) !== wasRun) {
    setWasRun(isRun(month));
    if (isRun(month)) setOpened(null);
  }
  const wide = useWideScreen();
  const [split, setSplit] = useSplitByWhoPaid();
  // Work expenses are left out of Spending's own totals unless this person switched them in (WorkExpenses.jsx).
  const [includeWork, setIncludeWork] = useIncludeWork();
  const tiles = useMemo(() => TILES.map((t) => (t.id === 'partner' ? { ...t, name: `With ${partnerName()}` } : t)), []);
  const tileOrder = useArrangement('money:spending', tiles);

  // Only the latest read lands: ‹ tapped twice let September's answer arrive after
  // August's, under August's heading (review Nov 15). `load` asks again (Try again, a change).
  const [asked, setAsked] = useState(0);
  const load = useCallback(() => setAsked((n) => n + 1), []);
  useEffect(() => {
    let live = true;
    money.get('/spending', { params: { month, ...workParams(includeWork) } }).then((answer) => {
      if (!live) return;
      setGot({ month, data: answer });
      setFailed(null);
    }).catch((err) => {
      if (live) setFailed({ month, text: err.message || 'Could not read Spending.' });
    });
    return () => { live = false; };
  }, [month, includeWork, asked]);

  // The period: a month, or a run of months (a quarter, a year; periods.js).
  // Its address is `month`, and every tile below reads it.
  const go = (m) => navigate({ search: m === thisMonth ? '' : `?month=${m}`, hash: '#spending' }, { replace: true });
  const setCrossFilters = (next) => {
    const nextParams = new URLSearchParams(location.search);
    const nextDay = next.day !== undefined ? next.day : selectedDay;
    const nextCat = next.cat !== undefined ? next.cat : selectedCat;
    if (nextDay) nextParams.set('day', nextDay);
    else nextParams.delete('day');
    if (nextCat) nextParams.set('cat', nextCat);
    else nextParams.delete('cat');
    const qs = nextParams.toString();
    navigate({ search: qs ? `?${qs}` : '', hash: location.hash || '#spending' }, { replace: true });
  };
  const onSelectDay = (dayIso) => setCrossFilters({ day: dayIso === selectedDay ? null : dayIso });
  const onSelectCategory = (catId) => setCrossFilters({ cat: catId === selectedCat ? null : catId });
  const clearFilters = () => setCrossFilters({ day: null, cat: null });
  const choices = periodChoices(thisMonth);
  const offered = choices.some((g) => g.items.some((i) => i.value === month));
  const steps = isWhole(month);
  // A run has no single sheet to open: a category goes to its purchases in the period.
  const open = (category) => (run
    ? navigate({ search: spendingLink(category.id, month), hash: '#activity' })
    : setOpened(category));

  const bar = (
    <div className="money-month">
      <button type="button" className="btn money-step" aria-label={run ? 'The period before' : 'The month before'}
        disabled={!steps} onClick={() => go(stepPeriod(month, -1))}>‹</button>
      <h2 className="money-h2 money-grow">
        <label className="money-period">
          <span className="money-sr">Period</span>
          <select className="money-select money-period-select" value={month} onChange={(e) => go(e.target.value)}>
            {!offered && <option value={month}>{monthName(month)}</option>}
            {choices.map((g) => (
              <optgroup key={g.group} label={g.group}>
                {g.items.map((i) => <option key={i.value} value={i.value}>{i.label}</option>)}
              </optgroup>
            ))}
          </select>
        </label>
      </h2>
      <button type="button" className="btn money-step" aria-label={run ? 'The period after' : 'The month after'}
        disabled={!steps || reachesNow(month, thisMonth)} onClick={() => go(stepPeriod(month, 1))}>›</button>
    </div>
  );
  // Stepping to another period keeps the period bar, so ‹ can be tapped again while it is read;
  // only the first read of the page has nothing else to show.
  const alone = (node) => (got ? <div className="money-stack">{bar}{node}</div> : node);
  if (error) return alone(<Problem error={error} onRetry={load} />);
  if (!data || waiting) return alone(waiting ? <Pending label="Adding up the month" /> : null);

  const widest = Math.max(1, ...data.categories.map((c) => Math.max(c.spent, c.usual || 0, c.target || 0)));
  const tallest = Math.max(1, ...data.history.map((h) => h.spent));
  const selectedCatName = selectedCat
    ? (selectedCat === 'none'
      ? 'Not sorted'
      : data.categories.find((c) => c.id === selectedCat)?.name
        || data.bills?.types?.find((t) => t.id === selectedCat)?.name
        || selectedCat)
    : '';
  const crossDrawer = (selectedDay || selectedCat) ? (
    <DayTxDrawer
      dayIso={selectedDay}
      month={month}
      categoryId={selectedCat}
      categoryName={selectedCatName}
      includeWork={includeWork}
      onClear={clearFilters}
    />
  ) : null;
  const shownTileIds = new Set(tileOrder.shown.map((t) => t.id));
  const drawerInCalendar = Boolean(crossDrawer && selectedDay && !run && shownTileIds.has('calendar'));
  const drawerInWhere = Boolean(crossDrawer && selectedCat && !selectedDay && shownTileIds.has('where'));
  const drawerFallback = crossDrawer && !drawerInCalendar && !drawerInWhere ? crossDrawer : null;

  const nodes = {
    summary: (
      <section className="money-card">
        <p className="money-big-2">{usd(data.total, { whole: true })}</p>
        {data.usual != null && (
          <p className="money-dim">
            {data.current ? 'By now, a usual month is ' : 'A usual month is '}{usd(data.usual, { whole: true })}
          </p>
        )}
        <ol className="money-history" aria-label="The last twelve months">
          {data.history.map((h) => (
            <li key={h.month} className={h.month >= periodEnds(month)[0] && h.month <= periodEnds(month)[1] ? 'is-this' : ''}>
              <span className={`money-history-bar${h.spent ? '' : ' is-empty'}`} style={{ height: `${Math.max(4, share(h.spent, tallest) * 100)}%` }} />
              <span className="money-history-label">{monthShort(h.month)}</span>
              <span className="money-sr">{monthName(h.month)}: {usd(h.spent, { whole: true })}</span>
            </li>
          ))}
        </ol>
        {yearOf(month, thisMonth) && <TaxLink key={month} year={yearOf(month, thisMonth)} />}
      </section>
    ),
    cashflow: run ? null : <CashFlow month={month} />,
    where: (
      <>
        <WhereItWent month={month} include={includeWork} selectedCategory={selectedCat} onSelectCategory={onSelectCategory} suppressDrawer />
        {drawerInWhere && crossDrawer}
      </>
    ),
    categories: (
      <section className="money-card" aria-labelledby="money-cats">
        {/* The switch sits in the title's own row, always in view (the owner, 2026-11-11: off until it is
            switched on, and easy to flip): one tap puts who paid under every category, one tap takes it away. */}
        <div className="money-card-head money-cats-head">
          <h2 className="money-h2" id="money-cats">By category</h2>
          {data.categories.length > 0 && (
            <label className="money-toggle">
              <input type="checkbox" role="switch" checked={split} onChange={(e) => setSplit(e.target.checked)} />
              <span className="money-toggle-track" aria-hidden="true"><span className="money-toggle-thumb" /></span>
              <span className="money-toggle-label">Split by who paid</span>
            </label>
          )}
        </div>
        {data.categories.length === 0 && <p className="money-dim">{run ? 'Nothing spent in this period yet.' : 'Nothing spent this month yet.'}</p>}
        <ul className="money-cats">
          {data.categories.map((c) => (
            <li key={c.id || 'unsorted'}>
              <button type="button" className="money-cat-top money-cat-open" aria-label={`${c.name}: ${usd(c.spent, { whole: true })}, ${run ? 'see its purchases' : 'see its year'}`}
                onClick={() => open({ id: c.id, name: c.name })}>
                <span className="money-row-name">{c.name}</span>
                <span className="money-row-amount">{usd(c.spent, { whole: true })}</span>
              </button>
              <div className="money-cat-bar" aria-hidden="true">
                <span className={`money-cat-fill${c.usual != null && c.spent > c.usual * 1.15 ? ' is-over' : ''}`}
                  style={{ width: `${share(c.spent, widest) * 100}%` }} />
                {c.usual != null && <span className="money-cat-usual" style={{ left: `${share(c.usual, widest) * 100}%` }} />}
              </div>
              {split && <PaidBy owners={c.owners} label={c.name} />}
              <p className="money-row-sub">
                {c.usual != null
                  ? (c.spent > c.usual ? `${usd(c.spent - c.usual, { whole: true })} above usual` : `${usd(c.usual - c.spent, { whole: true })} below usual`)
                  : run ? 'Usual is for one month' : 'No usual yet'}
                {c.target != null && (c.available ?? c.target) >= 0 ? ` · ${usd(c.spent, { whole: true })} of ${usd(c.available ?? c.target, { whole: true })}` : ''}
                {c.target != null && c.available < 0 ? ` · ${usd(c.available, { whole: true })} over before this month began` : ''}
                {c.carried && c.available >= 0 ? ` (${c.carried > 0 ? `${usd(c.carried, { whole: true })} rolled over` : `${usd(c.carried, { whole: true })} over from before`})` : ''}
                {c.private ? ` · ${c.private} private` : ''}
              </p>
            </li>
          ))}
        </ul>
        {/* For the partner: what the categories above leave out, as one line with no category (the server
            keeps a private purchase out of every category's number and list, and sends no "left out" count). */}
        {data.private_purchases && (
          <p className="money-row-sub" role="status">
            Private purchases: <strong>{usd(data.private_purchases.spent, { whole: true })}</strong>
            {' '}({data.private_purchases.count} {data.private_purchases.count === 1 ? 'purchase' : 'purchases'}, in the total)
          </p>
        )}
        {data.categories.length > 0 && !run && (
          <p className="money-dim money-small">
            The tick is a usual month by this day. Amber is more than 15% over it. Tap a category for its year.
          </p>
        )}
        {data.categories.length > 0 && run && (
          <p className="money-dim money-small">Tap a category for its purchases in this period.</p>
        )}
      </section>
    ),
    bills: <BillsCard bills={data.bills} current={data.current} onOpen={open} split={split} />,
    calendar: run ? null : (
      <>
        <DayCalendar month={month} include={includeWork} selectedDay={selectedDay} onSelectDay={onSelectDay} suppressDrawer />
        {drawerInCalendar && crossDrawer}
      </>
    ),
    shops: <TopShops month={month} include={includeWork} />,
    whopaid: <WhoPaid month={month} />,
    whosaved: <WhoSaved month={month} />,
    partner: run ? null : <WithPartner month={month} />,
    spendandwork: <SpendingAndWork />,
    work: <WorkExpenses include={includeWork} setInclude={setIncludeWork} onChanged={load} />,
  };
  const panels = tiles.map((t) => ({ id: t.id, title: t.name, size: t.size, node: nodes[t.id] }));

  return (
    <div className="money-stack">
      {bar}
      {drawerFallback}


      {!data.current && !run && (
        <button type="button" className="btn money-review-open" onClick={() => review(month)}>
          {monthName(month)} in review
        </button>
      )}
      <MonthReviewSheet month={reviewMonth || month} open={reviewing} onClose={() => setReviewing(false)} />

      {run && (
        <p className="money-dim money-small">
          Cash flow, the day calendar and {partnerName()}’s month are for one month. Pick a month to see them.
        </p>
      )}

      {/* The tiles, arranged by the reader (2026-11-11: "resize and re-arrange the
          tiles, especially on desktop"). A wide screen hands them to a Board:
          dragged into place, a third to the full width, hidden, packed so no
          column stands empty. A phone keeps its one column in its own order,
          moved or hidden from Arrange. Either is kept on this device. */}
      {wide ? (
        <Board id="money:spending" label="Spending tiles" panels={panels} pack />
      ) : (
        <>
          {tileOrder.shown.map((t) => <Fragment key={t.id}>{nodes[t.id]}</Fragment>)}
          <ArrangeButton arrangement={tileOrder} title="Arrange Spending" label="Spending's tiles" />
        </>
      )}
      {/* The sheet is one month's: a run of months has none (a category goes to Activity), so one left open closes. */}
      <CategorySheet category={run ? null : opened} month={month} include={includeWork} onClose={() => setOpened(null)} onChanged={load} />

      <Trips />
      <PastReviews onOpen={review} />
    </div>
  );
}

/**
 * Past reviews (roadmap X17; Copilot made its reviews browsable in Oct
 * 2026): every month that's over, newest first, with what was spent; one
 * opens that month's review. Folded at first; it is for looking back.
 */
function PastReviews({ onOpen }) {
  const [months, setMonths] = useState(null);
  useEffect(() => {
    let live = true;
    money.get('/month-review/months').then((r) => { if (live) setMonths(r?.items || []); }).catch(() => {});
    return () => { live = false; };
  }, []);
  if (!months?.length) return null;
  const oldest = months.at(-1).month;
  return (
    <Fold id="money:spending-past-reviews" title="Past reviews" count={months.length} defaultOpen={false}
      summary={`Every month since ${monthName(oldest)}`}
      className="money-card" titleClassName="money-h2" headingId="money-past-reviews" region>
      <ul className="money-rows">
        {months.map((m) => (
          <li key={m.month}>
            <button type="button" className="money-row money-row-open" onClick={() => onOpen(m.month)}>
              <span className="money-row-main">
                <span className="money-row-name">{monthName(m.month)}</span>
                <span className="money-row-sub">{m.purchases === 1 ? '1 purchase' : `${m.purchases.toLocaleString('en-US')} purchases`}</span>
              </span>
              <span className="money-row-amount">{usd(m.spent, { whole: true })}</span>
            </button>
          </li>
        ))}
      </ul>
    </Fold>
  );
}

/**
 * This month's bills by type (rent, internet, phone …), each against a usual
 * month on one scale, as By category draws its rows (2026-11-06:
 * "better classify some of the bills"). Bills stay out of Spending's total,
 * as they always have; a type opens its year, "No type" opens Bills' sheet
 * with its purchases narrowed to the ones of no type (to give each one),
 * and the button below opens Bills' own year with the month split by type.
 */
function BillsCard({ bills, current, onOpen, split }) {
  if (!bills || (!bills.spent && bills.usual == null)) return null;
  const types = bills.types || [];
  const widest = Math.max(1, ...types.map((t) => Math.max(t.spent, t.usual || 0)));
  return (
    <section className="money-card" aria-labelledby="money-bills">
      <div className="money-card-head">
        <h2 className="money-h2" id="money-bills">{bills.name}</h2>
        <span className="money-row-amount">{usd(bills.spent, { whole: true })}</span>
      </div>
      {split && <PaidBy owners={bills.owners} label={bills.name} />}
      {bills.usual != null && <p className="money-dim">A usual month is {usd(bills.usual, { whole: true })}</p>}
      {types.length > 0 && (
        <ul className="money-cats" aria-label={`${bills.name} by type`}>
          {types.map((t) => {
            const top = (
              <>
                <span className={`money-row-name${t.untyped ? ' money-dim' : ''}`}>{t.name}</span>
                <span className="money-row-amount">{usd(t.spent, { whole: true })}</span>
              </>
            );
            return (
              <li key={t.untyped ? 'untyped' : t.id}>
                {/* Bills of no type are Bills' own: they open Bills' sheet
                    with its purchases narrowed to them, to give them a type. */}
                {t.untyped ? (
                  <button type="button" className="money-cat-top money-cat-open"
                    aria-label={`${t.name}: ${usd(t.spent, { whole: true })}, see its purchases`}
                    onClick={() => onOpen({ id: bills.id, name: bills.name, type: 'own' })}>{top}</button>
                ) : (
                  <button type="button" className="money-cat-top money-cat-open"
                    aria-label={`${t.name}: ${usd(t.spent, { whole: true })}, see its year`}
                    onClick={() => onOpen({ id: t.id, name: t.name })}>{top}</button>
                )}
                <div className="money-cat-bar" aria-hidden="true">
                  <span className="money-cat-fill is-bill" style={{ width: `${share(t.spent, widest) * 100}%` }} />
                  {t.usual != null && <span className="money-cat-usual" style={{ left: `${share(t.usual, widest) * 100}%` }} />}
                </div>
                {split && <PaidBy owners={t.owners} label={t.name} />}
                <p className="money-row-sub">
                  {t.usual != null
                    ? (Math.abs(t.spent - t.usual) < 1 ? 'About usual'
                      : t.spent > t.usual ? `${usd(t.spent - t.usual, { whole: true })} above usual` : `${usd(t.usual - t.spent, { whole: true })} below usual`)
                    : 'No usual yet'}
                </p>
              </li>
            );
          })}
        </ul>
      )}
      <p className="money-dim money-small">
        Not counted in Spending above. The tick is a usual month{current ? '; a bill not due yet shows below it' : ''}.
      </p>
      <button type="button" className="btn money-explain" onClick={() => onOpen({ id: bills.id, name: bills.name })}>
        {bills.name}, month by month
      </button>
    </section>
  );
}

function MonthReviewSheet({ month, open, onClose }) {
  const { review, error } = useMonthReview(month, { skip: !open });
  return (
    <Sheet open={open} onClose={onClose} title={`${monthName(month)} in review`} titleId="money-review-sheet"
      scope="section-money">
      {error && <Problem error={error} />}
      {!review && !error && <Pending label="Reading the month" />}
      {review && <ReviewBody review={review} />}
    </Sheet>
  );
}
