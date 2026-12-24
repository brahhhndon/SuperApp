import { useCallback, useContext, useEffect, useRef, useState } from 'react';
import Icon from '../../shared/Icon.jsx';
import { twelve } from '../../shared/time.js';
import { BookLinks, Chip, Fold, Linked, PlaceLink, PlaceRow } from './parts.jsx';
import { PlaceContext } from './places.js';
import {
  chipLabel, dayLabel, dayTitle, longDayLabel, twelveHour, metersLabel, placeLinks, RAINY, routeUrl, linkProps, splitSentences,
  STATUS_2026, temperature, tierLabel,
} from './lib.js';
import { TripConfigContext } from './tripConfig.js';

const monthName = (iso) => new Date(`${iso}T12:00:00`).toLocaleString('en-US', { month: 'long' });

/**
 * The parts of the trip that read like a guide rather than a schedule: the
 * day strip and each day's headline, what else is good near the day's stops,
 * the crawls, the Día de Muertos season, and what is worth booking if a night
 * opens up. Headlines, warnings, the season and the crawls are written (see
 * apps/trip/guide.py); everything else is worked out from the plan.
 */

/** One chip per day; today and the Día de Muertos days marked.
 *
 * Eleven days never fit on a phone and rarely beside the Tonight panel, and a
 * row that scrolls gave no sign that it did: the chips were simply cut off at
 * the edge, and on a Mac only the arrow keys moved it. So the row says there
 * is more (a fade on the side with more, and on a mouse-driven screen an
 * arrow button there too), a mouse can drag it the way a finger swipes it,
 * and choosing a day — or opening on one — brings that chip into view.
 *
 * A drag never chooses a day: past a few pixels of movement the click that
 * ends it is swallowed, so letting go over a chip is not a tap on it.
 */
const DRAG_SLOP = 5;

