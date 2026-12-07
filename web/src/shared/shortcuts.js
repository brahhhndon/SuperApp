import { EDITABLE } from './keyboard.js';
import { readPref, writePref } from './prefs.js';

/**
 * Keyboard shortcuts, in one registry (phase 2.6; capture-and-search.md,
 * display-and-settings.md).
 *
 * A shortcut is a key ("?"), a sequence ("g t": G, then T within a moment),
 * or a chord with Cmd or Ctrl ("mod+k"). One listener on the document serves
 * them all, so the rules hold everywhere:
 *
 *   * a single-key shortcut (no Cmd/Ctrl) never fires while typing in an
 *     input, textarea, select or contenteditable;
 *   * single-key shortcuts can be switched off in the Display menu (WCAG
 *     2.1.4); chords keep working;
 *   * Cmd-[, Cmd-] and Cmd-comma are never taken: the Mac web app uses them.
 */

const PREF = 'shell.single-key';
const STATES = ['on', 'off'];
const SEQUENCE_MS = 1200;
const RESERVED = ['mod+[', 'mod+]', 'mod+,'];

const registry = new Map();
const listeners = new Set();
let snapshot = [];             // the registry as a list, replaced on change
let pending = null;            // the first key of a sequence, and when

function changed() {
  snapshot = [...registry.values()];
  listeners.forEach((fn) => fn());
}

export function singleKeyEnabled(storage) {
  return readPref(PREF, STATES, 'on', storage) === 'on';
}

export function setSingleKey(on, storage) {
  writePref(PREF, on ? 'on' : 'off', 'on', storage);
  changed();
}

/**
 * Add a shortcut. Returns a function that removes it. `id` replaces an
 * earlier registration with the same id (a remounted screen).
 */
export function register({ id, keys, label, group = 'General', run }) {
  const combo = keys.toLowerCase().trim();
  if (RESERVED.includes(combo)) throw new Error(`${keys} belongs to the Mac web app`);
  registry.set(id, { id, keys: combo, label, group, run });
  changed();
  return () => {
    if (registry.get(id)?.run !== run) return;
    registry.delete(id);
    changed();
  };
}

/** Every shortcut, for the sheet that lists them. The same array until one changes. */
export function listShortcuts() {
  return snapshot;
}

export function onShortcutsChange(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

// The same fields the on-screen keyboard counts (keyboard.js); `closest`, so
// a span inside a contenteditable counts too.
function typing(target) {
  if (!target || typeof target.closest !== 'function') return false;
  return Boolean(target.closest(EDITABLE));
}

const BUTTON_LIKE = 'button, a, summary, [role="button"]';

function nameOf(event) {
  const raw = String(event.key || '');
  const key = raw === ' ' || raw === 'Space' ? 'space' : raw.toLowerCase();
  if (event.metaKey || event.ctrlKey) return `mod+${key}`;
  if (event.shiftKey && key.length > 1) return `shift+${key}`;
  return key;
}

/** How a combination is written on screen: "g t" is G then T; mod is ⌘ on a Mac. */
export function keyLabels(keys, mac = /Mac|iPhone|iPad/.test(globalThis.navigator?.platform || '')) {
  return keys.split(' ').map((step) => step.split('+').map((part) => {
    if (part === 'mod') return mac ? '\u2318' : 'Ctrl';
    if (part === 'escape') return 'Esc';
    if (part === 'shift') return 'Shift';
    if (part === 'space') return 'Space';
    if (part === 'arrowright') return '→';
    if (part === 'arrowleft') return '←';
    return part.length === 1 ? part.toUpperCase() : part[0].toUpperCase() + part.slice(1);
  }).join(mac ? '' : '+'));
}

/** The decision for one keydown: the shortcut to run, or null. Exported to test. */
export function match(event, { now = Date.now(), storage } = {}) {
  if (event.altKey || event.isComposing) return null;
  const name = nameOf(event);
  const chord = name.startsWith('mod+');
  if (!chord && (typing(event.target) || !singleKeyEnabled(storage))) {
    pending = null;
    return null;
  }
  if ((name === 'space' || name === 'shift+space') && event.target?.closest?.(BUTTON_LIKE)) {
    pending = null;
    return null;
  }
  const shortcuts = [...registry.values()];
  const candidates = name.startsWith('shift+') && name !== 'shift+space'
    ? [name, name.slice(6)]
    : [name];
  if (pending && now - pending.at <= SEQUENCE_MS) {
    const first = pending.key;
    pending = null;
    for (const candidate of candidates) {
      const second = shortcuts.find((s) => s.keys === `${first} ${candidate}`);
      if (second) return second;
    }
  }
  for (const candidate of candidates) {
    const single = shortcuts.find((s) => s.keys === candidate);
    if (single) return single;
  }
  if (candidates.some((candidate) => shortcuts.some((s) => s.keys.startsWith(`${candidate} `)))) {
    const seqHead = candidates.find((c) => shortcuts.some((s) => s.keys.startsWith(`${c} `))) || name;
    pending = { key: seqHead, at: now };
  }
  return null;
}

/** The one listener. Called once from main.jsx. */
export function installShortcuts(doc = globalThis.document) {
  const onKey = (event) => {
    const found = match(event);
    if (!found) return;
    event.preventDefault();
    found.run(event);
  };
  doc.addEventListener('keydown', onKey);
  return () => doc.removeEventListener('keydown', onKey);
}

export const __testing = {
  reset() {
    registry.clear();
    snapshot = [];
    pending = null;
  },
};
