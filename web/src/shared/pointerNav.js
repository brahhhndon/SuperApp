import { addTransitionType, startTransition, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router';

/** Go to `to` as a link press would: a pointer's with the transition, the keyboard's without. */
function go(navigate, to, pointer) {
  if (!pointer) {
    navigate(to);
    return;
  }
  startTransition(() => {
    addTransitionType('pointer');
    navigate(to);
  });
}

/**
 * A tap or click on a link moves with a short transition; the keyboard, the
 * palette and Back cut straight to the page (.claude/rules/components.md:
 * "Animate pointer-initiated navigations only"). React Router 8 wraps every
 * navigation in a transition, so the page's <ViewTransition> (Shell.jsx)
 * animates only those tagged `pointer` here. A keyboard Enter on a link is a
 * click with no detail, and a modified click opens elsewhere: both are left
 * to the link.
 *
 * Shared by the frame's links and Home's tiles (Home.jsx).
 */
export function usePointerNavigation() {
  const navigate = useNavigate();
  return (event) => {
    if (event.defaultPrevented || event.detail === 0 || event.button !== 0
      || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const to = event.currentTarget.getAttribute('href');
    if (!to) return;
    event.preventDefault();
    go(navigate, to, true);
  };
}

/**
 * A link pressed while a page transition is starting would leave the app.
 *
 * React stops handling events when it commits and starts again once it has
 * changed the DOM. With a view transition that second step waits for the
 * browser's update callback, after the old page is captured: a frame, more on
 * a slow machine. A click in that gap never reaches the router's Link, so
 * nothing prevents the browser's own navigation and the whole app reloads
 * (2026-10-29: Enter on the NYC tab just after a click on Recipe Box, 4 runs
 * in 30 on the Unraid runner's Chromium; e2e/transitions.spec.js activates a
 * link at the very start of a transition to reproduce it in any browser).
 *
 * So one listener on the document holds such a click until the transition
 * has changed the DOM, then sends it again with the same `detail` (a pointer
 * or the keyboard), and the router takes it as it would have. If the link
 * went with the old page (a Home tile, on the phone), a click on it reaches
 * no router, so `navigateTo` goes to its address instead. Only an
 * unmodified primary click on a link to this app: a modified click or a
 * download is the browser's either way. Idempotent per document.
 */
export function installLinkHold(doc, navigateTo) {
  if (!doc || doc.__linkHoldInstalled) return () => {};
  doc.__linkHoldInstalled = true;

  // Transitions whose DOM update has run: React is handling events again.
  const updated = new WeakSet();

  const onClick = (event) => {
    const transition = doc.activeViewTransition;
    if (!transition || updated.has(transition)) return;
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const link = event.target?.closest?.('a[href]');
    if (!link || link.hasAttribute('download') || (link.target && link.target !== '_self')) return;
    if (link.origin !== doc.location.origin) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    const again = () => {
      updated.add(transition);
      if (!link.isConnected) {
        navigateTo(link.pathname + link.search + link.hash, event.detail > 0);
        return;
      }
      link.dispatchEvent(new doc.defaultView.MouseEvent('click', {
        bubbles: true, cancelable: true, detail: event.detail, button: 0,
      }));
    };
    transition.updateCallbackDone.then(again, again);
  };

  doc.addEventListener('click', onClick, { capture: true });
  return () => {
    doc.removeEventListener('click', onClick, { capture: true });
    doc.__linkHoldInstalled = false;
  };
}

/** installLinkHold for the app's document, with the router's navigate (Shell.jsx). */
export function useLinkHold() {
  const navigate = useNavigate();
  const latest = useRef(navigate);
  useEffect(() => { latest.current = navigate; }, [navigate]);
  useEffect(() => installLinkHold(globalThis.document, (to, pointer) => go(latest.current, to, pointer)), []);
}
