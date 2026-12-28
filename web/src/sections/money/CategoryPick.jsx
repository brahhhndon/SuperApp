import { useRef, useState } from 'react';
import CategoryOptions from './CategoryOptions.jsx';

/**
 * A purchase's category menu. A choice made in the open menu saves at once, as
 * on the iPhone. With the menu closed, a letter typed on a Mac moves the
 * select straight to another category: that saved on the first letter of
 * "groceries" and dropped the keyboard's place (review, Dec 27 2026). So what
 * letters find is only held, as `typed`, until Enter or its Save button;
 * Escape puts it back.
 *
 * `typed` is the held category id ('' is Not sorted), or null for none.
 * It stays enabled while it saves, or the keyboard would lose it. A choice made
 * meanwhile is shown and saved next, only the latest of them.
 */
// A menu's letter search runs on while keys come within about a second: a space then is part
// of a name ("eating out"), not the key that opens the menu.
const SAME_WORDS_MS = 1000;

export default function CategoryPick({ ref, value, typed, onTyped, onSave, categories, nameOf, saving, disabled }) {
  // Whether the last key was one that moves a closed menu by its letter.
  const byLetter = useRef(false);
  const letterAt = useRef(-Infinity);
  const [sending, setSending] = useState(null);     // the choice being saved, or waiting to be
  const going = useRef(false);
  const next = useRef(null);
  const send = async (id) => {
    setSending(id);
    next.current = id;
    if (going.current) return;
    going.current = true;
    try {
      while (next.current !== null) {
        const now = next.current;
        next.current = null;
        await onSave(now);
      }
    } finally {
      going.current = false;
      setSending(null);
    }
  };
  const save = () => { byLetter.current = false; send(typed); };
  // The button goes once it has saved: the keyboard goes to the menu, not to nowhere.
  const saveByButton = () => { ref?.current?.focus(); save(); };
  const onKeyDown = (e) => {
    const plain = e.key.length === 1 && !e.metaKey && !e.ctrlKey && !e.altKey;
    const letter = plain && (e.key !== ' ' || (byLetter.current && Date.now() - letterAt.current < SAME_WORDS_MS));
    if (letter) letterAt.current = Date.now();
    // Space and the arrows open the menu: what is picked there is a choice.
    byLetter.current = letter || (e.key === 'Shift' && byLetter.current);
    if (typed === null) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      save();
    }
    if (e.key === 'Escape') {
      // Only the letters go; the sheet stays open.
      e.preventDefault();
      e.stopPropagation();
      onTyped(null);
    }
  };
  const onChange = (e) => {
    const id = e.target.value;
    if (byLetter.current) { onTyped(id === (sending ?? value) ? null : id); return; }
    onTyped(null);
    send(id);
  };
  return (
    <>
      <label htmlFor="money-category" className="money-sr">Category</label>
      <select id="money-category" ref={ref} className="money-select" value={typed ?? sending ?? value}
        aria-busy={saving || undefined} disabled={disabled} aria-describedby={typed === null ? undefined : 'money-category-typed'}
        onPointerDown={() => { byLetter.current = false; }} onKeyDown={onKeyDown} onChange={onChange}>
        <option value="">Not sorted</option>
        <CategoryOptions categories={categories} keep={value} />
      </select>
      {typed !== null && (
        <div className="money-actions">
          <p id="money-category-typed" className="money-why" role="status">Not saved yet. Press Enter to save.</p>
          <button type="button" className="btn btn-primary" disabled={saving || disabled} onClick={saveByButton}>
            {saving ? 'Saving…' : `Save as ${typed ? nameOf(typed) : 'Not sorted'}`}
          </button>
        </div>
      )}
    </>
  );
}
