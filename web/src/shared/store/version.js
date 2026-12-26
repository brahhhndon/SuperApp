/**
 * The shape of what this device keeps: each screen's saved answers (copies.js)
 * and the mirror (client.js). A copy saved under another number is dropped.
 *
 * It was the build's own name, so every deploy threw the whole offline copy
 * away, on both phones, whether or not an answer had changed (review, Dec 24
 * 2026). Raise it only when a change to an answer would break a screen that is
 * drawn from an old one: a field renamed, removed, or given another type. A
 * field added needs nothing if the screen copes without it.
 */
export const DATA_VERSION = 1;
