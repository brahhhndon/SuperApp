import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { ApiError, dayLeft, fetchDay, fetchHome, fetchWeekStrip, review as reviewApi, weekStripLeft } from './api.js';
import Icon from './Icon.jsx';
import { GoalsStrip } from './Goals.jsx';
import { useSwipe } from './useSwipe.js';
import { markTodayReady } from './marks.js';
import PullToRefresh from './PullToRefresh.jsx';
import { twelveHour } from './time.js';
import { useArrangement } from './arrange.js';
import { useLocalDay, useNow } from './store/clock.js';
import { setLiveTrip } from './store/live.js';
import { useBackOnline } from './store/status.js';
import ArrangeButton from './ArrangeButton.jsx';
import { usePointerNavigation } from './pointerNav.js';
import { useMoneyHidden } from './moneyPrivacy.js';
import { DayTimeline, GlanceGrid, HeroCard, buildTimelineItems, quietTiles, withoutHero } from './TodayCommand.jsx';
import {
  Brief, FeedbackLog, Handled, LeadCard, ModeChip, Shutdown, briefOpenFor, repeatsHero, sentenceUnder, useTodayActions,
} from './TodayBrief.jsx';
import WeekStrip from './WeekStrip.jsx';
import { isPartner } from './viewer.js';

// After the page has drawn: the server is asked first, and it is seldom wanted.
const AlertsOff = lazy(() => import('./AlertsOff.jsx'));
// Only on a day with no dinner in it, and it brings the recipe box's own rules.
const DinnerCard = lazy(() => import('./DinnerCard.jsx'));
const TodayPeekSheet = lazy(() => import('./TodayPeekSheet.jsx'));

/* Today's blocks, in the order you choose and with the ones you don't use
   hidden, kept on this device (arrange.js). */
const BLOCKS = [
  { id: 'trip', name: 'Trip', icon: 'trip' },
  { id: 'dining', name: 'Date Night', icon: 'dining' },
  { id: 'kitchen', name: 'Recipe Box', icon: 'food' },
  { id: 'city', name: 'NYC Today', icon: 'city' },
];

/**
 * One date, across the sections that turn on one.
 *
 * The only screen here that no section could have built. Each already turns
 * on a date — dining plans a night out, kitchen plans a night in, city knows
 * what you said you wanted to go to — and none of them could see the others.
 * Eating out on Thursday and having planned a braise for Thursday were two
 * facts in two databases with nothing between them.
 *
 * The section blocks read and do not write: every action belongs to a section
 * that already does it properly, so each block links there rather than growing
 * a second, shallower version of the same form. Today's own brief does write,
 * and only its own things (TodayBrief.jsx): a card's Done, Dismiss and "Less
 * like this", the mode chip and "Done for the day", plus the one-tap Confirm
 * of a planned night, which is Date Night's own edit.
 */

/**
 * `n` days from today, as a local calendar date.
 *
 * Not `Date.now() + n * 86400000`. A day is not always 86,400,000ms: on the
 * evening of a spring-forward, adding 24 hours of *elapsed time* lands two
 * calendar days later, so "tomorrow" skipped 14 March entirely; in the early
 * hours of a fall-back it lands on the same day, so "tomorrow" showed today and
 * the button appeared dead. Twice a year, in the app's own timezone.
 *
 * `setDate` is DST-aware — it moves the calendar date and lets the clock
 * follow. Anchoring to midday first keeps every calculation clear of the
 * 00:00–03:00 window where transitions happen.
 */
export function dayFromToday(n, now = new Date()) {
  const d = new Date(now);
  d.setHours(12, 0, 0, 0);
  d.setDate(d.getDate() + n);
  return d;
}

/** Whole days between two local dates, DST included. */
export function daysBetween(from, to) {
  const a = new Date(from); a.setHours(12, 0, 0, 0);
  const b = new Date(to); b.setHours(12, 0, 0, 0);
  return Math.round((b - a) / (24 * 60 * 60 * 1000));
}