export function DayStrip({ days, selected, todayIso, onSelect, muertosDays }) {
  const strip = useRef(null);
  const drag = useRef(null);
  const swallow = useRef(false);
  const [more, setMore] = useState({ left: false, right: false });
  const [dragging, setDragging] = useState(false);

  const measure = useCallback(() => {
    const el = strip.current;
    if (!el) return;
    const left = el.scrollLeft > 1;
    const right = el.scrollLeft + el.clientWidth < el.scrollWidth - 1;
    setMore((m) => (m.left === left && m.right === right ? m : { left, right }));
  }, []);

  useEffect(() => {
    const el = strip.current;
    if (!el) return undefined;
    measure();
    el.addEventListener('scroll', measure, { passive: true });
    const ro = typeof ResizeObserver === 'function' ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => { el.removeEventListener('scroll', measure); ro?.disconnect(); };
  }, [measure, days.length]);

  // The chosen day in view, clear of the fade and the arrow with a chip's
  // width to spare, so the days around it show too. Only the strip scrolls;
  // the page stays put. Two frames late, because showing the arrows changes
  // the strip's padding, and the chip has to be placed against that.
  useEffect(() => {
    let frame = 0;
    const place = () => {
      const el = strip.current;
      const chip = el?.querySelector('.trip-daychip.is-on');
      if (!el || !chip) return;
      const pad = chip.offsetWidth + 44;
      const start = chip.offsetLeft - el.offsetLeft;
      const end = start + chip.offsetWidth;
      if (start - pad < el.scrollLeft) el.scrollLeft = Math.max(0, start - pad);
      else if (end + pad > el.scrollLeft + el.clientWidth) el.scrollLeft = end + pad - el.clientWidth;
      measure();
    };
    const raf = globalThis.requestAnimationFrame;
    if (typeof raf !== 'function') { place(); return undefined; }
    frame = raf(() => { frame = raf(place); });
    return () => globalThis.cancelAnimationFrame?.(frame);
  }, [selected, measure]);

  const step = (direction) => {
    const el = strip.current;
    if (!el) return;
    const reduce = globalThis.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
    const by = Math.max(el.clientWidth * 0.75, 120) * direction;
    if (typeof el.scrollBy === 'function') el.scrollBy({ left: by, behavior: reduce ? 'auto' : 'smooth' });
    else el.scrollLeft += by;
  };

  // A mouse drags; touch and pen keep the browser's own swipe, which already
  // works and has momentum this would not.
  const onPointerDown = (e) => {
    if (e.pointerType !== 'mouse' || e.button !== 0 || !strip.current) return;
    drag.current = { x: e.clientX, left: strip.current.scrollLeft, moved: false, id: e.pointerId };
  };
  const onPointerMove = (e) => {
    const d = drag.current;
    if (!d || e.pointerId !== d.id) return;
    const dx = e.clientX - d.x;
    if (!d.moved && Math.abs(dx) < DRAG_SLOP) return;
    if (!d.moved) {
      d.moved = true;
      setDragging(true);
      strip.current.setPointerCapture?.(e.pointerId);
    }
    strip.current.scrollLeft = d.left - dx;
  };
  const endDrag = (e) => {
    const d = drag.current;
    if (!d || (e && e.pointerId !== d.id)) return;
    if (d.moved) swallow.current = true;
    drag.current = null;
    setDragging(false);
  };
  const onClickCapture = (e) => {
    if (!swallow.current) return;
    swallow.current = false;
    e.preventDefault();
    e.stopPropagation();
  };

  return (
    <div className={`trip-daystrip-wrap${more.left ? ' has-before' : ''}${more.right ? ' has-after' : ''}`}>
      <button type="button" className="trip-daystrip-arrow is-before" aria-label="Earlier days"
        hidden={!more.left} onClick={() => step(-1)}><Icon name="back" /></button>
      <nav ref={strip} className={`trip-daystrip${dragging ? ' is-dragging' : ''}`} aria-label="Days"
        onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={endDrag}
        onPointerCancel={endDrag} onLostPointerCapture={() => endDrag()} onClickCapture={onClickCapture}
        onDragStart={(e) => e.preventDefault()}>
        {days.map((day) => {
          const { weekday, day: n } = chipLabel(day.date);
          const today = day.date === todayIso;
          return (
            <button key={day.date} type="button" onClick={() => onSelect(day.date)}
              className={`trip-daychip${day.date === selected ? ' is-on' : ''}${today ? ' is-today' : ''}${muertosDays.has(day.date) ? ' is-muertos' : ''}`}
              aria-pressed={day.date === selected} aria-current={today ? 'date' : undefined}
              // Starts with what the chip shows ("Wed 28"), then the month
              // it doesn't: Voice Control users say the visible words.
              aria-label={`${today ? 'Today' : weekday} ${n} ${monthName(day.date)}`}>
              <span className="trip-daychip-wd">{today ? 'Today' : weekday}</span>{' '}
              <span className="trip-daychip-n">{n}</span>
            </button>
          );
        })}
      </nav>
      <button type="button" className="trip-daystrip-arrow is-after" aria-label="Later days"
        hidden={!more.right} onClick={() => step(1)}><Icon name="forward" /></button>
    </div>
  );
}

/** What the day is, as a heading, and its items as a list under it (dayTitle). */
export function DayTitle({ text }) {
  const { title, items } = dayTitle(text);
  return (
    <>
      <h2 className="trip-dayhead-title">{twelveHour(title)}</h2>
      {items.length > 0 && (
        <ul className="trip-dayhead-items">
          {items.map((item) => <li key={item}>{twelveHour(item)}</li>)}
        </ul>
      )}
    </>
  );
}

