import { useRef } from 'react';

/**
 * A horizontal swipe, for a phone (Today's days, cook mode's steps, a row's
 * actions). Every swipe here has a button that does the same thing
 * (CLAUDE.md rule 6: every drag has a tap alternative); this only adds the
 * gesture a thumb expects.
 *
 *   - Only a clearly sideways move counts (past `threshold` px and more
 *     across than down), so a scroll is never read as a swipe.
 *   - A swipe that starts within `edge` px of either side of the screen is
 *     left alone: iOS uses that for Back.
 *   - A swipe that ends on a link or button does not also click it.
 *   - Starting on a field or a control (`ignore`) is not a swipe.
 *
 * Returns the handlers to spread on the swiping element; give that element
 * `touch-action: pan-y pinch-zoom` so the browser keeps vertical scrolling
 * and pinch-zoom, and leaves the horizontal move to us.
 */
export function useSwipe({ onLeft, onRight, threshold = 50, edge = 24,
  ignore = 'input, textarea, select, [contenteditable="true"]' } = {}) {
  const start = useRef(null);
  const swiped = useRef(false);

  return {
    onPointerDown(e) {
      swiped.current = false;
      const width = globalThis.innerWidth || 0;
      if (e.pointerType === 'mouse' && e.button !== 0) { start.current = null; return; }
      if (e.clientX < edge || (width && e.clientX > width - edge)) { start.current = null; return; }
      if (e.target?.closest?.(ignore)) { start.current = null; return; }
      start.current = { x: e.clientX, y: e.clientY };
    },
    onPointerUp(e) {
      const from = start.current;
      start.current = null;
      if (!from) return;
      const dx = e.clientX - from.x;
      const dy = e.clientY - from.y;
      if (Math.abs(dx) < threshold || Math.abs(dx) <= Math.abs(dy) * 1.5) return;
      swiped.current = true;
      if (dx < 0) onLeft?.(); else onRight?.();
    },
    onPointerCancel() { start.current = null; },
    // The click that follows a swipe is the swipe's, not the link's.
    onClickCapture(e) {
      if (!swiped.current) return;
      swiped.current = false;
      e.preventDefault();
      e.stopPropagation();
    },
  };
}
