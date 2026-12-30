import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router';
import { capture as api } from './api.js';
import { api as kitchen } from '../sections/kitchen/api.js';
import { asJpeg } from './photo.js';

/**
 * Add (phase 4.3; docs/specs/capture-and-search.md): one field for anything.
 *
 * Paste a link, type a sentence, or tap the keyboard's microphone and say it —
 * the iPhone's own dictation, on the device, so a voice note is text by the
 * time it is here (docs/specs/ai.md). "File it" sends it to the server, which
 * reads the link or asks Claude Haiku where it goes and comes back with a
 * card. Nothing is written until Save; Save can be undone for a few seconds.
 * The card is AI output: dimmer, labeled, and every field editable.
 *
 * "Add to shopping list" files nothing: the words go on the shared list as typed, with an Undo.
 *
 * Photo: a screenshot or a photo (a receipt, a poster) goes to the same filer,
 * Claude Haiku reading the image (never free Gemini: a screenshot is personal).
 * It leaves the phone as a JPEG (HEIC decoded here, shared/photo.js); words in
 * the field go with it as a caption. The server keeps the card, not the photo.
 */

// Long side, in pixels: small print on a receipt still reads at this size.
const PHOTO_LONGEST = 1800;

export const KINDS = [
  { id: 'restaurant', name: 'Restaurant', goes: 'Date Night' },
  { id: 'recipe', name: 'Recipe', goes: 'the Recipe Box' },
  { id: 'event', name: 'Event', goes: 'NYC Today' },
  { id: 'trip_note', name: 'Trip note', goes: 'the tray, for the trip' },
  { id: 'career_win', name: 'Career win', goes: 'the tray, to add in Career' },
  { id: 'unknown', name: 'Something else', goes: 'the tray' },
];

// Each kind's fields, in the order the card shows them (the server's FIELDS).
export const FIELDS = {
  restaurant: [['name', 'Name'], ['neighborhood', 'Neighborhood'], ['borough', 'Borough'], ['cuisine', 'Cuisine'],
    ['price', 'Price'], ['michelin', 'Michelin'], ['openDays', 'Open for dinner'], ['bookingUrl', 'Booking link'], ['note', 'Note', true]],
  recipe: [['title', 'Title'], ['cuisine', 'Cuisine'], ['protein', 'Protein'], ['url', 'Link'], ['notes', 'Notes', true],
    ['ingredients', 'Ingredients', true], ['instructions', 'Instructions', true]],
  event: [['title', 'Title'], ['date', 'Date'], ['time', 'Time'], ['venue', 'Venue'], ['url', 'Link']],
  trip_note: [['text', 'Note', true]],
  career_win: [['text', 'What happened', true]],
  unknown: [['text', 'Note', true]],
};

// A restaurant's fields that hold one of a list, as Date Night keeps them.
const same = (...values) => values.map((v) => [v, v]);
const CHOICES = {
  borough: same('Manhattan', 'Brooklyn', 'Queens', 'Bronx', 'Staten Island', 'Westchester', 'New Jersey'),
  price: same('$', '$$', '$$$', '$$$$'),
  michelin: [['*', '★ One star'], ['**', '★★ Two stars'], ['***', '★★★ Three stars'], ...same('Bib Gourmand', 'Recommended')],
};
const DAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

const LIST_LINE_MAX = 200;                          // the list's own limit; it would cut the rest
const UNDO_MS = 8000;

function blankFields(kind, from = {}) {
  return Object.fromEntries((FIELDS[kind] || []).map(([name]) => [name, from[name] ?? '']));
}

/** Which days it serves dinner: "Tue, Wed". None picked is every day, or not known. */
function DaysField({ label, value, onChange, disabled }) {
  const on = value ? value.split(', ') : [];
  const toggle = (day) => onChange(DAYS.filter((d) => (d === day ? !on.includes(d) : on.includes(d))).join(', '));
  return (
    <fieldset className="cap-row cap-days">
      <legend>{label}</legend>
      <div>
        {DAYS.map((day) => (
          <button type="button" key={day} className={`shell-display-option${on.includes(day) ? ' is-on' : ''}`}
            aria-pressed={on.includes(day)} onClick={() => toggle(day)} disabled={disabled}>{day}</button>
        ))}
      </div>
      {!on.length && <span>None picked: kept as every day</span>}
    </fieldset>
  );
}

