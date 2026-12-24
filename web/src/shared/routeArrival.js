import { useLayoutEffect, useRef } from 'react';
import { isEditable } from './keyboard.js';
import { whenHeading } from './pageTitle.js';

/**
 * A new page opens at its top, with focus on its heading (CLAUDE.md rule 8). React Router's own
 * ScrollRestoration needs its data router, which this app does not use, so a section opened from
 * halfway down another one opened halfway down.
 *
 * Only when a link, a shortcut or the palette went to another page (PUSH). Back and Forward are
 * left to the browser, which puts the scroll back; a tab, filter or open object changes the
 * address and not the page. Focus waits on `<main>` for a heading that comes with the page's
 * data, and is never taken from a field, from something open, or from what was focused meanwhile.
 */
export function useRouteArrival(pathname, navigationType) {
  const at = useRef(pathname);
  useLayoutEffect(() => {
    if (at.current === pathname) return undefined;
    at.current = pathname;
    if (navigationType !== 'PUSH') return undefined;
    const doc = globalThis.document;
    if (globalThis.scrollY > 0) globalThis.scrollTo({ top: 0, behavior: 'instant' });
    const active = doc.activeElement;
    const main = doc.getElementById('main');
    if (!main || isEditable(active) || active?.closest('[role="dialog"]:not([data-closed])')) return undefined;
    main.focus({ preventScroll: true });
    return whenHeading(doc, (h1) => {
      if (doc.activeElement !== main && doc.activeElement !== doc.body) return;
      if (!h1.hasAttribute('tabindex')) h1.setAttribute('tabindex', '-1');
      h1.focus({ preventScroll: true });
    });
  }, [pathname, navigationType]);
}
