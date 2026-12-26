import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  DndContext, PointerSensor, useDraggable, useDroppable, useSensor, useSensors,
} from '@dnd-kit/core';
import { CSS } from '@dnd-kit/utilities';
import { api } from '../api.js';
import { fetchWeekStrip } from '../../../shared/api.js';
import Fold from '../../../shared/Fold.jsx';
import { useBackOnline } from '../../../shared/store/status.js';
import { twelveHour } from '../../../shared/time.js';
import { computeCoverage } from '../utils.js';
import { addDays, iso, weekStart } from '../week.js';
import './week-tab-next.css';

/**
 * What is being cooked this week, and what has to be bought for it.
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

const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

function scoreRecipe(recipe, pantry) {
  return (computeCoverage(recipe, pantry)?.pct || 0)
    + (recipe.fav ? 25 : 0)
    + ((recipe.rating || 0) * 4);
}

function scoredCandidates(recipes, pantry) {
  return (recipes || [])
    .filter((r) => r && r.id && r.status !== 'Retired')
    .map((r) => ({ recipe: r, score: scoreRecipe(r, pantry) }))
    .sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      const byTitle = String(a.recipe.title || '').localeCompare(String(b.recipe.title || ''));
      return byTitle || String(a.recipe.id).localeCompare(String(b.recipe.id));
    })
    .map((entry) => entry.recipe);
}

function dinnerCandidates(recipes, pantry) {
  const dinners = (recipes || []).filter(
    (r) => r && r.id && r.status !== 'Retired' && (!r.cat || /dinner|main/i.test(r.cat)),
  );
  return scoredCandidates(dinners, pantry);
}

/**
 * Deterministically propose recipes for open weeknights (Mon–Fri) that have no
 * planned meal, no Date Night reservation (`!has_dining`), and no Trip day
 * (`!has_trip`), from `today` on: a dinner is not suggested for a night that is over.
 * Rotates cleanly when `seed` increments and avoids duplicates across the week. What was
 * planned lately (`recent`, recipe ids) comes last, so the same five dinners are not
 * suggested every week (review, Dec 24 2026).
 */
export function suggestWeeknights({ days, byDate, stripByDate, recipes, pantry, seed = 0, today = '', recent = [] }) {
  const pool = dinnerCandidates(recipes, pantry);
  if (!pool.length || !Array.isArray(days)) return [];

  const openDays = days.filter((day) => {
    const dow = (day.getDay() + 6) % 7;
    if (dow >= 5) return false;
    const date = iso(day);
    if (date < today) return false;
    if ((byDate?.[date]?.length || 0) > 0) return false;
    const strip = stripByDate?.[date];
    if (strip?.has_dining || strip?.has_trip) return false;
    return true;
  });

  if (!openDays.length) return [];

  const offset = ((seed % pool.length) + pool.length) % pool.length;
  const rotated = [...pool.slice(offset), ...pool.slice(0, offset)];

  const alreadyPlannedIds = new Set(
    Object.values(byDate || {})
      .flat()
      .map((m) => m?.recipeId)
      .filter(Boolean),
  );
  const lately = new Set(recent);
  const ordered = [
    ...rotated.filter((r) => !alreadyPlannedIds.has(r.id) && !lately.has(r.id)),
    ...rotated.filter((r) => !alreadyPlannedIds.has(r.id) && lately.has(r.id)),
    ...rotated.filter((r) => alreadyPlannedIds.has(r.id)),
  ];

  return openDays.slice(0, ordered.length).map((day, index) => ({
    date: iso(day),
    dayName: DAY_NAMES[(day.getDay() + 6) % 7],
    dayNum: day.getDate(),
    recipe: ordered[index],
  }));
}

/** How far to turn the pool for a week: a full week's dinners further each week. */
export function weekSeed(start) {
  return Math.round(Date.UTC(start.getFullYear(), start.getMonth(), start.getDate()) / (7 * 86400000)) * 5;
}
const LATELY_DAYS = 21;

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

export default function WeekTab({ recipes, pantry = {}, onOpenRecipe, onOpenList, toast }) {
  const [offset, setOffset] = useState(0);
  const [planned, setPlanned] = useState([]);
  const [list, setList] = useState(null);
  const [stripDays, setStripDays] = useState([]);
  const [stripError, setStripError] = useState('');
  const [readFor, setReadFor] = useState('');      // the week (its Monday) on screen is the answer for
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(null);      // the date being added to
  const [shelfOpen, setShelfOpen] = useState(false);
  const [proposal, setProposal] = useState(null);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 8 } }),
  );

  const start = useMemo(() => {
    const d = weekStart(new Date());
    d.setDate(d.getDate() + offset * 7);
    return d;
  }, [offset]);

  // `addDays`, not `start + i * 86400000`. A week containing a DST transition
  // has a 23- or 25-hour day in it, and stepping by elapsed milliseconds either
  // repeats a date or skips one.
  const days = useMemo(
    () => Array.from({ length: 7 }, (_, i) => addDays(start, i)),
    [start],
  );

  // Only the newest read is drawn: an Undo pressed while the week was still being
  // read again would otherwise be painted over by the older answer.
  const reading = useRef(0);
  const load = useCallback(async () => {
    const mine = ++reading.current;
    const from = iso(days[0]);
    const to = iso(days[6]);
    let stripFailed = false;
    try {
      const [meals, shopping, strip] = await Promise.all([
        api.listPlanned(from, to),
        api.shoppingList(from, to),
        fetchWeekStrip(from).catch(() => {
          stripFailed = true;
          return null;
        }),
      ]);
      if (mine !== reading.current) return;
      setPlanned(meals || []);
      setList(shopping);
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

  const today = iso(new Date());
  const weekOver = iso(days[6]) < today;

  // None left is null, not Monday: "Plan" put the dinner on a day already gone, or on
  // one that was full. Any day can still be picked by hand.
  const firstOpenDate = useMemo(() => {
    const open = days.find((day) => {
      const date = iso(day);
      if (date < today) return false;
      const strip = stripByDate[date];
      return !(byDate[date]?.length) && !strip?.has_dining && !strip?.has_trip;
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
      const choices = available.length > 0 ? available : allCandidates;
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
    // Another week's meals, list and busy nights are not this one's while it is read,
    // or after its read fails.
    setPlanned([]);
    setList(null);
    setStripDays([]);
    setStripError('');
    setOffset((o) => o + delta);
  };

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
                : 'No open weeknights to fill: the ones left already have meals, Date Night, or a trip.'}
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
          <div className="weekgrid">
          {days.map((day) => {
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

                {adding === date ? (
                  <AddMeal
                    recipes={recipes}
                    busy={busy}
                    onCancel={() => setAdding(null)}
                    onAdd={(body) => plan(date, body)}
                  />
                ) : (
                  <button type="button" className="weekadd" onClick={() => setAdding(date)}>
                    + add
                  </button>
                )}
              </DroppableDay>
            );
          })}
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
