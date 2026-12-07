import { describe, expect, it } from 'vitest';
import { dayPhrases, matchPhrases, normalize, readPrice } from './words.js';

describe('normalize', () => {
  it('lowers case, keeps dollar signs, and turns punctuation into single spaces', () => {
    expect(normalize('Casual Thai,  Wednesday — under $$!')).toBe('casual thai wednesday under $$');
    expect(normalize('what’s on')).toBe('whats on');
  });
});

describe('matchPhrases', () => {
  const phrases = [{ id: 'date', words: ['date'] }, { id: 'date night', words: ['date night'] },
    { id: 'thai', words: ['thai'] }];

  it('takes the longest phrase first, so "date night" is not "date" and a stray "night"', () => {
    const { found, rest } = matchPhrases('a date night spot', phrases);
    expect(found.map((p) => p.id)).toEqual(['date night']);
    expect(rest).toBe('');
  });

  it('matches whole words only and leaves the unknown ones as the rest', () => {
    const { found, rest } = matchPhrases('thaiish food in Williamsburg', phrases);
    expect(found).toEqual([]);
    expect(rest).toBe('thaiish food williamsburg');
  });

  it('returns each phrase once, in the order given', () => {
    expect(matchPhrases('thai date thai', phrases).found.map((p) => p.id)).toEqual(['date', 'thai']);
  });
});

describe('readPrice', () => {
  it.each([
    ['under $$', ['$', '$$']],
    ['$$$ or less', ['$', '$$', '$$$']],
    ['$$$ or more', ['$$$', '$$$$']],
    ['$$', ['$$']],
    ['cheap eats', ['$', '$$']],
    ['somewhere pricey', ['$$$', '$$$$']],
  ])('reads %s', (text, price) => {
    expect(readPrice(text).price).toEqual(price);
  });

  it('removes what it read and leaves the rest', () => {
    expect(readPrice('casual Thai under $$ Wednesday')).toEqual({ price: ['$', '$$'], rest: 'casual thai wednesday' });
  });

  it('reads nothing from text with no price', () => {
    expect(readPrice('casual Thai').price).toBeNull();
  });
});

describe('dayPhrases', () => {
  it('names each weekday, and today and tomorrow by date', () => {
    const wednesday = new Date(2026, 10, 4);
    const days = dayPhrases(wednesday);
    expect(days[3].words).toEqual(expect.arrayContaining(['wednesday', 'wed', 'weds', 'today', 'tonight']));
    expect(days[4].words).toEqual(expect.arrayContaining(['thursday', 'tomorrow']));
    expect(days[6].words).not.toContain('today');
  });

  it('wraps Saturday to Sunday for "tomorrow"', () => {
    expect(dayPhrases(new Date(2026, 10, 7))[0].words).toContain('tomorrow');
  });
});
