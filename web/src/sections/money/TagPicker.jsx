import { useEffect, useId, useRef, useState } from 'react';
import { money } from '../../shared/api.js';
import { InsetRow } from '../../shared/InsetList.jsx';
import { haptic } from '../../shared/haptic.js';

/**
 * A purchase's tags (roadmap X7; Lunch Money's, Copilot's): free-form words
 * like trip, reimbursable, gift, tax-deductible or work, several a purchase.
 * Each shows as a chip with its own remove button; a field adds one, and the
 * tags already made (then the suggested ones) are a tap away. Each change
 * saves at once and says so with an Undo that puts back the set before.
 *
 * They're his words, so a private purchase's show here too; the server never
 * sends one to Claude (apps/money/tags.py).
 *
 * In the purchase sheet it is one row (2026-11-08): "Tags" and the tags it
 * has (or "Add"); `open` and `onToggle` are the sheet's, which keeps one row
 * open at a time. Words typed and not added yet are "Unsaved" on the row,
 * and `onDirty(bool)` tells the sheet, which asks before dropping them;
 * leaving the row clears them. Add says "Adding…" while it waits.
 *
 * A tap builds on the set last sent, not the set drawn (Nov 20): each save
 * sends the whole set, and a second tap made before the first answer was
 * drawn sent the old set plus its own change, putting back a tag just taken
 * off. Only the answer to the newest save is drawn.
 */
export default function TagPicker({ tx, onSaid, open = false, onToggle, onDirty }) {
  const fieldId = useId();
  const [data, setData] = useState(null);      // { tags, items, suggested }
  const [words, setWords] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  // The set as last sent or answered, ahead of what is drawn (see above).
  const latest = useRef(null);
  const round = useRef(0);
  const take = (r) => { latest.current = (r?.tags || []).map((t) => t.name); setData(r); };
  const typed = Boolean(words.trim());
  useEffect(() => { onDirty?.(typed); }, [onDirty, typed]);
  // The row closed (or the sheet discarded it): what was typed goes.
  if (!open && words) setWords('');
  const path = `/transactions/${encodeURIComponent(tx.id)}/tags`;

  useEffect(() => {
    let live = true;
    money.get(path).then((r) => { if (live && r) take(r); }).catch(() => {});
    return () => { live = false; };
  }, [path]);

  if (!data) return null;
  const on = data.tags || [];
  const names = () => latest.current ?? on.map((t) => t.name);
  // In a tap: what was last sent counts.
  const has = (name) => names().some((n) => n.toLowerCase() === name.toLowerCase());
  // What to offer: tags already made, then the suggested ones, never one it has.
  const drawn = (name) => on.some((t) => t.name.toLowerCase() === name.toLowerCase());
  const offers = [...(data.items || []).map((t) => t.name), ...(data.suggested || [])].filter((n) => !drawn(n)).slice(0, 8);

  // Sends a set; draws the answer only if no newer set was sent meanwhile.
  const send = async (next) => {
    const mine = ++round.current;
    const was = latest.current;
    latest.current = next;
    try {
      const answer = await money.put(path, { names: next });
      if (mine === round.current) take(answer);
    } catch (err) {
      if (mine === round.current) latest.current = was;
      throw err;
    }
  };
  const save = async (next, text) => {
    haptic();
    setBusy(true);
    setError('');
    const before = names();
    try {
      await send(next);
      onSaid({ text, undo: () => send(before) });
      return true;
    } catch (err) {
      setError(err.message || 'Could not save the tags.');
      return false;
    } finally {
      setBusy(false);
    }
  };
  // What was typed goes once it is saved: a failed save keeps it, to try again.
  const add = async (name) => {
    const word = name.trim().replace(/\s+/g, ' ');
    if (!word || has(word)) { setWords(''); return; }
    if (await save([...names(), word], `Tagged ${word}`)) setWords((now) => (now === words ? '' : now));
  };
  const remove = (tag) => save(names().filter((n) => n.toLowerCase() !== tag.name.toLowerCase()), `Took off ${tag.name}`);

  return (
    <InsetRow label="Tags" value={on.length ? on.map((t) => t.name).join(', ') : 'Add'} unsaved={typed} open={open} onToggle={onToggle}
      error={error}>
      <div className="money-tags" role="group" aria-labelledby={`${fieldId}h`}>
        <p className="money-sr" id={`${fieldId}h`}>Tags</p>
        {on.length > 0 && (
          <ul className="money-chips money-tag-list">
            {on.map((t) => (
              <li key={t.id}>
                <button type="button" className="money-chip is-on" aria-label={`Remove tag ${t.name}`} onClick={() => remove(t)}>
                  {t.name} <span aria-hidden="true">×</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        <form className="money-tag-add" onSubmit={(e) => { e.preventDefault(); add(words); }}>
          <label className="money-sr" htmlFor={fieldId}>Add a tag</label>
          <input id={fieldId} className="money-input" value={words} maxLength={40} placeholder="Add a tag"
            autoComplete="off" enterKeyHint="done" onChange={(e) => setWords(e.target.value)} />
          <button type="submit" className="btn" disabled={!typed || busy} aria-busy={busy || undefined}>{busy ? 'Adding…' : 'Add'}</button>
        </form>
        {offers.length > 0 && (
          <div className="money-chips" role="group" aria-label="Tags to add">
            {offers.map((name) => (
              <button key={name} type="button" className="money-chip" onClick={() => add(name)}>+ {name}</button>
            ))}
          </div>
        )}
      </div>
    </InsetRow>
  );
}
