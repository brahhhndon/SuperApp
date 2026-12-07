/**
 * Light, dark, and following the system — which is three states, not two.
 *
 * The standalone city page had a light/dark toggle and it did not come across
 * in the port, for a stated reason: the shell and the other sections were
 * dark-only, so a light city inside them read as a rendering fault rather than
 * a preference. All four have a light palette now, so it can come back.
 *
 * **`system` is a real state and the default.** A two-way toggle has to pick a
 * starting side, and whichever it picks is wrong for half of readers — and
 * once it writes that choice down there is no way back to "whatever my phone
 * is doing", which is what most people actually want. So the stored value is
 * one of three, and `system` stamps nothing at all: `tokens.css` separates
 * light from dark by `prefers-color-scheme` in that case.
 *
 * Nothing here reads or writes a color. The whole mechanism is one attribute
 * on `<html>`; every color decision lives in the token file.
 */

import { cyclePref, readPref, writePref } from './prefs.js';

export const THEME_KEY = 'super-app:theme';

/** In cycle order, which is also the order the button steps through. */
export const THEMES = ['system', 'light', 'dark'];

/** What the browser will actually show, which is what the label has to say. */
export function resolveTheme(theme, prefersLight) {
  if (theme === 'light' || theme === 'dark') return theme;
  return prefersLight ? 'light' : 'dark';
}

/* Storage, the cycle and the stamp are in `prefs.js`; density uses the same
   three, and the failure handling is the part worth having once. */
export const readTheme = (storage) => readPref(THEME_KEY, THEMES, 'system', storage);
export const writeTheme = (theme, storage) => writePref(THEME_KEY, theme, 'system', storage);
export const nextTheme = (theme) => cyclePref(theme, THEMES);

/**
 * Stamp the choice on `<html>`, and keep the address bar in step.
 *
 * `theme-color` is the reason this does more than set an attribute. In an
 * installed app the status bar and the notch area are painted by the browser
 * from that meta tag, not by the page, so a page that goes light behind a dark
 * status bar is the single most obvious way an installed web app stops looking
 * installed. There are two tags, one per `prefers-color-scheme`, which covers
 * `system` on its own; an explicit choice has to override the one that does
 * not match, so this sets both to the same value and the media queries stop
 * mattering.
 */
export function applyTheme(theme, root = globalThis.document?.documentElement) {
  if (!root) return;
  if (theme === 'light' || theme === 'dark') root.setAttribute('data-theme', theme);
  else root.removeAttribute('data-theme');
  // Not `stampPref`: this one also has to keep `theme-color` in step, below.

  const doc = root.ownerDocument;
  if (!doc) return;
  const tags = doc.querySelectorAll('meta[name="theme-color"]');
  if (!tags.length) return;
  if (theme === 'system') {
    // Hand the decision back to the media queries the tags were born with.
    tags.forEach((tag) => {
      const original = tag.getAttribute('data-for-scheme');
      if (original) tag.setAttribute('media', `(prefers-color-scheme: ${original})`);
    });
    return;
  }
  const ground = getComputedStyle(root).getPropertyValue('--ground').trim();
  tags.forEach((tag) => {
    tag.removeAttribute('media');
    if (ground) tag.setAttribute('content', ground);
  });
}