/** A restaurant already saved, as long as the card still names it: only its blanks can be filled. */
function savedPlace(filed, kind, fields) {
  const plain = (name) => String(name || '').trim().toLowerCase();
  return kind === 'restaurant' && filed.kind === kind && filed.match?.blanks
    && plain(fields.name) === plain(filed.fields?.name ?? filed.match.name) ? filed.match : null;
}

/** The filer's card: kind, fields, why. Pure, for the states page. */
export function CaptureCardView({ filed, kind, fields, busy = '', error = '', onKind, onField, onSave, onDiscard }) {
  const how = filed.how === 'schema.org' ? 'From the page itself'
    : filed.how === 'image' ? 'AI · read from the photo by Claude' : 'AI · filed by Claude';
  const place = savedPlace(filed, kind, fields);
  const shown = (FIELDS[kind] || []).filter(([name]) => !place || name === 'name' || name === 'note' || place.blanks.includes(name));
  const fills = place && shown.some(([name]) => name !== 'name' && name !== 'note' && fields[name]);
  const kindName = KINDS.find((k) => k.id === kind)?.name || 'Something else';
  return (
    // A group, not a <section>: a labeled section is a landmark, and two cards
    // filed alike (the states page) would be two landmarks with one name.
    <div className="cap-card" role="group" aria-label={`Filed as ${kindName}`}>
      <p className="cap-label">{how}</p>
      {filed.note && <p className="cap-note">{filed.note}</p>}
      {filed.ask && kind === filed.kind && <p className="cap-note">Not sure where this goes: pick below.</p>}
      <label className="cap-row">
        <span>Goes to</span>
        <select value={kind} onChange={(e) => onKind?.(e.target.value)} disabled={Boolean(busy)}>
          {KINDS.map((k) => <option key={k.id} value={k.id}>{k.name} · {k.goes}</option>)}
        </select>
      </label>
      {place && (
        <p className="cap-note">
          Already in Date Night: {place.name}.{' '}
          {fills ? 'These are blank there, and Save fills them in. What it already has stays.'
            : place.blanks.length ? 'Nothing here fills its blanks. Save adds this to it as a note.'
              : 'It has all of these details. Save adds this to it as a note.'}
        </p>
      )}
      {place?.note && <p className="cap-note">{place.note}</p>}
      {filed.match && !filed.match.blanks && kind === filed.kind && (
        <p className="cap-note">
          Already in {filed.match.section === 'dining' ? 'Date Night' : 'the Recipe Box'}: {filed.match.name}.
          Save adds this to it as a note.
        </p>
      )}
      {shown.map(([name, label, long]) => (name === 'openDays' ? (
        <DaysField key={name} label={label} value={fields[name] ?? ''} onChange={(v) => onField?.(name, v)} disabled={Boolean(busy)} />
      ) : (
        <label className="cap-row" key={name}>
          <span>{label}</span>
          {long
            ? <textarea rows={name === 'text' || name === 'note' || name === 'notes' ? 3 : 4} value={fields[name] ?? ''}
              onChange={(e) => onField?.(name, e.target.value)} disabled={Boolean(busy)} />
            : CHOICES[name] ? (
              <select value={fields[name] ?? ''} onChange={(e) => onField?.(name, e.target.value)} disabled={Boolean(busy)}>
                <option value="">Not known</option>
                {CHOICES[name].map(([value, words]) => <option key={value} value={value}>{words}</option>)}
              </select>
            ) : <input type={name === 'date' ? 'date' : 'text'} value={fields[name] ?? ''}
              onChange={(e) => onField?.(name, e.target.value)} disabled={Boolean(busy)} />}
        </label>
      )))}
      {filed.why && <p className="cap-why">{filed.why}</p>}
      {error && <p className="cap-error" role="alert">{error}</p>}
      <div className="cap-actions">
        <button type="button" className="shell-display-option is-on" onClick={onSave} disabled={Boolean(busy)}>
          {busy === 'save' ? 'Saving…' : 'Save'}
        </button>
        <button type="button" className="shell-display-option" onClick={onDiscard} disabled={Boolean(busy)}>
          Discard
        </button>
      </div>
    </div>
  );
}