export function DayHeading({ day, todayIso, forecast = null }) {
  const wet = (forecast?.hours || []).filter((h) => (h.rain || 0) >= 50).map((h) => h.h);
  return (
    <header className="trip-dayhead">
      <p className="trip-dayhead-date">{day.date === todayIso ? `Today · ${longDayLabel(day.date)}` : longDayLabel(day.date)}</p>
      <DayTitle text={day.title || dayLabel(day.date) || day.label} />
      <WeatherStrip weather={day.weather} />
      {forecast?.summary && (
        <p className="trip-dayhead-weather">
          {day.weather && 'Live forecast: '}{twelveHour(forecast.summary)}
          {wet.length > 1 && ` (${twelve(wet[0], 0)}–${twelve(wet[wet.length - 1] + 1, 0)})`}
          {' · '}
          <a className="trip-inline" href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo</a>
        </p>
      )}
      {(day.warnings || []).map((w) => (
        <div key={w} className="trip-warning" role="note">
          {sentences(w).map((line) => <p key={line}>{twelveHour(line)}</p>)}
        </div>
      ))}
      <DayNotes notes={day.notes} />
    </header>
  );
}

/**
 * The day's forecast as Notion has it, loaded by the research pass: high and
 * low, the chance of rain, sunrise and sunset. "(calc.)" times are worked out
 * rather than published, and say so on hover and to a screen reader.
 */
export function WeatherStrip({ weather }) {
  const { units } = useContext(TripConfigContext);
  if (!weather) return null;
  const { high, low, rain, sunrise, sunset } = weather;
  const temps = typeof high === 'number' && typeof low === 'number';
  const calc = weather.sun_calc ? ' (calculated)' : '';
  return (
    <div className="trip-weather">
      <dl className="trip-weather-strip">
        {temps && <div><dt>High / low</dt><dd>{temperature(high, units)} / {temperature(low, units)}</dd></div>}
        {typeof rain === 'number' && (
          <div className={rain >= RAINY ? 'is-wet' : ''}><dt>Rain</dt><dd>{Math.round(rain)}%</dd></div>
        )}
        {sunrise && <div><dt>Sunrise</dt><dd><time title={calc.trim() || undefined}>{twelveHour(sunrise)}</time></dd></div>}
        {sunset && (
          <div><dt>Sunset</dt><dd><time title={calc.trim() || undefined}>{twelveHour(sunset)}</time>{calc && <span className="visually-hidden">{calc}</span>}</dd></div>
        )}
      </dl>
      {weather.forecast && <p className="trip-meta trip-weather-note">{twelveHour(weather.forecast)}</p>}
    </div>
  );
}

/**
 * A Warning one sentence to a line: Notion writes three or four in a row, and
 * on a phone that was one block to read at the door. Splits only where a
 * sentence ends and a capital starts the next, so "~4:30am" and "Oct 25" stay.
 */
export function sentences(text) {
  return splitSentences(text);   // lib.js: the one splitter, safe for "Av. Juárez"
}

/** The research's " · "-separated items, one to a line. */
export function noteItems(text) {
  return String(text || '').split(/\s+·\s+/).map((t) => t.trim()).filter(Boolean);
}

const DAY_NOTE_LABELS = [['bookings', 'Bookings'], ['events', 'Events'], ['closures', 'Closures'], ['calendar', 'Calendar']];

