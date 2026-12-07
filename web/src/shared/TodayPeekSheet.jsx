import { Suspense, lazy, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'react-router';
import { coverLine } from '@kitchen-lib/matcher.js';
import { needToBuy, scaleLine, splitSteps } from '../sections/kitchen/utils.js';
import { city, dining, kitchen } from './api.js';
import Icon from './Icon.jsx';
import { googleDirections, linkProps } from './links.js';
import { PantryRing } from './MicroCharts.jsx';
import Pending, { usePending } from './Pending.jsx';
import Sheet from './Sheet.jsx';
import StatusPill from './StatusPill.jsx';
import { timeColumn, twelveHour } from './time.js';
import './today-peek.css';

const CookMode = lazy(() => import('../sections/kitchen/components/CookMode.jsx'));

const FACTORS = [0.5, 1, 2, 3];

const TRIP_BOOKING_LABEL = {
  booked: 'Booked',
  pending: 'Requested',
  late: 'To book',
  due: 'To book',
  open: 'To book',
  cancelled: 'Canceled',
  'sold-out': 'Sold out',
};

const TRIP_BOOKING_TONE = {
  booked: 'good',
  pending: 'info',
  late: 'warning',
  due: 'warning',
  open: 'warning',
  cancelled: 'critical',
  'sold-out': 'critical',
};

function safeHttpUrl(raw) {
  if (!raw || typeof raw !== 'string') return null;
  try {
    const parsed = new URL(raw);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.toString() : null;
  } catch {
    return null;
  }
}

function recipeIdFromHref(href) {
  if (!href || typeof href !== 'string') return null;
  const queryIndex = href.indexOf('?');
  if (queryIndex < 0) return null;
  try {
    const params = new URLSearchParams(href.slice(queryIndex + 1));
    return params.get('open');
  } catch {
    return null;
  }
}

/** Normalize "7:30pm" or "19:30" into "HH:MM" for `<input type="time">` and `reservation_time`. */
function toTimeInput(raw) {
  if (!raw || typeof raw !== 'string') return '';
  const twentyFour = /^\s*(\d{1,2}):(\d{2})/.exec(raw);
  if (twentyFour && !/[ap]m/i.test(raw)) {
    const h = Number(twentyFour[1]);
    const m = Number(twentyFour[2]);
    if (h >= 0 && h <= 23 && m >= 0 && m <= 59) {
      return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
    }
  }
  const twelve = /(\d{1,2})(?::(\d{2}))?\s*(am|pm)/i.exec(raw);
  if (twelve) {
    let h = Number(twelve[1]) % 12;
    if (twelve[3].toLowerCase() === 'pm') h += 12;
    const m = Number(twelve[2] || 0);
    if (m >= 0 && m <= 59) {
      return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
    }
  }
  return '';
}

function icsEscape(value) {
  return String(value || '')
    .replace(/\\/g, '\\\\')
    .replace(/\r?\n/g, '\\n')
    .replace(/;/g, '\\;')
    .replace(/,/g, '\\,');
}

function formatIcsLocal(dateIso, hours, minutes) {
  const compact = String(dateIso || '').replace(/-/g, '');
  const hh = String(hours).padStart(2, '0');
  const mm = String(minutes).padStart(2, '0');
  return `${compact}T${hh}${mm}00`;
}

const RFC5545_OCTETS = 75;
const UTF8 = typeof TextEncoder !== 'undefined' ? new TextEncoder() : null;

function octetLen(str) {
  return UTF8 ? UTF8.encode(str).length : str.length;
}

/** Fold an iCalendar content line at 75 UTF-8 octets using CRLF + single space (RFC 5545 §3.1). */
function foldIcsLine(line) {
  if (octetLen(line) <= RFC5545_OCTETS) return line;
  const out = [];
  let current = '';
  let currentBytes = 0;
  let limit = RFC5545_OCTETS;
  for (const ch of line) {
    const bytes = octetLen(ch);
    if (currentBytes + bytes > limit && current) {
      out.push(current);
      current = ch;
      currentBytes = bytes;
      limit = RFC5545_OCTETS - 1; // Leading space uses 1 octet on continuation lines.
    } else {
      current += ch;
      currentBytes += bytes;
    }
  }
  if (current) out.push(current);
  return out.join('\r\n ');
}

export function buildIcs({ title, date, time, venue, url, eventKey }) {
  const cleanDate = /^\d{4}-\d{2}-\d{2}$/.test(date || '') ? date : new Date().toISOString().slice(0, 10);
  const compactDate = cleanDate.replace(/-/g, '');
  const start24 = toTimeInput(time);
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z');
  const cleanKey = String(eventKey || '')
    .replace(/[^a-zA-Z0-9._-]+/g, '-')
    .replace(/^-|-$/g, '');
  const uid = cleanKey
    ? `${cleanKey}@superapp`
    : `${compactDate}-${encodeURIComponent(title || 'event')}@superapp`;
  const lines = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    'PRODID:-//SuperApp//Today//EN',
    'BEGIN:VTIMEZONE',
    'TZID:America/New_York',
    'BEGIN:STANDARD',
    'DTSTART:19701101T020000',
    'RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU',
    'TZOFFSETFROM:-0400',
    'TZOFFSETTO:-0500',
    'END:STANDARD',
    'BEGIN:DAYLIGHT',
    'DTSTART:19700308T020000',
    'RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU',
    'TZOFFSETFROM:-0500',
    'TZOFFSETTO:-0400',
    'END:DAYLIGHT',
    'END:VTIMEZONE',
    'BEGIN:VEVENT',
    `UID:${uid}`,
    `DTSTAMP:${stamp}`,
    `SUMMARY:${icsEscape(title || 'Saved event')}`,
  ];
  if (start24) {
    const [h, m] = start24.split(':').map(Number);
    const endTotal = Math.min(23 * 60 + 59, h * 60 + m + 120);
    lines.push(`DTSTART;TZID=America/New_York:${formatIcsLocal(cleanDate, h, m)}`);
    lines.push(`DTEND;TZID=America/New_York:${formatIcsLocal(cleanDate, Math.floor(endTotal / 60), endTotal % 60)}`);
  } else {
    lines.push(`DTSTART;VALUE=DATE:${compactDate}`);
  }
  if (venue) lines.push(`LOCATION:${icsEscape(venue)}`);
  const safeUrl = safeHttpUrl(url);
  if (safeUrl) lines.push(`URL:${safeUrl}`);
  lines.push('END:VEVENT', 'END:VCALENDAR');
  return `${lines.map(foldIcsLine).join('\r\n')}\r\n`;
}

