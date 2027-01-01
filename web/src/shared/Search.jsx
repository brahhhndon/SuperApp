import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { searchEverything } from './api.js';
import Capture from './Capture.jsx';
import { doItems, goItems, readRecent } from './paletteItems.js';
import { SECTIONS } from './sections.js';
import { viewerStorage } from './viewer.js';
import { isPartner } from './viewer.js';

/**
 * One search, all four sections.
 *
 * In the shell rather than in a section, like Today and Schedules, and for the
 * same reason: no section may import another, so none of them could answer
 * "where did I put that". Four things behind one hostname with no way to ask
 * across them is four apps sharing a nav bar.
 *
 * Each result links where the server says it opens (`href`): a recipe opens
 * itself, since the Recipe Box takes ?open= (Oct 26); the rest open the tab
 * that lists them. Every row still shows enough to recognize it, and which
 * section it is in.
 */

const SECTION_NAME = Object.fromEntries(SECTIONS.map((s) => [s.id, s.name]));
const SECTION_PATH = Object.fromEntries(SECTIONS.map((s) => [s.id, s.path]));

// Long enough that typing a word does not fire four searches, short enough
// that it never feels like waiting.
export const DEBOUNCE_MS = 250;

/* Recents, for an empty search (DESIGN.md §6 and the spec: "Empty: recents").
   Two kinds: what was looked for here, kept when a result was opened (so the
   half-typed "chi" of "chicken" never lands in it), and the screens picked
   from the command palette, which keeps its own list (paletteItems.js). */
const TERMS_KEY = 'search.recent';
const TERMS_MAX = 5;

export function readTerms(storage = viewerStorage()) {
  try {
    return JSON.parse(storage?.getItem(TERMS_KEY) || '[]').filter((x) => typeof x === 'string' && x.trim());
  } catch { return []; }
}

export function rememberTerm(term, storage = viewerStorage()) {
  const t = String(term || '').trim();
  if (!t) return;
  try {
    const rest = readTerms(storage).filter((x) => x.toLowerCase() !== t.toLowerCase());
    storage?.setItem(TERMS_KEY, JSON.stringify([t, ...rest].slice(0, TERMS_MAX)));
  } catch { /* recents are a convenience */ }
}

/** The palette's recent picks that go somewhere, newest first. */
export function recentPlaces(recent = readRecent()) {
  const all = [...goItems(), ...doItems()].filter((x) => x.href);
  return recent.map((id) => all.find((x) => x.id === id)).filter(Boolean);
}

