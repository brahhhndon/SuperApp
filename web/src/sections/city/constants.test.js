import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { CATEGORIES, categoryKey } from './constants.js';

describe('an event’s category, for its color and icon', () => {
  it('keeps a known category as it is', () => {
    expect(categoryKey('Outdoor')).toBe('Outdoor');
    expect(categoryKey('arts')).toBe('Arts');
  });

  it('finds the known one a source’s own word means', () => {
    // Both came from the demo copy's sources and drew no color and no icon.
    expect(categoryKey('Outdoors')).toBe('Outdoor');
    expect(categoryKey('Food & Drink')).toBe('Food');
    expect(categoryKey('Markets')).toBe('Market');
  });

  it('is Other for a word it cannot place, and Community for none', () => {
    expect(categoryKey('Wellness')).toBe('Other');
    expect(categoryKey('')).toBe('Community');
    expect(categoryKey(undefined)).toBe('Community');
  });

  it('every category it can return has a color rule', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/sections/city/styles.css'), 'utf8');
    for (const { value } of CATEGORIES.filter((c) => c.value !== 'all')) {
      expect(css, value).toContain(`.section-city .cat-${value} {`);
    }
  });
});

describe('a card’s venue line', () => {
  it('says the venue once when the address already starts with it', async () => {
    const { venueLine } = await import('./components/EventCard.jsx');
    expect(venueLine('Public Records', 'Public Records, Brooklyn, NY')).toBe('Public Records, Brooklyn, NY');
    expect(venueLine('Smalls', '183 W 10th St')).toBe('Smalls · 183 W 10th St');
    expect(venueLine('Smalls', '')).toBe('Smalls');
  });
});
