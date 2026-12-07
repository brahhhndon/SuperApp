import { useEffect, useId, useRef, useState } from 'react';
import Icon from './Icon.jsx';
import './info-hint.css';

/**
 * Compact `?` disclosure popover for disclaimers and reference notes that do
 * not belong as permanent prose on a daily screen.
 *
 * Accessible without extra bundle weight: `aria-expanded` / `aria-controls`,
 * Escape and outside-pointer dismiss, and focus return to the trigger button.
 */
export default function InfoHint({ label, title, children, align = 'end', className = '' }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const wrapRef = useRef(null);
  const btnRef = useRef(null);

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
