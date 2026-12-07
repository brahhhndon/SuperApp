import Pending from '../../../shared/Pending.jsx';
import { dayDate } from '../../../shared/time.js';
import { isPartner } from '../../../shared/viewer.js';

/**
 * Follows (docs/specs/nyc-today.md: "following a venue or artist puts their
 * new announcements in the morning brief"). Two pieces:
 *
 *   - `FollowSheet` (FollowSheet.jsx, loaded when first opened): from a card,
 *     follow its venue or one of its acts (or a name typed in).
 *   - `FollowingStrip`: under the saved strip, who you follow, the shows
 *     found for them (news marked "New"), Unfollow, and the owner's Import
 *     from Lidarr when the server says Lidarr is set up.
 *
 * The server keeps follows per person and matches by name with no model; the
 * nightly look at 07:10 is what turns a new listing into news and a push.
 */

export function FollowingStrip({ data, open, onToggle, onUnfollow, onImport, importing, busy }) {
  if (!data) return <div className="saved-strip" aria-hidden="true"><span className="saved-toggle is-pending">&nbsp;</span></div>;
  const follows = data.follows || [];
  const shows = data.shows || [];
  const fresh = shows.filter((s) => s.new).length;
  // His library: never drawn for her (the server also leaves it out of her answer).
  const lidarr = data.lidarr?.configured && !isPartner();
  if (!follows.length && !lidarr) {
    return <div className="saved-strip"><p className="saved-none">Follow an artist or venue from any event</p></div>;
  }
  const artists = follows.filter((f) => f.kind === 'artist');
  const venues = follows.filter((f) => f.kind === 'venue');
  return (
    <div className="saved-strip">
      <button type="button" className={`saved-toggle${open ? ' open' : ''}`} aria-expanded={open} onClick={onToggle}>
        Following {follows.length}{fresh ? ` · ${fresh} new` : ''}
        <span aria-hidden="true">{open ? ' ▾' : ' ▸'}</span>
      </button>
      {open && (
        <div className="following-body">
          {shows.length > 0 && (
            <ul className="saved-list" aria-label="Their shows">
              {shows.map((s) => (
                <li key={s.id}>
                  <span className="saved-when">{dayDate(s.event_date)}</span>
                  {s.url ? <a href={s.url} target="_blank" rel="noopener noreferrer">{s.title}</a> : <span>{s.title}</span>}
                  {s.venue && <span className="saved-venue">{s.venue}</span>}
                  {s.new && <span className="follow-new">New</span>}
                </li>
              ))}
            </ul>
          )}
          {shows.length === 0 && follows.length > 0 && (
            <p className="saved-none">No shows found for them yet. The 7:10am look checks the weeks ahead.</p>
          )}
          {[['Artists', artists], ['Venues', venues]].map(([label, rows]) => rows.length > 0 && (
            <div key={label}>
              <h3 className="follow-head">{label}</h3>
              <ul className="following-list">
                {rows.map((f) => (
                  <li key={f.id}>
                    <span>{f.name}</span>
                    <button type="button" className="ics-link" disabled={busy} onClick={() => onUnfollow(f)}
                      aria-label={`Unfollow ${f.name}`}>
                      Unfollow
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
          {lidarr && (
            <div className="follow-import">
              <button type="button" className="btn" disabled={importing || busy} onClick={onImport}>
                Import from Lidarr
              </button>
              {importing && <Pending label="Reading your Lidarr library" />}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