function Recents({ onPick }) {
  const [terms] = useState(() => readTerms());
  const [places] = useState(() => recentPlaces());
  if (!terms.length && !places.length) return null;
  return (
    <>
      {terms.length > 0 && (
        <section className="find-group" aria-labelledby="find-recent-terms">
          <h2 id="find-recent-terms">Recent searches</h2>
          {/* One wrapping row: a term is a chip to tap, not a result. */}
          <p className="find-title">
            {terms.map((t) => (
              <button key={t} type="button" className="btn" onClick={() => onPick(t)}>{t}</button>
            ))}
          </p>
        </section>
      )}
      {places.length > 0 && (
        <section className="find-group" aria-labelledby="find-recent-places">
          <h2 id="find-recent-places">Recently opened</h2>
          <ul className="find-list">
            {places.map((x) => (
              <li key={x.id} className="find-row">
                <p className="find-title"><Link className="find-open" to={x.href}>{x.label}</Link></p>
                {x.hint && <p className="find-sub">{x.hint}</p>}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

export default function Search() {
  const [term, setTerm] = useState('');
  const [answer, setAnswer] = useState(null);
  const [searching, setSearching] = useState(false);
  const [failed, setFailed] = useState('');
  const inputRef = useRef(null);
  const requestRef = useRef(0);

  // /search#add (the palette's "Add something") is for Add, which takes the focus itself.
  useEffect(() => { if (globalThis.location?.hash !== '#add') inputRef.current?.focus(); }, []);

  const run = useCallback(async (q) => {
    const mine = ++requestRef.current;
    if (!q.trim()) {
      setAnswer(null);
      setSearching(false);
      setFailed('');
      return;
    }
    setSearching(true);
    try {
      const body = await searchEverything(q);
      // A slower earlier search must not overwrite a faster later one. Typing
      // "chicken" fires several; they can come back in any order.
      if (mine !== requestRef.current) return;
      setAnswer(body);
      setFailed('');
    } catch (err) {
      if (mine !== requestRef.current) return;
      setFailed(err.message || 'That search did not work.');
      setAnswer(null);
    } finally {
      if (mine === requestRef.current) setSearching(false);
    }
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => run(term), DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [term, run]);

  const groups = answer
    ? SECTIONS.map((s) => [s.id, answer.results?.[s.id] || []]).filter(([, rows]) => rows.length)
    : [];
  const errors = Object.entries(answer?.errors || {});
  // "Nothing" is claimed only of what could be read; the list below names the rest.
  const allFailed = errors.length > 0 && Object.keys(answer.results || {}).every((id) => id in answer.errors);
  const nothing = allFailed ? 'The search didn’t work in any section.'
    : errors.length ? `Nothing matching “${answer.query}” in the sections that could be searched.`
      : `Nothing matching “${answer?.query}”.`;

  // Search is a page, so it needs its own way out (Nov 10: "no way to close
  // out of the search"): back to the page it was opened from, or Today when it
  // was the first page of the visit (as the edge swipe in Shell does).
  const navigate = useNavigate();
  // The router's own mark of a visit's first page: its key is "default".
  const first = useLocation().key === 'default';
  const close = useCallback(() => {
    if (first) navigate('/today');
    else navigate(-1);
  }, [navigate, first]);
  useEffect(() => {
    // Not from a field: Escape there is for clearing it, and a note being typed stays.
    const onKey = (e) => { if (e.key === 'Escape' && !e.defaultPrevented && !e.target?.closest?.('input, textarea')) close(); };
    globalThis.addEventListener('keydown', onKey);
    return () => globalThis.removeEventListener('keydown', onKey);
  }, [close]);

  return (
    <div className="find">
      <header className="find-head">
        <div>
          <p className="find-eyebrow">Every section</p>
          <h1>Search</h1>
        </div>
        <button type="button" className="btn find-close" onClick={close}>Close</button>
      </header>

      {/* Add first: on the phone this tab is where things are put in as well
          as found (docs/specs/capture-and-search.md). */}
      {!isPartner() && <Capture />}

      <label className="find-field">
        <span className="visually-hidden">What to look for</span>
        <input
          enterKeyHint="search"
          autoCorrect="off"
          spellCheck={false}
          autoComplete="off"
          ref={inputRef}
          type="search"
          value={term}
          placeholder="Places, recipes, events, roles…"
          onChange={(e) => setTerm(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Escape') setTerm('');
            if (e.key === 'Enter' && answer?.total > 0) rememberTerm(term);
          }}
        />
      </label>

      <div className="find-status" aria-live="polite">
        {failed && <span className="find-error">{failed}</span>}
        {!failed && searching && <span>Looking…</span>}
        {!failed && !searching && answer && (
          <span>
            {answer.total === 0
              ? nothing
              : `${answer.total} result${answer.total === 1 ? '' : 's'} for “${answer.query}”.`}
            {answer.meaning && answer.meaning.ok === false && answer.meaning.note
              && ` Words only: ${answer.meaning.note}.`}
          </span>
        )}
      </div>

      {/* A section that failed is named. "No results" is an answer people
          believe, so a broken recipe box must not be able to look like an
          empty one. */}
      {errors.length > 0 && (
        <ul className="find-broken">
          {errors.map(([section, message]) => (
            <li key={section}>
              {SECTION_NAME[section] || section} could not be searched — {message}
            </li>
          ))}
        </ul>
      )}

      {!term.trim() && !answer && <Recents onPick={(t) => { setTerm(t); inputRef.current?.focus(); }} />}

      {groups.map(([section, rows]) => (
        <section key={section} className="find-group">
          <h2>
            {SECTION_NAME[section] || section}
            <Link className="find-goto" to={SECTION_PATH[section] || '/'}>Open</Link>
          </h2>
          <ul className="find-list">
            {rows.map((row, index) => (
              <li key={`${section}-${index}`} className={row.how === 'meaning' ? 'find-row is-meaning' : 'find-row'}>
                <p className="find-title">
                  {row.href
                    ? <Link className="find-open" to={row.href} onClick={() => rememberTerm(term)}>{row.title}</Link>
                    : row.title}
                  {row.kind && <span className="find-kind">{row.kind}</span>}
                  {/* Found by meaning, not by the words typed: ranked by a
                      model, so dimmer and labeled (docs/specs/ai.md). */}
                  {row.how === 'meaning' && <span className="find-kind find-similar">AI · similar</span>}
                </p>
                {row.subtitle && <p className="find-sub">{row.subtitle}</p>}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
