import { Suspense, lazy, useEffect, useId, useState } from 'react';
import { registerArrange, useShellArrangeHost } from './arrangeRegistry.js';
import './arrange.css';

const loadArrangeSheet = () => import('./ArrangeSheet.jsx');
const ArrangeSheet = lazy(loadArrangeSheet);

/**
 * Registers an Arrange sheet for the active screen.
 *
 * Inside <Shell> (every live screen), this registers the action into the
 * top-bar Display menu instead of rendering a floating button in the middle of
 * the daily canvas. Outside <Shell> (standalone unit tests, or when `inline`
 * is true), it renders the trigger button directly.
 */
export default function ArrangeButton({ arrangement, title, label, className = '', inline = false, reorder = true }) {
  const hosted = useShellArrangeHost() && !inline;
  const id = useId();
  const [open, setOpen] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const hidden = arrangement.all.length - arrangement.shown.length;

  useEffect(() => {
    if (!hosted) return undefined;
    return registerArrange({
      id,
      title: title || 'Arrange this screen',
      hidden,
      preload: loadArrangeSheet,
      open: () => { setLoaded(true); setOpen(true); },
    });
  }, [hosted, id, title, hidden]);

  return (
    <>
      {!hosted && (
        <button
          type="button"
          className={`arrange-open ${className}`.trim()}
          onClick={() => { setLoaded(true); setOpen(true); }}
          onPointerDown={loadArrangeSheet}
          onFocus={loadArrangeSheet}
        >
          Arrange{hidden > 0 ? ` · ${hidden} hidden` : ''}
        </button>
      )}
      {loaded && (
        <Suspense fallback={null}>
          <ArrangeSheet
            open={open}
            onClose={() => setOpen(false)}
            title={title}
            label={label}
            arrangement={arrangement}
            reorder={reorder}
          />
        </Suspense>
      )}
    </>
  );
}
