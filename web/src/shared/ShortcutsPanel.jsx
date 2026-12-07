import { useEffect, useRef, useSyncExternalStore } from 'react';
import { keyLabels, listShortcuts, onShortcutsChange, singleKeyEnabled } from './shortcuts.js';

/**
 * The sheet that lists the shortcuts, loaded the first time it opens
 * (Shortcuts.jsx keeps the keys themselves, which work from launch).
 */

function Keys({ keys }) {
  const steps = keyLabels(keys);
  return (
    <span className="shell-keys-combo">
      {steps.map((step, i) => (
        <span key={i}>
          {i > 0 && <span className="shell-keys-then"> then </span>}
          <kbd>{step}</kbd>
        </span>
      ))}
    </span>
  );
}

/** The list itself, also drawn on /__states. Rows with the same name share one line. */
export function ShortcutList({ shortcuts, singleKey = true }) {
  const groups = new Map();
  for (const s of shortcuts) {
    const rows = groups.get(s.group) || new Map();
    rows.set(s.label, [...(rows.get(s.label) || []), s.keys]);
    groups.set(s.group, rows);
  }
  return (
    <>
      {!singleKey && (
        <p className="shell-display-note">Single-key shortcuts are off (Display menu). Shortcuts with ⌘ or Ctrl still work.</p>
      )}
      {[...groups].map(([group, rows]) => (
        <div key={group} className="shell-display-group" role="group" aria-label={group}>
          <p className="shell-display-label">{group}</p>
          <dl className="shell-keys-list">
            {[...rows].map(([label, combos]) => (
              <div key={label} className="shell-keys-row">
                <dt>{label}</dt>
                <dd>{combos.map((k, i) => (
                  <span key={k}>{i > 0 && <span className="shell-keys-then"> or </span>}<Keys keys={k} /></span>
                ))}</dd>
              </div>
            ))}
          </dl>
        </div>
      ))}
    </>
  );
}

export default function ShortcutsPanel({ onClose }) {
  const panelRef = useRef(null);
  const shortcuts = useSyncExternalStore(onShortcutsChange, listShortcuts, listShortcuts);
  const singleKey = useSyncExternalStore(onShortcutsChange, () => singleKeyEnabled(), () => true);

  useEffect(() => {
    const returnTo = document.activeElement;
    const panel = panelRef.current;
    panel?.focus();
    const onKey = (event) => { if (event.key === 'Escape') onClose(); };
    const onPointer = (event) => {
      if (panel && !panel.contains(event.target)) onClose();
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('pointerdown', onPointer);
    // However it closes (Esc, a click outside, ? again), focus goes back to
    // where it was — unless a click outside already put it somewhere.
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('pointerdown', onPointer);
      if (returnTo?.isConnected && (!document.activeElement || document.activeElement === document.body
        || panel?.contains(document.activeElement))) returnTo.focus?.();
    };
  }, [onClose]);

  return (
    <div ref={panelRef} className="shell-display-panel shell-keys-panel" role="dialog" aria-label="Keyboard shortcuts" tabIndex={-1}>
      <ShortcutList shortcuts={shortcuts} singleKey={singleKey} />
      <p className="shell-display-note">Esc closes this.</p>
    </div>
  );
}
