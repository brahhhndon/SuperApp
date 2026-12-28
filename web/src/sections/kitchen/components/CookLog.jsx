import { useEffect, useState } from 'react';
import { api } from '../api.js';
import { dayDate } from '../../../shared/time.js';
import { fmtTime, stars } from '../utils.js';
import { personLabel } from '../people.js';
import { isPartner } from '../../../shared/viewer.js';

function EditEntryForm({ entry, onCancel, onSaved }) {
  const [actualPrep, setActualPrep] = useState(entry.actualPrep ?? '');
  const [actualCook, setActualCook] = useState(entry.actualCook ?? '');
  const [notes, setNotes] = useState(entry.notes || '');
  const [rating, setRating] = useState(entry.rating || 0);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState('');

  const save = async () => {
    setSaving(true);
    setFailed('');
    try {
      const updated = await api.updateCookLog(entry.recipeId, entry.id, {
        actualPrep: actualPrep === '' ? null : +actualPrep,
        actualCook: actualCook === '' ? null : +actualCook,
        notes,
        rating,
      });
      onSaved(updated);
    } catch (err) {
      setFailed(`Not saved: ${err.message || 'try again'}`);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="cooklog-entry">
      <div className="two">
        <label className="field">
          <span className="field-label">Actual prep min</span>
          <input inputMode="numeric" type="number" min="0" value={actualPrep} onChange={(e) => setActualPrep(e.target.value)} />
        </label>
        <label className="field">
          <span className="field-label">Actual cook min</span>
          <input inputMode="numeric" type="number" min="0" value={actualCook} onChange={(e) => setActualCook(e.target.value)} />
        </label>
      </div>
      <label className="field">
        <span className="field-label">Rating for this cook</span>
        <select value={rating} onChange={(e) => setRating(+e.target.value)}>
          {[0, 1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
      <label className="field">
        <span className="field-label">Notes</span>
        <textarea value={notes} placeholder="What actually happened this time" onChange={(e) => setNotes(e.target.value)} />
      </label>
      <div className="btnrow">
        <button className="btn" onClick={onCancel} disabled={saving}>Cancel</button>
        <button className="btn btn-primary" onClick={save} disabled={saving}>{saving ? 'Saving…' : 'Save'}</button>
      </div>
      {failed && <p className="cooklog-error" role="alert">{failed}</p>}
    </div>
  );
}

/** `changes` goes up when a cook was logged elsewhere (cook mode's Serve): read it again. */
export default function CookLog({ recipeId, recipe, changes = 0 }) {
  const [entries, setEntries] = useState(null);
  const [actualPrep, setActualPrep] = useState(recipe.prepTime ?? '');
  const [actualCook, setActualCook] = useState(recipe.cookTime ?? '');
  const [notes, setNotes] = useState('');
  const [rating, setRating] = useState(0);
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState(null);
  // Every failure here was silent, and a log that could not be read said "Not cooked yet"
  // (review, Dec 24 2026).
  const [failed, setFailed] = useState('');
  const [unread, setUnread] = useState('');
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let canceled = false;
    api.listCookLog(recipeId)
      .then((rows) => { if (!canceled) { setEntries(rows); setUnread(''); } })
      .catch((err) => { if (!canceled) setUnread(err.message || 'try again'); });
    return () => { canceled = true; };
  }, [recipeId, attempt, changes]);

  const submit = async () => {
    setSaving(true);
    setFailed('');
    try {
      const entry = await api.addCookLog(recipeId, {
        actualPrep: actualPrep === '' ? null : +actualPrep,
        actualCook: actualCook === '' ? null : +actualCook,
        notes,
        rating,
      });
      setEntries((prev) => [entry, ...(prev || [])]);
      setNotes('');
    } catch (err) {
      setFailed(`Not logged: ${err.message || 'try again'}`);
    } finally {
      setSaving(false);
    }
  };

  const removeEntry = async (id) => {
    if (!window.confirm('Delete this cook log entry? This cannot be undone.')) return;
    setFailed('');
    try {
      await api.deleteCookLog(recipeId, id);
      setEntries((prev) => prev.filter((e) => e.id !== id));
    } catch (err) {
      setFailed(`Not deleted: ${err.message || 'try again'}`);
    }
  };

  return (
    <div className="field" style={{ marginTop: 18 }}>
      <span className="field-label">Cook log</span>
      {unread && !entries?.length ? (
        <p className="cooklog-error" role="alert">
          Could not read the cook log: {unread}{' '}
          <button type="button" className="btn" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
        </p>
      ) : entries === null ? (
        <p className="emptyhint">Loading…</p>
      ) : entries.length === 0 ? (
        <p className="emptyhint">Not cooked yet — log it after the first time to track actual times.</p>
      ) : (
        entries.map((e) => (
          editingId === e.id ? (
            <EditEntryForm
              key={e.id}
              entry={e}
              onCancel={() => setEditingId(null)}
              onSaved={(updated) => {
                setEntries((prev) => prev.map((x) => (x.id === updated.id ? updated : x)));
                setEditingId(null);
              }}
            />
          ) : (
            <div className="cooklog-entry" key={e.id}>
              <div className="cooklog-date">
                {dayDate(e.cookedDay || e.cookedOn)} {e.rating ? `· ${stars(e.rating)}` : ''}
                <span className="cooklog-who"> · {personLabel(e.cookedBy || 'me')} cooked</span>
              </div>
              <div>
                Actual prep {fmtTime(e.actualPrep)} · cook {fmtTime(e.actualCook)}
                {e.notes ? ` — ${e.notes}` : ''}
              </div>
              {/* The partner changes only the cooks she logged; the server refuses the rest. */}
              {(!isPartner() || e.cookedBy === 'partner') && (
                <div className="btnrow" style={{ marginTop: 6 }}>
                  <button className="btn" onClick={() => setEditingId(e.id)}>Edit</button>
                  <button className="btn btn-danger" onClick={() => removeEntry(e.id)}>Delete</button>
                </div>
              )}
            </div>
          )
        ))
      )}

      <div className="two" style={{ marginTop: 10 }}>
        <label className="field">
          <span className="field-label">Actual prep min</span>
          <input inputMode="numeric" type="number" min="0" value={actualPrep} onChange={(e) => setActualPrep(e.target.value)} />
        </label>
        <label className="field">
          <span className="field-label">Actual cook min</span>
          <input inputMode="numeric" type="number" min="0" value={actualCook} onChange={(e) => setActualCook(e.target.value)} />
        </label>
      </div>
      <label className="field">
        <span className="field-label">Rating for this cook</span>
        <select value={rating} onChange={(e) => setRating(+e.target.value)}>
          {[0, 1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
      <label className="field">
        <span className="field-label">Notes</span>
        <textarea value={notes} placeholder="What actually happened this time" onChange={(e) => setNotes(e.target.value)} />
      </label>
      <button className="btn" disabled={saving} onClick={submit}>Log this cook</button>
      {failed && <p className="cooklog-error" role="alert">{failed}</p>}
    </div>
  );
}
