/**
 * Swipe in from the left edge to go back, in the installed app.
 *
 * Safari gives a page this gesture; a Home Screen app has none, so on the
 * iPhone a swipe from the edge did nothing (simulator, Oct 29) and the only
 * way back was the Home button at the top. This adds it there and only
 * there: in a Safari tab the browser's own swipe would fire as well.
 *
 * A sheet keeps its own ways out (useBackCloses: Back, Close, a drag), so a
 * swipe that starts in one is left alone, as is one in a field or in a row
 * that is scrolled sideways. An arrow follows the finger, so it is clear
 * before letting go that this goes back, and past THRESHOLD_PX it does.
 */

import { haptic } from './haptic.js';

export const EDGE_PX = 24;
export const THRESHOLD_PX = 80;
const SLOP_PX = 10;

const standalone = (win) => Boolean(win.navigator?.standalone
  || win.matchMedia?.('(display-mode: standalone)').matches);

function leftAlone(target, win) {
  if (!target?.closest) return false;
  if (target.closest('[role="dialog"], .sheet, .scrim, input, textarea, select, [contenteditable="true"]')) return true;
  for (let el = target; el && el !== win.document.body; el = el.parentElement) {
    if (el.scrollLeft > 0 && /(auto|scroll)/.test(win.getComputedStyle(el).overflowX)) return true;
  }
  return false;
}

export function installEdgeBack(onBack, win = globalThis.window) {
  const doc = win?.document;
  if (!doc || !standalone(win) || !win.matchMedia?.('(pointer: coarse)').matches) return () => {};

  const arrow = doc.createElement('div');
  arrow.className = 'edge-back';
  arrow.setAttribute('aria-hidden', 'true');
  arrow.textContent = '‹';
  let start = null;
  let tracking = false;

  const show = (dx, y) => {
    const progress = Math.min(1, dx / THRESHOLD_PX);
    arrow.style.top = `${y}px`;
    arrow.style.opacity = String(progress);
    arrow.style.transform = `translate(${Math.min(dx, THRESHOLD_PX) - THRESHOLD_PX / 2}px, -50%)`;
    arrow.classList.toggle('is-ready', progress >= 1);
  };
  const hide = () => { arrow.remove(); arrow.classList.remove('is-ready'); };

  const onStart = (e) => {
    const t = e.touches[0];
    start = null;
    tracking = false;
    if (e.touches.length !== 1 || t.clientX > EDGE_PX || leftAlone(e.target, win)) return;
    start = { x: t.clientX, y: t.clientY };
  };
  const onMove = (e) => {
    if (!start) return;
    const t = e.touches[0];
    const dx = t.clientX - start.x;
    const dy = t.clientY - start.y;
    if (!tracking) {
      if (Math.abs(dy) > SLOP_PX && Math.abs(dy) > Math.abs(dx)) { start = null; return; }   // a scroll
      if (dx < SLOP_PX) return;
      tracking = true;
      doc.body.append(arrow);
    }
    show(Math.max(0, dx), t.clientY);
  };
  const onEnd = (e) => {
    const t = e.changedTouches[0];
    const went = tracking && start && t.clientX - start.x >= THRESHOLD_PX;
    start = null;
    tracking = false;
    hide();
    if (went) { haptic(win); onBack(); }
  };

  doc.addEventListener('touchstart', onStart, { passive: true });
  doc.addEventListener('touchmove', onMove, { passive: true });
  doc.addEventListener('touchend', onEnd, { passive: true });
  doc.addEventListener('touchcancel', onEnd, { passive: true });
  return () => {
    doc.removeEventListener('touchstart', onStart);
    doc.removeEventListener('touchmove', onMove);
    doc.removeEventListener('touchend', onEnd);
    doc.removeEventListener('touchcancel', onEnd);
    hide();
  };
}
