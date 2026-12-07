import { useState } from 'react';
import Sheet from '../../../shared/Sheet.jsx';
import { followableArtists, followKey } from '../lib.js';

/**
 * From a card, follow its venue or one of its acts, or a name typed in when
 * the title is a tour name. One sheet for the page. Its own file so the
 * drawer loads when a Follow is first tapped, not with the first paint.
 */
export default function FollowSheet({ event, follows, onFollow, onUnfollow, onClose, busy }) {
  const [typed, setTyped] = useState('');
  const open = Boolean(event);
  const followed = (kind, name) => (follows || []).find((f) => f.kind === kind && followKey(f.name) === followKey(name));
  const artists = event ? followableArtists(event) : [];

  const choice = (kind, name, label) => {
    const on = followed(kind, name);
    return (
      <li key={`${kind}:${name}`}>
        <button type="button" className={`follow-choice${on ? ' is-on' : ''}`} aria-pressed={Boolean(on)} disabled={busy}
          onClick={() => (on ? onUnfollow(on) : onFollow(kind, name, event))}>
          <span className="follow-choice-name">{name}</span>
          <span className="follow-choice-kind">{on ? 'Following' : label}</span>
        </button>
      </li>
    );
  };

  return (
    <Sheet open={open} onClose={onClose} scope="section-city" title="Follow" closeLabel="Close follow">
      {event && (
        <div className="follow-sheet">
          <p className="follow-note">New shows they announce appear in your morning brief, with one alert.</p>
          {artists.length > 0 && (
            <>
              <h3 className="follow-head">Artists</h3>
              <ul className="follow-choices">
                {artists.map((name) => choice('artist', name, 'Follow artist'))}
              </ul>
            </>
          )}
          {event.venue && (
            <>
              <h3 className="follow-head">Venue</h3>
              <ul className="follow-choices">
                {choice('venue', event.venue, 'Follow venue')}
              </ul>
            </>
          )}
          <form className="follow-typed" onSubmit={(e) => {
            e.preventDefault();
            if (typed.trim()) { onFollow('artist', typed.trim()); setTyped(''); }
          }}>
            <label htmlFor="follow-typed-name">Another artist</label>
            <div className="follow-typed-row">
              <input id="follow-typed-name" type="text" value={typed} autoComplete="off"
                onChange={(e) => setTyped(e.target.value)} placeholder="Name as billed" />
              <button type="submit" className="btn" disabled={busy || !typed.trim()}>Follow</button>
            </div>
          </form>
        </div>
      )}
    </Sheet>
  );
}
