import { MONTHS } from './time.js';

/**
 * How an old balance is dated, in Money and on Today. The server alone decides
 * which are old (apps/money/freshness.py); these only write its answer.
 */

/** "Dec 12": the local day it was read, with its year once that is another one. */
export function asOfDay(ts, now = new Date()) {
  const d = new Date(ts);
  if (!ts || Number.isNaN(d.getTime())) return '';
  return `${MONTHS[d.getMonth()]} ${d.getDate()}${d.getFullYear() === now.getFullYear() ? '' : `, ${d.getFullYear()}`}`;
}

/** The names of what is old, each with its day: "Fabrikam (Dec 12) and Contoso (Dec 14)". */
export function asOfList(items) {
  const said = items.map((x) => `${x.name} (${asOfDay(x.since)})`);
  return said.length < 2 ? said.join('') : `${said.slice(0, -1).join(', ')} and ${said.at(-1)}`;
}

/** What Safe to spend says when a checking balance under it is old, `[{ name, since }]`; '' when none is. */
export function fromOldBalance(items) {
  return items?.length ? `Starts from an old balance: ${asOfList(items)}` : '';
}
