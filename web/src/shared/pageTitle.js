import { useEffect, useState } from 'react';

/**
 * The page's `#main h1`, now or when it arrives: a page that draws its heading after its data is
 * looked at again for a few seconds. Returns what stops the looking.
 */
export function whenHeading(doc, found) {
  let timer = null;
  let tries = 0;
  const look = () => {
    const h1 = doc.querySelector('#main h1');
    if (h1) { found(h1); return; }
    if ((tries += 1) <= 20) timer = setTimeout(look, 150);
  };
  look();
  return () => clearTimeout(timer);
}

/**
 * The page's own big title, and whether it has scrolled up under the top bar
 * (iOS's large title: big at the top of the page, then the bar says it once
 * you are reading further down). Shell shows it in the bar when it says more
 * than the section's name: Today's "Wed Oct 29", the trip's "Mexico City".
 *
 * Watches `#main h1` for the route given by `key`; a page that draws its
 * heading after its data arrives is waited for (whenHeading). All
 * state changes come from the observers, never directly from the effect.
 */
export function usePageTitle(key) {
  const [state, setState] = useState({ key, title: '', past: false });

  useEffect(() => {
    let io = null;
    let mo = null;
    const doc = globalThis.document;
    if (!doc || typeof IntersectionObserver === 'undefined') return undefined;

    const stop = whenHeading(doc, (h1) => {
      const bar = parseFloat(getComputedStyle(doc.documentElement).getPropertyValue('--shell-bar-h')) || 0;
      const text = () => (h1.textContent || '').replace(/\s+/g, ' ').trim();
      io = new IntersectionObserver(([entry]) => {
        setState({ key, title: text(), past: !entry.isIntersecting && entry.boundingClientRect.top < bar });
      }, { rootMargin: `-${Math.round(bar)}px 0px 0px 0px` });
      io.observe(h1);
      if (typeof MutationObserver !== 'undefined') {
        mo = new MutationObserver(() => setState((s) => ({ ...s, key, title: text() })));
        mo.observe(h1, { subtree: true, childList: true, characterData: true });
      }
    });
    return () => { stop(); io?.disconnect(); mo?.disconnect(); };
  }, [key]);

  // A title from the page before is never shown on this one.
  return state.key === key ? state : { key, title: '', past: false };
}

/** Whether the page's title adds anything to the bar's: not "The Recipe Box" under "Recipe Box". */
export function saysMore(pageTitle, barTitle) {
  const a = String(pageTitle || '').toLowerCase().replace(/^the\s+/, '').trim();
  const b = String(barTitle || '').toLowerCase().replace(/^the\s+/, '').trim();
  return Boolean(a) && a !== b && !a.includes(b) && !b.includes(a);
}
