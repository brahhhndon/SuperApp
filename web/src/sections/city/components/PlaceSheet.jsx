import Sheet from '../../../shared/Sheet.jsx';
import EventCard from './EventCard.jsx';
import { distanceWords, pointOf } from '../mapData.js';

/**
 * What a tapped pin holds: its events, as the list draws them, in the one
 * sheet. A venue with three shows tonight is one pin and one sheet of three.
 * Its own file, so it loads with the map.
 */
export default function PlaceSheet({ events, me, onClose, savedKeys, onToggleSaved, onAddToCalendar, onFollow }) {
  const open = Boolean(events?.length);
  const first = events?.[0];
  const away = open ? distanceWords(me, pointOf(first)) : '';
  const approximate = open && events.every((e) => e.geo === 'osm');
  return (
    <Sheet open={open} onClose={onClose} scope="section-city" title={first?.venue || 'Here'}
      closeLabel="Close place">
      {open && (
        <div className="place-sheet">
          {(away || approximate) && (
            <p className="place-sheet-note">
              {[away, approximate ? 'Pin placed from the venue’s name' : ''].filter(Boolean).join(' · ')}
            </p>
          )}
          <div className="events-grid">
            {events.map((event, i) => (
              <EventCard
                key={`${event.event_key || event.title}-${i}`}
                event={event}
                showDay={new Set(events.map((e) => e._event_date)).size > 1}
                onAddToCalendar={onAddToCalendar}
                saved={savedKeys?.has(event.event_key)}
                onToggleSaved={onToggleSaved}
                onFollow={onFollow}
              />
            ))}
          </div>
        </div>
      )}
    </Sheet>
  );
}
