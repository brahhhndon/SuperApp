import { Suspense, lazy, useEffect, useState } from 'react';
import { register } from './shortcuts.js';
import { isPartner } from './viewer.js';

const CaptureModal = lazy(() => import('./CaptureModal.jsx'));

/** Dispatched on window to open Quick Capture in place from anywhere. */
export const OPEN_CAPTURE = 'superapp:capture';

/**
 * Quick Capture overlay host (owner only): `N` shortcut or the top-bar `+`
 * button opens Capture in place without navigating away from the current
 * screen. Loaded lazily on first open so cold starts pay nothing.
 */
export default function CaptureHost() {
  const partner = isPartner();
  const [open, setOpen] = useState(false);
  const [wanted, setWanted] = useState(false);

  useEffect(() => {
    if (partner) return undefined;
    return register({
      id: 'capture',
      keys: 'n',
      label: 'Add a link, a note, or say it',
      group: 'General',
      run: () => { setWanted(true); setOpen(true); },
    });
  }, [partner]);

  useEffect(() => {
    if (partner) return undefined;
    const show = () => { setWanted(true); setOpen(true); };
    globalThis.addEventListener(OPEN_CAPTURE, show);
    return () => globalThis.removeEventListener(OPEN_CAPTURE, show);
  }, [partner]);

  if (partner || !wanted) return null;
  return (
    <Suspense fallback={null}>
      <CaptureModal open={open} onOpenChange={setOpen} />
    </Suspense>
  );
}
