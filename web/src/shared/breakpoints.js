/**
 * The four size classes, for code (docs/DESIGN.md §3). The stylesheets read the
 * same numbers from media.css as custom media; `media.test.js` fails if the two
 * ever disagree, which is the only way a layout and the JavaScript deciding
 * what to render could drift apart.
 */
import { useSyncExternalStore } from 'react';

export const BREAKPOINTS = Object.freeze({
  medium: 600,
  expanded: 840,
  large: 1200,
  xl: 1600,
});

/** The query for "at least this class", as media.css writes it. */
export const atLeast = (name) => `(width >= ${BREAKPOINTS[name]}px)`;

/** Fine pointer with hover: a mouse or trackpad, not a finger. */
export const FINE = '(hover: hover) and (pointer: fine)';

const noop = () => {};

/**
 * Whether a media query matches, kept current as the window changes.
 *
 * `useSyncExternalStore` rather than an effect, so the first render already has
 * the right answer (no layout flash) and React Compiler has nothing to track.
 * Where `matchMedia` does not exist (tests, an old browser) it reports
 * `fallback`.
 */
export function useMediaQuery(query, fallback = false) {
  const subscribe = (onChange) => {
    if (typeof window === 'undefined' || !window.matchMedia) return noop;
    const list = window.matchMedia(query);
    list.addEventListener('change', onChange);
    return () => list.removeEventListener('change', onChange);
  };
  const read = () => (typeof window !== 'undefined' && window.matchMedia
    ? window.matchMedia(query).matches
    : fallback);
  return useSyncExternalStore(subscribe, read, () => fallback);
}

/** The current size class by name: 'compact', 'medium', 'expanded', 'large' or 'xl'. */
export function useSizeClass() {
  const medium = useMediaQuery(atLeast('medium'));
  const expanded = useMediaQuery(atLeast('expanded'));
  const large = useMediaQuery(atLeast('large'));
  const xl = useMediaQuery(atLeast('xl'));
  if (xl) return 'xl';
  if (large) return 'large';
  if (expanded) return 'expanded';
  if (medium) return 'medium';
  return 'compact';
}
