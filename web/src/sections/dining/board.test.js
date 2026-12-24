/**
 * The airport board's pure parts, on a frozen clock: the countdown's three
 * tiers (in New York and on a phone elsewhere), the screen-reader thresholds,
 * the Drops groups, the Nights weeks, and when Drop mode opens by itself.
 */
import { describe, expect, it, vi } from 'vitest';
import {
  announcement, countdown, dropOf, dueForDropMode, goneAt, groupDrops, nightsByWeek, sameMinute,
  STATUS_LOOK, STATUS_ORDER, targetLine,
} from './board.js';

// Fri Nov 20 2026, 10:00am in New York (EST, UTC−5).
const DROP = Date.parse('2026-11-20T15:00:00.000Z');
const H = 3600 * 1000;

describe('the countdown', () => {
  it('more than a day: weekday, clock in ET, days and hours', () => {
    const c = countdown(DROP, DROP - (38 * H + 5 * 60000), 'America/New_York');
    expect(c.tier).toBe('days');
    expect(c.main).toBe('Fri 10:00am ET · 1d 14h');
  });

  it('within a day: clock and hours and minutes', () => {
    const c = countdown(DROP, DROP - (2 * H + 14 * 60000 + 30000), 'America/New_York');
    expect(c).toMatchObject({ tier: 'hours', main: '10:00am · 2h 14m' });
  });

  it('the last hour ticks minutes and seconds, the clock beneath', () => {
    const c = countdown(DROP, DROP - (14 * 60000 + 32000), 'America/New_York');
    expect(c).toMatchObject({ tier: 'hour', main: '14:32', sub: '10:00am ET' });
    expect(countdown(DROP, DROP - 1000, 'America/New_York').main).toBe('00:01');
  });

  it('from the drop on it says it is open', () => {
    expect(countdown(DROP, DROP + 4000, 'America/New_York')).toMatchObject({ tier: 'past', main: 'Open now' });
  });

  it('outside New York it adds the clock where the phone is', () => {
    expect(countdown(DROP, DROP - 30 * 60000, 'America/Mexico_City').sub).toBe('10:00am ET · 9:00am CST');
    expect(countdown(DROP, DROP - 3 * H, 'America/Los_Angeles').main).toBe('10:00am ET · 7:00am PST · 3h 00m');
    expect(countdown(DROP, DROP - 50 * H, 'Europe/Paris').main).toMatch(/^Fri 10:00am ET · 4:00pm GMT\+1 · 2d 2h$/);
  });

  it('says the right clock on either side of a DST change', () => {
    // Sun Mar 8 2026, 10:00am EDT is 14:00 UTC; the day before, 10:00am EST is 15:00 UTC.
    expect(countdown(Date.parse('2026-03-08T14:00:00Z'), Date.parse('2026-03-08T13:30:00Z'), 'America/New_York').sub)
      .toBe('10:00am ET');
    expect(countdown(Date.parse('2026-03-07T15:00:00Z'), Date.parse('2026-03-07T14:30:00Z'), 'America/New_York').sub)
      .toBe('10:00am ET');
  });
});

describe('what a screen reader hears', () => {
  it('only at T−15, T−2 and T−0', () => {
    expect(announcement(901, 900, 'Torrisi')).toBe('Torrisi opens in 15 minutes.');
    expect(announcement(899, 898, 'Torrisi')).toBe(null);
    expect(announcement(121, 120, 'Torrisi')).toBe('Torrisi opens in 2 minutes.');
    expect(announcement(1, 0, 'Torrisi')).toBe('Torrisi is open now.');
    expect(announcement(0, -1, 'Torrisi')).toBe(null);
    expect(announcement(null, 5, 'Torrisi')).toBe(null);
  });
});

const t = (over = {}) => ({
  key: 'k1', restaurant_id: 1, restaurant_name: 'Torrisi', status: 'upcoming', answered: false,
  drop_at_utc: new Date(DROP).toISOString(), drop_at: '2026-11-20T10:00:00', party: 2, window_label: '6:00–8:00pm',
  night: '2026-12-20', nights: [{ date: '2026-12-20', label: 'Sun Dec 20' }],
  link: { url: 'https://resy.com/cities/ny/venues/torrisi?date=2026-12-20&seats=2', filled: true }, ...over,
});

