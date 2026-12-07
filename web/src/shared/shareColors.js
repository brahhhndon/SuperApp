import { SWATCH_IDS } from './swatches.js';

/**
 * The colors of Money's owner shares (2026-11-11): "mine", "the partner's" and
 * "joint" in Who paid, Who saved and a category's split bars. Each person picks
 * their own, kept in their own profile with the section colors (accents.js, the
 * same per-person row and route), so one person's pick never paints the other's.
 *
 * By PERSON, not by viewer: `share-me` is the owner's accounts and `share-partner`
 * the partner's on both screens, which is how the default colors always were
 * (the owner's accounts in Money's own color, the partner's in blue, joint in grey).
 * A share left on its default is stored as absence, so "never chose" and "chose
 * the default" are one state, and the default is the same for both people.
 *
 * The choices are the curated swatches (swatches.js) plus `gray`, the neutral's own
 * accent. Each one's step 9 is solved by the palette generator to clear 3:1 on every
 * surface in every theme (palette.test.js checks it), so any pick reads in light,
 * dark and Increase Contrast. Color is never the only thing that says whose a share
 * is: every bar, row and dot carries the name and the percent beside it. Two shares
 * never hold the same color, here and on the server (core/accents.py), since they
 * could not be told apart.
 *
 * `core/accents.py` lists the same keys and choices; tests/test_accents.py fails if
 * the two differ.
 */
export const SHARE_KEYS = ['share-me', 'share-partner', 'share-both'];
export const SHARE_GRAY = 'gray';
export const SHARE_CHOICES = [...SWATCH_IDS, SHARE_GRAY];

/** The owner value a share key is for (Money's `me`, `partner`, `both`). */
export const shareOwner = (key) => key.replace(/^share-/, '');

/** The CSS color for a choice: a swatch's step 9, or the neutral's. */
export const shareColor = (choice) => (choice === SHARE_GRAY ? 'var(--neutral-9)' : `var(--swatch-${choice}-9)`);

/** The shares' choices only, known ones, no two alike (the first keeps a color). */
export function cleanShares(value) {
  const out = {};
  if (!value || typeof value !== 'object') return out;
  const taken = new Set();
  for (const key of SHARE_KEYS) {
    const choice = value[key];
    if (SHARE_CHOICES.includes(choice) && !taken.has(choice)) {
      out[key] = choice;
      taken.add(choice);
    }
  }
  return out;
}

/** A set of accents with the three shares' choices taken out: the section colors alone. */
export function withoutShares(value) {
  const out = { ...(value && typeof value === 'object' ? value : {}) };
  for (const key of SHARE_KEYS) delete out[key];
  return out;
}
