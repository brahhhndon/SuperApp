import { useEffect, useId, useRef, useState } from 'react';
import { Link, useInRouterContext } from 'react-router';
import { money } from '../../shared/api.js';
import Pending from '../../shared/Pending.jsx';
import { useMoneyHidden } from '../../shared/moneyPrivacy.js';
import { EMPTY, dayLink, spendingLink, toSearch } from './activityFilters.js';
import { isRun, isoDay, monthName, periodEnds, shortDate, txAmount, txMeta, txName, usd } from './lib.js';
import { workParams } from './WorkExpenses.jsx';
import './chart-scrub.css';

/**
 * Two small charts for Overview (2026-11-06: "very limited ways to
 * visualize any of the data").
 *
 * `PaceChart`: this month's spending added up day by day, a solid line that
 * stops at today, over a usual month added up the same way, dashed and
 * running to the month's end (apps/money/views.py `pace`). Copilot's home
 * screen leads with this chart and Monarch's users ask for Mint's version of
 * it; Apple Weather draws "usual" dashed the same way. One scale, one axis,
 * the line in the section's accent and usual in dim ink, so it reads in both
 * themes and without color: solid is this month, dashed is usual. A finger or
 * pointer on it reads any day; clicking/tapping locks a day and shows its
 * purchases inline.
 *
 * `Sparkline`: net worth day by day, a line and its last point, no axis. It
 * is a shape to glance at; the figure beside it is the number.
 */

const W = 320;
const H = 104;
const PAD = 8;
const DRAWER_LIMIT = 15;

function normalizeDay(val) {
  if (val == null || val === '') return null;
  if (typeof val === 'number') return Number.isFinite(val) ? val : null;
  if (/^\d{4}-\d{2}-\d{2}$/.test(String(val))) return Number(String(val).slice(8, 10));
  const n = Number(val);
  return Number.isFinite(n) ? n : null;
}

