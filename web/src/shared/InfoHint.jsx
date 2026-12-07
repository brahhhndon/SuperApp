import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import Icon from './Icon.jsx';
import './info-hint.css';

/**
 * Compact `?` disclosure popover for disclaimers and reference notes that do
 * not belong as permanent prose on a daily screen.
 *
 * Accessible without extra bundle weight: `aria-expanded` / `aria-controls`,
 * Escape and outside-pointer dismiss, and focus return to the trigger button.
 *
 * The panel hangs from its `?`, so a `?` far from the screen's edge on a phone pushed it off the side
 * (Money's terms, 2026-12-07). Once open it is measured and slid back inside the screen, keeping the
 * same margin the panel's width already leaves (`--info-hint-shift`).
 */

// The margin the panel keeps from the screen's sides: the panel's own width leaves 2 × --space-4.
const EDGE = 16;
export default function InfoHint({ label, title, children, align = 'end', className = '' }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const wrapRef = useRef(null);
  const btnRef = useRef(null);
  const panelRef = useRef(null);

  useLayoutEffect(() => {
    const panel = open ? panelRef.current : null;
    if (!panel) return;
    const r = panel.getBoundingClientRect();
    const width = document.documentElement.clientWidth || window.innerWidth;
    let by = 0;
    if (r.right > width - EDGE) by = width - EDGE - r.right;
    if (r.left + by < EDGE) by = EDGE - r.left;
    // Written straight to the panel (it mounts fresh on each open), so measuring costs no second render.
    if (by) panel.style.setProperty('--info-hint-shift', `${Math.round(by)}px`);
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => {
      if (event.key === 'Escape') {
        setOpen(false);
        btnRef.current?.focus();
      }
    };
    const onPointer = (event) => {
      if (wrapRef.current && !wrapRef.current.contains(event.target)) setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onPointer);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('pointerdown', onPointer);
    };
  }, [open]);

  return (
    <span className={`info-hint${className ? ` ${className}` : ''}`} ref={wrapRef}>
      <button
        ref={btnRef}
        type="button"
        className="info-hint-trigger"
        aria-label={label}
        aria-expanded={open}
        aria-controls={id}
        title={label}
        onClick={() => setOpen((v) => !v)}
      >
        <Icon name="info" size={1} />
      </button>
      {open && (
        <div
          ref={panelRef}
          id={id}
          role="dialog"
          aria-label={title || label}
          className={`info-hint-panel${align === 'start' ? ' is-start' : ''}`}
        >
          {title && <p className="info-hint-title">{title}</p>}
          <div className="info-hint-body">{children}</div>
        </div>
      )}
    </span>
  );
}