function downloadEventIcs(event, fallbackDate) {
  const ics = buildIcs({
    title: event?.title,
    date: event?.date || event?.event_date || fallbackDate,
    time: event?.time,
    venue: event?.venue,
    url: event?.url,
    eventKey: event?.event_key,
  });
  const slug = String(event?.title || 'event')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-|-$/g, '') || 'event';
  const blob = new Blob([ics], { type: 'text/calendar;charset=utf-8' });
  const href = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = href;
  link.download = `${slug}.ics`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
}

function sentenceCase(text) {
  if (!text) return '';
  const cleaned = String(text).replace(/[_-]+/g, ' ');
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}

function KitchenPeek({ item, open, onClose, onChanged, onStartCooking, say }) {
  const meal = item.meal || item;
  const recipeId = meal?.recipeId ?? meal?.recipe_id ?? recipeIdFromHref(item.href);
  const [loaded, setLoaded] = useState({ key: null, recipe: null, pantry: null, error: '', pantryError: '' });
  const [factor, setFactor] = useState(1);
  const [checked, setChecked] = useState(() => new Set());
  const [adding, setAdding] = useState(false);
  const [actionError, setActionError] = useState('');

  useEffect(() => {
    if (!open || !recipeId) return undefined;
    const controller = new AbortController();
    Promise.allSettled([
      kitchen.get(`/recipes/${encodeURIComponent(recipeId)}`, { signal: controller.signal }),
      kitchen.get('/pantry', { signal: controller.signal }),
    ]).then(([recipeRes, pantryRes]) => {
      if (controller.signal.aborted) return;
      if (recipeRes.status === 'rejected') {
        const err = recipeRes.reason;
        if (err?.name === 'AbortError') return;
        setLoaded({
          key: String(recipeId),
          recipe: null,
          pantry: null,
          error: err?.message || 'Could not load recipe details.',
          pantryError: '',
        });
        return;
      }
      const found = recipeRes.value && typeof recipeRes.value === 'object' ? recipeRes.value : null;
      const pantryOk = pantryRes.status === 'fulfilled' && pantryRes.value && typeof pantryRes.value === 'object';
      setLoaded({
        key: String(recipeId),
        recipe: found,
        pantry: pantryOk ? pantryRes.value : null,
        error: '',
        pantryError: pantryOk ? '' : 'Could not load your pantry to compare ingredients.',
      });
    });
    return () => controller.abort();
  }, [open, recipeId]);

  const ready = Boolean(recipeId) && loaded.key === String(recipeId);
  const waiting = usePending(Boolean(open && recipeId && !ready));
  const recipe = ready ? loaded.recipe : null;
  const pantry = ready ? loaded.pantry : null;

  const onHand = [...(pantry?.veg || []), ...(pantry?.protein || [])];
  const staples = pantry?.pantry || [];

  const rows = (recipe?.ingredients || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line, idx) => {
      const isHeader = /^\s*[a-z ]+:\s*$/i.test(line);
      const scaled = isHeader ? line : scaleLine(line, factor);
      const coverage = !isHeader && pantry ? coverLine(line, onHand, staples) : null;
      const inPantry = Boolean(coverage?.covered);
      const substantive = !isHeader && coverage !== null;
      return { idx, line, scaled, isHeader, inPantry, substantive };
    });

  const substantiveRows = rows.filter((r) => r.substantive);
  const matchedCount = substantiveRows.filter((r) => r.inPantry).length;
  const uncheckedLines = rows
    .filter((r) => !r.isHeader && !checked.has(r.idx))
    .map((r) => r.scaled);
  const missingToAdd = pantry
    ? needToBuy({ ingredients: uncheckedLines.join('\n') }, onHand, staples)
    : [];
  const hasSteps = Boolean(recipe && splitSteps(recipe.instructions).length > 0);

  const toggleRow = (idx) => {
    setChecked((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx);
      else next.add(idx);
      return next;
    });
  };

  const handleAddMissing = async () => {
    if (!missingToAdd.length || adding) return;
    setAdding(true);
    setActionError('');
    const createdIds = [];
    let attempted = 0;
    let failedCount = 0;
    let firstError = '';
    try {
      for (const line of missingToAdd) {
        try {
          const res = await kitchen.post('/shopping/items', { text: line });
          attempted += 1;
          if (res?.item?.id && res?.created !== false) createdIds.push(res.item.id);
        } catch (err) {
          failedCount += 1;
          if (!firstError) firstError = err?.message || 'Could not add item.';
        }
      }
      if (attempted === 0) {
        setActionError(firstError || 'Could not add missing items to shopping list.');
        return;
      }
      let pendingUndoIds = [...createdIds];
      const undo = pendingUndoIds.length ? async () => {
        const results = await Promise.allSettled(
          pendingUndoIds.map((id) => kitchen.del(`/shopping/items/${encodeURIComponent(id)}`)),
        );
        const remainingIds = [];
        results.forEach((result, i) => {
          if (result.status === 'rejected') remainingIds.push(pendingUndoIds[i]);
        });
        pendingUndoIds = remainingIds;
        onChanged?.();
        if (remainingIds.length) {
          say?.('Could not remove every added item — tap Undo to retry', undo);
          return;
        }
        say?.('Removed added ingredients');
      } : undefined;
      if (failedCount > 0) {
        setActionError(`Added ${attempted} of ${missingToAdd.length} items (${failedCount} failed).`);
        say?.(`Added ${createdIds.length} item${createdIds.length === 1 ? '' : 's'} (${failedCount} failed)`, undo);
      } else {
        const already = attempted - createdIds.length;
        const msg = createdIds.length
          ? already > 0
            ? `Added ${createdIds.length} item${createdIds.length === 1 ? '' : 's'} to shopping list (${already} already on list)`
            : `Added ${createdIds.length} item${createdIds.length === 1 ? '' : 's'} to shopping list`
          : 'Already on shopping list';
        say?.(msg, undo);
      }
      onChanged?.();
    } finally {
      setAdding(false);
    }
  };

  return (
    <div className="peek-body">
      <div className="peek-meta-row">
        <StatusPill tone="accent" icon="food">{recipeId ? 'Planned meal' : 'Meal idea'}</StatusPill>
        {substantiveRows.length > 0 && (
          <PantryRing matched={matchedCount} total={substantiveRows.length} label="In pantry" />
        )}
      </div>

      {!recipeId && (
        <p className="peek-note">No recipe is linked to this meal yet.</p>
      )}

      {waiting && <Pending label="Loading recipe" />}
      {ready && loaded.error && <p className="peek-error" role="alert">{loaded.error}</p>}
      {ready && loaded.pantryError && <p className="peek-error" role="alert">{loaded.pantryError}</p>}

      {recipe && (
        <>
          <div className="peek-scaler-row">
            <span className="peek-label">Servings</span>
            <div className="peek-scaler" role="group" aria-label="Servings">
              {FACTORS.map((f) => (
                <button
                  key={f}
                  type="button"
                  className="btn peek-factor"
                  aria-pressed={factor === f}
                  onClick={() => setFactor(f)}
                >
                  ×{f === 0.5 ? '½' : f}
                </button>
              ))}
            </div>
          </div>

          {rows.length > 0 && (
            <div className="peek-section">
              <p className="peek-label">Ingredients</p>
              <ul className="peek-ing-list">
                {rows.map((row) => {
                  if (row.isHeader) {
                    return <li key={row.idx} className="peek-ing-head">{row.line}</li>;
                  }
                  const isChecked = checked.has(row.idx);
                  return (
                    <li key={row.idx} className={`peek-ing-item${row.inPantry ? ' is-pantry' : ''}${isChecked ? ' is-checked' : ''}`}>
                      <label className="peek-ing-label">
                        <input
                          type="checkbox"
                          checked={isChecked}
                          onChange={() => toggleRow(row.idx)}
                        />
                        <span className="peek-ing-text">{row.scaled}</span>
                      </label>
                      {pantry && (
                        <StatusPill tone={row.inPantry ? 'good' : 'warning'} className="peek-ing-pill">
                          {row.inPantry ? 'In pantry' : 'Missing'}
                        </StatusPill>
                      )}
                    </li>
                  );
                })}
              </ul>
            </div>
          )}
        </>
      )}

      {actionError && <p className="peek-error" role="alert">{actionError}</p>}

      <div className="peek-actions">
        {hasSteps && (
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => onStartCooking(recipe)}
          >
            Start cooking
          </button>
        )}
        {recipe && missingToAdd.length > 0 && (
          <button
            type="button"
            className="btn"
            disabled={adding}
            aria-busy={adding || undefined}
            onClick={handleAddMissing}
          >
            {adding ? 'Adding…' : `Add missing to shopping list (${missingToAdd.length})`}
          </button>
        )}
        <Link to={item.href || '/kitchen'} className="btn btn-ghost" onClick={onClose}>
          Open in Recipe Box
        </Link>
      </div>
    </div>
  );
}

