import { useEffect, useState } from 'react';
import { useSwipe } from './useSwipe.js';
import './swipe.css';

/**
 * A row whose actions a swipe to the left reveals, as in Mail: "Booked",
 * "Remove". Shared, so every section's rows swipe the same way.
 *
 * The swipe is an accelerator, never the only way: the same actions are
 * reachable without it, either in the row itself (pass `alsoInRow`) or
 * through the "More" button this adds (CLAUDE.md rule 6). A swipe right, a
 * tap on an action or Escape closes the actions again.
 *
 * `actions`: [{ label, onAct, tone: 'critical' | undefined }].
 *
 * `onSwipeRight`: what a swipe right does while the actions are shut (Money's
 * Need you: approve Claude's guess, roadmap X3). Like the actions, it must
 * be reachable with a tap somewhere else too. With the actions open, a swipe
 * right only shuts them, as before.
 */
export default function SwipeRow({ actions, label, alsoInRow = false, onSwipeRight, className = '', children }) {
  const [open, setOpen] = useState(false);
  const swipe = useSwipe({
    onLeft: () => setOpen(true),
    onRight: () => { if (open) setOpen(false); else onSwipeRight?.(); },
  });

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setOpen(false); };
    globalThis.addEventListener('keydown', onKey);
    return () => globalThis.removeEventListener('keydown', onKey);
  }, [open]);

  return (
    <div className={`swipe-row${open ? ' is-open' : ''} ${className}`.trim()} {...swipe}>
      <div className="swipe-row-body">{children}</div>
      {!alsoInRow && (
        <button type="button" className="swipe-row-more" aria-expanded={open}
          aria-label={`${open ? 'Hide' : 'More'} actions for ${label}`} onClick={() => setOpen((o) => !o)}>
          ⋯
        </button>
      )}
      {open && (
        <div className="swipe-row-actions" role="group" aria-label={`Actions for ${label}`}>
          {actions.map((a) => (
            <button key={a.label} type="button" className={`swipe-row-action${a.tone ? ` is-${a.tone}` : ''}`}
              onClick={() => { setOpen(false); a.onAct(); }}>
              {a.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
