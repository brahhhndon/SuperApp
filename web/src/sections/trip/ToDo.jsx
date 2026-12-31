/** What still needs doing: what to book next, what is booked, reminders, and the plan’s own clashes. */
import { useContext, useState } from 'react';
import { timeColumn } from '../../shared/time.js';
import { trip as api } from '../../shared/api.js';
import {
  bookedStops, bookingOf, dayLabel, deadlineLabel, linkProps, stopBookingLinks, timeLabel, twelveHour,
} from './lib.js';
import { EditContext } from './editing.js';
import { TripConfigContext } from './tripConfig.js';
import { BookLinks, Chip, Fold, Linked } from './parts.jsx';
import { Actions, Reservation } from './Stop.jsx';

export function Reminders({ items, id = 'reminders', title = 'Don’t forget' }) {
  const { act } = useContext(EditContext);
  const [busy, setBusy] = useState('');
  if (!items?.length) return null;
  const reconfirm = async (r) => {
    setBusy(r.stop_id);
    try {
      await act(() => api.post(`/stops/${r.stop_id}/reservation`, { status: 'Reconfirmed' }), `${r.stop}: reconfirmed`,
        () => api.post(`/stops/${r.stop_id}/reservation`, { status: 'Booked' }));
    } finally {
      setBusy('');
    }
  };
  return (
    <Fold id={id} headingId={`trip-${id}-title`} title={title} className="trip-reminders"
      count={items.length}>
      <ul className="trip-tasks">
        {items.map((r) => (
          <li key={`${r.stop_id}-${r.date}-${r.kind || 'note'}`} className="trip-task">
            <Chip tone={r.days_left <= 1 ? 'critical' : r.days_left <= 3 ? 'warning' : 'dim'}>
              {r.days_left === 0 ? 'Today' : r.days_left === 1 ? 'Tomorrow' : dayLabel(r.date)}
              {r.minute != null ? ` ${timeLabel(r.minute)}` : ''}
            </Chip>
            <div className="trip-task-main">
              <p className="trip-task-name"><span className="trip-key">{deadlineLabel(r).replace(/ \d.*$/, '')}</span> {r.stop}</p>
              <p className="trip-task-detail"><Linked text={r.text} /></p>
              {r.kind === 'reconfirm' && (
                <div className="trip-actions">
                  <button type="button" className="btn" disabled={busy === r.stop_id}
                    onClick={() => reconfirm(r)}>
                    {busy === r.stop_id ? 'Saving…' : 'Mark reconfirmed'}
                  </button>
                </div>
              )}
            </div>
          </li>
        ))}
      </ul>
    </Fold>
  );
}