export function DayTxDrawer({
  dayIso = null,
  month = '',
  categoryId = null,
  categoryName = '',
  includeWork = false,
  onClear,
  showClear = true,
  activitySearch,
  title,
}) {
  const inRouter = useInRouterContext();
  const [answer, setAnswer] = useState({ key: null, items: null, count: 0, spent: 0, error: '' });

  const queryKey = dayIso
    ? `day|${dayIso}|${categoryId || ''}|${includeWork ? 1 : 0}`
    : categoryId
      ? `cat|${categoryId}|${month || ''}|${includeWork ? 1 : 0}`
      : null;

  useEffect(() => {
    if (!queryKey) return undefined;
    let live = true;
    const workFilter = includeWork ? {} : { work: 'hide' };
    const req = dayIso
      ? money.get('/activity', {
          params: {
            start: dayIso,
            end: dayIso,
            kind: 'spend,refund',
            limit: DRAWER_LIMIT,
            ...(categoryId ? { category: categoryId } : {}),
            ...workFilter,
          },
        })
      : month && !isRun(month)
        ? money.get('/spending/category/purchases', {
            params: { category: categoryId, month, limit: DRAWER_LIMIT, ...workParams(includeWork) },
          })
        : (() => {
            const [pStart, pEnd] = periodEnds(month);
            const [y, m] = (pEnd || pStart).split('-').map(Number);
            const start = `${pStart}-01`;
            const end = y && m ? isoDay(new Date(y, m, 0)) : start;
            return money.get('/activity', {
              params: {
                category: categoryId,
                kind: 'spend,refund',
                start,
                end,
                limit: DRAWER_LIMIT,
                ...workFilter,
              },
            });
          })();

    req.then(
      (res) => {
        if (!live) return;
        const list = Array.isArray(res?.items) ? res.items : [];
        const rawCount = typeof res?.count === 'number' ? res.count : res?.summary?.count;
        const rawSpent = typeof res?.spent === 'number' ? res.spent : res?.summary?.spent;
        const count = typeof rawCount === 'number' ? rawCount : list.length;
        const spent = typeof rawSpent === 'number'
          ? rawSpent
          : list.reduce((sum, tx) => sum + (Number(tx.amount) || 0), 0);
        setAnswer({ key: queryKey, items: list, count, spent, error: '' });
      },
      (err) => {
        if (!live) return;
        setAnswer({ key: queryKey, items: [], count: 0, spent: 0, error: err?.message || 'Could not read purchases.' });
      },
    );
    return () => { live = false; };
  }, [queryKey, dayIso, categoryId, month, includeWork]);

  if (!queryKey) return null;

  const current = answer.key === queryKey ? answer : null;
  const items = current?.items ? current.items.slice(0, DRAWER_LIMIT) : null;
  const totalCount = current ? Math.max(current.count, items?.length || 0) : 0;
  const remaining = items ? Math.max(0, totalCount - items.length) : 0;
  const totalSpent = current?.spent ?? 0;
  const heading = title || (
    dayIso && categoryName
      ? `${shortDate(dayIso)} · ${categoryName}`
      : dayIso
        ? shortDate(dayIso)
        : categoryName || (month ? monthName(month) : 'Purchases')
  );
  const targetSearch = activitySearch ?? (
    dayIso && categoryId
      ? toSearch({ ...EMPTY, show: 'spending', from: dayIso, to: dayIso, category: categoryId })
      : dayIso
        ? dayLink(dayIso)
        : categoryId && month
          ? spendingLink(categoryId === 'none' ? null : categoryId, month)
          : ''
  );

  const pickIds = [...new Set((items || []).map((t) => t.id).filter(Boolean))];
  const selectSearch = (() => {
    if (!targetSearch || !pickIds.length) return '';
    const sp = new URLSearchParams(targetSearch.startsWith('?') ? targetSearch.slice(1) : targetSearch);
    sp.set('pick', totalCount > (items?.length || 0) ? 'all' : pickIds.join(','));
    return `?${sp.toString()}`;
  })();

  return (
    <div className="money-tx-drawer" role="region" aria-label={`Filtered purchases: ${heading}`}>
      <div className="money-tx-drawer-head">
        <div>
          <h3 className="money-tx-drawer-title">{heading}</h3>
          {items && (
            <p className="money-tx-drawer-sub">
              {totalCount} {totalCount === 1 ? 'purchase' : 'purchases'}
              {totalCount > 0 ? ` · ${usd(totalSpent)}` : ''}
            </p>
          )}
        </div>
        <div className="money-tx-drawer-actions">
          {selectSearch && (inRouter ? (
            <Link className="money-link" to={{ search: selectSearch, hash: '#activity' }}>Select these</Link>
          ) : (
            <a className="money-link" href={`${selectSearch}#activity`}>Select these</a>
          ))}
          {targetSearch && (inRouter ? (
            <Link className="money-link" to={{ search: targetSearch, hash: '#activity' }}>Open in Activity</Link>
          ) : (
            <a className="money-link" href={`${targetSearch}#activity`}>Open in Activity</a>
          ))}
          {showClear && onClear && (
            <button type="button" className="money-clear-chip" onClick={onClear}>Clear filter</button>
          )}
        </div>
      </div>
      {!current && <Pending label="Reading purchases" />}
      {current?.error && <p className="money-error" role="alert">{current.error}</p>}
      {items && !current?.error && (
        <p className="money-sr" role="status" aria-live="polite">
          {totalCount === 0
            ? `No matching purchases for ${heading}.`
            : `Showing ${items.length} of ${totalCount} ${totalCount === 1 ? 'purchase' : 'purchases'} for ${heading}.`}
        </p>
      )}
      {items && items.length === 0 && !current?.error && <p className="money-dim">No matching purchases.</p>}
      {items && items.length > 0 && (
        <>
          <ul className="money-tx-drawer-list">
            {items.map((tx, idx) => {
              const badges = [tx.pending ? 'Pending' : '', (tx.split || tx.line) ? 'Split' : ''].filter(Boolean);
              const meta = [txMeta(tx) || shortDate(tx.date), ...badges].filter(Boolean).join(' · ');
              return (
                <li key={`${tx.id || 'tx'}:${tx.line || 0}:${idx}`} className="money-tx-drawer-row">
                  <div className="money-tx-drawer-main">
                    <span className="money-tx-drawer-name">{txName(tx)}</span>
                    <span className="money-tx-drawer-meta">{meta}</span>
                  </div>
                  <span
                    className={`money-tx-drawer-amt${Number(tx.amount) < 0 ? ' is-in' : ''}`}
                  >
                    {txAmount(tx.amount)}
                  </span>
                </li>
              );
            })}
          </ul>
          {remaining > 0 && (
            <p className="money-tx-drawer-foot">
              <span className="money-dim">and {remaining.toLocaleString('en-US')} more</span>
            </p>
          )}
        </>
      )}
    </div>
  );
}

