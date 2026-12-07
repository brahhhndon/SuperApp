import { describe, expect, it } from 'vitest';
import {
  PROBLEM_LABELS, STALE_AFTER_MONTHS, describeProblem, monthLabel, monthsSince, staleness,
} from './lib.js';

/**
 * `monthLabel` is here because of a bug the shared `Today.jsx` already had once:
 * constructing a Date from a partial ISO string parses it as UTC midnight,
 * which in New York is the previous day — and for "2026-01" that is the
 * previous *year*. A role beginning in January 2026 would render as December
 * 2025, on every card, every time, and read as a data-entry mistake.
 */
describe('monthLabel', () => {
  it('names the month without going through Date', () => {
    expect(monthLabel('2026-01')).toBe('January 2026');
    expect(monthLabel('2012-12')).toBe('December 2012');
  });

  it('does not shift January back into the previous year', () => {
    // `new Date('2026-01')` is 2025-12-31T19:00 in New York. This is the
    // regression that guard exists for.
    expect(monthLabel('2026-01')).toContain('2026');
    expect(monthLabel('2026-01')).not.toContain('2025');
  });

  it('leaves anything it does not recognize alone', () => {
    expect(monthLabel('')).toBe('');
    expect(monthLabel(null)).toBe('');
    expect(monthLabel('present')).toBe('present');
    expect(monthLabel('2026')).toBe('2026');
  });

  it('does not invent a month for an impossible one', () => {
    // The schema refuses to store this, so it should never arrive — but a
    // label reading "undefined 2026" would be a worse way to find that out.
    expect(monthLabel('2026-13')).toBe('2026-13');
    expect(monthLabel('2026-00')).toBe('2026-00');
  });
});

describe('monthsSince', () => {
  const at = (iso) => new Date(`${iso}T12:00:00`);

  it('counts whole calendar months, not elapsed days', () => {
    // Six months of 28-31 days each is not 180 days, and "six months old"
    // should not depend on which six months.
    expect(monthsSince('2026-03-08', at('2026-09-08'))).toBe(6);
    expect(monthsSince('2025-09-08', at('2026-09-08'))).toBe(12);
  });

  it('does not round a partial month up', () => {
    expect(monthsSince('2026-03-09', at('2026-09-08'))).toBe(5);
  });

  it('is zero on the day it was recorded', () => {
    expect(monthsSince('2026-09-08', at('2026-09-08'))).toBe(0);
  });

  it('returns null for anything undated', () => {
    expect(monthsSince('')).toBeNull();
    expect(monthsSince(null)).toBeNull();
    expect(monthsSince('2026-09')).toBeNull();
  });
});

/**
 * The policy, not the presentation: this decides when a figure stops being
 * shown as current. The claims it governs are percentages of a pipeline and a
 * partner ranking — quantities that move quarterly — so the point is that a
 * résumé generated next spring cannot silently assert a number nobody has
 * checked since this autumn.
 */
describe('staleness', () => {
  const at = (iso) => new Date(`${iso}T12:00:00`);

  it('is not stale before the threshold', () => {
    expect(staleness('2026-09-08', at('2026-09-08')).stale).toBe(false);
    expect(staleness('2026-05-08', at('2026-09-08')).stale).toBe(false);
  });

  it('is stale at the threshold, not a month after it', () => {
    const exactly = staleness('2026-03-08', at('2026-09-08'));
    expect(exactly.months).toBe(STALE_AFTER_MONTHS);
    expect(exactly.stale).toBe(true);
  });

  it('stays stale as it ages further', () => {
    expect(staleness('2024-01-01', at('2026-09-08')).stale).toBe(true);
  });

  it('an undated claim is never stale', () => {
    // Most achievements carry no date because they are not time-sensitive.
    // Treating those as stale would flag two thirds of the record.
    expect(staleness('').stale).toBe(false);
    expect(staleness('').months).toBeNull();
  });
});


/**
 * The verifier's codes are a stable contract; these words are not. Keeping
 * them apart is what lets the wording improve without a server change — and
 * what this checks is that the split has not quietly become a lie by way of a
 * code with no label.
 */
describe('describeProblem', () => {
  it('shows both versions when a bullet was reworded', () => {
    // The one where the server's own message — "bullet 2 does not match
    // achievement 11" — is the least useful form of the truth.
    const text = describeProblem({
      code: 'altered_text',
      message: 'bullet 1 does not match achievement 2',
      rendered: '25% of pipeline',
      stored: 'more than 25% of pipeline',
    });
    expect(text).toContain('25% of pipeline');
    expect(text).toContain('more than 25% of pipeline');
  });

  it('names the never-emit phrase and why it is on the list', () => {
    const text = describeProblem({
      code: 'excluded_phrase',
      phrase: 'Property Management LLC',
      reason: 'never on a résumé',
    });
    expect(text).toContain('Property Management LLC');
    expect(text).toContain('never on a résumé');
  });

  it('says where an unsourced figure appeared', () => {
    const text = describeProblem({
      code: 'unsourced_number', number: '47%', field: 'body',
    });
    expect(text).toContain('47%');
    expect(text).toContain('body');
  });

  it('names the company an unverified claim came from when it can', () => {
    const byId = { 7: { role: { company: 'Metro Systems' }, a: {} } };
    const text = describeProblem(
      { code: 'unverified_leads', achievement_id: 7, confidence: 'remembered' }, byId);
    expect(text).toContain('Metro Systems');
    expect(text).toContain('remembered');
  });

  it('falls back to the server message for a code it does not know', () => {
    // The property that matters: a new check on the server surfaces as prose
    // rather than as a blank line, without the frontend needing to ship first.
    const text = describeProblem({ code: 'something_new', message: 'A new kind of problem.' });
    expect(text).toBe('A new kind of problem.');
  });

  it('has a label for every code the verifier can emit', () => {
    // Mirrors apps/career/verify.py. A code with no label renders as the raw
    // identifier, which is legible but looks like a bug.
    const emitted = [
      'altered_text', 'unknown_achievement', 'unsourced_bullet',
      'archived_achievement', 'excluded_phrase', 'internal_without_opt_in',
      'unverified_leads', 'unverified_in_letter', 'unsourced_number',
    ];
    expect(emitted.filter((c) => !PROBLEM_LABELS[c])).toEqual([]);
  });
});
