/**
 * A light tap you can feel, for a deliberate action.
 *
 * iOS has no vibration API for the web. Since iOS 18 a switch
 * (`<input type="checkbox" switch>`) gives the system's own light haptic when
 * it is toggled, and a page can toggle one from inside a tap. So on an iPhone
 * this keeps one switch out of sight and toggles it; elsewhere it asks for a
 * 10ms vibration, which Android honors and a computer ignores.
 *
 * It only works inside the user's own gesture (a click or a touch's end), so
 * call it from a handler, never from a timer. Used sparingly, for things that
 * change state: a favorite, a cook-mode step, the edge swipe going back.
 * Not provable in the simulator, which has no haptics; a phone check.
 */

let label = null;

function switchLabel(doc) {
  if (label?.isConnected) return label;
  label = doc.createElement('label');
  label.setAttribute('aria-hidden', 'true');
  label.className = 'visually-hidden';
  const input = doc.createElement('input');
  input.type = 'checkbox';
  input.setAttribute('switch', '');
  input.tabIndex = -1;
  label.append(input);
  doc.body.append(label);
  return label;
}

export function haptic(win = globalThis.window) {
  try {
    if (typeof win?.navigator?.vibrate === 'function') { win.navigator.vibrate(10); return; }
    const doc = win?.document;
    if (!doc?.body || !win.matchMedia?.('(pointer: coarse)').matches) return;
    switchLabel(doc).click();
  } catch {
    /* A tap you feel is a nicety; nothing waits on it. */
  }
}
