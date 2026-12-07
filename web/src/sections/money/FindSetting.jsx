import { useId, useState } from 'react';
import Icon from '../../shared/Icon.jsx';
import { setFolded } from '../../shared/folds.js';
import { haptic } from '../../shared/haptic.js';

/**
 * "Find a setting" at the top of Money's Settings (2026-11-08: "easier
 * settings to find anything that has been changed"): type a few words and
 * the matching places are listed; tapping one (or Return for the first)
 * opens its fold, and the fold it sits in, and brings it into view, as iOS
 * Settings' search does.
 *
 * Client-side only: the words stay in this field, never in the address or a
 * request (P6). A place is `{ key, title, where, words, folds, heading }`:
 * `folds` are the Fold ids to open, outermost first, and `heading` the id of
 * the heading to bring into view.
 */

const MOST = 8;

/** Lowercase, without accents or curly quotes, so "cafe" finds "Café". */
export function plain(text) {
  return String(text || '').normalize('NFKD').replace(/[̀-ͯ]/g, '').replace(/[’‘]/g, '\'')
    .replace(/[“”]/g, '"').toLowerCase();
}

/** The places every word of `query` is found in, the best first. */
export function matches(places, query) {
  const words = plain(query).split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const scored = [];
  for (const p of places) {
    const title = plain(p.title);
    const all = `${title} ${plain(p.where)} ${plain(p.words)}`;
    if (!words.every((w) => all.includes(w))) continue;
    // A title that starts with the words first, then a title holding them.
    scored.push([title.startsWith(words[0]) ? 0 : words.every((w) => title.includes(w)) ? 1 : 2, p]);
  }
  return scored.sort((a, b) => a[0] - b[0]).map(([, p]) => p).slice(0, MOST);
}

/** Open a place's folds, then bring its heading into view and focus its toggle. */
export function goTo(place) {
  for (const id of place.folds || []) setFolded(id, false);
  const show = () => {
    const heading = document.getElementById(place.heading);
    if (!heading) return;
    heading.scrollIntoView?.({ block: 'start' });
    const target = heading.querySelector('button') || heading.closest('section')?.querySelector('button, input, select');
    target?.focus({ preventScroll: true });
  };
  // After the fold has drawn its body.
  if (typeof requestAnimationFrame === 'function') requestAnimationFrame(show);
  else show();
}

export default function FindSetting({ places }) {
  const [q, setQ] = useState('');
  const found = matches(places, q);
  const listId = useId();
  const go = (place) => {
    haptic();
    setQ('');
    goTo(place);
  };
  return (
    <div className="money-find" role="search" aria-label="Settings">
      <label className="money-search">
        <Icon name="search" />
        <span className="money-sr">Find a setting</span>
        <input type="search" className="money-input" value={q} placeholder="Find a setting" enterKeyHint="go"
          autoComplete="off" autoCorrect="off" spellCheck={false} aria-controls={q ? listId : undefined}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && found[0]) { e.preventDefault(); go(found[0]); }
            if (e.key === 'Escape' && q) { e.preventDefault(); setQ(''); }
          }} />
      </label>
      {q.trim() && (found.length ? (
        <ul className="money-rows money-find-results" id={listId} aria-label="Matching settings">
          {found.map((p) => (
            <li key={p.key}>
              <button type="button" className="money-row money-row-open money-change-row" onClick={() => go(p)}>
                <span className="money-row-main">
                  <span className="money-row-name">{p.title}</span>
                  {p.where && <span className="money-row-sub">{p.where}</span>}
                </span>
                <span className="money-chev" aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="money-dim" id={listId}>No setting matches “{q.trim()}”.</p>
      ))}
      {q.trim() && (
        <p className="money-sr" role="status">{`${found.length} ${found.length === 1 ? 'match' : 'matches'}`}</p>
      )}
    </div>
  );
}
