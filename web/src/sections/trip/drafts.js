/**
 * What was typed in a stop's form and not saved, by stop and form ("abc:edit", "abc:booked"): { initial, typed },
 * where `initial` has each typed field as it was when it was first typed over. In memory only, so a reload
 * forgets it and nothing is written to the browser.
 *
 * Closing the stop or changing the day used to drop it without a word (2026-12-28). The same rules and words as
 * Date Night's restaurant form (sections/dining/drafts.js); every field here is text.
 */
export const drafts = new Map();

const listeners = new Set();

/** Hear of every finished save, `(key, changes, done)`: the form that sent it may be gone, and opened again. */
export function onSaved(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The fields of `values` that are not as `initial` has them. */
export const changedFields = (initial, values) => Object.fromEntries(
  Object.entries(values).filter(([field, value]) => value !== initial[field]),
);

export function keepDraft(key, initial, values) {
  const typed = changedFields(initial, values);
  if (!Object.keys(typed).length) {
    drafts.delete(key);
    return;
  }
  // Typed over an older value and opened again since: still over that one, or the next opening
  // would no longer say that a newer one is there.
  const before = drafts.get(key);
  const first = Object.fromEntries(Object.keys(typed)
    .filter((field) => before && field in before.typed).map((field) => [field, before.initial[field]]));
  drafts.set(key, { initial: { ...initial, ...first }, typed });
}

/** Values the person has been shown, or saved: what was typed is over those now. */
export function rebaseDraft(key, changes) {
  const kept = drafts.get(key);
  if (kept) drafts.set(key, { ...kept, initial: { ...kept.initial, ...changes } });
}

/** A save finished. `entry` is what was kept when Save was pressed: typed over since, the newer typing stays. */
export function savedDraft(key, entry, changes) {
  const done = drafts.get(key) === entry;
  if (done) drafts.delete(key);
  else rebaseDraft(key, changes);
  listeners.forEach((listener) => listener(key, changes, done));
}

/**
 * The form as it was left, over the stop as it is `now`: only what was typed goes on top, so what changed since
 * in the other fields stays. `initial` is what the typing began from; `words` says it is there. Null when
 * nothing was kept.
 */
export function recallDraft(key, now) {
  const kept = drafts.get(key);
  if (!kept) return null;
  const over = changedFields(now, kept.typed);
  if (!Object.keys(over).length) {                       // the same has been saved since
    drafts.delete(key);
    return null;
  }
  const since = Object.keys(changedFields(kept.initial, now));
  const words = ['What you typed before and didn’t save is filled in.'];
  if (since.some((field) => field in over)) {
    words.push('Some of what you typed was changed since, so check before you save.');
  } else if (since.length) words.push('The stop has changed since.');
  return { values: { ...now, ...kept.typed }, initial: kept.initial, words: words.join(' ') };
}
