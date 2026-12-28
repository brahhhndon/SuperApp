import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  DndContext, PointerSensor, useDraggable, useDroppable, useSensor, useSensors,
} from '@dnd-kit/core';
import { CSS } from '@dnd-kit/utilities';
import { api } from '../api.js';
import { fetchWeekStrip } from '../../../shared/api.js';
import Fold from '../../../shared/Fold.jsx';
import { useLocalDay } from '../../../shared/store/clock.js';
import { useBackOnline } from '../../../shared/store/status.js';
import { twelveHour } from '../../../shared/time.js';
import { DAY_NAMES, LATELY_DAYS, dinnerCandidates, isQuick, suggestWeeknights, weekSeed } from '../suggest.js';
import { computeCoverage } from '../utils.js';
import { addDays, iso, midday, weekStart, weekWindow } from '../week.js';
import './week-tab-next.css';

/**
 * What is being cooked this week, and what has to be bought for it.
 *
 * This week is today and the six days after it, so a Sunday plans the week
 * ahead. The days since Monday are folded away above it.
 *
 * The cook log was always retrospective — it records a meal after it happened —
 * so dining could plan a night out and kitchen could only remember a night in.
 *
 * The shopping list is why the plan is worth keeping. The pantry already knew
 * what was on hand and the matcher already decided whether an ingredient line
 * was covered by it; that machinery existed and only ever decorated a
 * suggestion card. Pointed at a week of planned meals it answers the question
 * the app is actually for.
 */

function formatDiningLabel(stripDay) {
  if (stripDay.dining_locked) return 'Busy';
  const timeText = stripDay.dining_time ? twelveHour(stripDay.dining_time) : '';
  return [timeText, stripDay.dining_label].filter(Boolean).join(' · ') || 'Date Night';
}

function formatTripLabel(stripDay) {
  const stops = stripDay.trip_stops;
  if (stops > 0) return `Trip · ${stops} ${stops === 1 ? 'stop' : 'stops'}`;
  return 'Trip day';
}

function formatEventLabel(stripDay) {
  const count = stripDay.event_count || 1;
  return `${count} NYC event${count === 1 ? '' : 's'}`;
}

/** The calendar weeks that cover `from` to `to`, as one: the server answers Monday to Sunday. */
async function readStrips(from, to) {
  const weeks = [...new Set([from, to].map((day) => iso(weekStart(midday(day)))))];
  const strips = await Promise.all(weeks.map((day) => fetchWeekStrip(day)));
  if (!strips.every(Boolean)) return null;
  return {
    days: strips.flatMap((s) => (Array.isArray(s.days) ? s.days : [])),
    errors: Object.assign({}, ...strips.map((s) => s.errors)),
  };
}