/** Everything confirmed, in order, with what you need to show or change it. */
export function Booked({ days, toBook }) {
  const { mapCity } = useContext(TripConfigContext);
  const booked = bookedStops(days);
  const waiting = (toBook || []).filter((s) => s.booking.status === 'pending');
  return (
    <Fold id="booked" title="Booked" count={booked.length}>
      {booked.length === 0 ? (
        <p className="trip-dim">Nothing booked yet.</p>
      ) : (
        <ul className="trip-tasks">
          {booked.map((stop) => (
            <li key={stop.id} className="trip-task trip-booked-row">
              <Chip tone="positive">
                {/* Your own words for the time when you wrote some — "Lands 11:45am
                    (departs JFK 8:10am New York time)" says more about a flight
                    than its departure on Mexico City's clock. */}
                {dayLabel(stop.date)}{timeColumn(stop.time, stop.starts) ? ` · ${timeColumn(stop.time, stop.starts)}` : ''}
              </Chip>
              <div className="trip-task-main">
                <p className="trip-task-name">{stop.name}</p>
                <Reservation stop={stop} />
                <Actions stop={stop} />
              </div>
            </li>
          ))}
        </ul>
      )}
      {waiting.length > 0 && (
        <>
          <p className="trip-subhead">Waiting on a reply</p>
          <ul className="trip-tasks">
            {waiting.map((stop) => (
              <li key={stop.id} className="trip-task">
                <Chip tone="dim">{dayLabel(stop.date)}</Chip>
                <div className="trip-task-main">
                  <p className="trip-task-name">{stop.name}</p>
                  <p className="trip-meta">{stop.booking.detail}</p>
                  {stop.confirmation && <p className="trip-task-detail"><Linked text={stop.confirmation} /></p>}
                  <div className="trip-actions trip-booklinks"><BookLinks links={stopBookingLinks(stop, mapCity)} limit={2} /></div>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </Fold>
  );
}

const SHORT_LIST = 6;
export function BookNext({ items }) {
  const { mapCity } = useContext(TripConfigContext);
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, SHORT_LIST);
  return (
    <Fold id="book" headingId="trip-book-title" title="Book next"
      count={items.length}>
      {items.length === 0 ? (
        <p className="trip-dim">Nothing left to book.</p>
      ) : (
        <ul className="trip-tasks is-status">
          {shown.map((stop) => {
            const state = bookingOf(stop.booking.status);
            const place = stop.places.find((p) => p.name === stop.booking.place) || stop.places[0];
            return (
              <li key={stop.id} className="trip-task">
                <Chip tone={state.tone}>{state.label}</Chip>
                <div className="trip-task-main">
                  <p className="trip-task-name">{stop.name}</p>
                  <p className="trip-meta">
                    {dayLabel(stop.date)}{stop.time ? ` · ${timeColumn(stop.time, stop.starts)}` : ''}
                    {place && place.name !== stop.name ? ` · ${place.name}` : ''}
                  </p>
                  <p className="trip-task-detail"><Linked text={stop.booking.detail} /></p>
                  {place?.how_to_book && <p className="trip-how">{twelveHour(place.how_to_book)}</p>}
                  <div className="trip-actions trip-booklinks"><BookLinks links={stopBookingLinks(stop, mapCity)} limit={2} /></div>
                </div>
                {stop.url && (
                  <a className="trip-link" href={stop.url} {...linkProps(stop.url)}>
                    Notion →
                  </a>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {items.length > SHORT_LIST && (
        <button type="button" className="trip-more" onClick={() => setAll((v) => !v)}>
          {all ? 'Show fewer' : `Show all ${items.length}`}
        </button>
      )}
    </Fold>
  );
}

/**
 * Plan checks: Itinerary fields that contradict each other — a stop marked
 * "No booking needed" with a Sold out or Requested reservation, or two stops
 * that clash. Read-only; the fix is made in Notion. Closed-at-that-time is
 * "Hours to check" above.
 */
const CHECK_KIND = { overlap: 'Clash', booking: 'Booking', hours: 'Hours', calendar: 'Calendar' };

export function PlanChecks({ checks }) {
  if (!checks) return null;
  return (
    <Fold id="plan-checks" title="Plan checks" count={checks.length}>
      {checks.length === 0 ? (
        <p className="trip-dim">
          No stop’s fields contradict each other, no two planned stops clash, the research’s hours check has no
          warnings, and nothing clashes with the calendar.
        </p>
      ) : (
        <ul className="trip-tasks is-status">
          {checks.map((c) => (
            <li key={`${c.kind}-${c.stop_id}-${c.other_id || ''}`} className="trip-task">
              <Chip tone={c.severity === 'closed' ? 'critical' : 'warning'}>{CHECK_KIND[c.kind] || 'Check'}</Chip>
              <div className="trip-task-main">
                <p className="trip-task-name">{c.stop}</p>
                <p className="trip-meta">{dayLabel(c.date)}{c.time ? ` · ${twelveHour(c.time)}` : ''}</p>
                <p className="trip-task-detail"><Linked text={c.detail} /></p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </Fold>
  );
}
