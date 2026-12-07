/**
 * Small pure helpers for the career section.
 *
 * Pure and separate so they can be tested without a DOM — the staleness rule in
 * particular is a piece of policy, not presentation: it decides when a figure
 * stops being presented as current.
 */

const MONTHS = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];

/**
 * "2026-01" -> "January 2026". Anything else comes back untouched.
 *
 * Deliberately not `new Date(value)`: parsing "2026-01" as a date makes it
 * midnight UTC, which in New York is the previous December — so a role that
 * started in January would render as starting the year before.
 */
export function monthLabel(value) {
  const match = /^(\d{4})-(\d{2})$/.exec(value || '');
  if (!match) return value || '';
  const index = Number(match[2]) - 1;
  if (index < 0 || index > 11) return value;
  return `${MONTHS[index]} ${match[1]}`;
}

/** Whole months between two YYYY-MM-DD dates, by calendar rather than by
 *  elapsed days — "six months old" should not depend on which months. */
export function monthsSince(asOf, now = new Date()) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(asOf || '');
  if (!match) return null;
  const [, y, m, d] = match;
  let months = (now.getFullYear() - Number(y)) * 12 + (now.getMonth() + 1 - Number(m));
  if (now.getDate() < Number(d)) months -= 1;
  return months;
}

/**
 * How stale a dated figure is.
 *
 * Six months is the threshold because these are percentages of a pipeline and
 * a partner ranking — quantities that move quarterly. The point is not to hide
 * them but to stop a résumé generated next spring from asserting a number
 * nobody has checked since this autumn.
 */
export const STALE_AFTER_MONTHS = 6;

export function staleness(asOf, now = new Date()) {
  const months = monthsSince(asOf, now);
  if (months === null) return { stale: false, months: null };
  return { stale: months >= STALE_AFTER_MONTHS, months };
}


/**
 * Verifier problem codes, in the words a person would use.
 *
 * The codes are stable and meant to be branched on; these are not. Keeping the
 * two apart is what lets the wording here improve without a server change.
 */
export const PROBLEM_LABELS = {
  altered_text: 'reworded',
  unknown_achievement: 'invented',
  unsourced_bullet: 'uncited',
  archived_achievement: 'archived',
  excluded_phrase: 'never-emit',
  internal_without_opt_in: 'internal',
  unverified_leads: 'leads unverified',
  unverified_in_letter: 'unverified',
  unsourced_number: 'unsourced figure',
};

/**
 * One problem, said plainly.
 *
 * `altered_text` gets special handling because it is the one where the server's
 * own message — "bullet 2 does not match achievement 11" — is the least useful
 * form of the truth. What a reader needs is the two versions side by side, and
 * the payload already carries both.
 */
export function describeProblem(problem, byId = {}) {
  if (problem.code === 'altered_text') {
    return `“${problem.rendered}” was written, but your record says “${problem.stored}”.`;
  }
  if (problem.code === 'excluded_phrase') {
    return `“${problem.phrase}” is on the never-emit list${problem.reason ? ` (${problem.reason})` : ''}.`;
  }
  if (problem.code === 'unsourced_number') {
    // Two different rules behind one code. The body is prose a model wrote, so
    // it is held to what the document cites; the summary is written by a person
    // and may draw on the whole record. Saying "none of the claims it cites"
    // for a summary was simply wrong, and wrong in the direction that makes a
    // correct document look broken.
    return problem.field === 'summary'
      ? `${problem.number} appears in the opening, but nowhere in your record.`
      : `${problem.number} appears in the ${problem.field}, but in none of the claims it cites.`;
  }
  if (problem.code === 'unverified_leads' || problem.code === 'unverified_in_letter') {
    const found = byId[problem.achievement_id];
    const where = problem.code === 'unverified_leads'
      ? 'is in the opening bullets'
      : 'is in a cover letter';
    return `A ${problem.confidence} claim${found ? ` from ${found.role.company}` : ''} ${where}.`;
  }
  return problem.message;
}


/**
 * Today, local, as YYYY-MM-DD.
 *
 * Not `toISOString().slice(0, 10)`, which is UTC — at 8pm in New York that
 * returns tomorrow, and this repo has shipped that exact bug twice (`Today.jsx`
 * and the career editor). city has its own copy for the same reason; they are
 * four lines and the sections are deliberately independent of each other.
 */
export function todayIso(now = new Date()) {
  const pad = (n) => String(n).padStart(2, '0');
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}
