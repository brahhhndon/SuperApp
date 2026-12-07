import { viewerStorage } from './viewer.js';
/**
 * A reader's stored choices.
 *
 * There are two — appearance and density — and they are the same shape: a small
 * set of named values, one of which means "no choice", stamped on `<html>` as a
 * data attribute so CSS can act on it. Written once here rather than twice,
 * because the interesting part is the failure handling and duplicating that is
 * how one of them ends up without it.
 *
 * **`localStorage` is not present-or-absent.** The *getter* throws in a private
 * window and wherever site data is blocked, and first paint of an installed app
 * is exactly when that happens. Every access is wrapped, and an unreadable
 * store is not an error — it means nobody has chosen.
 *
 * The default is always stored as *absence*. Writing the word "system" would
 * work, but it makes "never chose" and "chose the default" two different values
 * that then have to behave identically forever.
 */

export function readPref(key, allowed, fallback, storage) {
  try {
    const store = storage ?? viewerStorage();
    const stored = store?.getItem(key);
    return allowed.includes(stored) ? stored : fallback;
  } catch {
    return fallback;
  }
}

export function writePref(key, value, fallback, storage) {
  try {
    const store = storage ?? viewerStorage();
    if (value === fallback) store?.removeItem(key);
    else store?.setItem(key, value);
  } catch {
    /* A preference that cannot be saved is still worth applying for this
       visit, so this failure is deliberately silent. */
  }
}

/** The next value in a cycle, recovering from anything not in it. */
export function cyclePref(value, allowed) {
  const i = allowed.indexOf(value);
  return allowed[(i === -1 ? 0 : i + 1) % allowed.length];
}

/** Stamp a choice on `<html>`, or remove the attribute for the default. */
export function stampPref(attribute, value, fallback, root = globalThis.document?.documentElement) {
  if (!root) return;
  if (value === fallback) root.removeAttribute(attribute);
  else root.setAttribute(attribute, value);
}
