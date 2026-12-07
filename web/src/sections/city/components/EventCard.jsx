import Icon from '../../../shared/Icon.jsx';
import { CATEGORY_ICON, categoryKey } from '../constants.js';
import { EVENT_STATUS_WORDS, eventStatus, formatCardDate } from '../lib.js';
import { placeIdOf } from '../mapData.js';
import { twelveHour } from '../../../shared/time.js';

/**
 * One event.
 *
 * The original built this as an HTML string and assigned the whole grid at once
 * — appending per card re-parsed the entire grid every time. React makes that
 * concern go away, and takes the manual `escHtml` on every interpolated field
 * with it: eleven call sites in the string version, each one a place an event
 * title with an apostrophe could break the markup.
 */
/**
 * The venue and its address, without saying the venue twice: an address
 * that already starts with it ("Public Records, Brooklyn, NY") read
 * "Public Records · Public Records, Brooklyn, NY" on every such card
 * (iPhone simulator walk, Oct 29).
 */
export function venueLine(venue, address) {
  if (!address) return venue;
  const v = String(venue || '').trim().toLowerCase();
  return v && String(address).trim().toLowerCase().startsWith(v) ? address : `${venue} · ${address}`;
}

export default function EventCard({
  event,
  showDay,
  onAddToCalendar,
  saved,
  onToggleSaved,
  onFollow,
  onHoverPlace,
  pinActive = false,
}) {
  // An explicit boolean from the server wins; otherwise read the price string.
  const isFree = typeof event.is_free === 'boolean'
    ? event.is_free
    : !event.price || event.price.toLowerCase().includes('free');

  const priceLabel = event.price || (isFree ? 'Free' : 'Unknown');
  const io = (event.indoor_outdoor || '').toLowerCase();
  // Sold out, cancelled and moved are each said in words (they were all
  // "Sold Out" until 2026-11-06). The first two are struck through: the
  // listing is no use to you. A moved event is still on, somewhere else.
  const status = eventStatus(event);
  const moved = status === 'moved';
  const struck = status === 'sold_out' || status === 'cancelled';
  const lineup = Array.isArray(event.lineup) ? event.lineup : [];
  const category = event.category || 'Event';
  const image = event.image_url || '';
  const pid = placeIdOf(event);

  // No direct link on the event — send the reader to a search rather than a
  // dead card. Visibly dimmed so the difference is obvious.
  const fallbackSearch = `https://www.google.com/search?q=${
    encodeURIComponent(`${event.title || ''} ${event.venue || ''} Brooklyn`)}`;

  return (
    <article
      className={`event-card${struck ? ' sold-out' : ''}${pinActive ? ' is-pin-active' : ''}`}
      data-place-id={pid || undefined}
      onMouseEnter={onHoverPlace ? () => onHoverPlace(pid) : undefined}
      onMouseLeave={onHoverPlace ? () => onHoverPlace(null) : undefined}
      onFocus={onHoverPlace ? () => onHoverPlace(pid) : undefined}
      onBlur={onHoverPlace ? (e) => {
        if (!e.currentTarget.contains(e.relatedTarget)) onHoverPlace(null);
      } : undefined}
    >
      {image && (
        <div className="card-hero">
          <img
            className="card-hero-img"
            src={image}
            alt=""
            loading="lazy"
            decoding="async"
          />
          <div className="card-hero-badge">
            <span className="card-emoji">
              <Icon name={CATEGORY_ICON[categoryKey(event.category)] || 'place'} size={1.3} />
            </span>
            <span className={`card-category cat-${categoryKey(event.category)}`} style={{ margin: 0 }}>
              {category}
            </span>
          </div>
        </div>
      )}

      <div className="card-top">
        {!image && (
          <span className="card-emoji" aria-hidden="true">
            <Icon name={CATEGORY_ICON[categoryKey(event.category)] || 'place'} size={1.3} />
          </span>
        )}
        <div className="card-meta">
          <h4 className="card-title">{event.title || 'Event'}</h4>
          {!image && (
            <span className={`card-category cat-${categoryKey(event.category)}`}>{category}</span>
          )}
        </div>
      </div>

      {lineup.length > 0 && (
        <div className="card-lineup">
          <span aria-hidden="true">＋</span> with {lineup.join(', ')}
        </div>
      )}

      {event.venue && (
        <div className="card-venue">
          <Icon name="place" /> {venueLine(event.venue, event.address)}
          {event.neighborhood && <span className="nbhd-chip">{event.neighborhood}</span>}
        </div>
      )}

      {/* Only when the results span more than one day. On a single-date search
          this would repeat the same date on every card. */}
      {showDay && event._event_date && (
        <div className="card-day">
          <Icon name="calendar" /> {formatCardDate(event._event_date)}
        </div>
      )}

      {event.time && (
        <div className="card-time"><Icon name="clock" /> {twelveHour(event.time)}</div>
      )}

      {(io === 'outdoor' || io === 'both' || status) && (
        <div className="card-badges">
          {io === 'outdoor' && <span className="badge badge-outdoor"><Icon name="outdoor" />Outdoor</span>}
          {io === 'both' && <span className="badge badge-both"><Icon name="indoor" />Indoor &amp; Outdoor</span>}
          {status && (
            <span className={`badge badge-${moved ? 'moved' : 'soldout'}`}>
              <Icon name={moved ? 'calendar' : 'soldout'} />{EVENT_STATUS_WORDS[status]}
            </span>
          )}
        </div>
      )}

      {event.description && <div className="card-desc">{event.description}</div>}

      <div className="card-footer">
        <span className={`price-tag ${isFree ? '' : 'paid'}`}>{priceLabel}</span>

        {event._event_date && (
          <button
            type="button"
            className="ics-link"
            onClick={() => onAddToCalendar(event)}
            title="Add to calendar"
          >
            <Icon name="calendar" /> Add
          </button>
        )}

        {/* Keeping one event, as opposed to saving the whole day as a digest.
            Undated events cannot be kept — there is nothing to file them
            under — so they get no star rather than a star that fails. */}
        {onToggleSaved && event._event_date && (
          <button
            type="button"
            className={`save-star${saved ? ' on' : ''}`}
            aria-pressed={!!saved}
            title={saved ? 'Saved — tap to remove' : 'Save this event'}
            onClick={() => onToggleSaved(event)}
          >
            <span aria-hidden="true">{saved ? '★' : '☆'}</span>
            <span className="visually-hidden">
              {saved ? `Remove ${event.title || 'this event'} from saved`
                     : `Save ${event.title || 'this event'}`}
            </span>
          </button>
        )}

        {/* Follow the artist or the venue: their next announcement reaches
            the morning brief (apps/city/follows.py). Opens one sheet for the page. */}
        {onFollow && (
          <button type="button" className="ics-link" onClick={() => onFollow(event)}
            aria-label={`Follow the artist or venue of ${event.title || 'this event'}`}>
            <Icon name="plus" /> Follow
          </button>
        )}

        {event.url ? (
          <a className="more-link" href={event.url} target="_blank" rel="noopener noreferrer">
            More info<span aria-hidden="true"> →</span>
            <span className="visually-hidden"> about {event.title || 'this event'}</span>
          </a>
        ) : (
          <a
            className="more-link"
            href={fallbackSearch}
            target="_blank"
            rel="noopener noreferrer"
            style={{ opacity: 0.6 }}
            title="No direct link — search Google"
          >
            Search<span aria-hidden="true"> →</span>
            <span className="visually-hidden"> Google for {event.title || 'this event'}</span>
          </a>
        )}
      </div>

      {event.source && <div className="event-source">via {event.source}</div>}
    </article>
  );
}
