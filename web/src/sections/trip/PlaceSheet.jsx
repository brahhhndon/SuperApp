import { lazy, useContext, useState } from 'react';
import Icon from '../../shared/Icon.jsx';
import LiveCheck from './LiveCheck.jsx';
import { ShowDriver } from './Offline.jsx';
import PlaceActions from './PlaceActions.jsx';
import { BookLinks, Chip, Linked, Prose, WriteUp } from './parts.jsx';
import { PlaceContext } from './places.js';
import { TripConfigContext } from './tripConfig.js';
import {
  citymapperUrl, closedOn, dayLabel, directionsUrl, homeLabel, honors, hoursFor, isSaved, linkProps, metersLabel, openNowLabel,
  placeFacts, placeLinks, plainLabel, ratingLabel, tierLabel, twelveHour, uberUrl, visitsOf, whatLabel,
} from './lib.js';

// Base UI's Drawer loads the first time a place opens; Trip's App holds the
// Suspense boundary.
const Sheet = lazy(() => import('../../shared/Sheet.jsx'));

/**
 * Everything about one place in one card, opened from anywhere a place shows.
 *
 * Friends' words come first — on a phone at the door they are the reason to
 * go in — then where it sits in the plan, its recognition, the research's
 * note, its hours and how to book. Then the buttons: get there, book it, save
 * it, put it on a day.
 *
 * The shared Sheet (Base UI Drawer): from the bottom on a phone, at two
 * heights, swiped down to close; a panel at the side on a wide screen.
 * Escape, Close, a tap outside or Back closes it, and focus goes back where
 * it was. Show driver opens over it; while it is up a tap on the card does
 * not count as a tap outside the sheet, and Back or Escape closes the card
 * alone. (Hiding the sheet for it left an extra history entry behind.)
 */
