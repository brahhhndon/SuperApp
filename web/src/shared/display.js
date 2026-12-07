/**
 * Text size and page width: the two display choices beside density.
 *
 * Same shape as density and the theme (prefs.js): a small set of named values,
 * the default stored as absence and stamped as nothing, anything else stamped
 * on `<html>` for tokens.css to act on.
 *
 * **Text size moves the type ladder and nothing else** — the mirror image of
 * density, which moves the spacing and never the type. Every font-size in the
 * app reads a `--text-*` step in rem (tokens.test.js enforces it), so the
 * setting is one root size in tokens.css: 15, 16 or 19px.
 *
 * **On the iPhone the system decides instead.** There the root follows the
 * phone's own text size (`font: -apple-system-body`), and this setting is not
 * offered: `followsSystemTextSize()` is the same test the stylesheet makes.
 *
 * **Width moves the frame, never a line of text.** `wide` lets `--shell-max`
 * run almost to the window's edge on a big screen, which is what a board of
 * panels wants; `--measure` still holds running prose at 68 characters.
 */
import { cyclePref, readPref, stampPref, writePref } from './prefs.js';

export const TEXT_SIZE_KEY = 'super-app:text-size';
export const TEXT_SIZES = ['normal', 'small', 'large'];
export const DEFAULT_TEXT_SIZE = 'normal';

export const readTextSize = (storage) => readPref(TEXT_SIZE_KEY, TEXT_SIZES, DEFAULT_TEXT_SIZE, storage);
export const writeTextSize = (value, storage) => writePref(TEXT_SIZE_KEY, value, DEFAULT_TEXT_SIZE, storage);
export const nextTextSize = (value) => cyclePref(value, TEXT_SIZES);
export const applyTextSize = (value, root) => stampPref('data-text-size', value, DEFAULT_TEXT_SIZE, root);

/**
 * True where the root font size follows the device's own text size: a touch
 * screen whose browser knows `-apple-system-body` (iPhone and iPad Safari).
 * Mirrors the `@supports` + `(hover: none)` block in tokens.css, so the menu
 * and the stylesheet can never disagree about who is in charge.
 */
export function followsSystemTextSize(win = typeof window === 'undefined' ? null : window) {
  try {
    return Boolean(win?.CSS?.supports?.('font', '-apple-system-body')
      && win.matchMedia?.('(hover: none)').matches);
  } catch {
    return false;
  }
}

export const WIDTH_KEY = 'super-app:width';
export const WIDTHS = ['standard', 'wide'];
export const DEFAULT_WIDTH = 'standard';

export const readWidth = (storage) => readPref(WIDTH_KEY, WIDTHS, DEFAULT_WIDTH, storage);
export const writeWidth = (value, storage) => writePref(WIDTH_KEY, value, DEFAULT_WIDTH, storage);
export const applyWidth = (value, root) => stampPref('data-width', value, DEFAULT_WIDTH, root);
