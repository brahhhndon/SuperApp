import { fetchWeekStrip } from '../../shared/api.js';
import { iso, midday, weekStart } from './week.js';

/** The calendar weeks that cover `from` to `to`, as one: the server answers Monday to Sunday. */
export async function readStrips(from, to) {
  const weeks = [...new Set([from, to].map((day) => iso(weekStart(midday(day)))))];
  const strips = await Promise.all(weeks.map((day) => fetchWeekStrip(day)));
  if (!strips.every(Boolean)) return null;
  return {
    days: strips.flatMap((s) => (Array.isArray(s.days) ? s.days : [])),
    errors: Object.assign({}, ...strips.map((s) => s.errors)),
  };
}
