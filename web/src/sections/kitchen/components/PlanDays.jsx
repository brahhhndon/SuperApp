import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api.js';
import { useLocalDay } from '../../../shared/store/clock.js';
import { useBusy } from '../../../shared/useBusy.js';
import { readStrips } from '../strips.js';
import { DAY_NAMES } from '../suggest.js';
import { addDays, iso, midday } from '../week.js';
import './plan-days.css';

/** What is on that evening already, a few words each. A day stays free to choose: it is only said. */
function alreadyOn(meals, strip) {
  const on = meals.map((m) => m.title);
  if (strip?.has_dining) on.push(strip.dining_locked ? 'Busy' : 'Date Night');
  if (strip?.has_trip) on.push('Trip');
  return !on.length && strip?.has_block ? ['Busy'] : on;
}

/**
 * The next seven days, to put this recipe on one with a tap (docs/specs/recipe-box.md, Week).
 * `onPlanned` runs after a change: This week may be open underneath.
 * It took six taps and typing the name again on This week (usability review, Dec 27 2026).
 */
export default function PlanDays({ recipe, onPlanned }) {
  const today = useLocalDay();
  const days = useMemo(() => Array.from({ length: 7 }, (_, i) => addDays(midday(today), i)), [today]);
  const [meals, setMeals] = useState([]);
  const [strips, setStrips] = useState([]);
  const [unread, setUnread] = useState(false);
  const [done, setDone] = useState(null);            // { id, day } once planned
  const [failed, setFailed] = useState('');
  const { busy, run, props } = useBusy();
  // Under the days, which can end where the sheet does: what a tap did was said off the screen.
  const said = useRef(null);
  useEffect(() => {
    if (done || failed) said.current?.scrollIntoView?.({ block: 'nearest' });
  }, [done, failed]);

  useEffect(() => {
    let live = true;
    const from = iso(days[0]);
    const to = iso(days[6]);
    // Drawn as it arrives, under anything planned here meanwhile: a tap before the calendar
    // answered was painted over, and the day looked free again.
    const readMeals = api.listPlanned(from, to).then((read) => {
      if (live) setMeals((here) => [...(read || []), ...here.filter((m) => m.here && !read?.some((r) => r.id === m.id))]);
    });
    Promise.allSettled([readMeals, readStrips(from, to)]).then(([planned, strip]) => {
      if (!live) return;
      if (strip.value) setStrips(strip.value.days);
      const missing = strip.value?.errors || {};
      setUnread(planned.status === 'rejected' || !strip.value || Boolean(missing.dining || missing.trip));
    });
    return () => { live = false; };
  }, [days]);

  const plan = (date, day) => run(date, async () => {
    setFailed('');
    try {
      const meal = await api.planMeal({ date, recipeId: recipe.id, title: recipe.title });
      setMeals((all) => [...all, { ...meal, date, here: true }]);
      setDone({ id: meal.id, day });
      onPlanned?.();
    } catch (err) {
      setFailed(`Not planned: ${err?.message || 'try again'}`);
    }
  });
  const undo = () => run('undo', async () => {
    setFailed('');
    try {
      await api.unplanMeal(done.id);
      setMeals((all) => all.filter((m) => m.id !== done.id));
      setDone(null);
      onPlanned?.();
    } catch (err) {
      setFailed(`Could not undo that: ${err?.message || 'try again'}`);
    }
  });

  return (
    <div className="plan-days" role="group" aria-label={`Plan ${recipe.title}`}>
      <ul>
        {days.map((day, i) => {
          const date = iso(day);
          const name = i === 0 ? 'Today' : `${DAY_NAMES[(day.getDay() + 6) % 7]} ${day.getDate()}`;
          const there = meals.filter((m) => m.date === date);
          const already = there.some((m) => m.recipeId === recipe.id);
          const on = alreadyOn(there, strips.find((s) => s.date === date));
          return (
            <li key={date}>
              <button type="button" className="btn plan-day" aria-disabled={already || undefined}
                onClick={() => { if (!already) plan(date, name); }} {...props(date)}>
                <span>{name}</span>{' '}
                {on.map((what, n) => <Fragment key={n}>{n > 0 && ' '}<span className="plan-day-on">{what}</span></Fragment>)}
              </button>
            </li>
          );
        })}
      </ul>
      {unread && <p className="emptyhint">Could not read everything that is on these days, so check before you plan.</p>}
      <div ref={said} className="plan-days-said">
        <p className="plan-days-done" role="status">
          {done && <>Planned for {done.day === 'Today' ? 'today' : done.day}.{' '}
            <button type="button" className="btn btn-ghost" onClick={undo} {...props('undo')}>{busy === 'undo' ? 'Undoing…' : 'Undo'}</button></>}
        </p>
        {failed && <p className="cooklog-error" role="alert">{failed}</p>}
      </div>
    </div>
  );
}
