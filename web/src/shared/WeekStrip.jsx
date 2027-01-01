import { useEffect, useRef, useState } from 'react';
import Icon from './Icon.jsx';
import './week-strip.css';

const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const JS_WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const ISO_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

function toIsoLocal(date) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function parseIsoLocal(iso) {
  const m = ISO_RE.exec(typeof iso === 'string' ? iso : '');
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 12, 0, 0, 0);
  if (Number.isNaN(d.getTime())) return null;
  return d;
}

function fallbackDays(anchorIso) {
  const base = parseIsoLocal(anchorIso) || (() => {
    const now = new Date();
    now.setHours(12, 0, 0, 0);
    return now;
  })();
  // Monday-first week: Mon=0 .. Sun=6.
  const sinceMon = (base.getDay() + 6) % 7;
  const monday = new Date(base);
  monday.setDate(base.getDate() - sinceMon);
  return Array.from({ length: 7 }, (_, i) => {
    const d = new Date(monday);
    d.setDate(monday.getDate() + i);
    return {
      date: toIsoLocal(d),
      weekday: WEEKDAYS[i],
      dayNum: d.getDate(),
      month: MONTHS[d.getMonth()],
      pips: [],
    };
  });
}

function countOf(flag, count) {
  if (typeof count === 'number' && count > 0) return Math.round(count);
  return flag ? 1 : 0;
}

/**
 * Normalize density pips from `/api/week-strip` (`has_meal`/`meal_count`,
 * `has_dining`, `has_event`/`event_count`, `has_trip`/`trip_stops`, `has_drop`)
 * into an ordered list of `{ kind, count }` entries.
 */
function extractPips(day) {
  if (!day || typeof day !== 'object') return [];
  const bag = {
    meal: countOf(day.has_meal, day.meal_count),
    dining: day.has_dining && !day.dining_locked ? 1 : 0,
    busy: day.has_dining && day.dining_locked ? 1 : 0,
    event: countOf(day.has_event, day.event_count),
    trip: countOf(day.has_trip, day.trip_stops),
    drop: day.has_drop ? 1 : 0,
  };

  return ['meal', 'dining', 'busy', 'event', 'trip', 'drop']
    .filter((kind) => bag[kind] > 0)
    .map((kind) => ({ kind, count: bag[kind] }));
}

function pipSummary(pips) {
  if (!pips.length) return '';
  return pips.map(({ kind, count }) => {
    if (kind === 'dining') return count > 1 ? `${count} dinners planned` : 'dinner planned';
    if (kind === 'busy') return 'busy';
    if (kind === 'meal') return count === 1 ? '1 meal' : `${count} meals`;
    if (kind === 'event') return count === 1 ? '1 event' : `${count} events`;
    if (kind === 'trip') return count === 1 ? '1 trip stop' : `${count} trip stops`;
    if (kind === 'drop') return count === 1 ? '1 drop' : `${count} drops`;
    return '';
  }).filter(Boolean).join(', ');
}

function formatWeekRange(days) {
  if (!days.length) return '';
  const first = days[0];
  const last = days[days.length - 1];
  if (!first.month || !last.month) return '';
  if (first.month === last.month) return `${first.month} ${first.dayNum} – ${last.dayNum}`;
  return `${first.month} ${first.dayNum} – ${last.month} ${last.dayNum}`;
}

function normalizeDays(week, selectedDate, todayDate) {
  if (Array.isArray(week?.days) && week.days.length > 0) {
    return week.days.slice(0, 7).map((raw) => {
      const parsed = parseIsoLocal(raw.date);
      const weekday = raw.weekday || raw.short || raw.label || (parsed ? JS_WEEKDAYS[parsed.getDay()] : '');
      const dayNum = raw.day ?? raw.dayNum ?? raw.day_num ?? (parsed ? parsed.getDate() : '');
      const month = raw.month || (parsed ? MONTHS[parsed.getMonth()] : '');
      return {
        date: raw.date,
        weekday,
        dayNum,
        month,
        pips: extractPips(raw),
      };
    });
  }
  return fallbackDays(selectedDate || todayDate);
}

/**
 * Seven-day Mon–Sun glass capsule strip for Today.
 * Shows section density pips (`meal`, `dining`, `event`, `trip`, `drop`) with
 * screen-reader count summaries so density never relies on color alone.
 */
