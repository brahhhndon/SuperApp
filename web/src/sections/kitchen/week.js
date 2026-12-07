/**
 * Calendar dates for the week view and the List, shared so the two always
 * mean the same seven days.
 */

/** A local date as YYYY-MM-DD. */
export function iso(date) {
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000)
    .toISOString().slice(0, 10);
}

/**
 * Monday of the week containing `date`. A cooking week starts when the shop does.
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

/** Monday to Sunday, `offset` weeks from this one, as { start, end } dates. */
export function weekWindow(offset = 0, now = new Date()) {
  const first = addDays(weekStart(now), offset * 7);
  return { start: iso(first), end: iso(addDays(first, 6)) };
}
