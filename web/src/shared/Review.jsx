import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router';
import { ApiError, review as reviewApi } from './api.js';
import { GoalsStrip } from './Goals.jsx';
import Icon from './Icon.jsx';
import PullToRefresh from './PullToRefresh.jsx';
import { useHashTab } from './SectionTabs.jsx';
import './review.css';

/**
 * The Sunday weekly review (docs/specs/today.md, "Weekly review and goals").
 *
 * One guided screen, a step at a time, the way the spec orders it: empty the
 * inbox, look back at last week, look ahead five weeks, browse the someday
 * lists. About ten minutes, and optional: any step can be skipped, and a
 * skipped step comes back on Monday (server/review.py decides when it is
 * due). Nothing here edits a plan: every row links to the section that does
 * that properly, as Today does.
 *
 * The step is in the address (#inbox … #someday), so Back and a reload keep
 * your place.
 */

export const STEPS = [
  { id: 'inbox', title: 'Empty the inbox' },
  { id: 'back', title: 'Look back' },
  { id: 'ahead', title: 'Look ahead five weeks' },
  { id: 'someday', title: 'Someday' },
];
const IDS = [...STEPS.map((s) => s.id), 'done'];

const SECTION_ICON = { dining: 'dining', kitchen: 'food', city: 'city', trip: 'trip' };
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

function Inbox({ inbox }) {
  const { captures, needs } = inbox;
  const waiting = (needs.now || 0) + (needs.today || 0);
  return (
    <>
      <p className="review-lede">Things you captured and haven&rsquo;t filed, and anything that needs you.</p>
      {captures.length > 0 ? (
        <ul className="review-list">
          {captures.map((c) => (
            <li key={c.id} className="review-row">
              <Link to="/search#add" className="review-row-link">
                <Icon name="plus" />
                <span className="review-row-title">{c.title}</span>
                <span className="review-row-detail">{c.kind === 'note' ? 'Kept note' : 'Not saved yet'}</span>
              </Link>
            </li>
          ))}
        </ul>
      ) : <Empty>Nothing waiting to be filed.</Empty>}
      {waiting > 0 && (
        <Link to="/today" className="review-aside">
          <Icon name="bell" /> {waiting} {waiting === 1 ? 'thing needs' : 'things need'} you on Today
        </Link>
      )}
    </>
  );
}

function Back({ rows, week, goals }) {
  return (
    <>
      <p className="review-lede">What was planned for {week.label}.</p>
      {goals?.length > 0 && (
        <ul className="review-list" aria-label={`Goals for ${week.label}`}>
          {goals.map((g) => <li key={g.id} className="review-row"><span className="review-row-title">{g.line}</span></li>)}
        </ul>
      )}
      {rows.length ? <ul className="review-list">{rows.map((r, i) => <Row key={`${r.date}-${i}`} {...r} />)}</ul>
        : <Empty>Nothing was planned that week.</Empty>}
    </>
  );
}