export default function PlaceSheet({ place, onClose }) {
  const { goToDay, days, todayIso } = useContext(PlaceContext);
  const { isDefault, spanish, mapCity } = useContext(TripConfigContext);        // Día de Muertos hours and the Spanish driver card are Mexico City's
  const [driver, setDriver] = useState(false);

  // Closed: the sheet stays mounted, empty, so it can slide away.
  if (!place) return <><Sheet open={false} onClose={onClose} scope="section-trip" className="trip-place-sheet" /></>;
  const visits = visitsOf(days, place.id);
  const tier = tierLabel(place.tier);
  const directions = directionsUrl(place, 'walking', { city: mapCity });
  const transit = directionsUrl(place, 'transit', { city: mapCity });
  const uber = uberUrl(place);
  // Citymapper knows Mexico City's metro, Metrobús and buses; it needs an
  // exact pin, so a place whose coordinates are rounded gets none.
  const citymapper = citymapperUrl(place);
  const links = placeLinks(place, mapCity);
  const open = place.open ? openNowLabel({ status: place.open }) : null;
  const far = place.from_me != null ? `${metersLabel(place.from_me)} from you` : homeLabel(place) && `${homeLabel(place)} from home`;
  const badges = [
    ...(place.shortlists || []),
    ...(place.signals || []),
    // The research pass's Walk-in answer, where there is one, says this better.
    ...(place.reserve && !place.walk_in ? ['Reserve ahead'] : []),
    ...(place.tags || []),
  ];
  const facts = placeFacts(place);
  const awards = honors(place);
  // The planned days "Closed on trip days" names: a visit that will meet a shut door.
  const shut = [...new Set(visits.map((v) => v.date).filter((d) => closedOn(place, d)))];
  const today = hoursFor(place, todayIso, isDefault);
  const titleId = `trip-sheet-${place.id}`;

  return (
    <>
    <Sheet open onClose={onClose} dismissible={!driver} scope="section-trip" className="trip-place-sheet" titleId={titleId}
      title={<span className="trip-sheet-name">{place.name}{isSaved(place) && <span className="trip-saved" aria-label="Saved"> ♥</span>}</span>}
      head={(
        <>
          <p className="trip-meta">
            {[whatLabel(place), place.neighborhood || plainLabel(place.zone), far].filter(Boolean).join(' · ')}
          </p>
          {ratingLabel(place) && <p className="trip-meta">{ratingLabel(place)} on Google</p>}
          {place.price_pp && <p className="trip-meta">Per person: {place.price_pp}</p>}
          {place.order_this && <p className="trip-order"><span className="trip-key">Order</span> {place.order_this}</p>}
        </>
      )}>
        <div className="trip-sheet-body">
          <p className="trip-sheet-badges">
            {shut.map((d) => <Chip key={`shut-${d}`} tone="warning">Closed {dayLabel(d)}</Chip>)}
            {tier && <Chip tone="accent">{tier}</Chip>}
            {awards.map((a) => <Chip key={a.key} tone="accent">{a.label}</Chip>)}
            {facts.map((f) => <Chip key={f.key} tone={f.tone}>{f.label}</Chip>)}
            {place.standout && <Chip tone="quiet">Standout</Chip>}
            {badges.map((b) => <Chip key={b} tone="quiet">{plainLabel(b)}</Chip>)}
            {open && open.label !== 'Hours unknown' && <Chip tone={open.tone}>{open.label}</Chip>}
            {place.status && place.status !== 'Want to go' && <Chip tone="dim">{place.status}</Chip>}
          </p>
          {place.lists?.length > 0 && <p className="trip-recs">From {place.lists.join(' · ')}</p>}

          <dl className="trip-facts">
            {(place.friends || []).map((f) => (
              <div key={f.who} className="trip-fact is-friend">
                <dt>{f.who}</dt>
                <dd><blockquote className="trip-quote">{f.said}</blockquote></dd>
              </div>
            ))}
            {visits.length > 0 && (
              <div className="trip-fact">
                <dt>In the plan</dt>
                <dd>
                  <ul className="trip-visits">
                    {visits.map(({ date, stop }) => (
                      <li key={stop.id}>
                        <button type="button" className="trip-placelink" onClick={() => goToDay(date)}>
                          {dayLabel(date)}{stop.time ? ` · ${twelveHour(stop.time)}` : ''} — {stop.name}
                          <span className="trip-placelink-mark" aria-hidden="true">›</span>
                        </button>
                        {(stop.booking?.status === 'booked' || String(stop.booking_state || '').toLowerCase() === 'booked')
                          && <Chip tone="positive">Booked</Chip>}
                      </li>
                    ))}
                  </ul>
                </dd>
              </div>
            )}
            {place.accolades && <div className="trip-fact"><dt>Recognition</dt><dd>{place.accolades}</dd></div>}
            {place.notes && <div className="trip-fact"><dt>Good to know</dt><dd><Prose text={place.notes} pageId={place.id} /></dd></div>}
            {today.holiday && (
              <div className="trip-fact">
                <dt>Hours today (Día de Muertos)</dt>
                <dd><Linked text={today.text} /></dd>
              </div>
            )}
            {place.hours && (
              <div className={`trip-fact${today.holiday ? ' is-dim' : ''}`}>
                <dt>{today.holiday ? 'Regular hours' : 'Hours'}</dt>
                <dd>{twelveHour(place.hours)}{place.open && place.open !== 'unknown' && place.open_detail
                  ? <span className="trip-dim"> — today, {twelveHour(place.open_detail)}</span> : null}</dd>
              </div>
            )}
            {place.how_to_book && <div className="trip-fact"><dt>How to book</dt><dd><Linked text={place.how_to_book} /></dd></div>}
            {isDefault && place.holiday_hours && !today.holiday && (
              <div className="trip-fact"><dt>Día de Muertos</dt><dd><Linked text={place.holiday_hours} /></dd></div>
            )}
            {place.closed_on_trip_days && (
              <div className="trip-fact"><dt>On trip days</dt><dd>{place.closed_on_trip_days}</dd></div>
            )}
            {place.dress_code && <div className="trip-fact"><dt>Dress code</dt><dd>{place.dress_code}</dd></div>}
            {place.typical_wait && <div className="trip-fact"><dt>Typical wait</dt><dd>{place.typical_wait}</dd></div>}
            {place.reservation_window && (
              <div className="trip-fact"><dt>Reservations open</dt><dd>{place.reservation_window}</dd></div>
            )}
            {place.review_summary && <div className="trip-fact"><dt>What reviewers say</dt><dd>{place.review_summary}</dd></div>}
          </dl>

          <div className="trip-actions">
            {directions && (
              <span className="trip-go" role="group" aria-label="Get there">
                <a className="btn btn-primary" href={directions} {...linkProps(directions)}><Icon name="place" /> Walk</a>
                <a className="btn trip-go-alt" href={transit} {...linkProps(transit)}>Transit</a>
                {citymapper && <a className="btn trip-go-alt" href={citymapper} {...linkProps(citymapper)}>Citymapper</a>}
                {uber && <a className="btn trip-go-alt" href={uber} {...linkProps(uber)}>Uber</a>}
                {place.address && (isDefault || spanish) && (
                  <button type="button" className="btn trip-go-alt" onClick={() => setDriver(true)}>
                    Show driver
                  </button>
                )}
              </span>
            )}
            <BookLinks links={links} limit={5} />
            {place.url && <a className="btn" href={place.url} {...linkProps(place.url)}>Notion →</a>}
          </div>
          <LiveCheck place={place} />
          <PlaceActions place={place} />
          <WriteUp pageId={place.id} />
          {(place.verified || place.verify_notes) && (
            <details className="trip-checked">
              <summary>Checked{place.verified ? ` ${dayLabel(place.verified)}` : ''}</summary>
              {place.verify_notes ? <Prose text={place.verify_notes} /> : <p className="trip-dim">No notes.</p>}
            </details>
          )}
        </div>
    </Sheet>
    <ShowDriver place={driver ? place : null} onClose={() => setDriver(false)} />
    </>
  );
}
