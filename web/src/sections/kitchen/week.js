/**
 * Calendar dates for the week view and the List, shared so the two always
 * mean the same seven days: this week is today and the six days after it.
 */

/** A local date as YYYY-MM-DD. */
export function iso(date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString().slice(0, 10);
}

/**
 * Monday of the week containing `date`: where "Earlier this week" begins.
 *
 * Anchored to midday, not midnight. Everything downstream steps day by day with
 * `setDate`, which is DST-aware, but midnight sits inside the window where a
 * transition happens and midday never does — so the anchor cannot land on an
 * hour that does not exist.
 */
export function weekStart(date) {
  const d = new Date(date);
  const day = (d.getDay() + 6) % 7;         // 0 = Monday
  d.setDate(d.getDate() - day);
  d.setHours(12, 0, 0, 0);
  return d;
}

/** `n` days after `date`, as a calendar date rather than 86,400,000ms later. */
export function addDays(date, n) {
  const d = new Date(date);
  d.setDate(d.getDate() + n);
  return d;
}

/** A YYYY-MM-DD date at midday, for the reason `weekStart` gives. */
export const midday = (date) => new Date(`${date}T12:00:00`);

/**
 * Seven days as { start, end }, `offset` weeks from the seven that start today.
 *
 * They ran Monday to Sunday until Dec 28 2026, so on a Sunday, when the week
 * is planned, six of the seven were over and none was a weeknight.
 */
export function weekWindow(offset = 0, now = new Date()) {
  const first = addDays(midday(iso(now)), offset * 7);
  return { start: iso(first), end: iso(addDays(first, 6)) };
}
