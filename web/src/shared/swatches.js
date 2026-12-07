/**
 * The colors a section can take (Display › Section colors).
 *
 * Curated, not a color wheel (2026-10-29): each swatch is one OKLCH
 * hue that scripts/palette.mjs turns into a full 12-step scale for dark,
 * light, Increase Contrast and Display P3, with steps 9–11 solved against the
 * contrast gate exactly as the five section scales are. So any pick keeps
 * every text and button readable in both themes. The palette script reads
 * this list, and `core/accents.py` checks a saved choice against it.
 *
 * The five section hues are on it, so a section's own color is one of the
 * choices and "default" needs no special case beyond `DEFAULT_SWATCH`.
 * Ordered around the hue wheel, which is how they are laid out. No pink: at
 * 335° it sat 22° from Rose and read as the same color in the picker (Oct 29);
 * Lime fills the widest gap instead, between Amber and Leaf.
 */
export const SWATCHES = [
  { id: 'rose', name: 'Rose', hue: 357.6, peak: 0.17 },
  { id: 'red', name: 'Red', hue: 25, peak: 0.17 },
  { id: 'coral', name: 'Coral', hue: 42.9, peak: 0.16 },
  { id: 'amber', name: 'Amber', hue: 75, peak: 0.15 },
  { id: 'lime', name: 'Lime', hue: 105, peak: 0.15 },
  { id: 'leaf', name: 'Leaf', hue: 131.7, peak: 0.14 },
  { id: 'green', name: 'Green', hue: 155, peak: 0.15 },
  { id: 'teal', name: 'Teal', hue: 180, peak: 0.12 },
  { id: 'sky', name: 'Sky', hue: 225, peak: 0.12 },
  { id: 'blue', name: 'Blue', hue: 256.1, peak: 0.12 },
  { id: 'indigo', name: 'Indigo', hue: 280, peak: 0.15 },
  { id: 'violet', name: 'Violet', hue: 309.1, peak: 0.16 },
];

/** Each section's own color, which is what "no choice" shows. */
export const DEFAULT_SWATCH = {
  dining: 'rose',
  kitchen: 'violet',
  city: 'coral',
  career: 'blue',
  trip: 'leaf',
  money: 'teal',
};

export const SWATCH_IDS = SWATCHES.map((s) => s.id);