export default function WeekTab({ recipes, pantry = {}, onOpenRecipe, onOpenList, toast }) {
  const [offset, setOffset] = useState(0);
  const [planned, setPlanned] = useState([]);
  const [list, setList] = useState(null);
  const [listError, setListError] = useState('');
  const [stripDays, setStripDays] = useState([]);
  const [stripError, setStripError] = useState('');
  const [readFor, setReadFor] = useState('');      // the week (its first day) on screen is the answer for
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(null);      // the date being added to, and the day it was begun
  const [shelfOpen, setShelfOpen] = useState(false);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 8 } }),
  );

  // Moves on at midnight while the screen stays open.
  const today = useLocalDay();
  // Suggestions are for the day they were made: after midnight one would be for a day that is over.
  const [suggested, setSuggested] = useState({ on: '', items: null });
  const proposal = suggested.on === today ? suggested.items : null;
  const setProposal = (next) => setSuggested((prev) => ({ on: today, items: typeof next === 'function' ? next(prev.items) : next }));
  const start = useMemo(() => midday(weekWindow(offset, midday(today)).start), [offset, today]);

  // `addDays`, not `start + i * 86400000`. A week containing a DST transition
  // has a 23- or 25-hour day in it, and stepping by elapsed milliseconds either
  // repeats a date or skips one.
  const days = useMemo(
    () => Array.from({ length: 7 }, (_, i) => addDays(start, i)),
    [start],
  );
  // The days of this calendar week that are over; none on a Monday.
  const earlier = useMemo(() => {
    if (offset !== 0) return [];
    const monday = weekStart(start);
    return Array.from({ length: (start.getDay() + 6) % 7 }, (_, i) => addDays(monday, i));
  }, [offset, start]);

  // Only the newest read is drawn: an Undo pressed while the week was still being
  // read again would otherwise be painted over by the older answer.
  const reading = useRef(0);
  const load = useCallback(async () => {
    const mine = ++reading.current;
    const from = iso(days[0]);
    const to = iso(days[6]);
    let stripFailed = false;
    let listFailed = '';
    // Whole calendar weeks, though only some days show: this device keeps each answer by
    // its address, and one that moved on every day left the week empty offline each morning.
    const monday = weekStart(days[0]);
    try {
      const [meals, shopping, strip] = await Promise.all([
        api.listPlanned(iso(monday), iso(addDays(monday, 13))),
        api.shoppingList(from, to).catch((err) => {
          listFailed = err.message || 'try again';
          return null;
        }),
        readStrips(iso(monday), iso(addDays(monday, 13))).catch(() => {
          stripFailed = true;
          return null;
        }),
      ]);
      if (mine !== reading.current) return;
      setPlanned(meals || []);
      setList(shopping);
      setListError(listFailed);
      setReadFor(from);
      setStripDays(Array.isArray(strip?.days) ? strip.days : []);
      if (stripFailed || !strip) {
        setStripError('Date Night and Trip availability could not be read — weeknight suggestions are paused.');
      } else if (strip.errors?.dining || strip.errors?.trip) {
        const missing = [];
        if (strip.errors.dining) missing.push('Date Night');
        if (strip.errors.trip) missing.push('Trip');
        setStripError(`${missing.join(' and ')} could not be read — weeknight suggestions are paused so those nights are not overwritten.`);
      } else {
        setStripError('');
      }
    } catch (err) {
      if (mine === reading.current) toast?.(err.message || 'Could not read the week');
    }
  }, [days, toast]);

  useEffect(() => { load(); }, [load]);
  useBackOnline(load);
  // The week on screen now, for what reads it after a change. An Undo tapped after moving to
  // another week read the week it was made in and drew that one (review, Dec 24 2026).
  const latest = useRef(load);
  useEffect(() => { latest.current = load; }, [load]);
  const reload = () => latest.current();
  const weekShown = useRef('');
  useEffect(() => { weekShown.current = iso(days[0]); }, [days]);

  const plan = async (date, body) => {
    setBusy(true);
    try {
      await api.planMeal({ date, ...body });
      setAdding(null);
      await reload();
    } catch (err) {
      toast?.(err.message || 'Could not plan that');
    } finally {
      setBusy(false);
    }
  };

  // Put back as it was: its day, recipe, servings and note. A new row, since the
  // old one is gone (from Notion's This Week too). A failure is thrown to the toast, which
  // offers the Undo again.
  const replan = async (meal) => {
    setBusy(true);
    try {
      await api.planMeal({
        date: meal.date, recipeId: meal.recipeId || undefined, title: meal.title,
        note: meal.note || undefined, servings: meal.servings ?? undefined,
      });
      await reload();
    } finally {
      setBusy(false);
    }
  };

  // Off the day at once, with Undo; back on it if the server says no.
  const unplan = async (meal) => {
    setBusy(true);
    setPlanned((all) => all.filter((m) => m.id !== meal.id));
    try {
      await api.unplanMeal(meal.id);
      toast?.(`Removed ${meal.title}`, { label: 'Undo', run: () => replan(meal) });
    } catch (err) {
      toast?.(err.message || 'Could not remove that');
    }
    await reload();
    setBusy(false);
  };

  // How many it is for. The List scales the meal's ingredients by it, and
  // Notion's This Week has the same Servings column.
  const setServings = async (meal, value) => {
    setBusy(true);
    try {
      const changed = await api.patchPlanned(meal.id, { servings: value === '' ? null : Number(value) });
      setPlanned((all) => all.map((m) => (m.id === meal.id ? { ...m, ...changed } : m)));
    } catch (err) {
      toast?.(err.message || 'Could not change the servings');
    } finally {
      setBusy(false);
    }
  };

  const makes = useMemo(() => Object.fromEntries((recipes || []).map((r) => [r.id, r.servings])), [recipes]);

  const byDate = useMemo(() => {
    const map = {};
    for (const meal of planned) (map[meal.date] ||= []).push(meal);
    return map;
  }, [planned]);

  const stripByDate = useMemo(() => {
    const map = {};
    for (const d of stripDays) {
      if (d?.date) map[d.date] = d;
    }
    return map;
  }, [stripDays]);

  const dinners = useMemo(() => dinnerCandidates(recipes, pantry), [recipes, pantry]);
  const shelfRecipes = useMemo(() => dinners.slice(0, 8), [dinners]);

  const weekOver = iso(days[6]) < today;

  // None left is null, not Monday: "Plan" put the dinner on a day already gone, or on
  // one that was full. Any day can still be picked by hand.
  const firstOpenDate = useMemo(() => {
    const open = days.find((day) => {
      const date = iso(day);
      if (date < today) return false;
      const strip = stripByDate[date];
      return !(byDate[date]?.length) && !strip?.has_dining && !strip?.has_trip && !strip?.has_block;
    });
    return open ? iso(open) : null;
  }, [days, byDate, stripByDate, today]);

  const openSuggestions = async () => {
    if (stripError) return;
    const week = iso(days[0]);
    setBusy(true);
    let recent = [];
    try {
      const before = await api.listPlanned(iso(addDays(days[0], -LATELY_DAYS)), iso(addDays(days[0], -1)));
      recent = (before || []).map((m) => m.recipeId).filter(Boolean);
    } catch { /* suggestions without it are still suggestions */ }
    setBusy(false);
    // Moved to another week meanwhile: these are not its nights.
    if (weekShown.current !== week) return;
    setProposal(suggestWeeknights({ days, byDate, stripByDate, recipes, pantry, seed: weekSeed(days[0]), today, recent }));
  };

  const shuffleSuggestedDay = (date) => {
    setProposal((prev) => {
      if (!prev?.length) return prev;
      const usedElsewhere = new Set(
        prev.filter((item) => item.date !== date).map((item) => item.recipe.id),
      );
      const allCandidates = dinnerCandidates(recipes, pantry);
      const available = allCandidates.filter((r) => !usedElsewhere.has(r.id));
      const quick = available.filter((r) => isQuick(r));
      const choices = quick.length > 1 ? quick : available.length > 0 ? available : allCandidates;
      if (choices.length <= 1) return prev;
      const current = prev.find((item) => item.date === date)?.recipe;
      const idx = choices.findIndex((r) => r.id === current?.id);
      const next = choices[(idx + 1) % choices.length];
      return prev.map((item) => (item.date === date ? { ...item, recipe: next } : item));
    });
  };

  // Each one taken off leaves the list, so an Undo tried again asks only for the rest.
  const unplanAll = async (ids) => {
    try {
      while (ids.length) {
        await api.unplanMeal(ids[0]);
        ids.shift();
      }
    } finally {
      await reload();
    }
  };

  const acceptProposal = async () => {
    if (!proposal?.length) return;
    setBusy(true);
    const createdIds = [];
    try {
      for (const item of proposal) {
        const created = await api.planMeal({ date: item.date, recipeId: item.recipe.id, title: item.recipe.title });
        if (created?.id != null) createdIds.push(created.id);
      }
      setProposal(null);
      await reload();
      toast?.(
        `Planned ${createdIds.length} dinner${createdIds.length === 1 ? '' : 's'}`,
        createdIds.length ? { label: 'Undo', run: () => unplanAll(createdIds) } : null,
      );
    } catch (err) {
      if (createdIds.length) {
        await reload();
        toast?.(
          `Planned ${createdIds.length} before an error: ${err.message || 'stopped early'}`,
          { label: 'Undo', run: () => unplanAll(createdIds) },
        );
      } else {
        toast?.(err.message || 'Could not accept suggested plan');
      }
    } finally {
      setBusy(false);
    }
  };

  const handleDragEnd = (event) => {
    const { active, over } = event;
    if (!active || !over) return;
    const recipeId = active.data?.current?.recipeId ?? active.id;
    const recipe = (recipes || []).find((r) => r.id === recipeId);
    const date = String(over.id);
    if (recipe && days.some((d) => iso(d) === date)) {
      plan(date, { recipeId: recipe.id, title: recipe.title });
    }
  };

  const shiftWeek = (delta) => {
    setProposal(null);
    setAdding(null);
    // Another week's meals, list and busy nights are not this one's while it is read,
    // or after its read fails.
    setPlanned([]);
    setList(null);
    setListError('');
    setStripDays([]);
    setStripError('');
    setOffset((o) => o + delta);
  };

  const dayCell = (day) => {
    const date = iso(day);
    const meals = byDate[date] || [];
    const stripDay = stripByDate[date];
    const hasContext = Boolean(stripDay?.has_dining || stripDay?.has_trip || stripDay?.has_event);
    return (
      <DroppableDay key={date} date={date} className={`weekday${date === today ? ' today' : ''}`}>
        <h4>
          {DAY_NAMES[(day.getDay() + 6) % 7]}
          <span className="daynum">{day.getDate()}</span>
        </h4>

        {hasContext && (
          <div className="week-context">
            {stripDay.has_dining && (
              <span className={`week-ctx-chip ${stripDay.dining_locked ? 'is-busy' : 'is-dining'}`}>
                {formatDiningLabel(stripDay)}
              </span>
            )}
            {stripDay.has_trip && (
              <span className="week-ctx-chip is-trip">{formatTripLabel(stripDay)}</span>
            )}
            {stripDay.has_event && (
              <span className="week-ctx-chip is-event">{formatEventLabel(stripDay)}</span>
            )}
          </div>
        )}

        {meals.map((meal) => (
          <div className="weekmeal" key={meal.id}>
            {meal.recipeId ? (
              <button type="button" className="linkish"
                      onClick={() => onOpenRecipe(meal.recipeId)}>
                {meal.title}
              </button>
            ) : (
              <span>{meal.title}</span>
            )}
            {meal.recipeId && (
              <Servings meal={meal} makes={makes[meal.recipeId]} busy={busy}
                onChange={(value) => setServings(meal, value)} />
            )}
            <button type="button" className="weekx" aria-label={`Remove ${meal.title}`}
                    disabled={busy} onClick={() => unplan(meal)}>×</button>
          </div>
        ))}

        {adding?.date === date ? (
          <AddMeal
            recipes={recipes}
            busy={busy}
            onCancel={() => setAdding(null)}
            onAdd={(body) => plan(date, body)}
          />
        ) : (
          <button type="button" className="weekadd" onClick={() => setAdding({ date, on: today })}>
            + add
          </button>
        )}
      </DroppableDay>
    );
  };

  // A meal being typed at midnight keeps its day where it was, not in the fold with the days that are over.
  const held = adding && adding.date >= adding.on && !days.some((d) => iso(d) === adding.date) ? adding.date : null;
  const folded = earlier.filter((d) => iso(d) !== held);

  return (
    <div className="weektab">
      <div className="weekhead">
        <div className="weekhead-nav">
          <button type="button" className="btn btn-icon" onClick={() => shiftWeek(-1)} aria-label="Previous week">‹</button>
          <strong>
            {offset === 0 ? 'This week' : offset === 1 ? 'Next week'
              : `Week of ${days[0].toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}`}
          </strong>
          <button type="button" className="btn btn-icon" onClick={() => shiftWeek(1)} aria-label="Next week">›</button>
        </div>
        <div className="weekhead-actions">
          <button
            type="button"
            className="btn week-suggest-btn"
            onClick={openSuggestions}
            disabled={busy || weekOver || readFor !== iso(days[0]) || !(recipes && recipes.length) || Boolean(stripError)}
          >
            Suggest weeknights
          </button>
          <button
            type="button"
            className="btn week-shelf-toggle"
            aria-expanded={shelfOpen}
            onClick={() => setShelfOpen((v) => !v)}
          >
            Quick-plan shelf
          </button>
        </div>
      </div>

      {stripError && (
        <p className="week-strip-error" role="alert">
          {stripError}
        </p>
      )}

      {proposal !== null && (
        <section className="week-suggest-bar" aria-label="Suggested weeknights">
          <div className="week-suggest-head">
            <h3 className="week-suggest-title">Suggested weeknights</h3>
            <div className="week-suggest-actions">
              {proposal.length > 0 && (
                <button type="button" className="btn btn-primary" disabled={busy} onClick={acceptProposal}>
                  Accept plan
                </button>
              )}
              <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => setProposal(null)}>
                Dismiss
              </button>
            </div>
          </div>
          {proposal.length === 0 ? (
            <p className="week-suggest-empty">
              {dinners.length === 0
                ? 'No dinner recipes available to suggest.'
                : 'No open weeknights in these seven days: each has a meal, Date Night, a trip or something else on.'}
            </p>
          ) : (
            <ul className="week-suggest-list">
              {proposal.map((item) => (
                <li key={item.date} className="week-suggest-item">
                  <span className="week-suggest-day">{item.dayName} {item.dayNum}</span>
                  <span className="week-suggest-recipe">{item.recipe.title}</span>
                  <button
                    type="button"
                    className="btn week-suggest-shuffle"
                    disabled={busy || dinners.length <= 1}
                    aria-label={`Shuffle ${item.dayName}`}
                    onClick={() => shuffleSuggestedDay(item.date)}
                  >
                    Shuffle
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <DndContext sensors={sensors} onDragEnd={handleDragEnd}>
        <div className="week-planner-body">
          {folded.length > 0 && (
            <Fold id="kitchen:earlier-days" level={3} className="week-earlier" title="Earlier this week" defaultOpen={false}
              count={folded.reduce((n, d) => n + (byDate[iso(d)]?.length || 0), 0) || null}>
              <div className="weekgrid">{folded.map(dayCell)}</div>
            </Fold>
          )}
          <div className="weekgrid">
          {[...(held ? [midday(held)] : []), ...days].map(dayCell)}
          </div>

          {shelfOpen && (
            <section className="week-shelf" aria-label="Quick-plan shelf">
              <div className="week-shelf-head">
                <h3 className="week-shelf-title">Quick-plan shelf</h3>
                <span className="week-shelf-hint">Drag onto a day or pick a day to plan</span>
              </div>
              {shelfRecipes.length === 0 ? (
                <p className="emptyhint">Add dinner recipes to your box to quick-plan from here.</p>
              ) : (
                <div className="week-shelf-list">
                  {shelfRecipes.map((r) => (
                    <ShelfCard
                      key={`${r.id}:${firstOpenDate}`}
                      recipe={r}
                      days={days}
                      defaultDate={firstOpenDate}
                      busy={busy}
                      pantry={pantry}
                      onPlan={(date) => plan(date, { recipeId: r.id, title: r.title })}
                    />
                  ))}
                </div>
              )}
            </section>
          )}
        </div>
      </DndContext>

      {listError && <p className="emptyhint">Could not count the shopping list: {listError}</p>}
      {list && (
        /* The list itself is the List tab now: checked off on both phones,
           amounts added up, by aisle. This says how much there is and goes
           there. */
        <Fold id="kitchen:shopping-list" level={3} className="shoplist" title="Shopping list"
          aside={<span className="shopaside"><span className="ct">{list.items.length}</span></span>}>
          {list.items.length === 0 ? (
            <p className="emptyhint">
              {list.meals === 0
                ? 'Nothing planned yet. Add a meal above and the list builds itself.'
                : 'Everything these meals need is already in the pantry.'}
            </p>
          ) : (
            <p className="shopsummary">
              {list.items.length} thing{list.items.length === 1 ? '' : 's'} to buy for these meals
              {list.alreadyHave > 0 && `, and ${list.alreadyHave} more already in the pantry`}.
            </p>
          )}
          {list.withoutRecipe.length > 0 && (
            <p className="emptyhint">
              No ingredients for {list.withoutRecipe.join(', ')} — planned as an idea
              rather than a recipe.
            </p>
          )}
          {onOpenList && list.items.length > 0 && (
            <button type="button" className="btn shopopen" onClick={() => onOpenList(offset)}>
              Open the list
            </button>
          )}
        </Fold>
      )}
    </div>
  );
}

function DroppableDay({ date, className, children }) {
  const { isOver, setNodeRef } = useDroppable({ id: date });
  return (
    <div ref={setNodeRef} className={`${className}${isOver ? ' is-drop-over' : ''}`}>
      {children}
    </div>
  );
}

function ShelfCard({ recipe, days, defaultDate, busy, pantry, onPlan }) {
  const [selectedDate, setSelectedDate] = useState(defaultDate || '');
  // Nothing open is no day chosen, never the week's first.
  const activeDate = days.some((d) => iso(d) === selectedDate) ? selectedDate : (defaultDate || '');
  const coverage = computeCoverage(recipe, pantry);
  const { listeners, setNodeRef, transform, isDragging } = useDraggable({
    id: `shelf-${recipe.id}`,
    data: { recipeId: recipe.id },
  });
  const style = transform ? { transform: CSS.Translate.toString(transform) } : undefined;

  return (
    <div
      ref={setNodeRef}
      style={style}
      className={`week-shelf-card${isDragging ? ' is-dragging' : ''}`}
    >
      <div className="week-shelf-card-top">
        <button
          type="button"
          className="week-shelf-grip"
          tabIndex={-1}
          aria-hidden="true"
          {...listeners}
        >
          ⠿
        </button>
        <div className="week-shelf-meta">
          <span className="week-shelf-name">{recipe.title}</span>
          {(recipe.fav || coverage) && (
            <span className="week-shelf-sub">
              {recipe.fav ? '★ Favorite' : ''}
              {recipe.fav && coverage ? ' · ' : ''}
              {coverage ? `${coverage.pct}% pantry` : ''}
            </span>
          )}
        </div>
      </div>
      <div className="week-shelf-controls">
        <label className="week-shelf-day-label">
          <span className="visually-hidden">Add to day for {recipe.title}</span>
          <select
            className="week-shelf-select"
            value={activeDate}
            disabled={busy}
            onChange={(e) => setSelectedDate(e.target.value)}
          >
            {!activeDate && <option value="">Pick a day</option>}
            {days.map((day) => {
              const d = iso(day);
              const name = DAY_NAMES[(day.getDay() + 6) % 7];
              return (
                <option key={d} value={d}>
                  {name} {day.getDate()}
                </option>
              );
            })}
          </select>
        </label>
        <button
          type="button"
          className="btn week-shelf-plan"
          disabled={busy || !activeDate}
          onClick={() => onPlan(activeDate)}
        >
          Plan
        </button>
      </div>
    </div>
  );
}

/** Pick a recipe, or type what you feel like. Both are first-class. */
function AddMeal({ recipes, busy, onAdd, onCancel }) {
  const [text, setText] = useState('');
  // Blank is "as the recipe makes"; a number scales the List for this meal.
  const [servings, setServings] = useState('');
  const withServings = (body) => onAdd(servings ? { ...body, servings: Number(servings) } : body);
  const matches = useMemo(() => {
    const q = text.trim().toLowerCase();
    if (!q) return [];
    return recipes.filter((r) => r.title.toLowerCase().includes(q)).slice(0, 5);
  }, [recipes, text]);

  return (
    <div className="weekadding">
      {/* A placeholder is not an accessible name: it is announced
          inconsistently and disappears the moment you type. The visible label
          is the placeholder; the real one is here. */}
      <label>
        <span className="visually-hidden">Recipe or idea to plan</span>
        <input
          autoComplete="off"
          // The field appears because Add was just pressed; focus belongs in it.
          // eslint-disable-next-line jsx-a11y/no-autofocus
          autoFocus
          value={text}
          placeholder="Recipe or idea…"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') onCancel();
            if (e.key === 'Enter' && text.trim()) withServings({ title: text.trim() });
          }}
        />
      </label>
      <label className="weekservings">
        <span>Servings</span>
        <select value={servings} onChange={(e) => setServings(e.target.value)}>
          <option value="">As the recipe makes</option>
          {SERVING_CHOICES.map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
      {matches.map((r) => (
        <button key={r.id} type="button" className="weekmatch" disabled={busy}
                onClick={() => withServings({ recipeId: r.id })}>
          {r.title}
        </button>
      ))}
      {text.trim() && (
        <button type="button" className="weekmatch idea" disabled={busy}
                onClick={() => withServings({ title: text.trim() })}>
          Plan “{text.trim()}” as an idea
        </button>
      )}
    </div>
  );
}

const SERVING_CHOICES = Array.from({ length: 12 }, (_, i) => i + 1);

/** How many a planned meal is for, beside its name. Blank is as the recipe makes. */
function Servings({ meal, makes, busy, onChange }) {
  const label = makes ? `Serves ${makes}` : 'As written';
  return (
    <label className="weekserves">
      <span className="visually-hidden">Servings for {meal.title}</span>
      <select value={meal.servings ?? ''} disabled={busy} onChange={(e) => onChange(e.target.value)}>
        <option value="">{label}</option>
        {SERVING_CHOICES.map((n) => <option key={n} value={n}>For {n}</option>)}
      </select>
    </label>
  );
}
