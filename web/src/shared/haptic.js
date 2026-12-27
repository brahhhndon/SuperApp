/**
 * A light tap you can feel, for a deliberate action, on a phone with the
 * vibration API (Android). An iPhone has none for the web.
 *
 * Until Dec 27 2026 an iPhone got its haptic from a hidden switch at the end
 * of the page, clicked by code. Safari gives no haptic for a click a script
 * makes any more (WebKit pull 65327), and that click moved the focus to the
 * switch, which scrolled Money's list to the bottom on every Approve. Don't
 * bring it back.
 *
 * Call it from the user's own gesture, never a timer. Used sparingly, for
 * things that change state: a favorite, a cook-mode step, the edge swipe.
 */
export function haptic(win = globalThis.window) {
  try {
    win?.navigator?.vibrate?.(10);
  } catch {
    /* A tap you feel is a nicety; nothing waits on it. */
  }
}
