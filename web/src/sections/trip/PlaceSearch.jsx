import { useEffect, useId, useRef, useState } from 'react';
import { trip as api } from '../../shared/api.js';

/**
 * A line of text that finds a place (the server asks the geocoding service, apps/trip/geocode.py: the browser
 * never does), and a tap on a result picks it: name, country, map pin, time zone and currency. Used by the new
 * trip's "Where" and "Where you're staying", and by changing a trip's home base.
 *
 * `onPick(result)` gets `{name, label, region, country, country_code, lat, lon, timezone, currency}`.
 *
 * `kind="stay"` finds a hotel or a street address instead of a city (review 2026-11-13, Fix-first #19: the city
 * search found neither, and the pin fell back to the city's center): Google Places when the server has a key, else
 * OpenStreetMap, biased to `near` (the trip's city, `{lat, lon, ...}`). A stay result also has `address`, `source`
 * ('google' | 'osm', credited under the list as each service asks) and `street_only` (the pin is the street's middle,
 * not the door). The result picked is said under the line, with its address, so a wrong pick is seen before Create.
 */
/*
 * A combobox as the pattern says (review L7): the input names the list it controls only while there is one, the arrow
 * keys move through the options (`aria-activedescendant` says which), Enter picks it and Escape closes the list; an
 * option is the row itself, not a button inside a row that says it is an option.
 */
const WAIT = 350;                    // ms after the last key before asking
const MIN = 2;                       // letters

const CREDIT = { google: 'Google Maps', osm: '© OpenStreetMap contributors' };

export default function PlaceSearch({ label, hint, placeholder, initial = '', onPick, onText, kind = 'city', near = null }) {
  const id = useId();
  const [text, setText] = useState(initial);
  const [picked, setPicked] = useState(initial);        // what the line says since a pick: not asked again
  const [results, setResults] = useState([]);
  const [source, setSource] = useState(null);              // which service answered the list on screen
  const [chosen, setChosen] = useState(null);              // the stay result picked, said under the line
  const [state, setState] = useState('idle');             // idle | searching | none | failed
  const ask = useRef(0);
  const [active, setActive] = useState(-1);                 // the option the arrow keys are on

  // Nothing to ask for a line that is too short, or that is the label of the place just picked.
  const q = text.trim();
  const idle = q.length < MIN || q === picked.trim();
  const stay = kind === 'stay';
  const nearLat = near?.lat;
  const nearLon = near?.lon;

  useEffect(() => {
    if (idle) { ask.current += 1; return undefined; }       // an answer still on its way is no longer wanted
    const turn = ++ask.current;
    const timer = setTimeout(async () => {
      setState('searching');
      try {
        const body = stay
          ? { q, kind: 'stay', ...(nearLat != null && nearLon != null ? { near: { ...near, lat: nearLat, lon: nearLon } } : {}) }
          : { q };
        const got = await api.post('/trips/geocode', body);
        if (turn !== ask.current) return;                  // a newer line of text has been asked since
        setResults(got?.results || []);
        setSource(got?.source || null);
        setState((got?.results || []).length ? 'idle' : 'none');
      } catch {
        if (turn === ask.current) { setResults([]); setState('failed'); }
      }
    }, WAIT);
    return () => clearTimeout(timer);
    // `near` is read by its pin only: a new object for the same city is not a new question.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, idle, stay, nearLat, nearLon]);

  const found = idle ? [] : results;
  const status = idle ? 'idle' : state;

  const pick = (result) => {
    ask.current += 1; setPicked(result.label); setResults([]); setState('idle'); setActive(-1); setText(result.label);
    setChosen(stay ? result : null); onPick(result);
  };
  const optionId = (i) => `${id}-option-${i}`;
  const onKeyDown = (e) => {
    if (!found.length) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive((i) => (i + 1) % found.length); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive((i) => (i <= 0 ? found.length - 1 : i - 1)); }
    else if (e.key === 'Enter' && active >= 0) { e.preventDefault(); pick(found[active]); }
  };
  // Escape closes the list and nothing else: the sheet this sits in would close too if it heard it. The sheet listens
  // first, so this does too, in the capture phase (as the driver card does, Offline.jsx), and only while a list is open.
  const listed = found.length > 0;
  useEffect(() => {
    if (!listed) return undefined;
    const onEscape = (e) => {
      if (e.key !== 'Escape') return;
      e.stopImmediatePropagation();
      setResults([]);
      setActive(-1);
    };
    globalThis.addEventListener('keydown', onEscape, true);
    return () => globalThis.removeEventListener('keydown', onEscape, true);
  }, [listed]);

  return (
    <div className="trip-place-search">
      <label className="trip-field" htmlFor={id}>
        <span className="trip-key">{label}</span>
        <input id={id} type="text" autoComplete="off" role="combobox" aria-autocomplete="list" aria-expanded={found.length > 0}
          aria-controls={found.length > 0 ? `${id}-list` : undefined}
          aria-activedescendant={found.length > 0 && active >= 0 ? optionId(active) : undefined}
          value={text} placeholder={placeholder} maxLength={120} onKeyDown={onKeyDown}
          onChange={(e) => { setText(e.target.value); setActive(-1); if (chosen && e.target.value.trim() !== chosen.label) setChosen(null); onText?.(e.target.value); }} />
      </label>
      {hint && <p className="trip-meta">{hint}</p>}
      <p className="trip-meta" role="status">
        {status === 'searching' && 'Looking…'}
        {status === 'none' && (stay
          ? `Nothing found${near?.name ? ` near ${near.name}` : ''}: try the street and number, or the hotel's name as it spells it.`
          : 'No place found: try the city and the country.')}
        {status === 'failed' && 'The place search could not be reached. Try again in a moment.'}
      </p>
      {found.length > 0 && (
        <ul className="trip-place-list" id={`${id}-list`} role="listbox" aria-label={`${label}: matches`}>
          {found.map((r, i) => (
            // A tap picks it (the row is the target); the keyboard uses the arrows and Enter on the input.
            // eslint-disable-next-line jsx-a11y/click-events-have-key-events
            <li key={`${r.lat},${r.lon},${r.label}`} id={optionId(i)} role="option" aria-selected={i === active}
              className="trip-place-option" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(r)}>
              <span>{r.label}</span>
              <span className="trip-meta">{stay
                ? (r.street_only ? 'The street, not the door: the pin is its middle' : r.address || '')
                : `${r.timezone}${r.currency ? ` · ${r.currency}` : ''}`}</span>
            </li>
          ))}
        </ul>
      )}
      {found.length > 0 && stay && CREDIT[source] && (
        <p className="trip-place-credit" translate="no">{CREDIT[source]}</p>
      )}
      {chosen && (
        <p className="trip-meta trip-place-chosen">
          Picked: {chosen.label}{chosen.street_only ? ' (the street only: type the number for the door)' : ''}
          {CREDIT[chosen.source] ? ` · ${CREDIT[chosen.source]}` : ''}
        </p>
      )}
    </div>
  );
}
