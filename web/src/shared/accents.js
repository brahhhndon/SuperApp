/**
 * Each section's color, chosen from the curated swatches (swatches.js).
 *
 * The same everywhere (2026-10-29): the choice is kept on the server
 * (`/api/prefs/accents`) and on this device, which paints it before the first
 * frame (index.html) and when the server cannot be reached.
 *
 * **How a choice paints.** A section's scale is `--<section>-1…12` (and their
 * `-light` twins, which Recipe Box's paper reads directly). Choosing a swatch
 * points all 24 at the swatch's scale, on `<html>`'s own style:
 * `--dining-9: var(--swatch-teal-9)`. The swatch's tokens follow the theme,
 * Increase Contrast and Display P3 themselves (palette.css), so the section
 * does too, and every contrast figure holds because the swatch was solved the
 * same way. Everything that paints with the section, `--tone-*`,
 * `--accent-<section>`, Home's tile icons, reads those tokens.
 *
 * A section's own color is stored as absence, as every other preference is
 * (prefs.js), so "never chose" and "chose the default" are one state.
 */
import { clientFor } from './api.js';
import { SHARE_KEYS, cleanShares, shareColor } from './shareColors.js';
import { DEFAULT_SWATCH, SWATCH_IDS } from './swatches.js';
import { viewerStorage } from './viewer.js';

export const ACCENTS_KEY = 'super-app:accents';
// Set while a choice made here has not reached the server: a save that failed
// (offline, or the server busy). Until it is cleared this device's choice wins,
// and the next sync sends it, rather than taking the server's older one back.
export const PENDING_KEY = 'super-app:accents-pending';
const STEPS = 12;

/**
 * Only known sections and known swatches, and no defaults; and Money's three share
 * colors (shareColors.js), known choices only, no two alike. They are kept in the
 * same set so they are in the same per-person row on the server.
 */
export function cleanAccents(value) {
  const out = {};
  if (!value || typeof value !== 'object') return out;
  for (const [section, swatch] of Object.entries(value)) {
    if (section in DEFAULT_SWATCH && SWATCH_IDS.includes(swatch) && swatch !== DEFAULT_SWATCH[section]) {
      out[section] = swatch;
    }
  }
  return { ...out, ...cleanShares(value) };
}

export function readAccents(storage) {
  try {
    const store = storage ?? viewerStorage();
    return cleanAccents(JSON.parse(store?.getItem(ACCENTS_KEY) || '{}'));
  } catch {
    return {};
  }
}

export function writeAccents(accents, storage) {
  try {
    const store = storage ?? viewerStorage();
    const clean = cleanAccents(accents);
    if (Object.keys(clean).length) store?.setItem(ACCENTS_KEY, JSON.stringify(clean));
    else store?.removeItem(ACCENTS_KEY);
  } catch {
    /* Still applied for this visit; the server keeps it for the next. */
  }
}

/** Point each section's scale at its chosen swatch, or back at its own. */
export function applyAccents(accents, root = globalThis.document?.documentElement) {
  if (!root) return;
  const clean = cleanAccents(accents);
  for (const section of Object.keys(DEFAULT_SWATCH)) {
    const swatch = clean[section];
    for (let n = 1; n <= STEPS; n += 1) {
      for (const suffix of ['', '-light']) {
        const name = `--${section}-${n}${suffix}`;
        if (swatch) root.style.setProperty(name, `var(--swatch-${swatch}-${n}${suffix})`);
        else root.style.removeProperty(name);
      }
    }
  }
  applyShares(clean, root);
}

/**
 * Money's share colors, painted once for everything below `<html>` (a sheet is outside
 * Money's page, so the root is the one place that reaches all of it): `--share-me`,
 * `--share-partner`, `--share-both`, set from this person's choice and removed for the
 * default, which Money's styles name themselves (`var(--share-me, var(--accent))`).
 */
function applyShares(clean, root) {
  for (const key of SHARE_KEYS) {
    if (clean[key]) root.style.setProperty(`--${key}`, shareColor(clean[key]));
    else root.style.removeProperty(`--${key}`);
  }
}

/** The swatch a section shows: its choice, or its own. */
export const swatchFor = (accents, section) => cleanAccents(accents)[section] || DEFAULT_SWATCH[section];

const prefs = clientFor('prefs');

function pending(storage, value) {
  try {
    const store = storage ?? viewerStorage();
    if (value === undefined) return store?.getItem(PENDING_KEY) === '1';
    if (value) store?.setItem(PENDING_KEY, '1');
    else store?.removeItem(PENDING_KEY);
  } catch {
    /* No storage: nothing can be pending past this visit anyway. */
  }
  return Boolean(value);
}

/**
 * The server's choice, painted and kept here when it differs. A device that
 * cannot reach the server keeps what it last knew, and a choice made here that
 * never reached the server is sent now instead of being undone by the
 * server's older one (found 2026-11-01: a pick made offline reverted on the
 * next launch).
 */
export async function syncAccents({ storage, root } = {}) {
  if (pending(storage)) {
    const mine = readAccents(storage);
    try {
      await prefs.put('/accents', { accents: mine });
      pending(storage, false);
    } catch {
      /* Still unsent: keep it, and try again next time. */
    }
    return mine;
  }
  try {
    // Asked live, never answered from the device's copy: a replayed answer is the
    // server's choice as it was, and painted over a newer one made here (review, 2026-11-15).
    const { accents } = await prefs.get('/accents', { keep: false });
    const server = cleanAccents(accents);
    if (JSON.stringify(server) !== JSON.stringify(readAccents(storage))) {
      writeAccents(server, storage);
      applyAccents(server, root);
    }
    return server;
  } catch {
    return readAccents(storage);
  }
}

/** Save a whole set of choices: here at once, then on the server. */
export async function saveAccents(accents, { storage, root } = {}) {
  const clean = cleanAccents(accents);
  writeAccents(clean, storage);
  applyAccents(clean, root);
  pending(storage, true);
  const { accents: saved } = await prefs.put('/accents', { accents: clean });
  pending(storage, false);
  return cleanAccents(saved);
}