/** What else the research found for the day, under its Warning. */
export function DayNotes({ notes }) {
  const rows = DAY_NOTE_LABELS.filter(([key]) => notes?.[key]);
  if (!rows.length) return null;
  return (
    <dl className="trip-daynotes">
      {rows.map(([key, label]) => (
        <div key={key} className="trip-daynote">
          <dt>{label}</dt>
          <dd>
            {noteItems(notes[key]).length > 1 ? (
              <ul className="trip-daynote-list">
                {noteItems(notes[key]).map((item) => <li key={item}><Linked text={item} /></li>)}
              </ul>
            ) : <Linked text={notes[key]} />}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** "Also good near today's stops": up to five, each saying which stop it is near. */
export function AlsoNear({ day }) {
  const { open, lookup } = useContext(PlaceContext);
  const found = (day.also_near || []).map((f) => ({ ...f, place: lookup(f.place_id) })).filter((f) => f.place);
  if (!found.length) return null;
  return (
    <Fold id="also-near" level={3} className="trip-alsonear" headingId={`trip-near-${day.date}`} titleClassName="trip-subtitle"
      title={`Also good near ${day.date ? 'this day’s' : 'the'} stops`}
      aside={<span className="trip-meta">best-rated, within ~1 km</span>}>
      <ul className="trip-results">
        {found.map((f) => (
          <PlaceRow key={f.place_id} place={f.place} onOpen={open}
            aside={`${f.walk_min} min walk`} note={`${metersLabel(f.distance_m).replace(/ · .*/, '')} from ${shortStop(f.near)}`} />
        ))}
      </ul>
    </Fold>
  );
}

function shortStop(name) {
  const plain = String(name || '').replace(/^(Breakfast|Late lunch|Lunch|Dinner|Coffee|Snack|Drinks|Nightcap)(:| at)\s*/i, '');
  return plain.length > 28 ? `${plain.slice(0, 26)}…` : plain;
}

/** Reusable routes for a free afternoon or evening, each walkable in order. */
export function Crawls({ crawls }) {
  const { open, lookup } = useContext(PlaceContext);
  const { mapCity } = useContext(TripConfigContext);
  if (!crawls?.length) return <p className="trip-dim">No crawls written yet.</p>;
  return (
    <div className="trip-crawls">
      <p className="trip-dim">Routes to drop into any free afternoon or evening. Tap a stop for everything about it.</p>
      {crawls.map((crawl) => {
        const stops = crawl.stops.map((s) => ({ ...s, place: s.place_id ? lookup(s.place_id) : null }));
        const route = routeUrl(stops.map((s) => s.place || { name: s.name }), mapCity);
        return (
          <Fold key={crawl.id} id={`crawl-${crawl.id}`} defaultOpen={false} className="trip-crawl"
            title={crawl.emoji ? `${crawl.emoji} ${crawl.name}` : crawl.name}
            aside={<span className="trip-meta">{crawl.stops.length} stops</span>}>
            <p className="trip-meta">{crawl.when}</p>
            <ol className="trip-crawl-stops">
              {stops.map((s) => (
                <li key={s.name}>
                  {s.place ? (
                    <PlaceLink place={s.place} onOpen={open}>
                      {s.place.name}
                      {tierLabel(s.place.tier) && <span className="trip-badge"> {tierLabel(s.place.tier)}</span>}
                    </PlaceLink>
                  ) : <span className="trip-crawl-name">{s.name}</span>}
                  <span className="trip-crawl-tip">{s.tip}</span>
                </li>
              ))}
            </ol>
            {route && (
              <div className="trip-actions">
                <a className="btn btn-primary" href={route} {...linkProps(route)}>Walk the route →</a>
              </div>
            )}
          </Fold>
        );
      })}
    </div>
  );
}

const SEASON_STATE = {
  booked: { label: 'Booked', tone: 'positive' },
  planned: { label: 'In the plan', tone: 'accent' },
  optional: { label: 'Optional', tone: 'dim' },
  skipped: { label: 'Skipped', tone: 'dim' },
};

/** The Día de Muertos season as a timeline, set against the plan. */
export function Muertos({ entries, todayIso, onDay }) {
  const { open, lookup } = useContext(PlaceContext);
  if (!entries?.length) return <p className="trip-dim">No season events written yet.</p>;
  const big = entries.filter((e) => e.big && e.state !== 'skipped');
  return (
    <section className="trip-muertos" aria-label="Día de Muertos">
      {big.length > 0 && (
        <Fold id="not-to-miss" className="trip-callout" title="Not to miss" titleClassName="trip-subtitle">
          <ul className="trip-callout-list">
            {big.map((e) => (
              <li key={e.name}>
                <strong>{e.name}</strong>
                <span className="trip-meta"> · {twelveHour(e.stop ? `${dayLabel(e.stop.date)}${e.stop.time ? `, ${e.stop.time}` : ''}` : e.when)}</span>
              </li>
            ))}
          </ul>
        </Fold>
      )}
      <ol className="trip-timeline">
        {entries.map((entry) => {
          // A crossed-off event keeps its own dates: the stop it was is not a plan.
          const e = entry.state === 'skipped' ? { ...entry, stop: null } : entry;
          const state = SEASON_STATE[e.state];
          const status = STATUS_2026[e.status_2026];
          const places = e.place_ids.map(lookup).filter(Boolean);
          return (
            <li key={e.name} className={`trip-tl${e.big ? ' is-big' : ''}${e.state === 'skipped' ? ' is-skipped' : ''}${e.on_now ? ' is-now' : ''}`}>
              <p className="trip-tl-when">
                {e.stop ? dayLabel(e.stop.date) : e.when}
                {(e.stop?.time || e.time) && ` · ${twelveHour(e.stop?.time || e.time)}`.replace(/ · —$/, '')}
                {e.on_now && e.from !== e.to && <span className="trip-tl-on"> · on now</span>}
              </p>
              <p className="trip-tl-name">
                {e.name}
                {state && <> <Chip tone={state.tone}>{state.label}</Chip></>}
                {status && <> <Chip tone={status.tone}>{status.label}</Chip></>}
              </p>
              {e.note && <p className="trip-tl-note">{e.note}</p>}
              {(e.best_time || e.cost) && (
                <dl className="trip-tl-facts">
                  {e.best_time && <div><dt>Best time</dt><dd><Linked text={e.best_time} /></dd></div>}
                  {e.cost && <div><dt>Cost</dt><dd><Linked text={e.cost} /></dd></div>}
                </dl>
              )}
              {e.skipped && <p className="trip-tl-note trip-dim">{e.skipped}</p>}
              {e.address && <p className="trip-tl-note trip-dim">{e.address}</p>}
              {(places.length > 0 || e.stop) && (
                <p className="trip-tl-links">
                  {places.map((p) => <PlaceLink key={p.id} place={p} onOpen={open} />)}
                  {e.stop && (
                    <button type="button" className="trip-placelink" onClick={() => onDay(e.stop.date)}>
                      {e.stop.date === todayIso ? 'Today' : dayLabel(e.stop.date)} in the plan
                      <span className="trip-placelink-mark" aria-hidden="true">›</span>
                    </button>
                  )}
                </p>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/** "N of M booked", with a bar: the one number the Book tab is about. */
export function BookingProgress({ done, total }) {
  if (!total) return null;
  return (
    <div className="trip-progress">
      <p className="trip-progress-label"><strong>{done} of {total}</strong> bookings made</p>
      <div className="trip-progress-bar" role="progressbar" aria-label="Bookings made"
        aria-valuemin={0} aria-valuemax={total} aria-valuenow={done}>
        <span style={{ width: `${Math.round((done / total) * 100)}%` }} />
      </div>
    </div>
  );
}

/** When its reservations open and how long the line is, where the research found out. */
function bookingNote(place) {
  return [place.reservation_window && `Reservations: ${place.reservation_window}`,
    place.typical_wait && `Wait: ${place.typical_wait}`].filter(Boolean).join(' · ') || undefined;
}

/** The best reservable places not in the plan, for a night that opens up. */
export function WorthBooking({ ids }) {
  const { mapCity } = useContext(TripConfigContext);
  const { open, lookup } = useContext(PlaceContext);
  const places = (ids || []).map(lookup).filter(Boolean);
  if (!places.length) return null;
  return (
    <Fold id="worth" title="Worth booking if a night opens up" count={places.length}>
      <p className="trip-dim">The best-rated restaurants and bars that take reservations and aren’t in the plan.</p>
      <ul className="trip-results">
        {places.map((p) => (
          <PlaceRow key={p.id} place={p} onOpen={open} note={bookingNote(p)}>
            <div className="trip-actions trip-booklinks">
              <BookLinks links={placeLinks(p, mapCity).filter((l) => l.label !== 'Google Maps')} limit={2} />
            </div>
          </PlaceRow>
        ))}
      </ul>
    </Fold>
  );
}
