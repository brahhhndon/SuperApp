import { useEffect, useId, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { money } from '../../shared/api.js';
import Sheet from '../../shared/Sheet.jsx';
import Fold from '../../shared/Fold.jsx';
import RowMenu, { PRESS_CLASS, useRowMenu } from '../../shared/RowMenu.jsx';
import { atLeast, useMediaQuery } from '../../shared/breakpoints.js';
import { dayLink, privateLink, shopLink, spendingLink } from './activityFilters.js';
import { AskAbout } from './AskMoney.jsx';
import { CategoryWho } from './CategoryWho.jsx';
import CategoryOptions from './CategoryOptions.jsx';
import { categoryLabel } from './categories.js';
import { monthName, monthShort, share, shortDate, txAmount, usd } from './lib.js';
import Pending from '../../shared/Pending.jsx';
import Problem from './Problem.jsx';
import ShopSheet from './ShopSheet.jsx';
import YearBars from './YearBars.jsx';
import { isPartner } from '../../shared/viewer.js';
import { useMoneyHidden } from '../../shared/moneyPrivacy.js';
import { DayTxDrawer } from './Pace.jsx';
import { workParams } from './WorkExpenses.jsx';
import './chart-scrub.css';

/**
 * Spending's charts beyond the month's bars (2026-11-06: "very
 * limited ways to visualize any of the data"; the gameplan doc's ranked
 * list). Each is a server sum (apps/money/views.py) drawn on one scale,
 * bars and lengths rather than pies (NN/g), in the section's accent; and
 * each has its numbers in words for a screen reader.
 *
 * - `CategorySheet`: tap a category for its last twelve months, the average
 *   of the full ones as a dashed line, and where its money went this month
 *   (Monarch's and Tiller's category trend). Under By type, the month's
 *   purchases themselves (Nov 6: "why can't I click into a category
 *   to see the transactions that make up that category?"): a type's bar
 *   narrows them to it, "No type" to the parent's own; each row changes its
 *   type or category in place, with Undo, and offers its shop's rule so
 *   next month's lands there too. "See all N in Activity" is the old tap.
 * - `TopShops`: the month's shops, biggest first. A private shop is folded
 *   into one "Private purchases" row by the server and never named. Folds to
 *   its count and the biggest (Fold.jsx, Nov 7). A shop's row has a menu
 *   (roadmap X2: hold it, right-click it or the context-menu key): Open shop,
 *   and Rename, which opens its sheet at the name. The private row has none.
 * - `DayCalendar`: the month as a calendar, each day shaded by what went out
 *   (Lunch Money's and Actual's), the days money came in marked; a day opens
 *   its purchases in Activity.
 * - `WhereItWent`: the month's money from what came in to bills (by type:
 *   rent, internet …), spending (by category), saving and what was left, as a Sankey on a wide screen (Monarch's,
 *   Fina's) and as one stacked bar on a phone, where a Sankey's labels don't
 *   fit (the owner asked for both, 2026-11-06).
 *
 * Color carries meaning, the same in every Money chart (tokens.css, "Money's
 * meanings"): money in is green, money out coral, saving and net worth blue;
 * bills are neutral, the section's teal is for what you can touch.
 */

export function CategorySheet({ category, month, include = false, onClose, onChanged }) {
  const navigate = useNavigate();
  // A month of the twelve, opened in Activity (roadmap N11).
  const goMonth = (m) => { onClose(); navigate({ search: spendingLink(category.id, m), hash: '#activity' }); };
  // Each answer is kept with the category and month it is for, so opening
  // another category never shows the last one's year (or its error) under
  // the new name while its own is on the way.
  const asked = category ? `${category.id || 'none'}|${month}` : null;
  const [answer, setAnswer] = useState({ asked: null, data: null, error: '' });
  const [reading, setReading] = useState({ asked: null, at: null });
  // Which type the purchases are narrowed to: a type's id, 'own' for "No
  // type", '' for all. Each opening starts from what it was opened with
  // (Bills' "No type" row opens it narrowed), set while rendering as React
  // advises for state that follows a prop; so does what was last said.
  const [opened, setOpened] = useState(category);
  const [only, setOnly] = useState(category?.type || '');
  const [said, setSaid] = useState(null);           // { text, undo, offer }
  const [problem, setProblem] = useState('');
  if (category !== opened) {
    setOpened(category);
    setOnly(category?.type || '');
    setSaid(null);
    setProblem('');
  }
  // Bumped after a change here: the year and the purchases read again, the
  // ones on screen staying until the new ones come.
  const [version, setVersion] = useState(0);
  const [list, setList] = useState({ key: null, data: null, failed: false });
  const [categories, setCategories] = useState([]);
  const open = Boolean(category);
  useEffect(() => {
    if (!asked) return undefined;
    let live = true;
    const [id, m] = asked.split('|');
    money.get('/spending/category', { params: { category: id, month: m, ...workParams(include) } })
      .then((d) => { if (live) setAnswer({ asked, data: d, error: '' }); })
      .catch((err) => { if (live) setAnswer({ asked, data: null, error: err.message || 'Could not read the category.' }); });
    return () => { live = false; };
  }, [asked, version, include]);
  const listKey = asked ? `${asked}|${only}` : null;
  useEffect(() => {
    if (!listKey) return undefined;
    let live = true;
    const [id, m, type] = listKey.split('|');
    const params = { category: id, month: m, ...workParams(include) };
    if (type) params.type = type;
    money.get('/spending/category/purchases', { params })
      .then((d) => { if (live) setList({ key: listKey, data: d, failed: false }); })
      .catch(() => { if (live) setList({ key: listKey, data: null, failed: true }); });
    return () => { live = false; };
  }, [listKey, version, include]);
  useEffect(() => {
    if (!open) return undefined;
    let live = true;
    // Every one, hidden too, as the purchase sheet reads them: a row's
    // select shows the visible ones and its own.
    money.get('/categories').then((r) => { if (live) setCategories(r?.items || []); }).catch(() => {});
    return () => { live = false; };
  }, [open]);
  const data = answer.asked === asked ? answer.data : null;
  const error = answer.asked === asked ? answer.error : '';
  const at = reading.asked === asked ? reading.at : null;
  const setAt = (i) => setReading({ asked, at: i });
  const purchases = list.key === listKey ? list.data : null;
  const failed = list.key === listKey && list.failed;
  const items = Array.isArray(purchases?.items) ? purchases.items : null;

  const nameOf = (id) => (categories.some((c) => c.id === id) ? categoryLabel(id, categories) : id || 'Not sorted');
  // The family a row's type is chosen from: the open category's parent, or
  // itself when it has types (Bills: No type, Rent, Internet and TV …).
  const here = categories.find((c) => c.id === category?.id);
  const familyId = here?.parent || (categories.some((c) => c.parent === here?.id) ? here?.id : null);
  const family = familyId ? categories.find((c) => c.id === familyId) : null;
  const types = family ? categories.filter((c) => c.parent === familyId) : [];

  const reread = () => { setVersion((v) => v + 1); onChanged?.(); };
  const toggle = (type) => setOnly((now) => (now === type ? '' : type));

  // One purchase moved: Select's move of one (POST /transactions/batch, the
  // same change as the purchase sheet's PATCH), whose Undo puts back exactly
  // what it was, Claude's guess and its reason too, where a PATCH back left
  // it "You chose it". Then its shop's rule is read so the sheet can offer to
  // file every one there (a payee counted as a bill has a rule that says Bills).
  const move = async (tx, id) => {
    if (!id || id === tx?.category) return;
    setProblem('');
    let undoId = null;
    try {
      const r = await money.post('/transactions/batch', { action: 'category', ids: [tx.id], category: id });
      undoId = r?.undo ?? null;
    } catch (err) {
      setProblem(err.message || 'Could not move it.');
      return;
    }
    let offer = null;
    if (!tx?.private) {
      try {
        const r = await money.get(`/transactions/${encodeURIComponent(tx.id)}/rule`);
        const rule = r?.rule || null;
        if (rule?.category !== id) offer = { tx, category: id, rule };
      } catch { /* no offer, then */ }
    }
    setSaid({
      text: `${tx?.name}: moved to ${nameOf(id)}`,
      undo: undoId != null ? () => money.post('/transactions/batch/undo', { undo: undoId }) : null,
      offer,
    });
    reread();
  };
  const undo = async () => {
    const back = said?.undo;
    if (!back) return;
    setProblem('');
    try {
      await back();
      setSaid({ text: 'Undone', undo: null, offer: null });
      reread();
    } catch (err) {
      setProblem(err.message || 'Could not undo that.');
    }
  };
  // Every one from the shop, from now on: the purchase sheet's rule (POST
  // /rules), which also moves earlier ones you didn't sort by hand.
  const everyOne = async () => {
    const offer = said?.offer;
    if (!offer) return;
    setProblem('');
    try {
      const r = await money.post('/rules', { transaction_id: offer.tx.id, category: offer.category });
      const moved = r?.changed > 0 ? `, and ${r.changed} more moved` : '';
      setSaid({ text: `Every one from ${offer.tx.name} goes to ${nameOf(offer.category)}${moved}`, undo: null, offer: null });
      reread();
    } catch (err) {
      setProblem(err.message || 'Could not make the rule.');
    }
  };

  const typeName = only === 'own' ? 'No type' : (categories.find((c) => c.id === only)?.name
    || data?.types?.find((t) => t.id === only && !t.untyped)?.name || '');
  const linkTo = only && only !== 'own' ? only : category?.id;
  const seeAll = only === 'own' ? `See all of ${data?.name || category?.name} in Activity`
    : purchases && purchases.count > (items?.length || 0) ? `See all ${purchases.count} in Activity` : 'See them in Activity';

  const shown = at != null && data ? data.history[at] : null;
  return (
    <Sheet open={open} onClose={onClose} title={category?.name || ''} titleId="money-cat-sheet" scope="section-money">
      {error && <Problem error={error} />}
      {!data && !error && <Pending label="Reading its year" />}
      {data && (
        <div className="money-stack">
          <div className="money-stat">
            <p className="money-big-2">{usd(data.history.at(-1).spent, { whole: true })} in {monthName(month)}</p>
            <p className="money-stat-note">
              {data.average != null ? `About ${usd(data.average, { whole: true })} in a usual month` : 'No full month to compare with yet'}
              {data.parent ? ` · counts in ${data.parent.name}` : ''}
            </p>
          </div>
          <YearBars history={data.history} average={data.average} month={month} at={at} onAt={setAt} onMonth={goMonth}
            label={`${data.name}, the last twelve months${data.average != null ? `; usual ${usd(data.average, { whole: true })}` : ''}`} />
          <p className="money-forecast-read" aria-live="polite">
            {shown ? (
              <>
                <strong>{monthName(shown.month)}: {usd(shown.spent, { whole: true })}</strong>
                {' '}
                <button type="button" className="btn money-quiet" onClick={() => goMonth(shown.month)}>
                  See {monthShort(shown.month)}’s purchases
                </button>
              </>
            ) : (
              <>
                <span className="money-forecast-key"><span className="money-flow-swatch is-in" aria-hidden="true" /> {monthShort(month)}</span>
                {data.average != null && <span className="money-forecast-key"><span className="money-forecast-swatch is-cushion" aria-hidden="true" /> Usual</span>}
              </>
            )}
          </p>
          <CategoryWho name={data.name} categoryId={category.id} month={month} owners={data.owners}
            history={data.owners_history} onGo={onClose} />
          {data.types?.length > 0 && (
            <>
              <h3 className="money-h3">By type</h3>
              <TypeBars items={data.types} label={`${data.name} by type in ${monthName(month)}`} only={only} onPick={toggle} />
            </>
          )}
          <h3 className="money-h3" id="money-cat-buys">Purchases in {monthName(month)}</h3>
          {only && (
            <p className="money-dim money-small money-buys-only">
              {only === 'own' ? 'Just the ones of no type' : `Just ${typeName || 'one type'}`}
              <button type="button" className="btn money-quiet" onClick={() => setOnly('')}>Show all</button>
            </p>
          )}
          {said && (
            <div className="money-said" role="status">
              <span>{said.text}</span>
              {said.undo && <button type="button" className="btn" onClick={undo}>Undo</button>}
              {said.offer && (
                <>
                  {said.offer.rule && (
                    <span className="money-why">Its rule still sends later ones to {nameOf(said.offer.rule.category)}.</span>
                  )}
                  <button type="button" className="btn" onClick={everyOne}>
                    {said.offer.rule ? `Send every one to ${nameOf(said.offer.category)}` : `Every one from ${said.offer.tx.name}`}
                  </button>
                </>
              )}
            </div>
          )}
          {problem && <p className="money-error" role="alert">{problem}</p>}
          {!purchases && !failed && <Pending label="Finding them" />}
          {failed && <p className="money-dim">Couldn’t read them just now. They’re all in Activity.</p>}
          {items && items.length === 0 && <p className="money-dim">None in {monthName(month)}.</p>}
          {items && items.length > 0 && (
            <ul className="money-rows" aria-labelledby="money-cat-buys">
              {items.map((tx) => (
                <PurchaseRow key={`${tx.id}:${tx.line || 0}`} tx={tx} categories={categories} family={family} types={types} onMove={move} />
              ))}
            </ul>
          )}
          <button type="button" className="btn money-explain"
            onClick={() => { onClose(); navigate({ search: spendingLink(linkTo, month), hash: '#activity' }); }}>
            {seeAll}
          </button>
          {category?.id && (
            <AskAbout key={asked} context={{ category: category.id, month }}
              about={`${data.name || category.name} in ${monthName(month)}`} onLeave={onClose} />
          )}
          {data.shops.length > 0 && (
            <>
              <h3 className="money-h3">Where it went in {monthName(month)}</h3>
              <ShopBars items={data.shops} onGo={onClose}
                linkFor={(s) => (s.key ? shopLink(s.key, s.name, month, category.id) : s.private ? privateLink(month) : null)} />
            </>
          )}
        </div>
      )}
    </Sheet>
  );
}

/**
 * One of the month's purchases: date, name, amount, and its category as a
 * select, one tap and a pick away. In a category with types (Bills: Rent,
 * Internet and TV …) the family comes first, its own purchases as "No
 * type"; any other category follows, so a purchase can leave it too. A
 * private one is only ever "Private purchase", as the server sends it.
 */
function PurchaseRow({ tx, categories, family, types, onMove }) {
  const others = family ? categories.filter((c) => c.id !== family.id && c.parent !== family.id) : categories;
  return (
    <li className="money-row money-buy">
      <div className="money-row-main">
        <span className={`money-row-name${tx.private ? ' money-private-name' : ''}`}>{tx.name}</span>
        <span className="money-row-sub">{shortDate(tx.date)}{tx.pending ? ' · Pending' : ''}{tx.line ? ' · Split' : ''}</span>
        {/* One line of a split purchase (X6): its category changes on the purchase's sheet. */}
        {!tx.line && <select className="money-select money-buy-pick" value={tx.category || ''}
          aria-label={`${family ? 'Type' : 'Category'} of ${tx.name}, ${shortDate(tx.date)}, ${usd(tx.amount)}`}
          onChange={(e) => onMove(tx, e.target.value)}>
          {!tx.category && <option value="">Not sorted</option>}
          {family && (
            <optgroup label={family.name}>
              <option value={family.id}>No type</option>
              {types.filter((c) => !c.hidden || c.id === tx.category).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </optgroup>
          )}
          <CategoryOptions categories={others} keep={tx.category} />
          {/* Until the list arrives, its own category still names itself. */}
          {tx.category && !categories.some((c) => c.id === tx.category) && <option value={tx.category}>{tx.category_name || tx.category}</option>}
        </select>}
      </div>
      <span className={`money-row-amount${Number(tx.amount) < 0 ? ' money-in' : ''}`}>{txAmount(tx.amount)}</span>
    </li>
  );
}

/** A category's month split among its types (Bills: rent, internet …), on
    one scale; its own purchases of no type are "No type". Each narrows the
    purchases below to it, and a second tap shows them all again. */
function TypeBars({ items, label, only, onPick }) {
  const widest = Math.max(1, ...items.map((t) => t.spent));
  return (
    <ul className="money-cats money-cats-tight" aria-label={label}>
      {items.map((t) => (
        <li key={t.untyped ? 'untyped' : t.id}>
          <button type="button" className="money-cat-top money-cat-open money-type-pick"
            aria-pressed={only === (t.untyped ? 'own' : t.id)}
            onClick={() => onPick(t.untyped ? 'own' : t.id)}>
            <span className={`money-row-name${t.untyped ? ' money-dim' : ''}`}>{t.name}</span>
            <span className="money-row-amount">{usd(t.spent, { whole: true })}</span>
          </button>
          <div className="money-cat-bar" aria-hidden="true">
            <span className="money-cat-fill" style={{ width: `${share(t.spent, widest) * 100}%` }} />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** Shops on one scale. With `linkFor`, a row opens its purchases in
    Activity (roadmap N11); "Private purchases" opens the month's private
    ones, by label only. */
function ShopBars({ items, label, linkFor, onGo, onOpen, press }) {
  const widest = Math.max(1, ...items.map((s) => s.spent));
  return (
    <ul className="money-cats money-cats-tight" aria-label={label}>
      {/* Two shops can share a name (different places, one chain). */}
      {items.map((s, i) => (
        <li key={`${i}-${s.name}`}>
          {(() => {
            const top = (
              <>
                <span className={`money-row-name${s.private ? ' money-private-name' : ''}`}>{s.name}</span>
                <span className="money-row-amount">{usd(s.spent, { whole: true })}</span>
              </>
            );
            if (onOpen && s.key) {
              return (
                <button type="button" className={`money-cat-top money-cat-open${press ? ` ${PRESS_CLASS}` : ''}`}
                  {...(press ? press(s) : {})} onClick={() => onOpen(s)}
                  aria-label={`${s.name}: ${usd(s.spent, { whole: true })}, ${s.count} ${s.count === 1 ? 'purchase' : 'purchases'}; open the shop`}>{top}</button>
              );
            }
            const search = linkFor?.(s);
            return search
              ? <Link className="money-cat-top money-cat-open" to={{ search, hash: '#activity' }} onClick={onGo}
                  aria-label={`${s.name}: ${usd(s.spent, { whole: true })}, ${s.count} ${s.count === 1 ? 'purchase' : 'purchases'}; see them`}>{top}</Link>
              : <div className="money-cat-top">{top}</div>;
          })()}
          <div className="money-cat-bar" aria-hidden="true">
            <span className="money-cat-fill" style={{ width: `${share(s.spent, widest) * 100}%` }} />
          </div>
          <p className="money-row-sub">{s.count} {s.count === 1 ? 'purchase' : 'purchases'}</p>
        </li>
      ))}
    </ul>
  );
}

export function TopShops({ month, include = false }) {
  const headingId = useId();
  // A run of months (a quarter, a year) has no shop sheet, which is one month's: a row opens the shop's purchases in it.
  const run = month.includes('..');
  // With the month they were for: another month's shops are never drawn under this one (review Nov 20, M4).
  const [got, setGot] = useState(null);
  const items = got?.month === month ? got.items : null;
  const [shop, setShop] = useState(null);
  // Opened from a row's menu at Rename (X2): its sheet opens at the name.
  const [renaming, setRenaming] = useState(false);
  const menu = useRowMenu();
  // Read again after a rename, so the row says the new name.
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let live = true;
    money.get('/spending/shops', { params: { month, ...workParams(include) } })
      .then((r) => { if (live) setGot({ month, items: r.items || [] }); })
      .catch(() => { if (live) setGot({ month, items: [] }); });
    return () => { live = false; };
  }, [month, version, include]);
  if (!items?.length) return null;
  return (
    <Fold id="money:spending-shops" title="Top shops" count={items.length}
      summary={`${items[0].name}, ${usd(items[0].spent, { whole: true })}, the most`}
      className="money-card" titleClassName="money-h2" headingId={headingId} region>
      {/* A shop opens its sheet; the private row its month's private purchases, by label (N11, N15). */}
      <ShopBars items={items} label={`Top shops in ${monthName(month)}`} onOpen={run ? undefined : setShop}
        press={run ? undefined : menu.bind}
        linkFor={(s) => (s.private ? privateLink(month) : run && s.key ? shopLink(s.key, s.name, month) : null)} />
      <ShopSheet shop={shop} month={month} startRenaming={renaming} onChanged={() => setVersion((v) => v + 1)}
        onSwitch={setShop}
        onClose={() => { setShop(null); setRenaming(false); }} />
      <RowMenu menu={menu} label={menu.subject ? `${menu.subject.name}: actions` : ''} items={menu.subject ? [
        { label: 'Open shop', onAct: () => setShop(menu.subject) },
        // A shop's name is his to give (2026-11-13).
        !isPartner() && { label: 'Rename…', onAct: () => { setRenaming(true); setShop(menu.subject); } },
      ].filter(Boolean) : []} />
    </Fold>
  );
}

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
/* Five steps of the accent, by the day's share of the month's biggest day. */
const step = (spent, most) => (spent <= 0 ? 0 : Math.min(4, 1 + Math.floor(share(spent, most) * 4)));

export function DayCalendar({ month, include = false, selectedDay = null, onSelectDay, suppressDrawer = false }) {
  const navigate = useNavigate();
  const headingId = useId();
  const hidden = useMoneyHidden();
  // With the month it was for, as TopShops (review Nov 20, M4).
  const [got, setGot] = useState(null);
  const data = got?.month === month ? got.data : null;
  useEffect(() => {
    let live = true;
    money.get('/spending/days', { params: { month, ...workParams(include) } })
      .then((r) => { if (live) setGot({ month, data: r }); })
      .catch(() => { if (live) setGot({ month, data: null }); });
    return () => { live = false; };
  }, [month, include]);
  if (!data?.days?.length) return null;
  const most = Math.max(1, ...data.days.map((d) => d.spent));
  // Sunday first, as an American calendar: Python's weekday() is Monday 0.
  const lead = (data.first_weekday + 1) % 7;
  const cells = [...Array(lead).fill(null), ...data.days];
  const biggest = data.days.reduce((a, b) => (b.spent > a.spent ? b : a), data.days[0]);
  return (
    <section className="money-card" aria-labelledby={headingId}>
      <div className="money-card-head">
        <h2 className="money-h2" id={headingId}>Day by day</h2>
        {biggest.spent > 0 && <span className="money-dim money-small">Biggest: {shortDate(biggest.date)}, {usd(biggest.spent, { whole: true })}</span>}
      </div>
      <div className="money-cal" role="group" aria-label={`Spending each day in ${monthName(month)}`}>
        <div className="money-cal-row" aria-hidden="true">
          {WEEKDAYS.map((w) => <span key={w} className="money-cal-weekday">{w}</span>)}
        </div>
        {Array.from({ length: Math.ceil(cells.length / 7) }, (_, r) => (
          <div className="money-cal-row" key={r}>
            {cells.slice(r * 7, r * 7 + 7).map((d, i) => {
              if (!d) return <span key={`blank-${i}`} aria-hidden="true" />;
              const isSelected = selectedDay === d.date;
              const spendLabel = hidden
                ? (d.spent !== 0 ? 'hidden amount' : 'nothing spent')
                : (d.spent > 0 ? `${usd(d.spent, { whole: true })} spent`
                  : d.spent < 0 ? `${usd(-d.spent, { whole: true })} back in refunds` : 'nothing spent');
              return (
                <button key={d.date} type="button"
                  className={`money-cal-day is-${step(d.spent, most)}${d.income ? ' is-income' : ''}${isSelected ? ' is-selected' : ''}`}
                  aria-pressed={onSelectDay ? isSelected : undefined}
                  aria-label={`${shortDate(d.date)}: ${spendLabel}${d.income ? ', money came in' : ''}`}
                  onClick={() => (onSelectDay
                    ? onSelectDay(isSelected ? null : d.date)
                    : navigate({ search: dayLink(d.date), hash: '#activity' }))}>
                  <span className="money-cal-date">{Number(d.date.slice(8))}</span>
                  {d.spent > 0 && <span className="money-cal-amount">{usd(d.spent, { whole: true })}</span>}
                </button>
              );
            })}
          </div>
        ))}
      </div>
      <ul className="money-legend">
        <li><span className="money-swatch money-cal-key is-1" aria-hidden="true" />Less</li>
        <li><span className="money-swatch money-cal-key is-4" aria-hidden="true" />More</li>
        <li><span className="money-cal-income-key" aria-hidden="true" />Money came in</li>
      </ul>
      {!suppressDrawer && onSelectDay && selectedDay && (
        <DayTxDrawer dayIso={selectedDay} month={month} includeWork={include} onClear={() => onSelectDay(null)} />
      )}
    </section>
  );
}

/* ── Where it went ──────────────────────────────────────────────────────── */

const SW = 720;
const SH = 320;
const NODE = 12;
const GAP = 10;
const MIN_NODE = 14;
const COLS = [0, 330, 560];

/** Stack values down a column: each node's top and height, in SVG units. */
function stack(values, scale, minimum = 0) {
  let y = 0;
  return values.map((v) => {
    const h = Math.max(minimum, v * scale);
    const node = { y, h };
    y += h + GAP;
    return node;
  });
}

/** A ribbon from one band of a node to a band of the next, as a curved strip. */
function ribbon(x0, a0, a1, x1, b0, b1) {
  const m = (x0 + x1) / 2;
  return `M${x0},${a0}C${m},${a0} ${m},${b0} ${x1},${b0}L${x1},${b1}C${m},${b1} ${m},${a1} ${x0},${a1}Z`;
}

export function WhereItWent({ month, include = false, selectedCategory = null, onSelectCategory, suppressDrawer = false }) {
  const wide = useMediaQuery(atLeast('large'));
  const headingId = useId();
  const hidden = useMoneyHidden();
  // With the month it was for, as TopShops (review Nov 20, M4).
  const [got, setGot] = useState(null);
  const data = got?.month === month ? got.data : null;
  useEffect(() => {
    let live = true;
    money.get('/spending/flow', { params: { month } }).then((r) => { if (live) setGot({ month, data: r }); })
      .catch(() => { if (live) setGot({ month, data: null }); });
    return () => { live = false; };
  }, [month]);
  if (!data) return null;

  // Both columns add up to the same total (views.flow): money that came back
  // in refunds is a source of its own, so Spending is what was bought and
  // each category's band fits inside it. "Left over", not "Kept": Cash flow
  // above counts what moved to saving as kept, and this shows it apart.
  const sources = [
    { key: 'in', name: 'Came in', value: data.income, tone: 'in' },
    { key: 'refunds', name: 'Refunds', value: data.refunds, tone: 'in' },
    { key: 'before', name: 'From what you had', value: data.from_before, tone: 'neutral' },
  ].filter((n) => n.value > 0);
  const middle = [
    { key: 'bills', name: 'Bills', value: data.bills, tone: 'neutral' },
    { key: 'spending', name: 'Spending', value: data.bought, tone: 'out' },
    { key: 'saving', name: 'Saved', value: data.saving, tone: 'worth' },
    { key: 'left', name: 'Left over', value: data.left, tone: 'in' },
  ].filter((n) => n.value > 0);
  const total = sources.reduce((a, n) => a + n.value, 0);
  if (!(total > 0) || !middle.length) return null;
  const came = sources.map((n) => (n.key === 'in' ? `${usd(n.value, { whole: true })} came in`
    : `${usd(n.value, { whole: true })} ${n.key === 'refunds' ? 'in refunds' : 'from what you had'}`));
  const sentence = hidden
    ? `Where money went in ${monthName(month)} (amounts hidden).`
    : `${came.join(' and ')}: ${middle.map((n) => `${n.name.toLowerCase()} ${usd(n.value, { whole: true })}`).join(', ')}.`;

  const selectedName = selectedCategory
    ? (selectedCategory === 'none'
      ? 'Not sorted'
      : (data.categories || []).find((c) => (c.id || 'none') === selectedCategory)?.name
        || (data.bill_types || []).find((b) => b.id === selectedCategory)?.name
        || selectedCategory)
    : '';

  if (!wide) {
    const flowCats = data.categories || [];
    const catWidest = Math.max(1, ...flowCats.map((c) => c.spent));
    return (
      <section className="money-card" aria-labelledby={headingId}>
        <h2 className="money-h2" id={headingId}>Where it went</h2>
        <div className="money-bar money-flowbar" role="img" aria-label={sentence}>
          {middle.map((n) => <span key={n.key} className={`is-${n.tone}`} style={{ flexGrow: share(n.value, total) }} />)}
        </div>
        <ul className="money-legend">
          {middle.map((n) => (
            <li key={n.key}><span className={`money-swatch money-flowkey is-${n.tone}`} aria-hidden="true" />{n.name} <strong>{usd(n.value, { whole: true })}</strong></li>
          ))}
        </ul>
        {onSelectCategory && flowCats.length > 0 && (
          <ul className="money-cats money-cats-tight money-flow-cats" aria-label="Filter by category">
            {flowCats.map((c) => {
              const catId = c.id || 'none';
              const isSelected = selectedCategory === catId;
              return (
                <li key={catId}>
                  <button
                    type="button"
                    className={`money-cat-top money-cat-open money-flow-cat-btn${isSelected ? ' is-selected' : ''}`}
                    aria-pressed={isSelected}
                    aria-label={`${c.name}: ${hidden ? 'hidden amount' : usd(c.spent, { whole: true })}, filter purchases`}
                    onClick={() => onSelectCategory(isSelected ? null : catId)}
                  >
                    <span className="money-row-name">{c.name}</span>
                    <span className="money-row-amount">{usd(c.spent, { whole: true })}</span>
                  </button>
                  <div className="money-cat-bar" aria-hidden="true">
                    <span className="money-cat-fill" style={{ width: `${share(c.spent, catWidest) * 100}%` }} />
                  </div>
                </li>
              );
            })}
          </ul>
        )}
        {!suppressDrawer && onSelectCategory && selectedCategory && (
          <DayTxDrawer month={month} categoryId={selectedCategory} categoryName={selectedName} includeWork={include}
            onClear={() => onSelectCategory(null)} />
        )}
      </section>
    );
  }

  // The third column: Bills by type (rent, internet …), then Spending by
  // category, each in the order of its node in the middle so no ribbon
  // crosses another. A month without bills has no types to fan out.
  const billsAt = middle.findIndex((n) => n.key === 'bills');
  const billTypes = billsAt >= 0 ? (data.bill_types || []).map((b) => ({ key: `b-${b.id}`, name: b.name, value: b.spent, tone: 'neutral' })) : [];
  const cats = data.categories.map((c) => ({ key: c.id || 'none', name: c.name, value: c.spent, tone: 'out' }));
  const columns = [sources, middle, [...billTypes, ...cats]];
  const fans = [billTypes, cats].filter((f) => f.length)
    .map((f) => `${f === billTypes ? 'Bills' : 'Spending'}: ${f.map((n) => `${n.name} ${usd(n.value, { whole: true })}`).join(', ')}.`);
  const fullSentence = hidden ? sentence : [sentence, ...fans].join(' ');
  const tallest = Math.max(...columns.map((col) => col.length));
  const scale = (SH - GAP * (tallest - 1) - MIN_NODE * tallest * 0.25) / total;
  const placed = columns.map((col, i) => stack(col.map((n) => n.value), scale, i === 2 ? MIN_NODE : 2));
  const ribbons = [];
  // Sources to the middle: both stacks read as one run from 0 to the total.
  let si = 0;
  let mi = 0;
  let usedA = 0;
  let usedB = 0;
  while (si < sources.length && mi < middle.length) {
    const take = Math.min(sources[si].value - usedA, middle[mi].value - usedB);
    const sa = placed[0][si];
    const mb = placed[1][mi];
    const ka = sa.h / sources[si].value;
    const kb = mb.h / middle[mi].value;
    ribbons.push({ key: `${si}-${mi}`, tone: middle[mi].tone,
      d: ribbon(COLS[0] + NODE, sa.y + usedA * ka, sa.y + (usedA + take) * ka, COLS[1], mb.y + usedB * kb, mb.y + (usedB + take) * kb) });
    usedA += take;
    usedB += take;
    if (sources[si].value - usedA < 0.005) { si += 1; usedA = 0; }
    if (middle[mi].value - usedB < 0.005) { mi += 1; usedB = 0; }
  }
  // Bills to its types, and Spending to its categories.
  const fan = (at, nodes, offset, tone) => {
    if (at < 0 || !nodes.length) return;
    const node = placed[1][at];
    const k = node.h / middle[at].value;
    let used = 0;
    nodes.forEach((c, i) => {
      const t = placed[2][offset + i];
      ribbons.push({ key: `c${offset + i}`, tone,
        d: ribbon(COLS[1] + NODE, node.y + used * k, node.y + (used + c.value) * k, COLS[2], t.y, t.y + t.h) });
      used += c.value;
    });
  };
  fan(billsAt, billTypes, 0, 'neutral');
  fan(middle.findIndex((n) => n.key === 'spending'), cats, billTypes.length, 'out');
  const height = Math.max(...placed.map((col) => (col.length ? col.at(-1).y + col.at(-1).h : 0)));
  return (
    <section className="money-card" aria-labelledby={headingId}>
      <h2 className="money-h2" id={headingId}>Where it went</h2>
      <div className="money-sankey">
        <svg viewBox={`0 0 ${SW} ${height}`} preserveAspectRatio="none" role="img" aria-label={fullSentence} className="money-sankey-svg">
          {ribbons.map((r) => <path key={r.key} className={`money-sankey-ribbon is-${r.tone}`} d={r.d} />)}
          {columns.map((col, ci) => col.map((n, i) => {
            const nodeId = ci === 2 ? (n.key.startsWith('b-') ? n.key.slice(2) : n.key) : null;
            const nodeSelected = Boolean(selectedCategory && nodeId === selectedCategory);
            const nodeDimmed = Boolean(selectedCategory && ci === 2 && nodeId !== selectedCategory);
            return (
              <rect key={`${ci}-${n.key}`}
                className={`money-sankey-node is-${n.tone}${nodeSelected ? ' is-selected' : ''}${nodeDimmed ? ' is-dimmed' : ''}`}
                x={COLS[ci]} y={placed[ci][i].y} width={NODE} height={placed[ci][i].h} />
            );
          }))}
        </svg>
        {columns.map((col, ci) => col.map((n, i) => {
          const style = { left: `${((COLS[ci] + NODE + 6) / SW) * 100}%`, top: `${((placed[ci][i].y + placed[ci][i].h / 2) / height) * 100}%` };
          const words = <>{n.name} <strong>{usd(n.value, { whole: true })}</strong></>;
          // A bill type or a category opens its month's purchases (roadmap
          // N11). Only here, on a wide screen: a phone gets the bar instead.
          if (ci === 2) {
            const id = n.key.startsWith('b-') ? n.key.slice(2) : n.key;
            if (onSelectCategory && id !== 'private') {
              const isSelected = selectedCategory === id;
              return (
                <button key={`l${ci}-${n.key}`} type="button"
                  className={`money-sankey-label money-sankey-link${isSelected ? ' is-selected' : ''}`}
                  style={style} aria-pressed={isSelected}
                  onClick={() => onSelectCategory(isSelected ? null : id)}
                  aria-label={`${n.name}: ${hidden ? 'hidden amount' : usd(n.value, { whole: true })}, filter purchases`}>
                  {words}
                </button>
              );
            }
            return (
              <Link key={`l${ci}-${n.key}`} className="money-sankey-label money-sankey-link" style={style}
                to={{ search: id === 'private' ? privateLink(month) : spendingLink(id === 'none' ? null : id, month), hash: '#activity' }}
                aria-label={`${n.name}: ${hidden ? 'hidden amount' : usd(n.value, { whole: true })}, see its purchases`}>{words}</Link>
            );
          }
          return <span key={`l${ci}-${n.key}`} className="money-sankey-label" aria-hidden="true" style={style}>{words}</span>;
        }))}
      </div>
      {!suppressDrawer && onSelectCategory && selectedCategory && (
        <DayTxDrawer month={month} categoryId={selectedCategory} categoryName={selectedName} includeWork={include}
          onClear={() => onSelectCategory(null)} />
      )}
    </section>
  );
}