/** Minutes past midnight from "7:30pm", "7:30 PM" or "19:30", or null. */
export function startMinutes(text) {
  const twelve = /(\d{1,2})(?::(\d{2}))?\s*(AM|PM)/i.exec(text || '');
  if (twelve) {
    const hour = Number(twelve[1]) % 12 + (twelve[3].toUpperCase() === 'PM' ? 12 : 0);
    return hour * 60 + Number(twelve[2] || 0);
  }
  const twentyFour = /^\s*(\d{1,2}):(\d{2})\b/.exec(text || '');
  if (twentyFour) {
    const hour = Number(twentyFour[1]);
    const minute = Number(twentyFour[2]);
    if (hour <= 23 && minute <= 59) return hour * 60 + minute;
  }
  return null;
}

// How long a dinner is assumed to run, for deciding whether a show that night
// is a companion or a clash. Deliberately generous: telling someone they have a
// conflict when they do not is worse than staying quiet, because the second
// false alarm is the one that makes the whole line ignorable.
const DINNER_MINUTES = 105;

/**
 * The one thing this screen can say that neither section could.
 *
 * Dining knows there is a table at 7:30. City knows you saved a show. Only
 * something looking at both can say those two do not fit — or, more often, that
 * they do, which is the more useful message and the one nothing was giving you.
 *
 * Silent unless both carry a time. A reservation with no time and an event with
 * no time is two facts, not a conflict, and guessing at either would produce
 * exactly the false alarm this is built to avoid.
 */
export function overlapNote(planned, saved) {
  // A canceled night is no dinner to clash with.
  if (!planned || planned.status === 'cancelled' || !saved?.length) return null;
  const dinner = startMinutes(planned.time);
  if (dinner === null) return null;

  const timed = saved
    .map((event) => ({ event, at: startMinutes(event.time) }))
    .filter((row) => row.at !== null);
  if (!timed.length) return null;

  const clash = timed.find((row) => row.at < dinner + DINNER_MINUTES && row.at >= dinner - 30);
  if (clash) {
    return {
      kind: 'clash',
      text: `${clash.event.title} starts at ${twelveHour(clash.event.time)}, during dinner at ${planned.name}.`,
    };
  }
  const after = timed
    .filter((row) => row.at >= dinner + DINNER_MINUTES)
    .sort((a, b) => a.at - b.at)[0];
  if (after) {
    return {
      kind: 'fits',
      text: `${after.event.title} at ${twelveHour(after.event.time)} — after dinner at ${planned.name}.`,
    };
  }
  return null;
}

// A dinner is offered from five in the morning, not a minute past midnight, until nine at night.
const DINNER_HOURS = [5, 21];

// How long a day fetched on hover is good for: the tap that follows, not the evening.
const PREFETCH_MS = 60 * 1000;

function iso(date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString().slice(0, 10);
}

/** "YYYY-MM-DD" as a local Date at midnight. */
function fromIso(dateIso) {
  const [y, m, d] = dateIso.split('-').map(Number);
  return new Date(y, m - 1, d);
}

/** Monday ("YYYY-MM-DD") of the Mon–Sun week containing `dateIso`. */
function weekStartIso(dateIso) {
  const d = fromIso(dateIso);
  d.setHours(12, 0, 0, 0);
  const sinceMon = (d.getDay() + 6) % 7;
  d.setDate(d.getDate() - sinceMon);
  return iso(d);
}

function readableDay(dateIso) {
  const [y, m, d] = dateIso.split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, {
    weekday: 'long', month: 'long', day: 'numeric',
  });
}

