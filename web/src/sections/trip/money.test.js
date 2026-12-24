import { describe, expect, it } from 'vitest';
import { dollars, withDollars } from './money.js';

describe('pesos as dollars', () => {
  it('rounds to the dollar above a hundred, to the cent below', () => {
    expect(dollars(5500, 0.05427)).toBe('US$298');
    expect(dollars(85, 0.05427)).toBe('US$4.61');
    expect(dollars(100000, 0.05427)).toBe('US$5,427');
  });

  it('follows every MX$ in a note, and leaves text alone without a rate', () => {
    const note = 'Tasting menu MX$5,500 pp. MX$4,000 deposit paid; MX$ 500 for a no-show.';
    expect(withDollars(note, 0.05427)).toBe(
      'Tasting menu MX$5,500 (≈US$298) pp. MX$4,000 (≈US$217) deposit paid; MX$ 500 (≈US$27.13) for a no-show.');
    expect(withDollars(note, null)).toBe(note);
    expect(withDollars('US$420 paid', 0.05)).toBe('US$420 paid');
  });
});

describe('review L1 (2026-11-11): money read in the same money, and amounts written the other way round', () => {
  it('writes a code-style quote with a space: GBP 40.50, not GBP40.50', () => {
    expect(dollars(45, 0.9, 'GBP')).toBe('GBP 40.50');
    expect(dollars(5500, 0.05427)).toBe('US$298');                         // a symbol-style quote does not take one
  });

  it('follows an amount written after the number (45 €) as well as before it (€45)', () => {
    expect(withDollars('Dinner €45 pp, wine 30 € each', 1.08, '€', 'US$')).toBe(
      'Dinner €45 (≈US$48.60) pp, wine 30 € (≈US$32.40) each');
  });

  it('reads a decimal comma and thousands by dots (review 2026-12-24), and leaves what is neither alone', () => {
    expect(withDollars('Coffee 4,50 €, tasting menu 1.234,50 €', 1, '€', 'US$')).toBe('Coffee 4,50 € (≈US$4.50), tasting menu 1.234,50 € (≈US$1,235)');
    expect(withDollars('Suite €1.200, villa €1.250.000', 1, '€', 'US$')).toBe('Suite €1.200 (≈US$1,200), villa €1.250.000 (≈US$1,250,000)');
    expect(withDollars('US$1,234.50 or MX$5,500', 0.05)).toBe('US$1,234.50 or MX$5,500 (≈US$275)');
    expect(withDollars('€1,2,3', 1, '€', 'US$')).toBe('€1,2,3');
  });
});