/** What is waiting: drafts not yet saved and notes kept here. */
export function CaptureTray({ items, onOpen, onDiscard }) {
  if (!items?.length) return null;
  return (
    <section className="cap-tray" aria-labelledby="cap-tray-h">
      <h3 id="cap-tray-h">Waiting</h3>
      <ul>
        {items.map((c) => (
          <li key={c.id} className="cap-tray-row">
            <span className="cap-tray-kind">{c.status === 'kept' ? 'Kept' : 'Draft'} · {c.filed?.kind_name}</span>
            <span className="cap-tray-text">{c.filed?.title || c.text}</span>
            <span className="cap-tray-actions">
              {c.status === 'draft' && <button type="button" className="shell-display-option" onClick={() => onOpen?.(c)}>File</button>}
              {c.status === 'kept' && c.saved?.href && <Link className="shell-display-option" to={c.saved.href}>Open</Link>}
              <button type="button" className="shell-display-option" onClick={() => onDiscard?.(c)}>Discard</button>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function Capture({ focusField = false, hideHeading = false, onNavigate } = {}) {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [card, setCard] = useState(null);       // the capture being filed
  const [kind, setKind] = useState('unknown');
  const [fields, setFields] = useState({});
  const [done, setDone] = useState(null);       // the capture just saved, while Undo is offered
  const [items, setItems] = useState([]);
  const undoTimer = useRef(null);
  const fieldRef = useRef(null);
  const location = useLocation();
  // /search#add, or the in-place Capture sheet: the cursor goes here.
  useEffect(() => {
    if (focusField || location.hash === '#add') fieldRef.current?.focus();
  }, [focusField, location.key, location.hash]);

  const loadTray = useCallback(async () => {
    try {
      const body = await api.get('');
      setItems(body.items || []);
    } catch { /* the tray is a convenience; the field still works */ }
  }, []);
  useEffect(() => { loadTray(); }, [loadTray]);
  useEffect(() => () => clearTimeout(undoTimer.current), []);

  const open = (c) => {
    setCard(c);
    setKind(c.filed.kind);
    setFields(blankFields(c.filed.kind, c.filed.fields));
    setError('');
  };

  const file = async (event) => {
    event.preventDefault();
    if (!text.trim() || busy) return;
    setBusy('file');
    setError('');
    setDone(null);
    try {
      const made = await api.post('', { text });
      open(made);
      setText('');
    } catch (err) {
      setError(err.message || 'That could not be filed.');
    } finally {
      setBusy('');
    }
  };

  const toList = async () => {
    // One thing a line, as the list keeps them.
    const lines = text.split('\n').map((line) => line.trim()).filter(Boolean);
    if (!lines.length || busy) return;
    if (lines.some((line) => line.length > LIST_LINE_MAX)) {
      setError(`Put one thing on each line, up to ${LIST_LINE_MAX} characters.`);
      return;
    }
    setBusy('list');
    setError('');
    setDone(null);
    clearTimeout(undoTimer.current);
    const added = [];
    try {
      for (const line of lines) added.push(await kitchen.addShoppingItem(line));
      setText('');
      fieldRef.current?.focus();
    } catch (err) {
      setText(lines.slice(added.length).join('\n'));      // what is still to add
      setError(err.message || 'That is not on the shopping list yet.');
    } finally {
      setBusy('');
    }
    if (!added.length) return;
    // More of something already there has no line of its own to take back off.
    const own = added.map(({ item, created }, n) => (created ? { id: item.id, typed: lines[n] } : null)).filter(Boolean);
    setDone({ listItems: own, saved: { href: '/kitchen#list',
      label: added.length === 1 ? `On the shopping list: ${added[0].item.text}` : `${added.length} things are on the shopping list` } });
    undoTimer.current = setTimeout(() => setDone(null), UNDO_MS);
  };

  const filePhoto = async (event) => {
    const picked = event.target.files?.[0];
    event.target.value = '';                       // the same photo can be chosen again
    if (!picked || busy) return;
    setBusy('photo');
    setError('');
    setDone(null);
    try {
      const form = new FormData();
      form.append('photo', await asJpeg(picked, PHOTO_LONGEST));
      if (text.trim()) form.append('caption', text.trim());
      open(await api.upload('/image', form));
      setText('');
    } catch (err) {
      setError(err.message || 'That photo could not be filed.');
    } finally {
      setBusy('');
    }
  };

  const changeKind = (next) => {
    setKind(next);
    // Carry what fits: a title stays a title, a note stays a note.
    const carry = { ...fields, title: fields.title || fields.name, name: fields.name || fields.title,
      text: fields.text || card?.text || '' };
    setFields(blankFields(next, next === card?.filed.kind ? { ...card.filed.fields, ...fields } : carry));
  };

  const save = async () => {
    setBusy('save');
    setError('');
    try {
      const saved = await api.post(`/${encodeURIComponent(card.id)}/save`, { kind, fields });
      setCard(null);
      setDone(saved);
      clearTimeout(undoTimer.current);
      undoTimer.current = setTimeout(() => setDone(null), UNDO_MS);
      loadTray();
    } catch (err) {
      setError(err.message || 'That did not save.');
    } finally {
      setBusy('');
    }
  };

  // One Undo at a time: a double tap sent two, and the second's error said a
  // capture that had just been undone could not be (review, 2026-11-20).
  const undoing = useRef(false);
  const undo = async () => {
    if (undoing.current) return;
    undoing.current = true;
    setBusy('undo');
    clearTimeout(undoTimer.current);
    try {
      if (done.listItems) {
        for (const { id } of done.listItems) await kitchen.removeShoppingItem(id);
        setText((now) => [...done.listItems.map(({ typed }) => typed), now].filter(Boolean).join('\n'));
        setDone(null);
      } else {
        const back = await api.post(`/${encodeURIComponent(done.id)}/undo`);
        setDone(null);
        open(back);
      }
    } catch (err) {
      setError(err.message || 'That could not be undone.');
      setDone(null);
    } finally {
      undoing.current = false;
      setBusy('');
    }
    loadTray();
  };

  const discard = async (c) => {
    try {
      await api.post(`/${encodeURIComponent(c.id)}/discard`);
    } catch { /* gone either way from this screen */ }
    if (card?.id === c.id) setCard(null);
    loadTray();
  };

  return (
    <section className="cap" aria-labelledby={hideHeading ? undefined : 'cap-h'} aria-label={hideHeading ? 'Add' : undefined}>
      {!hideHeading && <h2 id="cap-h">Add</h2>}
      <form className="cap-form" onSubmit={file}>
        <label className="cap-field">
          <span className="visually-hidden">What to add</span>
          <textarea ref={fieldRef} rows={2} value={text} onChange={(e) => setText(e.target.value)} enterKeyHint="send"
            placeholder="A link, a note, or say it with the mic" />
        </label>
        <label className={`shell-display-option cap-photo${busy ? ' is-disabled' : ''}`}>
          {busy === 'photo' ? 'Reading…' : 'Photo'}
          <input className="visually-hidden" type="file" accept="image/*" onChange={filePhoto}
            disabled={Boolean(busy)} aria-label="File a screenshot or photo" />
        </label>
        <button type="submit" className="shell-display-option is-on" disabled={!text.trim() || Boolean(busy)}>
          {busy === 'file' ? 'Reading…' : 'File it'}
        </button>
      </form>
      <div className="cap-direct">
        <button type="button" className="shell-display-option" onClick={toList} disabled={!text.trim() || Boolean(busy)}>
          {busy === 'list' ? 'Adding…' : 'Add to shopping list'}
        </button>
      </div>
      {error && !card && <p className="cap-error" role="alert">{error}</p>}
      {done && (
        <p className="cap-done" role="status">
          {done.saved?.label || 'Saved'}.{' '}
          {done.saved?.href && <Link to={done.saved.href} onClick={onNavigate}>Open</Link>}{' '}
          {done.listItems?.length !== 0 && (
            <button type="button" className="cap-undo" onClick={undo} disabled={busy === 'undo'}>
              {busy === 'undo' ? 'Undoing…' : 'Undo'}
            </button>
          )}
        </p>
      )}
      {card && (
        <CaptureCardView filed={card.filed} kind={kind} fields={fields} busy={busy} error={error}
          onKind={changeKind} onField={(name, value) => setFields((f) => ({ ...f, [name]: value }))}
          onSave={save} onDiscard={() => discard(card)} />
      )}
      <CaptureTray items={items.filter((c) => c.id !== card?.id)} onOpen={open} onDiscard={discard} />
    </section>
  );
}
