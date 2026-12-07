/**
 * Grouping a day into the parts of a day.
 *
 * The behavior worth pinning is what happens to events the bands do not
 * describe: they have to appear, and they must not be filed under a time the
 * data does not support.
 */

import { describe, expect, it } from 'vitest';
import { groupByTime, TIME_BANDS } from './lib.js';

const ev = (title, time_of_day) => ({ title, time_of_day, source: 'Luma' });

describe('groupByTime', () => {
  it('returns the bands in the order a day happens', () => {
    const groups = groupByTime([
      ev('c', 'Evening'), ev('a', 'Morning'), ev('b', 'Afternoon'),
    ]);
    expect(groups.map((g) => g.key)).toEqual(['Morning', 'Afternoon', 'Evening']);
  });

  it('drops bands with nothing in them', () => {
    // A heading with nothing under it is a gap the reader has to interpret.
    const groups = groupByTime([ev('a', 'Evening')]);
    expect(groups.map((g) => g.key)).toEqual(['Evening']);
  });

  it('keeps every event exactly once', () => {
    const events = [
      ev('a', 'Morning'), ev('b', 'Evening'), ev('c', ''),
      ev('d', 'All Day'), ev('e', 'Nonsense'),
    ];
    const flat = groupByTime(events).flatMap((g) => g.events);
    expect(flat).toHaveLength(events.length);
    expect(new Set(flat.map((e) => e.title)).size).toBe(events.length);
  });

  it('files an unreadable time at the end, not in the morning', () => {
    // The beginning would claim a morning the data does not support.
    const groups = groupByTime([ev('a', ''), ev('b', 'Morning')]);
    expect(groups.map((g) => g.key)).toEqual(['Morning', 'unscheduled']);
    expect(groups[1].events.map((e) => e.title)).toEqual(['a']);
  });

  it('preserves the order it was given inside a band', () => {
    // Which is what lets the sort keep meaning something: it orders within.
    const groups = groupByTime([
      ev('first', 'Evening'), ev('second', 'Evening'), ev('third', 'Evening'),
    ]);
    expect(groups[0].events.map((e) => e.title)).toEqual(['first', 'second', 'third']);
  });

  it('returns nothing for nothing', () => {
    expect(groupByTime([])).toEqual([]);
  });

  it('exposes the bands it knows about', () => {
    expect(TIME_BANDS).toContain('Morning');
    expect(TIME_BANDS).toContain('Evening');
  });
});
