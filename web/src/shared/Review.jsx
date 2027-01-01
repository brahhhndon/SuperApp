import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router';
import { ApiError, money as moneyApi, review as reviewApi } from './api.js';
import Fold from './Fold.jsx';
import { GoalsStrip } from './Goals.jsx';
import Icon from './Icon.jsx';
import { useMoneyHidden } from './moneyPrivacy.js';
import PullToRefresh from './PullToRefresh.jsx';
import './review.css';

/**
 * The weekly check-in (docs/specs/today.md, "Weekly check-in and goals").
 *
 * One card about money that ends with Done: what was spent, what is left to
 * sort, what is due in the next seven days (apps/money/checkin.py). Under it
 * the goals, and two lists folded to their names: the next five weeks and the
 * someday lists, kept from the four-step weekly review this replaced (the
 * owner, Jan 1 2027). Nothing here edits a plan: every row links to the
 * section that does that properly, as Today does.
 */

const DOLLARS = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const WHOLE = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', maximumFractionDigits: 0 });
const dayWords = (iso) => new Date(`${iso}T12:00`).toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' });
const words = (err, otherwise) => (err instanceof ApiError ? err.message : otherwise);

const SECTION_ICON = { dining: 'dining', kitchen: 'food', city: 'city', trip: 'trip' };
const SECTION_NAME = { dining: 'Date Night', kitchen: 'Recipe Box', city: 'NYC Today', trip: 'Trip' };
const SECTION_HREF = { dining: '/dining', kitchen: '/kitchen#week', city: '/city', trip: '/trip#plan' };

function Row({ section, title, detail, day }) {
  return (
    <li className="review-row" data-for={section}>
      <Link to={SECTION_HREF[section] || '/today'} className="review-row-link">
        <Icon name={SECTION_ICON[section] || 'today'} />
        <span className="review-row-title">{title}</span>
        {(day || detail) && <span className="review-row-detail">{[day, detail].filter(Boolean).join(' · ')}</span>}
      </Link>
    </li>
  );
}

function Empty({ children }) {
  return <p className="review-empty">{children}</p>;
}

