import { useState } from 'react';
import { useNavigate } from 'react-router';
import Icon from './Icon.jsx';
import { act, dropUndo, undoLast, useAttention } from './store/attention.js';

/**
 * An item's way in (its first action that goes somewhere) and its answers
 * (the rest, settled here). The way in is the item's title in a list, so the
 * answers are the only buttons under it (the owner, Nov 24: an Open button
 * beside every item, and answers of every width wrapping onto a second row).
 */
export function splitActions(item) {
  const actions = item?.actions || [];
  const open = actions.find((a) => a.href) || null;
  return { open, answers: actions.filter((a) => a !== open) };
}

/**
 * The item's title as its way in: a button that goes where its first link does,
 * with a chevron. Plain text when the item goes nowhere.
 */
export function NeedsTitle({ item, className = '', onDone, children }) {
  const navigate = useNavigate();
  const { open } = splitActions(item);
  if (!open) return <span className={className}>{children}</span>;
  return (
    <button type="button" className={`needs-title-open ${className}`.trim()} title={open.label}
      onClick={() => { onDone?.(); navigate(open.href); }}>
      <span>{children}</span>
      <Icon name="forward" />
    </button>
  );
}

/**
 * A needs-you item's actions: go somewhere, or settle it here. Drawn by the
 * bell's list (NeedsList.jsx), Money's Needs you and the Now banner (Bell.jsx).
 * `answersOnly`: the way in is the title (NeedsTitle), so only the answers are
 * drawn, side by side at one width.
 */
export default function NeedsActions({ item, onDone, answersOnly = false }) {
  const navigate = useNavigate();
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const run = async (action) => {
    if (action.href) {
      onDone?.();
      navigate(action.href);
      return;
    }
    setBusy(action.label);
    setError('');
    try {
      await act(action);
    } catch (err) {
      setError(err.message || 'That did not work.');
    } finally {
      setBusy('');
    }
  };
  const shown = answersOnly ? splitActions(item).answers : item.actions || [];
  if (!shown.length && !error) return null;
  return (
    <div className={`shell-needs-actions${answersOnly ? ' is-answers' : ''}`}
      style={answersOnly ? { '--answers': Math.max(1, shown.length) } : undefined}>
      {shown.map((action) => (
        <button key={action.label} type="button" className="shell-display-option" disabled={Boolean(busy)}
          onClick={() => run(action)}>
          {busy === action.label ? 'Working…' : action.label}
        </button>
      ))}
      {error && <p className="shell-display-note" role="status">{error}</p>}
    </div>
  );
}

/**
 * The Undo for the last action that can be undone (Money's Count it as a
 * bill, Count as one, and the subscription answers; review, Nov 13): drawn
 * above the list, since the item it was about has left it. The same Undo the
 * Recurring screen offers, through the same server undo.
 */
export function UndoNotice() {
  const { undoable } = useAttention();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  if (!undoable && !error) return null;
  const undo = async () => {
    setBusy(true);
    setError('');
    try {
      await undoLast();
    } catch (err) {
      setError(err.message || 'Could not undo that.');
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="shell-needs-actions" role="status">
      {undoable && (
        <>
          <p className="shell-display-note">{undoable.text}</p>
          <button type="button" className="shell-display-option" disabled={busy} onClick={undo}>
            {busy ? 'Working…' : 'Undo'}
          </button>
          <button type="button" className="shell-display-option" disabled={busy} onClick={dropUndo}>OK</button>
        </>
      )}
      {error && <p className="shell-display-note">{error}</p>}
    </div>
  );
}
