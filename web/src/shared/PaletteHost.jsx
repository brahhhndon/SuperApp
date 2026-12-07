import { Suspense, lazy, useEffect, useState } from 'react';
import { register } from './shortcuts.js';

const Palette = lazy(() => import('./Palette.jsx'));

/**
 * ⌘K / Ctrl+K opens the command palette and closes it again. The palette and
 * Base UI arrive with the first press, so nobody who never presses it pays
 * for them on load.
 */
/** Dispatched on window to open the palette from anywhere. */
export const OPEN_PALETTE = 'superapp:palette';

export default function PaletteHost({ actions }) {
  const [open, setOpen] = useState(false);
  const [wanted, setWanted] = useState(false);

  useEffect(() => register({
    id: 'palette', keys: 'mod+k', label: 'Go to, find or do', group: 'General',
    run: () => { setWanted(true); setOpen((v) => !v); },
  }), []);

  // The phone's thumb button (Shell.jsx, ReachBar) opens it too.
  useEffect(() => {
    const show = () => { setWanted(true); setOpen(true); };
    globalThis.addEventListener(OPEN_PALETTE, show);
    return () => globalThis.removeEventListener(OPEN_PALETTE, show);
  }, []);

  if (!wanted) return null;
  return (
    <Suspense fallback={null}>
      <Palette open={open} onOpenChange={setOpen} actions={actions} />
    </Suspense>
  );
}