function DiningPeek({ item, onClose, onChanged, onConfirmNight, say }) {
  const planned = item.planned || null;
  const [timeDraft, setTimeDraft] = useState(() => toTimeInput(planned?.time || ''));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  // STRICT PARTNER GUARD: never reveal Confirm, time picker, booking link, or
  // Maps for a surprise night locked to the partner.
  if (planned?.locked) {
    return (
      <div className="peek-body">
        <div className="peek-meta-row">
          <StatusPill tone="neutral">Busy</StatusPill>
        </div>
        <p className="peek-note">That evening is already taken.</p>
        <div className="peek-actions">
          <Link to="/dining" className="btn" onClick={onClose}>
            Open Date Night
          </Link>
        </div>
      </div>
    );
  }

  if (!planned) {
    return (
      <div className="peek-body">
        {item.tag && (
          <div className="peek-meta-row">
            <StatusPill tone="neutral" icon="dining">{item.tag}</StatusPill>
          </div>
        )}
        <div className="peek-actions">
          <Link to="/dining" className="btn" onClick={onClose}>
            Open in Date Night
          </Link>
        </div>
      </div>
    );
  }

  const statusTone = planned.status === 'confirmed'
    ? 'good'
    : planned.status === 'cancelled'
      ? 'critical'
      : 'info';
  const formattedTime = planned.time ? twelveHour(planned.time) : '';
  const mapsUrl = safeHttpUrl(planned.googleMapsUrl || planned.appleMapsUrl)
    || googleDirections(
      {
        name: planned.name || item.title,
        address: planned.address,
        area: planned.neighborhood,
      },
      { city: 'New York' },
    );

  const handleConfirm = async () => {
    if (!onConfirmNight || busy) return;
    setBusy(true);
    setError('');
    try {
      await onConfirmNight(planned);
      onChanged?.();
    } catch (err) {
      setError(err?.message || 'Could not confirm this night.');
    } finally {
      setBusy(false);
    }
  };

  const handleSaveTime = async (e) => {
    e.preventDefault();
    if (!planned.id || busy) return;
    setBusy(true);
    setError('');
    const previousTime = toTimeInput(planned.time || '') || null;
    const nextTime = timeDraft || null;
    try {
      await dining.patch(`/planned-nights/${planned.id}`, {
        reservation_time: nextTime,
      });
      const undo = previousTime !== nextTime ? async () => {
        await dining.patch(`/planned-nights/${planned.id}`, {
          reservation_time: previousTime,
        });
        onChanged?.();
        say?.('Reservation time restored');
      } : undefined;
      say?.(timeDraft ? `Time updated to ${twelveHour(timeDraft)}` : 'Reservation time cleared', undo);
      onChanged?.();
    } catch (err) {
      setError(err?.message || 'Could not update reservation time.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="peek-body">
      <div className="peek-meta-row">
        <StatusPill tone={statusTone} icon="dining">{sentenceCase(planned.status || 'planned')}</StatusPill>
        {formattedTime && (
          <StatusPill tone="neutral" icon="clock">{formattedTime}</StatusPill>
        )}
      </div>

      {planned.notes && <p className="peek-note">{planned.notes}</p>}

      {planned.id != null && (
        <form className="peek-time-form" onSubmit={handleSaveTime}>
          <label className="peek-field" htmlFor="peek-dining-time">
            <span className="peek-label">Change time</span>
            <input
              id="peek-dining-time"
              type="time"
              value={timeDraft}
              onChange={(e) => setTimeDraft(e.target.value)}
            />
          </label>
          <button type="submit" className="btn" disabled={busy} aria-busy={busy || undefined}>
            {busy ? 'Saving…' : 'Save time'}
          </button>
        </form>
      )}

      {error && <p className="peek-error" role="alert">{error}</p>}

      <div className="peek-actions">
        {planned.status === 'planned' && onConfirmNight && (
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy}
            aria-busy={busy || undefined}
            onClick={handleConfirm}
          >
            Confirm
          </button>
        )}
        {mapsUrl && (
          <a href={mapsUrl} {...linkProps(mapsUrl)} className="btn">
            <Icon name="place" size={1} />
            <span>Maps</span>
          </a>
        )}
        <Link to="/dining" className="btn btn-ghost" onClick={onClose}>
          Open in Date Night
        </Link>
      </div>
    </div>
  );
}

function CityPeek({ item, date, onClose, onChanged, say }) {
  const event = item.event || item;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const venue = event.venue || item.meta || '';
  const timeText = event.time ? twelveHour(event.time) : item.when || '';
  const rawStatus = event.event_status || item.tag || 'Saved';
  const statusTone = rawStatus === 'sold_out' || rawStatus === 'cancelled'
    ? 'critical'
    : rawStatus === 'moved'
      ? 'warning'
      : 'info';

  const mapsQuery = [venue || item.title, 'New York'].filter(Boolean).join(', ');
  const mapsUrl = mapsQuery
    ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(mapsQuery)}`
    : null;
  const externalUrl = item.external ? safeHttpUrl(item.href) : safeHttpUrl(event.url);

  const handleAddCalendar = () => {
    downloadEventIcs(
      {
        title: event.title || item.title,
        date: event.date || event.event_date || date,
        time: event.time || item.when,
        venue,
        url: externalUrl || '',
        event_key: event.event_key,
      },
      date,
    );
    say?.('Calendar file downloaded');
  };

  const handleUnsave = async () => {
    if (busy) return;
    const key = event.event_key || null;
    if (!key) {
      setError('Could not identify this saved event.');
      return;
    }
    setBusy(true);
    setError('');
    const restoreBody = {
      title: event.title || item.title,
      date: event.date || event.event_date || date,
      venue: event.venue ?? '',
      time: event.time || '',
      url: externalUrl || '',
      source: event.source || '',
      ...(event.event_status ? { event_status: event.event_status } : {}),
      ...(event.address ? { address: event.address } : {}),
      ...(event.category ? { category: event.category } : {}),
      ...(event.price ? { price: event.price } : {}),
      ...(event.description ? { description: event.description } : {}),
      ...(event.image_url ? { image_url: event.image_url } : {}),
      ...(Array.isArray(event.lineup) && event.lineup.length ? { lineup: event.lineup } : {}),
      ...(event.neighborhood ? { neighborhood: event.neighborhood } : {}),
      ...(event.zip_code ? { zip_code: event.zip_code } : {}),
      ...(event.indoor_outdoor ? { indoor_outdoor: event.indoor_outdoor } : {}),
      ...(event.is_free != null ? { is_free: event.is_free } : {}),
      ...(event.time_of_day ? { time_of_day: event.time_of_day } : {}),
      ...(event.tickets_sold_out != null ? { tickets_sold_out: event.tickets_sold_out } : {}),
    };
    try {
      await city.del(`/saved/${encodeURIComponent(key)}`);
      say?.('Removed from saved events', async () => {
        await city.post('/saved', restoreBody);
        onChanged?.();
        say?.('Saved event restored');
      });
      onChanged?.();
      onClose?.();
    } catch (err) {
      setError(err?.message || 'Could not remove saved event.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="peek-body">
      <div className="peek-meta-row">
        <StatusPill tone={statusTone} icon="city">{sentenceCase(rawStatus)}</StatusPill>
        {timeText && <StatusPill tone="neutral" icon="clock">{timeText}</StatusPill>}
      </div>

      {venue && (
        <p className="peek-detail-line">
          <Icon name="place" size={1} />
          <span>{venue}</span>
        </p>
      )}

      {error && <p className="peek-error" role="alert">{error}</p>}

      <div className="peek-actions">
        <button type="button" className="btn btn-primary" onClick={handleAddCalendar}>
          <Icon name="calendar" size={1} />
          <span>Add to calendar (.ics)</span>
        </button>
        {mapsUrl && (
          <a href={mapsUrl} {...linkProps(mapsUrl)} className="btn">
            <Icon name="place" size={1} />
            <span>Maps</span>
          </a>
        )}
        <button
          type="button"
          className="btn btn-danger"
          disabled={busy}
          aria-busy={busy || undefined}
          onClick={handleUnsave}
        >
          {busy ? 'Removing…' : 'Unsave'}
        </button>
        {externalUrl && (
          <a href={externalUrl} target="_blank" rel="noopener noreferrer" className="btn">
            Event link
          </a>
        )}
        <Link to={item.external ? '/city' : (item.href || '/city')} className="btn btn-ghost" onClick={onClose}>
          Open in NYC Today
        </Link>
      </div>
    </div>
  );
}

function DriverCardOverlay({ name, area, address, onClose }) {
  const closeRef = useRef(null);
  const onCloseRef = useRef(onClose);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const previous = globalThis.document?.activeElement;
    closeRef.current?.focus();
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.stopImmediatePropagation();
        onCloseRef.current?.();
      }
    };
    globalThis.addEventListener('keydown', onKey, true);
    return () => {
      globalThis.removeEventListener('keydown', onKey, true);
      previous?.focus?.();
    };
  }, []);

  const card = (
    <div className="section-trip">
      <div
        className="peek-driver"
        role="dialog"
        aria-modal="true"
        aria-label={`Show driver: ${name}`}
      >
        <div className="peek-driver-copy">
          <p className="peek-driver-name">{name}</p>
          {address && <p className="peek-driver-address">{address}</p>}
          {area && <p className="peek-driver-area">{area}</p>}
        </div>
        <button
          ref={closeRef}
          type="button"
          className="btn btn-primary peek-driver-close"
          onClick={onClose}
        >
          Close
        </button>
      </div>
    </div>
  );

  if (typeof document !== 'undefined' && document.body) {
    return createPortal(card, document.body);
  }
  return card;
}

function TripPeek({ item, onClose, onOpenDriver }) {
  const stop = item.stop || item;
  const venueName = stop.place || stop.name || item.title;
  const area = stop.area || item.meta || '';
  const timeText = item.when || (stop.time || stop.starts != null ? timeColumn(stop.time, stop.starts) : '');
  const bookingKey = typeof stop.booking === 'string' ? stop.booking : stop.booking?.status;
  const bookingLabel = TRIP_BOOKING_LABEL[bookingKey] || item.tag || '';
  const bookingTone = TRIP_BOOKING_TONE[bookingKey] || 'neutral';

  const mapsUrl = googleDirections({
    name: venueName,
    address: stop.address,
    area,
  }) || `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent([venueName, area].filter(Boolean).join(', '))}`;

  return (
    <div className="peek-body">
      <div className="peek-meta-row">
        {bookingLabel && (
          <StatusPill tone={bookingTone} icon="trip">{bookingLabel}</StatusPill>
        )}
        {timeText && <StatusPill tone="neutral" icon="clock">{timeText}</StatusPill>}
      </div>

      {(area || stop.address) && (
        <p className="peek-detail-line">
          <Icon name="place" size={1} />
          <span>{[stop.address, area].filter(Boolean).join(' · ')}</span>
        </p>
      )}

      <div className="peek-actions">
        {mapsUrl && (
          <a href={mapsUrl} {...linkProps(mapsUrl)} className="btn btn-primary">
            <Icon name="place" size={1} />
            <span>Maps</span>
          </a>
        )}
        <button
          type="button"
          className="btn"
          onClick={() => onOpenDriver({ name: venueName, area, address: stop.address || '' })}
        >
          Show driver
        </button>
        <Link to="/trip#plan" className="btn btn-ghost" onClick={onClose}>
          Open in Trip
        </Link>
      </div>
    </div>
  );
}

/**
 * Lazy-loaded daily quick-action sheet opened from a Today timeline item.
 * Keeps the 80% daily flows inside Today (servings + pantry + Cook mode,
 * dining confirm / time edit with strict partner surprise guard, saved event
 * .ics + unsave, trip Maps + Show driver).
 */
export default function TodayPeekSheet({
  item,
  date,
  open,
  onClose,
  onChanged,
  onConfirmNight,
  say,
}) {
  const [cookingRecipe, setCookingRecipe] = useState(null);
  const [driverStop, setDriverStop] = useState(null);

  const itemKey = open && item ? `${item.section || ''}:${item.id || item.title || ''}` : '';
  const [lastKey, setLastKey] = useState(itemKey);
  if (itemKey !== lastKey) {
    setLastKey(itemKey);
    if (cookingRecipe) setCookingRecipe(null);
    if (driverStop) setDriverStop(null);
  }

  const isOpen = Boolean(open && item);

  return (
    <>
      <Sheet
        open={isOpen}
        onClose={onClose}
        dismissible={!driverStop && !cookingRecipe}
        title={item?.title || 'Details'}
        titleId="today-peek-title"
        closeLabel="Close details"
        scope={item?.section ? `section-${item.section}` : ''}
        className="today-peek-sheet"
      >
        {item?.section === 'kitchen' && (
          <KitchenPeek
            key={itemKey}
            item={item}
            open={isOpen}
            onClose={onClose}
            onChanged={onChanged}
            onStartCooking={(recipe) => setCookingRecipe(recipe)}
            say={say}
          />
        )}
        {item?.section === 'dining' && (
          <DiningPeek
            key={itemKey}
            item={item}
            onClose={onClose}
            onChanged={onChanged}
            onConfirmNight={onConfirmNight}
            say={say}
          />
        )}
        {item?.section === 'city' && (
          <CityPeek
            key={itemKey}
            item={item}
            date={date}
            onClose={onClose}
            onChanged={onChanged}
            say={say}
          />
        )}
        {item?.section === 'trip' && (
          <TripPeek
            key={itemKey}
            item={item}
            onClose={onClose}
            onOpenDriver={(stopInfo) => setDriverStop(stopInfo)}
          />
        )}
      </Sheet>

      {cookingRecipe && (
        <Suspense fallback={<Pending label="Opening Cook mode" />}>
          <CookMode recipe={cookingRecipe} onClose={() => setCookingRecipe(null)} />
        </Suspense>
      )}

      {driverStop && (
        <DriverCardOverlay
          name={driverStop.name}
          area={driverStop.area}
          address={driverStop.address}
          onClose={() => setDriverStop(null)}
        />
      )}
    </>
  );
}
