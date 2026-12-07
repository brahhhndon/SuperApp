/**
 * How much room the app gives itself.
 *
 * **Density changes the space between things, never the size of the things.**
 * That is the whole rule, and it is what separates this from a zoom control: a
 * compact setting that also shrank the type would trade legibility for rows,
 * which is not a trade worth offering. The type ladder is untouched; only the
 * spacing ladder moves.
 *
 * It is possible at all because every padding, margin and gap in the four
 * sections reads `--space-*`. Before that conversion there were 731 spacing
 * declarations written as literals and this feature would have meant editing
 * all of them; after it, it is one block that re-points eleven tokens — the
 * same shape as the light theme, for the same reason.
 */
import { cyclePref, readPref, stampPref, writePref } from './prefs.js';

export const DENSITY_KEY = 'super-app:density';

/** `comfortable` is the default and stamps nothing. */
export const DENSITIES = ['comfortable', 'compact'];
export const DEFAULT_DENSITY = 'comfortable';

export const readDensity = (storage) =>
  readPref(DENSITY_KEY, DENSITIES, DEFAULT_DENSITY, storage);

export const writeDensity = (value, storage) =>
  writePref(DENSITY_KEY, value, DEFAULT_DENSITY, storage);

export const nextDensity = (value) => cyclePref(value, DENSITIES);

export const applyDensity = (value, root) =>
  stampPref('data-density', value, DEFAULT_DENSITY, root);
