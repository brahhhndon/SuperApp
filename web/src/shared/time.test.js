import { describe, expect, it } from 'vitest';
import { clockAt, dayDate, shortMoment, timeColumn, twelve, twelveHour } from './time.js';
import EXAMPLES from '../../../tests/clock_examples.json';

// The same examples core/clock.py is held to (tests/test_clock.py), so the
// server and the browser cannot drift apart: "8:00pm", always the minutes.

describe('the app\'s one way of writing a time', () => {
  it.each(EXAMPLES.twelve)('(%i, %i) is %s', (hour, minute, expected) => {
    expect(twelve(hour, minute)).toBe(expected);
  });

  it.each(EXAMPLES.text)('%j reads %j, and reading it again changes nothing', (text, expected) => {
    expect(twelveHour(text)).toBe(expected);
    expect(twelveHour(expected)).toBe(expected);
  });

  it('writes a Date\'s own clock', () => {
    expect(clockAt(new Date(2026, 9, 22, 13, 26))).toBe('1:26pm');
    expect(clockAt('not a date')).toBe('');
  });
});

describe('dayDate, a calendar day', () => {
  it.each(EXAMPLES.day)('%j (today %s) is %j', (when, today, expected) => {
    expect(dayDate(when, today)).toBe(expected);
  });

  it('takes a Date for today', () => {
    expect(dayDate('2026-10-24', new Date(2026, 9, 22))).toBe('Sat Oct 24');
    expect(dayDate(undefined)).toBe('');
  });
});

describe('twelveHour, a time before a colon', () => {
  // Schedules: "built in: nightly at 04:30: saved events into Notion" stayed
  // 24-hour, as the colon after it was taken for seconds (Oct 29).
  it('reads a time followed by a colon and a space, and still skips seconds', () => {
    expect(twelveHour('nightly at 04:30: saved events')).toBe('nightly at 4:30am: saved events');
    expect(twelveHour('at 03:30:15 exactly')).toBe('at 03:30:15 exactly');
  });
});

describe('timeColumn, the Time column', () => {
  it('shows a bare time from the server\'s reading of it (Oct 26: "9:00")', () => {
    expect(timeColumn('9:00', 540)).toBe('9:00am');
    expect(timeColumn('~4:15', 255)).toBe('~4:15am');
    expect(timeColumn('22:30', 1350)).toBe('10:30pm');
  });

  it('reads a bare time as a clock when there is no reading', () => {
    expect(timeColumn('9:00', null)).toBe('9:00am');
    expect(timeColumn('7:45', undefined)).toBe('7:45am');
  });

  it('keeps words and ranges as written, 12-hour', () => {
    expect(timeColumn('11:00–14:30', 660)).toBe('11:00am–2:30pm');
    expect(timeColumn('Dinner', 1170)).toBe('Dinner');
    expect(timeColumn('', 1170)).toBe('7:30pm');
    expect(timeColumn('', null)).toBe('');
  });
});

describe('shortMoment', () => {
  it('writes a moment the app’s way, not the browser’s', () => {
    expect(shortMoment(new Date(2026, 9, 22, 13, 26, 17).toISOString())).toBe('Oct 22, 1:26pm');
    expect(shortMoment('not a date')).toBe('not a date');
  });
});
