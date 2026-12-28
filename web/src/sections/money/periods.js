import { isRun, monthName, periodEnds, shiftMonth } from './lib.js';

/**
 * What Spending can be asked for (the owner, 2026-11-11: "sort these tiles by
 * any month in the last 12 months, as well as see views for the year,
 * quarter, etc."): one of the last twelve months, a quarter, the year so far,
 * the last twelve months, a whole year. A period is a month ("2026-10") or a
 * run ("2026-07..2026-09"); `periodChoices` names the ones worth offering and
 * `stepPeriod` moves one by its own length.
 */

const run = (from, to) => (from === to ? from : `${from}..${to}`);

/** Grouped for a picker: [{ group, items: [{ value, label }] }]. `thisMonth` is "2026-11". */
export function periodChoices(thisMonth) {
  const year = Number(thisMonth.slice(0, 4));
  const month = Number(thisMonth.slice(5, 7));
  const months = Array.from({ length: 12 }, (_, i) => shiftMonth(thisMonth, -i)).map((value) => ({ value, label: monthName(value) }));
  // This quarter and the three before it, each whole (a quarter still running ends in its own last month).
  const firstOfQuarter = `${year}-${String(Math.floor((month - 1) / 3) * 3 + 1).padStart(2, '0')}`;
  const quarters = Array.from({ length: 4 }, (_, i) => shiftMonth(firstOfQuarter, -3 * i))
    .map((from) => { const value = run(from, shiftMonth(from, 2)); return { value, label: monthName(value) }; });
  // One entry per value: in December "so far" and "the last twelve months" are the same twelve months,
  // so it is offered once (the first), and last year is always offered (it was dropped in December).
  const years = [
    month > 1 && { value: `${year}-01..${thisMonth}`, label: `${year} so far` },
    { value: `${shiftMonth(thisMonth, -11)}..${thisMonth}`, label: 'The last twelve months' },
    { value: `${year - 1}-01..${year - 1}-12`, label: `${year - 1}` },
  ].filter(Boolean).filter((item, i, all) => all.findIndex((other) => other.value === item.value) === i);
  return [
    { group: 'Months', items: months },
    { group: 'Quarters', items: quarters },
    { group: 'Years', items: years },
  ];
}

/** Whether a period is a whole calendar quarter or year, which can step to the one before and after. */
export function isWhole(period) {
  const [from, to] = periodEnds(period);
  if (from === to) return true;
  const [, m] = from.split('-').map(Number);
  const [, m2] = to.split('-').map(Number);
  const length = (Number(to.slice(0, 4)) - Number(from.slice(0, 4))) * 12 + m2 - m + 1;
  return (length === 3 && (m - 1) % 3 === 0) || (length === 12 && m === 1);
}

/** The calendar year a period is, whole or so far (2026), or null. */
export function yearOf(period, thisMonth) {
  const [from, to] = periodEnds(period);
  const year = from.slice(0, 4);
  const whole = from.endsWith('-01') && isRun(period) && [`${year}-12`, thisMonth].includes(to) && to.startsWith(year);
  return whole ? Number(year) : null;
}

/** From January 1 to April 15 the year being filed, the one before; null after (taxes.py's FILING_ENDS). */
export const filingYear = (today) => (today.slice(5, 10) <= '04-15' ? Number(today.slice(0, 4)) - 1 : null);

/** The period `by` steps on (one month for a month, three for a quarter, twelve for a year); same one when it is not whole. */
export function stepPeriod(period, by) {
  if (!isRun(period)) return shiftMonth(period, by);
  if (!isWhole(period)) return period;
  const [from, to] = periodEnds(period);
  const length = (Number(to.slice(0, 4)) - Number(from.slice(0, 4))) * 12 + Number(to.slice(5, 7)) - Number(from.slice(5, 7)) + 1;
  return run(shiftMonth(from, by * length), shiftMonth(to, by * length));
}

/** Whether the period holds `thisMonth` or later: nothing after it to step to. */
export const reachesNow = (period, thisMonth) => periodEnds(period)[1] >= thisMonth;
