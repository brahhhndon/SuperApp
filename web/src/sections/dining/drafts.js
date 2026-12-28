/**
 * What was typed in a restaurant's form and not saved, by restaurant ("new" for a new one,
 * "discovery-4" for one started from a discovery): { initial, typed }, where `initial` has each typed
 * field as it was when it was first typed over. A table typed on a
 * night is here too. In memory only, so a
 * reload forgets it and nothing is written to the browser.
 *
 * Back, the edge swipe and another tab used to drop it without a word (2026-12-28). Asking
 * first would put a history entry back during a Back, which iOS may skip.
 */
export const drafts = new Map();

/** The table typed on a night ("We have a table"). */
export const tableKey = (date) => `table-${date}`;

/** What the form changed. An empty box and no value are one, and so are 30 and "30". */
export function changedFields(initial, draft, sent) {
  const plain = (v) => (v === "" || v === undefined || v === null ? null
    : typeof v === "number" ? String(v) : JSON.stringify(v).replace(/^"(.*)"$/s, "$1"));
  return Object.fromEntries(
    Object.entries(sent).filter(([field]) => plain(initial[field]) !== plain(draft[field])),
  );
}

export function keepDraft(key, initial, draft) {
  const typed = changedFields(initial, draft, draft);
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

/**
 * A save finished. `entry` is what was kept when Save was pressed: still there, it is done with.
 * Typed over since, that stays, and what was saved (`changes`) is not news to it. True when done with.
 */
export function savedDraft(key, entry, changes = {}) {
  const now = drafts.get(key);
  if (now === entry) {
    drafts.delete(key);
    return true;
  }
  if (now) drafts.set(key, { ...now, initial: { ...now.initial, ...changes } });
  return false;
}

/** The new restaurants being added, by the key of their form. */
export const adding = new Set();

/**
 * A new restaurant was added from the form kept under `key`, which sent `sent`. What was typed since is
 * a change to that restaurant, so it moves there, and the next new one starts empty. True when there was any.
 */
export function addedDraft(key, entry, sent, created) {
  const now = drafts.get(key);
  drafts.delete(key);
  if (!now || now === entry) return false;
  const form = { ...now.initial, ...now.typed };
  const typed = changedFields(sent, form, form);
  if (!Object.keys(typed).length) return false;
  drafts.set(created.id, { initial: created, typed });
  return true;
}

/**
 * The form as it was left, over the restaurant as it is `now`: only what was typed goes on top,
 * so what changed since in the other `fields` stays. `words` says so. Null when nothing was kept.
 */
export function recallDraft(key, now, fields) {
  const kept = drafts.get(key);
  if (!kept) return null;
  const draft = { ...now, ...kept.typed };
  const over = changedFields(now, draft, kept.typed);
  if (!Object.keys(over).length) {                       // the same has been saved since
    drafts.delete(key);
    return null;
  }
  const since = Object.keys(changedFields(kept.initial, now, Object.fromEntries(fields.map((f) => [f, null]))));
  const words = ["What you typed before and didn’t save is filled in."];
  if (since.some((field) => field in over)) {
    words.push("Some of what you typed was changed since, so check before you save.");
  } else if (since.length) words.push("The restaurant has changed since.");
  return { draft, words: words.join(" ") };
}
