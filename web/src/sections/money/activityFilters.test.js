/**
 * Activity's filters: the address round-trips, the server is asked for the
 * right thing, and the words typed never reach the address.
 */
import { describe, expect, it } from 'vitest';
import {
  EMPTY, described, fromSearch, narrowed, range, request, spendingLink, suggestName, suggestedViews, toSearch,
} from './activityFilters.js';

const NOV_5 = new Date(2026, 10, 5);

describe('the address', () => {
  it('round-trips what is set, in a steady order, and drops what it does not know', () => {
    const f = fromSearch('?sort=largest&category=eating_out&when=month&bogus=1&least=50');
    expect(f).toMatchObject({ when: 'month', category: 'eating_out', least: '50', sort: 'largest' });
    expect(toSearch(f)).toBe('?when=month&category=eating_out&least=50&sort=largest');
    expect(toSearch(EMPTY)).toBe('');
  });

  it('refuses nonsense rather than sending it', () => {
    const f = fromSearch('?when=someday&show=everything&from=2026-13-45&least=-3&most=lots&sort=random');
    expect(f).toEqual(EMPTY);
  });

  it('a "when" wins over typed dates, and newest is the order not written down', () => {
    expect(fromSearch('?when=30d&from=2026-10-01')).toMatchObject({ when: '30d', from: '' });
    expect(fromSearch('?sort=newest').sort).toBe('');
  });

  it('never holds the words typed in the search box', () => {
    expect(toSearch({ ...EMPTY, q: 'christmas', category: 'gifts' })).toBe('?category=gifts');
  });
});

describe('what the server is asked', () => {
  it('turns a "when" into dates as of today', () => {
    expect(range('month', NOV_5)).toEqual({ start: '2026-11-01', end: '2026-11-05' });
    expect(range('last-month', NOV_5)).toEqual({ start: '2026-10-01', end: '2026-10-31' });
    expect(range('30d', NOV_5)).toEqual({ start: '2026-10-07', end: '2026-11-05' });
    expect(range('year', NOV_5)).toEqual({ start: '2026-01-01', end: '2026-11-05' });
    expect(range('last-month', new Date(2026, 0, 15))).toEqual({ start: '2025-12-01', end: '2025-12-31' });
  });

  it('sends only what is set, with the show row as a kind or a flag', () => {
    expect(request(EMPTY)).toEqual({ sort: 'newest' });
    expect(request({ ...EMPTY, show: 'spending', when: 'month', least: '20' }, '', NOV_5)).toEqual({
      kind: 'spend,refund', start: '2026-11-01', end: '2026-11-05', least: '20', sort: 'newest' });
    expect(request({ ...EMPTY, show: 'need-you' })).toEqual({ flag: 'need_you', sort: 'newest' });
    expect(request(EMPTY, '  blue bottle ')).toEqual({ q: 'blue bottle', sort: 'newest' });
  });

  it('counts as filtered by anything but the order', () => {
    expect(narrowed({ ...EMPTY, sort: 'largest' })).toBe(false);
    expect(narrowed(EMPTY, 'x')).toBe(true);
    expect(narrowed({ ...EMPTY, shop: 'ent-blue-bottle' })).toBe(true);
  });
});

describe('said back in words', () => {
  const names = { accounts: [{ id: 'amex', name: 'Amex', mask: '1004' }], categories: [{ id: 'eating_out', name: 'Eating out' }] };

  it('names each filter and says what clears it', () => {
    const chips = described({ ...EMPTY, when: 'last-month', account: 'amex', category: 'eating_out', least: '50', most: '200',
      shop: 'k', shopname: 'Blue Bottle' }, names);
    expect(chips.map((c) => c.label)).toEqual(['Last month', 'From Blue Bottle', 'Amex ••1004', 'Eating out', '$50 to $200']);
    expect(chips.find((c) => c.key === 'shop').clear).toEqual({ shop: '', shopname: '' });
    expect(described({ ...EMPTY, from: '2026-10-01' }, names)[0].label).toBe('Thu Oct 1 to today');
    expect(described({ ...EMPTY, category: 'none' }, names)[0].label).toBe('Not sorted yet');
  });

  it('offers a name for saving', () => {
    expect(suggestName({ ...EMPTY, category: 'eating_out', when: 'month' }, '', names)).toBe('This month, Eating out');
    expect(suggestName(EMPTY, 'uber', names)).toBe('“uber”');
  });

  it('a Spending row opens that category for that whole month', () => {
    expect(spendingLink('eating_out', '2026-02')).toBe('?from=2026-02-01&to=2026-02-28&show=spending&category=eating_out');
    expect(spendingLink(null, '2026-10')).toBe('?from=2026-10-01&to=2026-10-31&show=spending&category=none');
  });
});

describe('saved views keep their dates relative (roadmap X17)', () => {
  // What Activity saves: the filters on screen and the words, as plain JSON.
  const saved = (search) => JSON.parse(JSON.stringify({ ...fromSearch(search), q: '' }));
  const asked = (value, today) => request(fromSearch(toSearch({ ...EMPTY, ...value })), value.q || '', today);

  it('"this month" saves as this month, never as the days it meant', () => {
    const value = saved('?when=month&category=eating_out');
    expect(value).toMatchObject({ when: 'month', from: '', to: '' });
    expect(asked(value, NOV_5)).toMatchObject({ start: '2026-11-01', end: '2026-11-05' });
    expect(asked(value, new Date(2027, 0, 20))).toMatchObject({ start: '2027-01-01', end: '2027-01-20' });
  });

  it('"last 90 days, shared with the partner" moves with the day it is opened', () => {
    const [, shared] = suggestedViews([]);
    expect(shared).toEqual({ name: 'Last 90 days, shared with Partner', value: { when: '90d', show: 'shared' } });
    expect(asked(shared.value, NOV_5)).toMatchObject({ flag: 'shared', start: '2026-08-08', end: '2026-11-05' });
    expect(asked(shared.value, new Date(2026, 11, 31))).toMatchObject({ start: '2026-10-03', end: '2026-12-31' });
  });

  it('suggests eating out only while that category is there', () => {
    expect(suggestedViews([{ id: 'eating_out', name: 'Eating out' }])[0].name).toBe('This month, eating out');
    expect(suggestedViews([{ id: 'groceries', name: 'Groceries' }]).map((v) => v.name))
      .not.toContain('This month, eating out');
    for (const view of suggestedViews([])) expect(toSearch(fromSearch(toSearch({ ...EMPTY, ...view.value })))).toBe(toSearch({ ...EMPTY, ...view.value }));
  });
});