export default function Today() {
  const blocks = useArrangement('today', BLOCKS);
  // The day on screen is either today, which moves on at midnight while the
  // screen stays open (useLocalDay), or a day picked by hand, which stays put.
  // It was an offset from the day the screen mounted, so an app left open
  // overnight kept asking for yesterday under the heading "Today" and filed
  // Done, mode and shutdown against it (review, 2026-11-20).
  const today = useLocalDay();
  const [picked, setPicked] = useState(null);
  // A picked day that has become today follows the clock again from here.
  if (picked !== null && picked === today) setPicked(null);
  const date = picked ?? today;
  const offset = picked === null ? 0 : daysBetween(fromIso(today), fromIso(picked));
  const setOffset = useCallback((change) => setPicked((was) => {
    const from = was === null ? 0 : daysBetween(fromIso(today), fromIso(was));
    const next = typeof change === 'function' ? change(from) : change;
    return next === 0 ? null : iso(dayFromToday(next, fromIso(today)));
  }), [today]);
  const [day, setDay] = useState(null);
  const [home, setHome] = useState(null);
  const [homeAnswered, setHomeAnswered] = useState(false);
  const [weekState, setWeekState] = useState({ key: null, data: null, error: '' });
  const [peekItem, setPeekItem] = useState(null);
  const [peekLoaded, setPeekLoaded] = useState(false);
  const [error, setError] = useState('');
  const tap = usePointerNavigation();
  const moneyHidden = useMoneyHidden();
  const now = useNow({ every: 15 * 1000 });
  const weekKey = weekStartIso(date);
  const prefetchedDays = useRef(new Map());
  // Every day and week asked for since the last refresh, on screen or not (refresh).
  const askedDays = useRef(new Set());
  const askedWeeks = useRef(new Set());

  // Live hero + glance tiles from `/api/home` (for today's command center).
  const homeAsked = useRef(0);
  const loadHome = useCallback(() => {
    const ask = ++homeAsked.current;
    return fetchHome().then(
      (answer) => {
        if (ask === homeAsked.current && answer && (answer.hero || answer.tiles)) {
          setHome(answer);
          setLiveTrip(answer.hero?.kind === 'trip' ? answer.hero : null);
        }
      },
      () => { /* Today still renders from /api/day if /api/home is unavailable */ },
    ).finally(() => setHomeAnswered(true));
  }, []);

  useEffect(() => { loadHome(); }, [loadHome]);

  // 7-day Mon–Sun summary strip (`/api/week-strip`), keyed by the week's Monday
  // so stepping within the same week reuses the strip without refetching.
  const weekAsked = useRef(0);
  const loadWeekStrip = useCallback(() => {
    const targetKey = weekKey;
    askedWeeks.current.add(targetKey);
    const ask = ++weekAsked.current;
    return fetchWeekStrip(targetKey).then(
      (answer) => {
        if (ask !== weekAsked.current) return;
        if (Array.isArray(answer?.days)) {
          setWeekState({ key: targetKey, data: answer, error: '' });
        }
      },
      () => {
        if (ask !== weekAsked.current) return;
        setWeekState({
          key: targetKey,
          data: null,
          error: 'Could not load week summary.',
        });
      },
    );
  }, [weekKey]);

  useEffect(() => { loadWeekStrip(); }, [loadWeekStrip]);

  // Which load is the latest: an answer for a day no longer on screen is dropped.
  // Two quick taps drew the later day's heading over the earlier day's
  // blocks, and Done was filed against the wrong day (review, 2026-11-15).
  const asked = useRef(0);
  const load = useCallback(async () => {
    const ask = ++asked.current;
    askedDays.current.add(date);
    setError('');
    // The day before stays until its own answer is replaced, never under another day's heading.
    setDay((was) => (was?.date && was.date !== date ? null : was));
    try {
      // Today's own answer carries its sentence (server/brief.py), so the
      // sentence and the day appear together.
      const needBrief = offset === 0;
      const cached = prefetchedDays.current.get(date);
      let answer;
      prefetchedDays.current.delete(date);
      if (cached && cached.brief === needBrief && performance.now() - cached.at < PREFETCH_MS) {
        answer = await cached.promise;
      } else {
        answer = await fetchDay(date, { brief: needBrief });
      }
      if (ask === asked.current) setDay(answer);
    } catch (err) {
      if (ask !== asked.current) return;
      setError(err instanceof ApiError
        ? err.message
        : 'Could not reach the server.');
      setDay(null);
    }
  }, [date, offset]);

  useEffect(() => { load(); }, [load]);

  const refresh = useCallback(() => {
    prefetchedDays.current.clear();
    // A day stepped past is not read again, and is not on screen either: its saved copy, read
    // while offline, must not keep saying that this one is old.
    askedDays.current.forEach((d) => { if (d !== date) dayLeft(d); });
    askedDays.current.clear();
    askedWeeks.current.forEach((w) => { if (w !== weekKey) weekStripLeft(w); });
    askedWeeks.current.clear();
    return Promise.all([load(), loadHome(), loadWeekStrip()]);
  }, [date, weekKey, load, loadHome, loadWeekStrip]);
  // Back on the app: everything on screen is asked for again. Only the hero was, so
  // the installed app, reopened at 6pm, kept the morning's brief under a fresh hero.
  useEffect(() => {
    const again = () => { if (document.visibilityState === 'visible') refresh(); };
    document.addEventListener('visibilitychange', again);
    return () => document.removeEventListener('visibilitychange', again);
  }, [refresh]);

  // Today's mode and brief (server/today_mode.py, server/today_brief.py): on
  // today's date only. The brief is open in the morning and folded to its
  // count after, unless it was opened or closed by hand in this mode.
  const mode = offset === 0 ? day?.mode || null : null;
  const brief = mode ? day?.today || null : null;
  const [briefOpenIn, setBriefOpenIn] = useState({});
  const briefOpen = mode ? briefOpenIn[mode.id] ?? briefOpenFor(mode.id) : false;
  const [status, setStatus] = useState(null);
  const say = useCallback((text, undo) => setStatus(text ? { text, undo } : null), []);
  // A status line, then gone, as a toast is: Undo stays for eight seconds.
  useEffect(() => {
    if (!status) return undefined;
    const gone = setTimeout(() => setStatus(null), 8000);
    return () => clearTimeout(gone);
  }, [status]);
  const actions = useTodayActions(day?.date || date, load, say);

  // The goals and, on Sunday (and Monday if it was not done), the check-in.
  // Its own read: a review that cannot be gathered must not hold Today up.
  const [review, setReview] = useState(null);
  const loadReview = useCallback(() => {
    if (isPartner()) return;                         // his goals and review: refused her (core/access.py)
    reviewApi.get().then(setReview, () => {});
  }, []);
  useEffect(() => { loadReview(); }, [loadReview]);

  useBackOnline(() => { refresh(); loadReview(); });

  // The hero moves on with the clock: left open past a noon show, it still had
  // that show up next at dinnertime. Once for each change the server names.
  const movedOn = useRef('');
  const changesAt = home?.hero?.changes_at;
  useEffect(() => {
    if (!changesAt || movedOn.current === changesAt || !(Date.parse(changesAt) <= now)) return;
    movedOn.current = changesAt;
    refresh();
  }, [changesAt, now, refresh]);

  // The app's own vital: Today drawn with its data (docs/QUALITY.md, budget
  // "Today ready on launch"). After the commit that shows the data, so the
  // number is when it was on screen, not when it arrived.
  useEffect(() => { if (day) markTodayReady(); }, [day]);

  // Swipe to the next or the previous day; a tap in the week strip is the same without the gesture.
  const swipe = useSwipe({ onLeft: () => setOffset((o) => o + 1), onRight: () => setOffset((o) => o - 1) });

  const label = offset === 0 ? 'Today' : offset === 1 ? 'Tomorrow' : readableDay(date);
  const shownIds = blocks.shown.map((b) => b.id);
  const meals = day?.kitchen?.meals || [];
  const saved = day?.city?.saved || [];
  const planned = day?.dining?.planned || null;
  const block = day?.dining?.block || null;
  const trip = day?.trip?.stops?.length ? day.trip : null;
  const empty = !planned && !block && meals.length === 0 && saved.length === 0 && !trip;
  // Today with nothing planned, and every section read: only what has something in it is drawn,
  // Money first (docs/specs/today.md, "A day with nothing planned").
  const quiet = offset === 0 && Boolean(day) && empty && !Object.keys(day.errors || {}).length;
  // No meal, night out, busy evening or trip, all of them read, and still time to cook.
  const hour = new Date(now).getHours();
  const dinnerOpen = offset === 0 && Boolean(day) && !meals.length && !planned && !block && !trip
    && !['kitchen', 'dining', 'trip'].some((id) => day.errors?.[id])
    && day.mode?.id !== 'closed' && hour >= DINNER_HOURS[0] && hour < DINNER_HOURS[1] && shownIds.includes('kitchen');
  const overlap = overlapNote(planned, saved);
  const hero = offset === 0 && home?.hero && !home.hero.quiet ? home.hero : null;
  const timelineItems = withoutHero(buildTimelineItems(day, shownIds), hero);
  const tripVisible = trip && shownIds.includes('trip');
  // The day says where the tiles go, so they wait for it: Money would move from under a thumb.
  const tiles = offset === 0 && (day || error) ? home?.tiles || null : null;
  const { money: moneyFirst, rest } = quiet ? quietTiles(tiles) : { money: null, rest: tiles };
  const goals = review?.goals?.some((g) => g.count > 0) ? review.goals : null;
  const hasRail = offset === 0 && Boolean((rest && Object.keys(rest).length) || goals);
  const leadCard = brief && !repeatsHero(brief.lead, hero) ? <LeadCard lead={brief.lead} /> : null;
  const emptyBrief = quiet && !brief?.brief?.total;

  const prefetchDate = useCallback((d) => {
    const kept = prefetchedDays.current.get(d);
    if (!d || d === date || (kept && performance.now() - kept.at < PREFETCH_MS)) return;
    const needBrief = d === today;
    const promise = fetchDay(d, { brief: needBrief }).catch((err) => {
      prefetchedDays.current.delete(d);
      throw err;
    });
    // Prevent unhandled rejection when prefetch fails while unawaited.
    promise.catch(() => {});
    askedDays.current.add(d);
    prefetchedDays.current.set(d, { brief: needBrief, promise, at: performance.now() });
  }, [date, today]);

  const weekData = weekState.key === weekKey ? weekState.data : null;
  const weekError = weekState.key === weekKey ? weekState.error : '';
  const weekLoading = weekState.key !== weekKey && !weekError;

  const openPeek = useCallback((item) => {
    if (!item) return;
    setPeekLoaded(true);
    setPeekItem(item);
  }, []);

  const openHeroPeek = useCallback((heroCard) => {
    if (!heroCard || !['kitchen', 'dining', 'trip', 'city'].includes(heroCard.kind)) return;
    const section = heroCard.kind;
    const dayMeals = day?.kitchen?.meals || [];
    const daySaved = day?.city?.saved || [];
    const dayStops = day?.trip?.stops || [];
    const meal = section === 'kitchen'
      ? (dayMeals.find((m) => m.title === heroCard.title) || null)
      : null;
    const planned = section === 'dining' ? (day?.dining?.planned || null) : null;
    const event = section === 'city'
      ? (daySaved.find((e) => e.title === heroCard.title) || null)
      : null;
    const stop = section === 'trip'
      ? (dayStops.find((s) => s.name === heroCard.title) || null)
      : null;

    const matched = section === 'kitchen' ? meal
      : section === 'dining' ? (planned && (planned.locked || !planned.name || planned.name === heroCard.title) ? planned : null)
      : section === 'city' ? event
      : stop;
    if (!matched) return;

    openPeek({
      id: `hero:${section}:${heroCard.title}`,
      section,
      title: heroCard.title,
      href: heroCard.href,
      when: heroCard.time || '',
      meta: heroCard.detail || '',
      meal,
      planned,
      event,
      stop,
    });
  }, [day, openPeek]);

  return (
    <div className="today-page" aria-busy={(!day && !error) || undefined} {...swipe}>
      <PullToRefresh onRefresh={refresh} />
      <div className="today-head">
        <div className="today-head-nav">
          <h1>{label}</h1>
          {mode && <ModeChip mode={mode} onChoose={actions.chooseMode} />}
        </div>

        <div className="today-head-tools">
          <label className="today-jump btn">
            <Icon name="calendar" />
            <span aria-hidden="true">Go to a day</span>
            <input
              type="date"
              aria-label="Jump to a date"
              value={date}
              onClick={(event) => {
                try { event.currentTarget.showPicker?.(); } catch { /* not allowed here; the field still takes typing */ }
              }}
              onChange={(event) => {
                const picked = event.target.value;
                if (!picked) return;
                const [y, m, d] = picked.split('-').map(Number);
                setOffset(daysBetween(fromIso(today), new Date(y, m - 1, d)));
              }}
            />
          </label>

          {offset !== 0 && (
            <button type="button" className="btn btn-ghost" onClick={() => setOffset(0)}>Today</button>
          )}
        </div>
      </div>

      <WeekStrip
        selectedDate={date}
        todayDate={today}
        week={weekData}
        loading={weekLoading}
        error={weekError}
        onSelectDate={(nextDate) => setOffset(daysBetween(fromIso(today), fromIso(nextDate)))}
        onPrevWeek={() => setOffset((o) => o - 7)}
        onNextWeek={() => setOffset((o) => o + 7)}
        onPrefetchDate={prefetchDate}
      />

      {/* Quiet, the column keeps its width with nothing beside it: Money ran the whole of a wide window. */}
      <div className={hasRail || quiet ? 'today-grid' : 'today-primary'}>
        <div className="today-primary">
          {offset === 0 && day && <Suspense fallback={null}><AlertsOff /></Suspense>}
          {hero && <HeroCard hero={hero} now={now} onTap={tap} onPeek={openHeroPeek} />}

          {/* The day in one sentence, as the morning push says it, less what the
              hero names (so it waits for the hero's answer). Not on a day with
              nothing in it: the empty state below already says so. */}
          {offset === 0 && homeAnswered && day?.brief?.parts?.length > 0 && (
            <p className="today-sentence">{sentenceUnder(day.brief, hero)}</p>
          )}

          {status && (
            <p className="today-status" role="status">
              {status.text}
              {status.undo && (
                <button type="button" className="btn btn-ghost" onClick={() => { const undo = status.undo; setStatus(null); undo(); }}>
                  Undo
                </button>
              )}
            </p>
          )}

          {quiet && leadCard}
          {moneyFirst && <GlanceGrid tiles={moneyFirst} moneyHidden={moneyHidden} onTap={tap} label="Money" heading={false} />}

          {dinnerOpen && (homeAnswered || !quiet) && (
            <Suspense fallback={null}><DinnerCard key={date} date={date} onChanged={refresh} say={say} /></Suspense>
          )}

          {brief && (
            <>
              {!quiet && leadCard}
              {mode.id === 'evening' && (
                <Shutdown shutdown={brief.shutdown} busy={actions.busy}
                  onConfirmDinner={actions.confirmDinner} onDone={actions.shutdown} />
              )}
              {!emptyBrief && (
                <Brief brief={brief.brief} end={brief.end} busy={actions.busy}
                  open={briefOpen}
                  onToggle={() => setBriefOpenIn((was) => ({ ...was, [mode.id]: !briefOpen }))} onAct={actions.act} />
              )}
              {mode.id === 'closed' && (
                <Shutdown shutdown={brief.shutdown} busy={actions.busy}
                  onConfirmDinner={actions.confirmDinner} onDone={actions.shutdown} />
              )}
            </>
          )}

          {offset === 0 && review?.due && (
            <Link to="/review" className="today-review">
              <Icon name="check" />
              <span><strong>Weekly check-in</strong> · {review.week.label}</span>
            </Link>
          )}

          {error && <p className="today-error" role="alert">{error}</p>}

          {/* A section that failed is named, not hidden. A broken recipe box must
              not be able to make a night look free. */}
          {day?.errors && Object.entries(day.errors).map(([section, message]) => (
            <p className="today-error" key={section} role="alert">
              {section} could not be read: {message}
            </p>
          ))}

          {day && empty && !error && (
            <p className="today-empty">
              Nothing planned. <Link to="/city">See what is on</Link>,{' '}
              <Link to="/kitchen#week">plan a meal</Link>,{' '}
              <Link to="/dining">book a night out</Link>, or{' '}
              <Link to="/trip">open the trip</Link>.
            </p>
          )}

          <DayTimeline
            items={timelineItems}
            tripMeta={tripVisible ? trip : null}
            overlap={overlap}
            busy={actions.busy}
            onConfirmNight={(night) => actions.confirmDinner(night.id, `${night.name} is confirmed`)}
            onTap={tap}
            onPeek={openPeek}
          />

          {brief && <Handled handled={brief.brief?.handled} onUndo={actions.undo} busy={actions.busy} />}
          {brief && !emptyBrief && <FeedbackLog />}
        </div>

        {hasRail && (
          <aside className="today-rail" aria-label="Overview">
            <GlanceGrid tiles={rest} moneyHidden={moneyHidden} onTap={tap} />
            <GoalsStrip goals={goals} />
          </aside>
        )}
      </div>

      {peekLoaded && (
        <Suspense fallback={null}>
          <TodayPeekSheet
            item={peekItem}
            date={date}
            open={Boolean(peekItem)}
            onClose={() => setPeekItem(null)}
            onChanged={refresh}
            onConfirmNight={(night) => actions.confirmDinner(night.id, `${night.name} is confirmed`)}
            say={say}
          />
        </Suspense>
      )}

      {/* Show or hide only: the timeline's order is the clock's. */}
      <ArrangeButton arrangement={blocks} title="Arrange Today" label="Today's sections" reorder={false} />
    </div>
  );
}
