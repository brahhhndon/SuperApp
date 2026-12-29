import { useId, useRef, useState } from 'react';

/**
 * A menu whose choice saves at once. A choice made in the open menu does, as on
 * the iPhone. With the menu closed, a letter typed on a Mac moves the select
 * straight to another choice: that saved on the first letter of "groceries"
 * and dropped the keyboard's place (review, Dec 27 2026). So what letters find
 * is only held until Enter or its Save button; Escape puts it back.
 *
 * `onSave(value)` may answer false when it failed: what was typed stays, to try
 * again. `saveAs(value)` is the button's words. The held value ('' is a choice
 * too) or null is kept here, or by a parent that must know, as `typed` and
 * `onTyped` (a state setter).
 *
 * Pass `saving` for this menu's own save, not `disabled`: it stays enabled, or
 * the keyboard would lose it. A choice made meanwhile is shown and saved next,
 * only the latest of them.
 */
// A menu's letter search runs on while keys come within about a second: a space then is part
// of a name ("eating out"), not the key that opens the menu.
const SAME_WORDS_MS = 1000;

export default function TypedSelect({ ref, id, label, className = 'money-select', value, typed: held, onTyped, onSave,
  saveAs, saving, disabled, children }) {
  const [own, setOwn] = useState(null);
  const typed = held === undefined ? own : held;
  const setTyped = onTyped || setOwn;
  const mine = useRef(null);
  const select = ref || mine;
  const note = useId();
  // Whether the last key was one that moves a closed menu by its letter.
  const byLetter = useRef(false);
  const letterAt = useRef(-Infinity);
  const [sending, setSending] = useState(null);     // the choice being saved, or waiting to be
  const going = useRef(false);
  const next = useRef(null);
  const send = async (to) => {
    setSending(to);
    next.current = to;
    if (going.current) return;
    going.current = true;
    try {
      while (next.current !== null) {
        const now = next.current;
        next.current = null;
        // Held letters go once they are saved; letters typed since are another choice.
        if (await onSave(now) !== false) setTyped((was) => (was === now ? null : was));
      }
    } finally {
      going.current = false;
      setSending(null);
    }
  };
  const save = () => { byLetter.current = false; send(typed); };
  // The button goes once it has saved: the keyboard goes to the menu, not to nowhere.
  const saveByButton = () => { select.current?.focus(); save(); };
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
      setTyped(null);
    }
  };
  const onChange = (e) => {
    const to = e.target.value;
    if (byLetter.current) { setTyped(to === (sending ?? value) ? null : to); return; }
    setTyped(null);
    send(to);
  };
  return (
    <>
      <label htmlFor={id} className="money-sr">{label}</label>
      <select id={id} ref={select} className={className} value={typed ?? sending ?? value}
        aria-busy={saving || undefined} disabled={disabled} aria-describedby={typed === null ? undefined : note}
        onPointerDown={() => { byLetter.current = false; }} onKeyDown={onKeyDown} onChange={onChange}>
        {children}
      </select>
      {typed !== null && (
        <div className="money-actions">
          <p id={note} className="money-why" role="status">Not saved yet. Press Enter to save.</p>
          <button type="button" className="btn btn-primary" disabled={saving || disabled} onClick={saveByButton}>
            {saving ? 'Saving…' : saveAs(typed)}
          </button>
        </div>
      )}
    </>
  );
}
