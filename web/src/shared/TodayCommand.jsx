import { Link } from 'react-router';
import { fromOldBalance } from './asOf.js';
import Icon from './Icon.jsx';
import { PantryRing, SpendSparkline, TempRangeBar } from './MicroCharts.jsx';
import { SECTIONS } from './sections.js';
import { timeColumn, twelveHour } from './time.js';
import './today-command.css';

const OFF = ['cancelled', 'sold-out'];
const sentence = (text) => (text ? String(text).charAt(0).toUpperCase() + String(text).slice(1) : '');

/** Relative countdown until a stop's ISO start: "in 40 min", "now", or "". */
export function untilStart(startsAt, now) {
  const at = Date.parse(startsAt);
  if (Number.isNaN(at)) return '';
  const gap = Math.ceil((at - now) / 60000);
  if (gap < 0 || gap >= 180) return '';
  if (gap === 0) return 'now';
  const hours = Math.floor(gap / 60);
  const mins = gap % 60;
  if (!hours) return `in ${mins} min`;
  return mins ? `in ${hours} hr ${mins} min` : `in ${hours} hr`;
}

/** Minutes past midnight from "7:30pm", "7:30 PM", or "19:30", or null. */
function parseMinutes(text) {
  const twelve = /(\d{1,2})(?::(\d{2}))?\s*(AM|PM)/i.exec(text || '');
  if (twelve) {
    const hour = (Number(twelve[1]) % 12) + (twelve[3].toUpperCase() === 'PM' ? 12 : 0);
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

const HERO_ICON = {
  ...Object.fromEntries(SECTIONS.map((s) => [s.id, s.icon])),
  needs: 'bell',
};

const HERO_CTA = {
  kitchen: 'Start cooking',
  dining: 'Open Date Night',
  trip: 'Open stop',
  city: 'View event',
  needs: 'Review now',
};

/**
 * Where the hero's button goes, and what it says. A planned recipe's opens cook
 * mode itself (`cook=1`, read by the Recipe Box), since that is what the button
 * says; the server's own address stays the recipe, which the widget and Quick
 * peek use too. A meal that is only a name has no steps, so it opens the week.
 */
function heroAction(hero) {
  if (hero.kind !== 'kitchen') return { to: hero.href, cta: HERO_CTA[hero.kind] || 'Open' };
  return /[?&]open=/.test(hero.href || '')
    ? { to: `${hero.href}&cook=1`, cta: HERO_CTA.kitchen }
    : { to: hero.href, cta: 'Open this week' };
}

const PEEK_KINDS = new Set(['kitchen', 'dining', 'trip', 'city']);

/**
 * Flighty-inspired Live Hero Card for Unified Today.
 * Elevated on `--surface-raised` with `--edge-sheen` and `--shadow-hero`,
 * ticking relative timer, and a single direct action.
 */
export function HeroCard({ hero, now, onTap, onPeek }) {
  if (!hero || hero.quiet) return null;
  const soon = hero.starts_at && now != null ? untilStart(hero.starts_at, now) : hero.soon;
  const { to, cta } = heroAction(hero);
  const canPeek = Boolean(onPeek && PEEK_KINDS.has(hero.kind));
  return (
    <section
      className="today-hero"
      data-for={hero.section || undefined}
      aria-label={`Up next: ${hero.title}`}
    >
      <div className="today-hero-top">
        <span className="today-hero-label">
          <Icon name={HERO_ICON[hero.kind] || 'today'} size={1.1} />
          <span>{hero.label}</span>
          {soon && <span className="today-hero-timer" role="timer"> · {soon}</span>}
        </span>
        {hero.time && <span className="today-hero-clock">{twelveHour(hero.time) || hero.time}</span>}
      </div>
      <div className="today-hero-body">
        <div className="today-hero-copy">
          <p className="today-hero-title">{hero.title}</p>
          {hero.detail && <p className="today-hero-detail">{hero.detail}</p>}
        </div>
        {(hero.href || canPeek) && (
          <div className="today-hero-actions">
            {canPeek && (
              <button
                type="button"
                className="btn btn-ghost today-hero-peek"
                onClick={() => onPeek(hero)}
              >
                Quick peek
              </button>
            )}
            {hero.href && (
              <Link to={to} onClick={onTap} className="btn btn-primary today-hero-cta">
                {cta}
              </Link>
            )}
          </div>
        )}
      </div>
      {hero.then && <p className="today-hero-then">Then · {hero.then}</p>}
    </section>
  );
}

const TRIP_BADGE = {
  booked: 'Booked',
  pending: 'Requested',
  late: 'To book',
  due: 'To book',
  open: 'To book',
  cancelled: 'Canceled',
  'sold-out': 'Sold out',
};

/**
 * Build a unified, chronologically sorted list of items for one day across
 * Trip, Date Night, Recipe Box, and NYC Today, respecting hidden sections from
 * `useArrangement('today', ...)`.
 */
/**
 * The timeline less the one row the hero already shows (DESIGN.md §5: a card
 * never repeats the hero). Only tonight's table, meal or event: a trip's next
 * stop stays, since there the timeline is the trip's day.
 */
export function withoutHero(items, hero) {
  if (!hero || !['dining', 'kitchen', 'city'].includes(hero.kind)) return items;
  const at = items.findIndex((item) => item.section === hero.kind && item.title === hero.title);
  return at < 0 ? items : [...items.slice(0, at), ...items.slice(at + 1)];
}

export function buildTimelineItems(day, allowedIds = null) {
  const allowed = allowedIds ? new Set(allowedIds) : null;
  const ok = (id) => !allowed || allowed.has(id);
  const items = [];

  if (ok('trip') && day?.trip?.stops?.length) {
    const tripName = day.trip.name || 'Trip';
    for (const stop of day.trip.stops) {
      const sortAt = stop.starts != null ? stop.starts : parseMinutes(stop.time);
      items.push({
        id: `trip:${stop.id}`,
        section: 'trip',
        sectionLabel: tripName,
        title: stop.name,
        when: stop.time ? timeColumn(stop.time, stop.starts) : '',
        sortAt,
        meta: stop.area || '',
        tag: TRIP_BADGE[stop.booking] || '',
        optional: Boolean(stop.optional || OFF.includes(stop.booking)),
        href: '/trip#plan',
        actionLabel: 'Open',
        stop,
        tripName,
      });
    }
  }

  if (ok('dining') && day?.dining?.planned) {
    const p = day.dining.planned;
    items.push({
      id: `dining:${p.id || p.name}`,
      section: 'dining',
      sectionLabel: 'Date Night',
      title: p.name,
      when: p.time ? twelveHour(p.time) : '',
      sortAt: parseMinutes(p.time),
      meta: '',
      tag: sentence(p.status),
      optional: p.status === 'cancelled',
      href: '/dining',
      actionLabel: 'Open',
      planned: p,
    });
  } else if (ok('dining') && day?.dining?.block) {
    const b = day.dining.block;
    items.push({
      id: `dining:block:${b.type}`,
      section: 'dining',
      sectionLabel: 'Date Night',
      title: b.label || sentence(b.type),
      when: '',
      sortAt: null,
      meta: '',
      tag: b.label ? sentence(b.type) : '',
      optional: false,
      href: '/dining',
      actionLabel: 'Open',
    });
  }

  if (ok('kitchen') && day?.kitchen?.meals?.length) {
    for (const meal of day.kitchen.meals) {
      items.push({
        id: `kitchen:${meal.id}`,
        section: 'kitchen',
        sectionLabel: 'Recipe Box',
        title: meal.title,
        when: '',
        sortAt: null,
        meta: 'Cooking at home',
        tag: meal.recipeId ? '' : 'Idea',
        optional: false,
        href: meal.recipeId ? `/kitchen?open=${encodeURIComponent(meal.recipeId)}` : '/kitchen#week',
        actionLabel: meal.recipeId ? 'Cook' : 'Plan',
        meal,
      });
    }
  }

  if (ok('city') && day?.city?.saved?.length) {
    day.city.saved.forEach((event, idx) => {
      items.push({
        id: `city:${event.title}-${idx}`,
        section: 'city',
        sectionLabel: 'NYC Today',
        title: event.title,
        when: event.time ? twelveHour(event.time) : '',
        sortAt: parseMinutes(event.time),
        meta: event.venue || '',
        tag: '',
        optional: false,
        href: event.url || '/city',
        external: Boolean(event.url),
        actionLabel: 'Open',
        event,
      });
    });
  }

  // Chronological order: timed items ascending by clock minute, untimed after.
  return items
    .map((item, index) => ({ item, index }))
    .sort((a, b) => {
      const at = a.item.sortAt;
      const bt = b.item.sortAt;
      if (at != null && bt != null) return at - bt || a.index - b.index;
      if (at != null) return -1;
      if (bt != null) return 1;
      return a.index - b.index;
    })
    .map(({ item }) => item);
}

/**
 * Chronological vertical timeline rail for the day's schedule across sections.
 */
export function DayTimeline({ items, tripMeta, overlap, busy, onConfirmNight, onTap, onPeek }) {
  if (!items.length && !tripMeta) return null;
  return (
    <section className="today-schedule" aria-label="Schedule">
      {tripMeta && (
        <div className="today-trip-head" data-for="trip">
          <div className="today-trip-head-copy">
            <h2 className="today-trip-name">{tripMeta.name || 'Trip'}</h2>
            {tripMeta.title && <p className="today-trip-title">{tripMeta.title}</p>}
          </div>
          <Link className="btn btn-ghost today-open" to="/trip#plan" onClick={onTap} aria-label={`Open ${tripMeta.name || 'Trip'}`}>
            Open
          </Link>
          {tripMeta.warnings?.map((w) => (
            <p className="today-overlap clash today-trip-warn" key={w}>⚠ {w}</p>
          ))}
        </div>
      )}

      {overlap && (
        <p className={`today-overlap ${overlap.kind}`}>
          {overlap.kind === 'clash' ? '⚠ ' : '→ '}{overlap.text}
        </p>
      )}

      {items.length > 0 && (
        <ol className="today-timeline">
          {items.map((item) => (
            <li
              key={item.id}
              className={`today-tl-row${item.optional ? ' is-optional' : ''}`}
              data-for={item.section}
            >
              <span className="today-tl-time">{item.when || 'Any time'}</span>
              <span className="today-tl-rail" aria-hidden="true">
                <span className="today-tl-dot" />
              </span>
              <div className="today-tl-card">
                <div className="today-tl-main">
                  <p className="today-tl-title">
                    {item.external ? (
                      <a href={item.href} target="_blank" rel="noopener noreferrer">{item.title}</a>
                    ) : (
                      <Link to={item.href} onClick={onTap}>{item.title}</Link>
                    )}
                  </p>
                  <p className="today-tl-meta">
                    <span className="today-tl-section">{item.sectionLabel}</span>
                    {/* No "·" before it: the row wraps on a phone and the dot
                        was left starting a line of its own. The section's
                        color already sets the two apart. */}
                    {item.meta && <span>{item.meta}</span>}
                    {item.tag && <span className="today-tag">{item.tag}</span>}
                  </p>
                </div>
                <div className="today-tl-actions">
                  {onPeek && (
                    <button
                      type="button"
                      className="btn btn-ghost today-tl-peek"
                      onClick={() => onPeek(item)}
                      aria-label={`Quick peek ${item.title}`}
                    >
                      Peek
                    </button>
                  )}
                  {/* Not on a night locked to this viewer: her view of his
                      surprise is "planned", and it is not hers to confirm. */}
                  {item.planned && item.planned.status === 'planned' && !item.planned.locked && onConfirmNight && (
                    <button
                      type="button"
                      className="btn"
                      disabled={busy}
                      onClick={() => onConfirmNight(item.planned)}
                    >
                      Confirm
                    </button>
                  )}
                  {!item.external && (
                    <Link
                      to={item.href}
                      onClick={onTap}
                      className="btn btn-ghost today-tl-link"
                      aria-label={`${item.actionLabel} ${item.title}`}
                    >
                      {item.actionLabel}
                    </Link>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

const GLANCE_ORDER = ['money', 'trip', 'dining', 'kitchen', 'city', 'career'];

/**
 * The tiles on a day with nothing planned: Money on its own, to go first, and
 * of the rest only those with something to say. The others are the links in
 * "Nothing planned". A section that couldn't load is still named.
 */
export function quietTiles(tiles) {
  if (!tiles) return { money: null, rest: null };
  const { money, ...others } = tiles;
  const rest = Object.fromEntries(Object.entries(others).filter(([, tile]) => tile && (!tile.quiet || tile.error)));
  return { money: money ? { money } : null, rest };
}

function MoneyPacing({ pacing, hidden }) {
  if (!pacing) return null;
  if (hidden) {
    return (
      <div className="glance-pacing is-hidden" aria-hidden="true">
        <div className="glance-pacing-track" />
      </div>
    );
  }
  const pct = Math.max(0, Math.min(100, Math.round((pacing.ratio ?? 0) * 100)));
  const note = pacing.short
    ? 'Tight before payday'
    : [
      pacing.per_day != null ? `$${Math.round(pacing.per_day)}/day` : '',
      pacing.days_left ? `${pacing.days_left}d left` : '',
    ].filter(Boolean).join(' · ');
  return (
    <div className="glance-pacing">
      <div
        className={`glance-pacing-track${pacing.short ? ' is-short' : ''}`}
        role="progressbar"
        aria-label="Safe to spend remaining before payday"
        aria-valuenow={pct}
        aria-valuemin={0}
        aria-valuemax={100}
      >
        <span className="glance-pacing-fill" style={{ width: `${pct}%` }} />
      </div>
      {note && <span className="glance-pacing-note">{note}</span>}
    </div>
  );
}

/**
 * Compact live section glance cards (Money with pay-period pacing bar, Trip,
 * Date Night, Recipes, NYC, Career for owner). Filtered automatically by
 * `SECTIONS` so the partner never sees Career.
 */
export function GlanceGrid({ tiles, moneyHidden = false, onTap, label = 'At a glance', heading = true }) {
  if (!tiles) return null;
  const visible = GLANCE_ORDER
    .map((id) => SECTIONS.find((s) => s.id === id))
    .filter((s) => s && tiles[s.id]);
  if (!visible.length) return null;

  return (
    <section className="today-glance" aria-label={label}>
      {heading && <h2 className="today-glance-heading">At a glance</h2>}
      <div className="today-glance-grid">
        {visible.map((section) => {
          const live = tiles[section.id];
          const isMoney = section.id === 'money';
          const maskMoney = isMoney && moneyHidden;
          const line = maskMoney ? 'Amounts hidden' : live.line;
          const more = maskMoney ? 'Tap to open Money' : live.more;
          const old = isMoney && !maskMoney && fromOldBalance(live.old_checking);
          return (
            <Link
              key={section.id}
              to={live.href || section.path}
              onClick={onTap}
              data-for={section.id}
              className={`glance-card${live.quiet ? ' is-quiet' : ''}${isMoney ? ' is-money' : ''}`}
            >
              <span className="glance-head">
                <Icon name={section.icon} size={1.05} />
                <span className="glance-name">{section.short || section.name}</span>
              </span>
              <span className={`glance-line${live.error ? ' is-error' : ''}`}>{line}</span>
              {old && <span className="glance-more">{old}</span>}
              {isMoney && <MoneyPacing pacing={live.pacing} hidden={moneyHidden} />}
              {isMoney && live.pacing && (
                <SpendSparkline points={live.pacing.series || []} hidden={moneyHidden} label="Balance to payday" />
              )}
              {section.id === 'kitchen' && live.pantry_total > 0 && (
                <PantryRing matched={live.pantry_matched} total={live.pantry_total} />
              )}
              {section.id === 'trip' && live.weather_low != null && live.weather_high != null && (
                <TempRangeBar low={live.weather_low} high={live.weather_high} />
              )}
              {more && <span className="glance-more">{more}</span>}
            </Link>
          );
        })}
      </div>
    </section>
  );
}