export function PaceChart({
  pace,
  monthLabel,
  selectedDay: controlledSelectedDay,
  onSelectDay,
  month,
  moneyHidden,
}) {
  const [at, setAt] = useState(null);
  const [internalDay, setInternalDay] = useState(null);
  const dragRef = useRef({ downX: null, moved: false });
  const titleId = useId();
  const storeHidden = useMoneyHidden();
  const hidden = moneyHidden ?? storeHidden;

  if (!pace?.spent?.length) return null;

  const { days, spent, usual } = pace;
  const isControlled = controlledSelectedDay !== undefined;
  const parsedSelected = normalizeDay(isControlled ? controlledSelectedDay : internalDay);
  const selected = parsedSelected != null && parsedSelected >= 1 && parsedSelected <= days ? parsedSelected : null;

  const top = Math.max(1, ...spent, ...(usual || []));
  // Refunds can take a running total below zero (a return early in the
  // month): the scale reaches down to it, and zero is the base line.
  const bottom = Math.min(0, ...spent, ...(usual || []));
  const x = (day) => ((day - 1) / Math.max(1, days - 1)) * W;
  const y = (v) => PAD + (1 - (v - bottom) / (top - bottom)) * (H - PAD * 2);
  const path = (values) => values.map((v, i) => `${i ? 'L' : 'M'}${x(i + 1).toFixed(1)},${y(v).toFixed(1)}`).join('');
  const line = path(spent);
  const zero = y(0).toFixed(1);
  const area = `${line}L${x(spent.length).toFixed(1)},${zero}L0,${zero}Z`;
  const today = spent.length;
  const now = spent[today - 1];
  const usualNow = usual ? usual[today - 1] : null;

  const readDay = (dayNum) => (dayNum != null ? {
    day: dayNum,
    spent: dayNum <= today ? spent[dayNum - 1] : null,
    usual: usual ? usual[dayNum - 1] : null,
  } : null);

  const hoverDay = at != null ? at : null;
  const activeDay = hoverDay ?? selected;
  const reading = readDay(activeDay);
  const selectedReading = readDay(selected);

  const commitDay = (dayNum) => {
    const next = dayNum === selected ? null : dayNum;
    if (!isControlled) setInternalDay(next);
    onSelectDay?.(next);
  };

  const dayFromEvent = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    if (!box.width) return null;
    const share = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    return 1 + Math.round(share * (days - 1));
  };

  const read = (event) => {
    const d = dayFromEvent(event);
    if (d != null) setAt(d);
  };

  const handlePointerDown = (event) => {
    dragRef.current = { downX: event.clientX, moved: false };
    read(event);
  };

  const handlePointerMove = (event) => {
    if (dragRef.current.downX != null && Math.abs(event.clientX - dragRef.current.downX) > 8) {
      dragRef.current.moved = true;
    }
    read(event);
  };

  const handlePointerLeave = () => {
    setAt(null);
    dragRef.current = { downX: null, moved: false };
  };

  const handleClick = (event) => {
    if (dragRef.current.moved) {
      dragRef.current = { downX: null, moved: false };
      return;
    }
    const picked = dayFromEvent(event) ?? at ?? today;
    commitDay(picked);
  };

  const clearSelection = () => {
    if (!isControlled) setInternalDay(null);
    onSelectDay?.(null);
  };

  const title = hidden
    ? `Spending pace for ${monthLabel || 'this month'} (amounts hidden).`
    : usual
      ? `${usd(now, { whole: true })} spent by day ${today}; a usual month is ${usd(usualNow, { whole: true })} by then and ${usd(usual.at(-1), { whole: true })} in all.`
      : `${usd(now, { whole: true })} spent by day ${today}.`;

  const dayIso = selectedReading && month ? `${month}-${String(selectedReading.day).padStart(2, '0')}` : null;
  const scrubDay = activeDay ?? today;
  const scrubReading = readDay(scrubDay);
  const scrubValueText = scrubReading
    ? `${monthLabel ? `${monthLabel} ${scrubReading.day}` : `Day ${scrubReading.day}`}: ${
      hidden
        ? 'amounts hidden'
        : [
            scrubReading.spent != null ? `${usd(scrubReading.spent, { whole: true })} spent` : '',
            scrubReading.usual != null ? `usual ${usd(scrubReading.usual, { whole: true })}` : '',
          ].filter(Boolean).join(', ')
    }`
    : '';

  return (
    <figure className="money-pace">
      <div className="money-forecast-plot">
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-labelledby={titleId}
          className={`money-pace-svg${onSelectDay || month ? ' is-interactive' : ''}`}
          onPointerMove={handlePointerMove}
          onPointerDown={handlePointerDown}
          onPointerLeave={handlePointerLeave}
          onClick={handleClick}>
          <title id={titleId}>{title}</title>
          <line className="money-pace-base" x1="0" x2={W} y1={zero} y2={zero} vectorEffect="non-scaling-stroke" />
          {usual && <path className="money-pace-usual" d={path(usual)} vectorEffect="non-scaling-stroke" />}
          <path className="money-forecast-area" d={area} />
          <path className="money-forecast-line" d={line} vectorEffect="non-scaling-stroke" />
          {activeDay != null && (
            <line
              className={`money-forecast-cross${selected === activeDay ? ' is-selected' : ''}`}
              x1={x(activeDay)} x2={x(activeDay)} y1="0" y2={H} vectorEffect="non-scaling-stroke"
            />
          )}
        </svg>
        <span className="money-forecast-dot is-low" aria-hidden="true"
          style={{ left: `${(x(today) / W) * 100}%`, top: `${(y(now) / H) * 100}%` }} />
        {reading?.spent != null && reading.day !== today && (
          <span className={`money-forecast-dot${selected === reading.day ? ' is-selected' : ''}`} aria-hidden="true"
            style={{ left: `${(x(reading.day) / W) * 100}%`, top: `${(y(reading.spent) / H) * 100}%` }} />
        )}
      </div>
      {(onSelectDay || month) && (
        <div className="money-pace-scrub">
          <input
            type="range"
            className="money-pace-range"
            min={1}
            max={days}
            value={scrubDay}
            aria-label={`Inspect ${monthLabel || 'month'} pace day`}
            aria-valuetext={scrubValueText}
            onChange={(e) => setAt(Number(e.target.value))}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                commitDay(scrubDay);
              } else if (e.key === 'Escape' && selected != null) {
                e.preventDefault();
                clearSelection();
              }
            }}
          />
          <button
            type="button"
            className="money-clear-chip"
            aria-pressed={selected === scrubDay}
            onClick={() => commitDay(scrubDay)}
          >
            {selected === scrubDay ? `Showing day ${scrubDay}` : `Show day ${scrubDay}`}
          </button>
        </div>
      )}
      <figcaption className="money-forecast-read" aria-live="polite">
        {reading ? (
          <strong>
            {monthLabel ? `${monthLabel} ${reading.day}` : `Day ${reading.day}`}:
            {reading.spent != null ? ` ${usd(reading.spent, { whole: true })} spent` : ''}
            {reading.usual != null ? `${reading.spent != null ? ' ·' : ''} usual ${usd(reading.usual, { whole: true })}` : ''}
          </strong>
        ) : (
          <>
            <span className="money-forecast-key"><span className="money-forecast-swatch" aria-hidden="true" /> This month</span>
            {usual && (
              <span className="money-forecast-key">
                <span className="money-forecast-swatch is-cushion" aria-hidden="true" /> Usual month, {usd(usual.at(-1), { whole: true })} in all
              </span>
            )}
          </>
        )}
      </figcaption>
      {selectedReading && (
        <div className="money-scrub-bar" role="status" aria-live="polite">
          <span className="money-scrub-pill">
            {monthLabel ? `${monthLabel} ${selectedReading.day}` : `Day ${selectedReading.day}`}
            {selectedReading.spent != null ? ` · ${usd(selectedReading.spent, { whole: true })} spent` : ''}
            {selectedReading.usual != null ? ` · usual ${usd(selectedReading.usual, { whole: true })}` : ''}
          </span>
          <button type="button" className="money-clear-chip" onClick={clearSelection}>
            Clear filter
          </button>
        </div>
      )}
      {dayIso && (
        <DayTxDrawer dayIso={dayIso} onClear={clearSelection} showClear={false} />
      )}
    </figure>
  );
}

const SW = 120;
const SH = 32;

export function Sparkline({ values, label }) {
  if (!values || values.length < 2) return null;
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  const span = hi - lo || 1;
  const x = (i) => (i / (values.length - 1)) * SW;
  const y = (v) => 3 + (1 - (v - lo) / span) * (SH - 6);
  const d = values.map((v, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join('');
  return (
    <span className="money-spark">
      <svg viewBox={`0 0 ${SW} ${SH}`} preserveAspectRatio="none" role="img" aria-label={label} className="money-spark-svg">
        <path className="money-forecast-line" d={d} vectorEffect="non-scaling-stroke" />
      </svg>
      <span className="money-spark-dot" aria-hidden="true"
        style={{ left: '100%', top: `${(y(values.at(-1)) / SH) * 100}%` }} />
    </span>
  );
}