function Ahead({ ahead }) {
  const trips = ahead.trips || (ahead.trip ? [ahead.trip] : []);     // `trip`: a copy saved before there could be two
  const empty = !trips.length && !ahead.nights.length && !ahead.events.length;
  return (
    <>
      <p className="review-lede">The next five weeks: trips, nights out and what you saved.</p>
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
      <p className="review-lede">Lists for one day: worth a look while you plan the week.</p>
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
  const [error, setError] = useState('');
  const [skipped, setSkipped] = useState([]);
  const [busy, setBusy] = useState(false);
  const [changing, setChanging] = useState(false);
  const [step, setStep] = useHashTab(IDS, { fallback: 'inbox' });

  const load = useCallback(() => reviewApi.get().then(
    (answer) => { setData(answer); setError(''); },
    (err) => setError(err instanceof ApiError ? err.message : 'Could not reach the server.'),
  ), []);
  useEffect(() => { load(); }, [load]);

  // Monday after a Sunday with skips: only the skipped steps, again.
  const carried = Boolean(data?.due && data.done?.skipped?.length);
  const walk = carried ? STEPS.filter((s) => data.done.skipped.includes(s.id)) : STEPS;
  const at = step === 'done' || walk.some((s) => s.id === step) ? step : walk[0].id;
  const index = walk.findIndex((s) => s.id === at);
  const current = walk[index];

  const finish = (skips) => {
    setBusy(true);
    reviewApi.finish(skips).then(
      (answer) => { setData(answer); setStep('done'); },
      (err) => setError(err instanceof ApiError ? err.message : 'Could not save that. Try again.'),
    ).finally(() => setBusy(false));
  };

  const advance = (skip) => {
    const skips = skip ? [...new Set([...skipped, current.id])] : skipped.filter((s) => s !== current.id);
    setSkipped(skips);
    if (index < walk.length - 1) setStep(walk[index + 1].id);
    else finish(skips.filter((s) => walk.some((w) => w.id === s)));
  };

  // The goal targets save as they change; the strip shows the change at once.
  const setTarget = (id, target) => {
    setData((d) => d && { ...d, goals: d.goals.map((g) => (g.id === id ? { ...g, target, met: g.count >= target } : g)) });
    reviewApi.setGoal(id, target).then((answer) => setData(answer), (err) => {
      setError(err instanceof ApiError ? err.message : 'Could not save the goal.');
      load();
    });
  };

  return (
    <div className="review">
      <PullToRefresh onRefresh={load} />
      <header className="review-head">
        <h1 tabIndex={-1}>Weekly review</h1>
        {data && <p className="review-week">{data.week.label} · about ten minutes</p>}
      </header>

      {error && <p className="review-error" role="alert">{error}</p>}
      {!data && !error && <p className="review-empty" aria-busy="true">Gathering the week…</p>}

      {data && (
        <div className="review-goals">
          <GoalsStrip goals={data.goals} onTarget={changing ? setTarget : null} />
          <button type="button" className="review-link-button" aria-expanded={changing}
            onClick={() => setChanging((c) => !c)}>
            {changing ? 'Done changing goals' : 'Change goals'}
          </button>
        </div>
      )}

      {data && current && (
        <section className="review-step" aria-labelledby="review-step-title">
          <p className="review-progress">
            {carried ? 'Carried from Sunday · ' : ''}Step {index + 1} of {walk.length}
            <span className="review-dots" aria-hidden="true">
              {walk.map((s, i) => <span key={s.id} className={i <= index ? 'is-on' : ''} />)}
            </span>
          </p>
          <h2 id="review-step-title">{current.title}</h2>
          {at === 'inbox' && <Inbox inbox={data.steps.inbox} />}
          {at === 'back' && <Back rows={data.steps.back} week={data.week} goals={data.week_goals} />}
          {at === 'ahead' && <Ahead ahead={data.steps.ahead} />}
          {at === 'someday' && <Someday someday={data.steps.someday} />}
          <div className="review-actions">
            {index > 0 && (
              <button type="button" className="btn review-back" aria-label="Previous step"
                onClick={() => setStep(walk[index - 1].id)}>
                <Icon name="back" />
              </button>
            )}
            <button type="button" className="btn" disabled={busy} onClick={() => advance(true)}>
              Skip for now
            </button>
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => advance(false)}>
              {index === walk.length - 1 ? 'Finish review' : 'Next'}
            </button>
          </div>
        </section>
      )}

      {data && at === 'done' && (
        <section className="review-step is-done" role="status">
          <h2><Icon name="check" /> Review done</h2>
          <p className="review-lede">
            {data.done?.skipped?.length
              ? `Skipped ${data.done.skipped.length === 1 ? 'one step' : `${data.done.skipped.length} steps`}: ${data.done.skipped.map((id) => STEPS.find((s) => s.id === id)?.title).join(', ')}. ${new Date(`${data.today}T12:00`).getDay() === 0 ? 'They come back tomorrow.' : ''}`
              : 'All four steps, for the week of ' + data.week.label + '.'}
          </p>
          <div className="review-actions">
            <button type="button" className="btn" onClick={() => { setSkipped([]); setStep('inbox'); }}>
              Go through it again
            </button>
            <Link to="/today" className="btn btn-primary">Back to Today</Link>
          </div>
        </section>
      )}
    </div>
  );
}
