/**
 * Amounts read here (Cook mode's scaling) and by the shopping list
 * (kitchen/grocery.py) are the same: both are held to amounts.json, so a change
 * to one alone fails. test_grocery.py is the other half.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { isHeading } from '@kitchen-lib/matcher.js';
import { formatAmount, parseAmount, scaleLine } from './utils.js';

const SHARED = JSON.parse(readFileSync(
  resolve(import.meta.dirname, '../../../../apps/kitchen/pytests/amounts.json'), 'utf8'));

describe('amounts, as the shopping list has them', () => {
  it.each(SHARED.amounts)('reads "%s" as %s', (text, value) => {
    if (value === null) expect(Number.isFinite(parseAmount(text))).toBe(false);
    else expect(parseAmount(text)).toBeCloseTo(value, 4);
  });

  it.each(SHARED.written)('writes %s as "%s"', (value, text) => {
    expect(formatAmount(value)).toBe(text);
  });

  it.each(SHARED.lines)('scales "$line"', ({ line, low, high }) => {
    if (low === null) expect(scaleLine(line, 2)).toBe(line);
    else {
      const twice = [low, high].filter((n) => n !== undefined).map((n) => formatAmount(n * 2)).join('–');
      expect(scaleLine(line, 2).startsWith(`${twice} `)).toBe(true);
    }
  });

  it.each(SHARED.headings)('"%s" is a heading: %s', (line, heading) => {
    expect(isHeading(line)).toBe(heading);
  });
});