export default function WeekStrip({
  week,
  selectedDate,
  todayDate,
  onSelectDate,
  onPrevWeek,
  onNextWeek,
  onPrefetchDate,
  loading = false,
  error = '',
  label = 'This week',
}) {
  const days = normalizeDays(week, selectedDate, todayDate);
  const weekRange = formatWeekRange(days);
  const dayRefs = useRef([]);
  const [focusEntry, setFocusEntry] = useState(null);
  const focusDate = focusEntry?.selectedDate === selectedDate ? focusEntry.date : null;

  const activeIdx = (() => {
    const byFocus = focusDate ? days.findIndex((d) => d.date === focusDate) : -1;
    if (byFocus >= 0) return byFocus;
    const bySelected = selectedDate ? days.findIndex((d) => d.date === selectedDate) : -1;
    if (bySelected >= 0) return bySelected;
    const byToday = todayDate ? days.findIndex((d) => d.date === todayDate) : -1;
    return byToday >= 0 ? byToday : 0;
  })();

  // An arrow key past either end brings the next week's buttons, and the one that
  // had the focus is gone: it goes on to the day after (or before), not to the page.
  const crossedTo = useRef(null);
  const firstDate = days[0]?.date;
  useEffect(() => {
    const to = crossedTo.current;
    if (!to) return;
    crossedTo.current = null;
    dayRefs.current[to === 'first' ? 0 : days.length - 1]?.focus();
  }, [firstDate, days.length]);

  const sectionErrors = week?.errors && typeof week.errors === 'object'
    ? Object.entries(week.errors).map(([section, msg]) => `${section} could not be read: ${msg}`)
    : [];
  const combinedErrors = [error, ...sectionErrors].filter(Boolean);

  const handleDayKeyDown = (e, idx) => {
    let nextIdx;
    if (e.key === 'ArrowRight') nextIdx = idx + 1;
    else if (e.key === 'ArrowLeft') nextIdx = idx - 1;
    else if (e.key === 'Home') nextIdx = 0;
    else if (e.key === 'End') nextIdx = days.length - 1;
    else return;

    e.preventDefault();
    if (nextIdx < 0) {
      crossedTo.current = 'last';
      onPrevWeek?.();
      return;
    }
    if (nextIdx >= days.length) {
      crossedTo.current = 'first';
      onNextWeek?.();
      return;
    }
    const target = days[nextIdx];
    if (target) {
      setFocusEntry({ selectedDate, date: target.date });
      dayRefs.current[nextIdx]?.focus();
    }
  };

  return (
    <div className="week-strip-wrap">
      <div
        className={`week-strip${loading ? ' is-loading' : ''}`}
        role="region"
        aria-label={label}
        aria-busy={loading || undefined}
      >
        <button
          type="button"
          className="week-nav is-prev"
          onClick={onPrevWeek}
          aria-label="Previous week"
        >
          <Icon name="back" size={1.1} />
        </button>

        {weekRange && (
          <span className="week-range" aria-hidden="true">{weekRange}</span>
        )}

        <div className="week-days">
          {days.map((d, idx) => {
            const isSelected = Boolean(selectedDate && d.date === selectedDate);
            const isToday = Boolean(todayDate && d.date === todayDate);
            const summary = pipSummary(d.pips);
            const dayHead = d.month ? `${d.weekday} ${d.dayNum}, ${d.month}` : `${d.weekday} ${d.dayNum}`;
            const ariaLabel = [
              dayHead,
              isToday ? 'today' : '',
              summary,
            ].filter(Boolean).join(', ');

            return (
              <button
                key={d.date}
                ref={(el) => { dayRefs.current[idx] = el; }}
                type="button"
                className={`week-day${isSelected ? ' is-selected' : ''}${isToday ? ' is-today' : ''}`}
                tabIndex={idx === activeIdx ? 0 : -1}
                aria-current={isToday ? 'date' : undefined}
                aria-pressed={isSelected}
                aria-label={ariaLabel}
                onClick={() => onSelectDate?.(d.date)}
                onKeyDown={(e) => handleDayKeyDown(e, idx)}
                onMouseEnter={() => onPrefetchDate?.(d.date)}
                onFocus={() => {
                  setFocusEntry({ selectedDate, date: d.date });
                  onPrefetchDate?.(d.date);
                }}
              >
                <span className="week-day-name">{d.weekday}</span>
                {' '}
                <span className="week-day-num">{d.dayNum}</span>
                <span className="week-day-pips" aria-hidden="true">
                  {d.pips.map((pip) => (
                    <span key={pip.kind} className={`week-pip is-${pip.kind}`} />
                  ))}
                </span>
                {summary && <span className="week-sr-only">{`, ${summary}`}</span>}
              </button>
            );
          })}
        </div>

        <button
          type="button"
          className="week-nav is-next"
          onClick={onNextWeek}
          aria-label="Next week"
        >
          <Icon name="forward" size={1.1} />
        </button>
      </div>

      {combinedErrors.map((msg) => (
        <p key={msg} className="week-strip-error" role="alert">
          {msg}
        </p>
      ))}
    </div>
  );
}
