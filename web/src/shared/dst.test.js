/**
 * A day is not 86,400,000 milliseconds.
 *
 * Twice a year in New York it is 23 hours or 25. Every "next day" button in
 * this app was written as `now + 24h of elapsed time`, and that is wrong in
 * both directions:
 *
 *   * On the evening before a spring-forward, adding 24 hours lands *two*
 *     calendar days later — so 14 March was unreachable, and stepping forward
 *     from the 13th showed the 15th.
 *   * In the early hours of a fall-back, it lands on the *same* day — so
 *     "tomorrow" showed today and the button looked dead.
 *
 * `setDate` moves the calendar date and lets the clock follow, which is what
 * "tomorrow" means to a person. Anchoring at midday keeps every calculation
 * clear of the 00:00–03:00 window where transitions actually happen.
 *
 * These run in America/New_York, pinned below rather than inherited: the
 * fixtures are New York wall-clock times, so in a zone without DST (CI runs in
 * UTC) 23:30 on the 13th *is* the 14th and the assertions were wrong, not
 * uneventful — `web · vitest` was red on every push for a week while every
 * Mac passed. Node reads TZ when a Date is first formatted, so setting it at
 * the top of the file, before the fixtures below are built, is enough.
 */
process.env.TZ = 'America/New_York';

import { describe, expect, it } from 'vitest';
import { dayFromToday, daysBetween } from './Today.jsx';

const iso = (d) =>
  new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);

// 2027-03-14 is the spring-forward; 2026-11-01 is the fall-back.
const SPRING_EVE_LATE = new Date('2027-03-13T23:30:00-05:00');
const SPRING_DAY_EARLY = new Date('2027-03-14T00:30:00-05:00');
const FALL_BACK_EARLY = new Date('2026-11-01T00:30:00-04:00');
const ORDINARY = new Date('2026-09-15T09:00:00-04:00');

describe('stepping a day forward', () => {
  it('is uneventful on an ordinary day', () => {
    expect(iso(dayFromToday(0, ORDINARY))).toBe('2026-09-15');
    expect(iso(dayFromToday(1, ORDINARY))).toBe('2026-09-16');
    expect(iso(dayFromToday(-1, ORDINARY))).toBe('2026-09-14');
  });

  it('does not skip the day the clocks go forward', () => {
    // The failing case: +24h from 23:30 on the 13th lands on the 15th.
    expect(iso(dayFromToday(0, SPRING_EVE_LATE))).toBe('2027-03-13');
    expect(iso(dayFromToday(1, SPRING_EVE_LATE))).toBe('2027-03-14');
    expect(iso(dayFromToday(2, SPRING_EVE_LATE))).toBe('2027-03-15');
  });

  it('still moves on the morning the clocks go back', () => {
    // The other failing case: +24h from 00:30 on a 25-hour day stays put.
    expect(iso(dayFromToday(0, FALL_BACK_EARLY))).toBe('2026-11-01');
    expect(iso(dayFromToday(1, FALL_BACK_EARLY))).toBe('2026-11-02');
  });

  it('steps backwards across a transition too', () => {
    expect(iso(dayFromToday(-1, SPRING_DAY_EARLY))).toBe('2027-03-13');
  });

  it('crosses a transition in a long jump without drifting', () => {
    // Thirty days from mid-February passes the spring-forward.
    const from = new Date('2027-02-20T09:00:00-05:00');
    expect(iso(dayFromToday(30, from))).toBe('2027-03-22');
  });

  it('crosses a year end', () => {
    const from = new Date('2026-12-30T09:00:00-05:00');
    expect(iso(dayFromToday(3, from))).toBe('2027-01-02');
  });
});

describe('counting days between two dates', () => {
  it('counts calendar days, not elapsed hours', () => {
    // The date picker turns a chosen date into an offset. A 23-hour day between
    // them must still count as one.
    expect(daysBetween(new Date('2027-03-13T09:00:00-05:00'),
                       new Date('2027-03-14T09:00:00-04:00'))).toBe(1);
    expect(daysBetween(new Date('2026-10-31T09:00:00-04:00'),
                       new Date('2026-11-01T09:00:00-05:00'))).toBe(1);
  });

  it('is zero for the same day whatever the time', () => {
    expect(daysBetween(new Date('2026-09-15T00:05:00-04:00'),
                       new Date('2026-09-15T23:55:00-04:00'))).toBe(0);
  });

  it('is negative going backwards', () => {
    expect(daysBetween(new Date('2026-09-15T09:00:00-04:00'),
                       new Date('2026-09-13T09:00:00-04:00'))).toBe(-2);
  });

  it('spans a transition over a long range', () => {
    expect(daysBetween(new Date('2027-03-01T09:00:00-05:00'),
                       new Date('2027-03-31T09:00:00-04:00'))).toBe(30);
  });
});
