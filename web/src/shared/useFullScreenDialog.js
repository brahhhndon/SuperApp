import { useCallback, useEffect, useRef } from 'react';
import { useHandBack } from './opener.js';
import { tabbablesIn } from './tabbing.js';

/**
 * The keyboard for a view that covers the whole screen (Cook mode, the driver's card): its own
 * box over a sheet, not a sheet, so none of this comes with it.
 *
 *   - Opening moves focus into it: to `initialFocus`, else the box itself (tabIndex -1).
 *   - Tab goes round inside it, never to what it covers.
 *   - Escape closes it and nothing under it: heard before the sheet's own (capture).
 *   - Closing gives focus back to what opened it (opener.js).
 *
 * Something opened over it later (the palette) keeps its own keys. Returns the ref for the box,
 * which has role="dialog", aria-modal="true" and tabIndex={-1}.
 */
export function useFullScreenDialog({ open = true, onClose, initialFocus }) {
  const box = useRef(null);
  const close = useRef(onClose);
  const handBack = useHandBack(open);
  useEffect(() => { close.current = onClose; }, [onClose]);

  useEffect(() => {
    if (!open) return undefined;
    (initialFocus?.current || box.current)?.focus({ preventScroll: true });
    const onKey = (e) => {
      const here = box.current;
      if (!here || (e.key !== 'Escape' && e.key !== 'Tab')) return;
      const active = globalThis.document.activeElement;
      const inside = here.contains(active);
      const above = !inside && active?.closest?.('[role="dialog"], [role="menu"]');
      if (above && here.compareDocumentPosition(above) & Node.DOCUMENT_POSITION_FOLLOWING) return;
      if (e.key === 'Escape') {
        e.stopImmediatePropagation();
        close.current?.();
        return;
      }
      e.preventDefault();
      e.stopImmediatePropagation();
      // Every step, not only the ends: Safari's own Tab passes over buttons.
      const stops = tabbablesIn(here);
      const at = stops.indexOf(active);
      const next = at < 0 ? (e.shiftKey ? -1 : 0) : (at + (e.shiftKey ? -1 : 1)) % stops.length;
      (stops.at(next) || here).focus();
    };
    globalThis.addEventListener('keydown', onKey, true);
    return () => globalThis.removeEventListener('keydown', onKey, true);
  }, [open, initialFocus]);

  return useCallback((el) => {
    box.current = el;
    const back = handBack(el);
    return () => { box.current = null; back?.(); };
  }, [handBack]);
}