/** The three figures. `hidden`: the eye in Money's header is closed on this device. */
function MoneyFigures({ money, week, today, hidden }) {
  const amount = (value, format = DOLLARS) => (hidden ? 'Hidden' : format.format(value));
  const { bills } = money;
  return (
    <>
      <div className="checkin-spent">
        <p className="review-lede">{today <= week.to ? 'Spent this week' : `Spent ${week.label}`}</p>
        <p className="checkin-big">{amount(money.spent, WHOLE)}</p>
      </div>
      {money.behind.length > 0 && (
        <p className="review-lede">
          {money.behind.join(' and ')} {money.behind.length === 1 ? 'hasn’t' : 'haven’t'} been read lately, so newer purchases may be missing.
        </p>
      )}
      {money.to_sort > 0 ? (
        <Link to="/money?show=need-you#activity" className="review-aside">
          <Icon name="search" /> {money.to_sort} {money.to_sort === 1 ? 'purchase' : 'purchases'} to sort
        </Link>
      ) : <p className="review-aside"><Icon name="check" /> Nothing to sort</p>}
      <div>
        <h3 className="review-sub">
          {bills.length
            ? `${bills.length} ${bills.length === 1 ? 'bill' : 'bills'} due in the next ${money.bill_days} days · ${amount(money.bills_total)}`
            : `No bills due in the next ${money.bill_days} days`}
        </h3>
        {bills.length > 0 && (
          <ul className="review-list">
            {bills.map((b, i) => (
              <li key={`${b.date}-${b.name}-${i}`} className="review-row checkin-bill">
                <span className="review-row-title">{b.name}</span>
                <span className="checkin-amount">{b.variable && !hidden ? 'about ' : ''}{amount(b.amount)}</span>
                <span className="review-row-detail">{dayWords(b.date)}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <p className="review-lede">Private purchases are left out.</p>
    </>
  );
}

function Ahead({ ahead }) {
  const { trips } = ahead;
  const empty = !trips.length && !ahead.nights.length && !ahead.events.length;
  return (
    <>
      {trips.map((t) => (
        <Link key={`${t.name}-${t.start}`} to="/trip" className="review-aside" data-for="trip">
          <Icon name="trip" /> {t.name} {t.when}
        </Link>
      ))}
      {(ahead.nights.length > 0 || ahead.events.length > 0) && (
        <ul className="review-list">
          {ahead.nights.map((n) => (
            <Row key={`n-${n.date}`} section="dining" title={n.name} day={n.day}
              detail={n.status === 'confirmed' ? 'Confirmed' : ''} />
          ))}
          {ahead.events.map((e, i) => <Row key={`e-${e.date}-${i}`} section="city" title={e.title} day={e.day} detail={e.venue} />)}
        </ul>
      )}
      {empty && <Empty>Nothing planned yet. Date Night has free evenings to fill.</Empty>}
    </>
  );
}

function Someday({ someday }) {
  return (
    <>
      <h3 className="review-sub">Recipes to try{someday.recipes_total ? ` · ${someday.recipes_total}` : ''}</h3>
      {someday.recipes.length ? (
        <ul className="review-list">{someday.recipes.map((t) => <Row key={t} section="kitchen" title={t} />)}</ul>
      ) : <Empty>No recipes waiting to be tried.</Empty>}
      <h3 className="review-sub">Starred, nothing planned{someday.restaurants_total ? ` · ${someday.restaurants_total}` : ''}</h3>
      {someday.restaurants.length ? (
        <ul className="review-list">{someday.restaurants.map((n) => <Row key={n} section="dining" title={n} />)}</ul>
      ) : <Empty>Every starred restaurant has a night planned.</Empty>}
    </>
  );
}

export default function Review() {
  const [data, setData] = useState(null);
  const [money, setMoney] = useState(null);
  const [error, setError] = useState('');
  const [moneyError, setMoneyError] = useState('');
  const [busy, setBusy] = useState(false);
  const [changing, setChanging] = useState(false);
  const hidden = useMoneyHidden();

  const load = useCallback(async () => {
    try {
      const answer = await reviewApi.get();
      setData(answer);
      setError('');
      // Money on its own: the lists still show when it can't be read, and the card says so.
      try {
        setMoney(await moneyApi.get(`/check-in?start=${answer.week.from}&end=${answer.week.to}`));
        setMoneyError('');
      } catch (err) {
        setMoney(null);
        setMoneyError(words(err, 'Could not reach the server.'));
      }
    } catch (err) {
      setError(words(err, 'Could not reach the server.'));
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const finish = () => {
    setBusy(true);
    setError('');
    reviewApi.finish().then(setData, (err) => setError(words(err, 'Could not save that. Try again.')))
      .finally(() => setBusy(false));
  };

  // The goal targets save as they change; the strip shows the change at once.
  const setTarget = (id, target) => {
    setData((d) => d && { ...d, goals: d.goals.map((g) => (g.id === id ? { ...g, target, met: g.count >= target } : g)) });
    reviewApi.setGoal(id, target).then(setData, async (err) => {
      await load();
      setError(words(err, 'Could not save the goal.'));
    });
  };

  const unread = Object.keys(data?.errors || {}).map((id) => SECTION_NAME[id] || id);

  return (
    <div className="review">
      <PullToRefresh onRefresh={load} />
      <header className="review-head">
        <h1 tabIndex={-1}>Weekly check-in</h1>
        {data && <p className="review-week">{data.week.label}</p>}
      </header>

      {error && <p className="review-error" role="alert">{error}</p>}
      {!data && !error && <p className="review-empty" aria-busy="true">Gathering the week…</p>}

      {data && (
        <section className="review-step" aria-labelledby="checkin-title">
          <h2 id="checkin-title">Your money</h2>
          {moneyError && (
            <div role="alert" className="checkin-failed">
              <p className="review-error">Money couldn’t be read, so there are no figures. {moneyError}</p>
              <button type="button" className="btn" onClick={load}>Try again</button>
            </div>
          )}
          {!money && !moneyError && <p className="review-empty" aria-busy="true">Reading Money…</p>}
          {money && !money.connected && <p className="review-empty">No bank is connected yet. <Link to="/money#settings">Connect one in Money</Link>.</p>}
          {money?.connected && <MoneyFigures money={money} week={data.week} today={data.today} hidden={hidden} />}
          {data.done ? (
            <p className="checkin-done" role="status"><Icon name="check" /> Done for {data.week.label}</p>
          ) : money && (
            <div className="review-actions">
              <button type="button" className="btn btn-primary" disabled={busy} aria-busy={busy || undefined} onClick={finish}>Done</button>
            </div>
          )}
        </section>
      )}

      {data && (
        <div className="review-goals">
          <GoalsStrip goals={data.goals} onTarget={changing ? setTarget : null} />
          <button type="button" className="review-link-button" aria-expanded={changing}
            onClick={() => setChanging((c) => !c)}>
            {changing ? 'Done changing goals' : 'Change goals'}
          </button>
        </div>
      )}

      {data && unread.length > 0 && (
        <p className="review-error" role="alert">{unread.join(' and ')} couldn’t be read, so what is below may be incomplete.</p>
      )}
      {data && (
        <>
          <Fold id="review:ahead" title="Look ahead five weeks" defaultOpen={false} className="review-step">
            <Ahead ahead={data.ahead} />
          </Fold>
          <Fold id="review:someday" title="Someday" defaultOpen={false} className="review-step">
            <Someday someday={data.someday} />
          </Fold>
        </>
      )}
    </div>
  );
}