describe('the Drops list', () => {
  it('groups by Now, Today, Tomorrow and day, answered ones last', () => {
    const now = DROP - 3 * H;    // 7:00am Fri
    const groups = groupDrops([
      t({ key: 'a', drop_at_utc: new Date(DROP + 48 * H).toISOString() }),
      t({ key: 'b' }),
      t({ key: 'c', drop_at_utc: new Date(DROP + 24 * H).toISOString() }),
      t({ key: 'd', status: 'be_ready', drop_at_utc: new Date(now + 5 * 60000).toISOString() }),
      t({ key: 'e', status: 'missed', drop_at_utc: new Date(now - H).toISOString() }),
      t({ key: 'f', status: 'booked', drop_at_utc: new Date(DROP + 72 * H).toISOString() }),
    ], now);
    expect(groups.map((g) => [g.label, g.targets.map((x) => x.key)])).toEqual([
      ['Now', ['d']], ['Today', ['b']], ['Tomorrow', ['c']], ['Sun Nov 22', ['a']], ['After the drop', ['e', 'f']],
    ]);
  });

  it('writes the row line as the spec does', () => {
    expect(targetLine(t())).toBe('Sun 12/20 · 2 · 6:00–8:00pm');
    expect(targetLine(t({ nights: [{ date: '2026-12-20', label: 'Sun Dec 20' }, { date: '2026-12-21', label: 'Mon Dec 21' }] })))
      .toBe('Sun 12/20 +1 · 2 · 6:00–8:00pm');
  });

  it('has a word, a tone and a look for every status, never color alone', () => {
    expect(STATUS_ORDER).toEqual(['planned', 'upcoming', 'be_ready', 'live', 'booked', 'missed', 'notify_on', 'check_rule']);
    const looks = Object.values(STATUS_LOOK).map((l) => `${l.tone}/${l.look}`);
    expect(new Set(looks).size).toBe(looks.length);
    Object.values(STATUS_LOOK).forEach((l) => expect(l.label).toMatch(/\w/));
  });
});

describe('the Nights agenda', () => {
  const nights = [
    { date: '2026-11-21', label: 'Sat Nov 21', week_of: '2026-11-15', winnable: 2, targets: [] },
    { date: '2026-11-24', label: 'Tue Nov 24', week_of: '2026-11-22', winnable: 0, targets: [] },
  ];
  it('by week, with Winnable only', () => {
    expect(nightsByWeek(nights).map((w) => w.label)).toEqual(['Week of Sun Nov 15', 'Week of Sun Nov 22']);
    expect(nightsByWeek(nights, true).map((w) => w.nights.map((n) => n.date))).toEqual([['2026-11-21']]);
  });
});

describe('Drop mode', () => {
  it('opens by itself from T−2, not before, and not once answered or put away', () => {
    const list = [t()];
    expect(dueForDropMode(list, DROP - 121000)).toBe(null);
    expect(dueForDropMode(list, DROP - 120000).key).toBe('k1');
    expect(dueForDropMode(list, DROP + 9 * 60000).key).toBe('k1');
    expect(dueForDropMode(list, DROP + 11 * 60000)).toBe(null);
    expect(dueForDropMode([t({ answered: true })], DROP)).toBe(null);
    expect(dueForDropMode(list, DROP, new Set(['k1']))).toBe(null);
    expect(dueForDropMode([t({ link: null })], DROP)).toBe(null);
  });

  it('follows the push link to the restaurant, or a key', () => {
    const list = [t(), t({ key: 'k2', restaurant_id: 2, restaurant_name: 'Carbone' })];
    expect(dropOf('#board?drop=2', list).restaurant_name).toBe('Carbone');
    expect(dropOf('#board?drop=k1', list).key).toBe('k1');
    expect(dropOf('#board', list)).toBe(null);
    expect(dropOf('#board?drop=9', list)).toBe(null);
  });

  it('lists the backups in the same minute', () => {
    const list = [t(), t({ key: 'k2', restaurant_name: 'Carbone' }),
      t({ key: 'k3', drop_at_utc: new Date(DROP + 60000).toISOString() })];
    expect(sameMinute(list[0], list).map((x) => x.key)).toEqual(['k2']);
  });

  it('notes when a table was seen gone, in New York', () => {
    expect(goneAt(DROP + 41000)).toBe('10:00:41');
  });
});

it('a tick of the clock makes no new formatter (2026-12-24)', () => {
  countdown(DROP, DROP - 30 * 60000, 'America/New_York');
  goneAt(DROP);
  const made = vi.spyOn(Intl, 'DateTimeFormat');
  countdown(DROP, DROP - 29 * 60000, 'America/New_York');
  goneAt(DROP + 1000);
  expect(made).not.toHaveBeenCalled();
  made.mockRestore();
});
