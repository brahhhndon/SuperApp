import { useEffect, useId, useRef, useState } from 'react';
import { sameSearch, useSavedSearches } from './savedSearches.js';
import './filters.css';

/**
 * A row of one-tap searches above a section's filters: "Weeknight casual",
 * "Anniversary". Tapping one sets every filter it holds; the one matching the
 * filters on screen shows as chosen. "Save this search" appears once there is
 * something to save, and asks for a name, offering the search in words.
 *
 * section:  'dining' | 'kitchen' | 'city' | 'money' (savedSearches.js)
 * value:    the filters on screen, as plain JSON
 * canSave:  whether they are worth saving (some filter is set)
 * suggest:  a name to offer ("casual Thai places")
 * onApply:  (value) => set the section's filters from a saved one
 * suggestions: [{ name, value }] offered while nothing is saved yet (Money's
 *           "This month, eating out"); one tapped sets its filters, and
 *           saving it offers its name
 *
 * Shows nothing at all until something is saved or savable, so a section with
 * no saved searches looks as it did.
 */
export default function SavedSearches(props) {
  const store = useSavedSearches(props.section);
  return <SavedSearchesView {...props} {...store} />;
}

/** The row itself, given its list and how to change it; the states page draws it with a fixed list. */
export function SavedSearchesView({ value, canSave, suggest = '', onApply, list, add, remove, restore, suggestions = [] }) {
  const [naming, setNaming] = useState(null);
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState(null);
  const label = useId();
  const nameField = useRef(null);
  const isNaming = naming !== null;
  // The field opens on a tap of "Save this search": take the keyboard to it.
  useEffect(() => {
    if (isNaming) nameField.current?.focus();
  }, [isNaming]);

  const current = list.find((s) => sameSearch(s.value, value));
  const offerSave = canSave && !current;
  // Suggestions only until something is saved: then the list is his.
  const offered = list.length ? [] : suggestions;
  const suggested = offered.find((s) => sameSearch(s.value, value));
  if (!list.length && !offered.length && !offerSave && !note) return null;

  const fail = (err) => setNote({ text: err?.message || 'That didn’t save. Try again.' });

  const save = async (event) => {
    event.preventDefault();
    const name = (naming || '').trim();
    if (!name) {
      nameField.current?.focus();
      return;
    }
    setNaming(null);
    try {
      await add(name, value);
      setNote({ text: `Saved “${name}”.` });
    } catch (err) {
      fail(err);
    }
  };

  const drop = async (search) => {
    const before = list;
    try {
      await remove(search.id);
      setNote({ text: `Removed “${search.name}”.`, undo: before });
      if (list.length <= 1) setEditing(false);
    } catch (err) {
      fail(err);
    }
  };

  const undo = async () => {
    const back = note?.undo;
    setNote(null);
    try {
      await restore(back);
    } catch (err) {
      fail(err);
    }
  };

  return (
    <div className="filter-set saved-searches">
      <p className="filter-label" id={label}>{list.length || !offered.length ? 'Saved searches' : 'Suggested'}</p>
      <div className="filter-row" data-scroll-hint role="group" aria-labelledby={label}>
        {list.map((search) => (editing ? (
          <button key={search.id} type="button" className="filter-chip saved-remove"
            aria-label={`Remove ${search.name}`} onClick={() => drop(search)}>
            <span aria-hidden="true">×</span> {search.name}
          </button>
        ) : (
          <button key={search.id} type="button" className={`filter-chip${search === current ? ' is-on' : ''}`}
            aria-pressed={search === current} onClick={() => { setNote(null); onApply(search.value); }}>
            {search.name}
          </button>
        )))}
        {offered.map((s) => (
          <button key={s.name} type="button" className={`filter-chip${s === suggested ? ' is-on' : ''}`}
            aria-pressed={s === suggested} onClick={() => { setNote(null); onApply(s.value); }}>
            {s.name}
          </button>
        ))}
        {offerSave && !editing && naming === null && (
          <button type="button" className="filter-chip saved-add" onClick={() => { setNote(null); setNaming(suggested?.name || suggest); }}>
            + Save this search
          </button>
        )}
        {list.length > 0 && naming === null && (
          <button type="button" className="filter-chip saved-edit" aria-pressed={editing}
            onClick={() => setEditing((on) => !on)}>
            {editing ? 'Done' : 'Edit'}
          </button>
        )}
      </div>
      {naming !== null && (
        <form className="saved-name" onSubmit={save}>
          <input ref={nameField} className="saved-name-input" aria-label="Name this search" value={naming}
            maxLength={40} enterKeyHint="done" autoComplete="off"
            onChange={(e) => setNaming(e.target.value)} />
          <button type="submit" className="btn">Save</button>
          <button type="button" className="btn" onClick={() => setNaming(null)}>Cancel</button>
        </form>
      )}
      <p role="status" className="saved-note">
        {note?.text}
        {note?.undo && <>{' '}<button type="button" className="saved-undo" onClick={undo}>Undo</button></>}
      </p>
    </div>
  );
}
