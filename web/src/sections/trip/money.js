import { createContext } from 'react';

/**
 * The trip's money, read as the one prices are shown in (pesos as dollars for Mexico City). The rate
 * comes from the server once a day (Frankfurter, via /api/trip/fx) and reaches every piece of text
 * through this context, so "MX$5,500 pp" in a note reads "MX$5,500 pp (≈US$298)" without anyone doing
 * the sum at the table. For another trip the same, in its own money: "€45 pp (≈US$49)".
 */
export const FxContext = createContext(null);

const escape = (text) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** 5500 → "US$298"; 85 → "US$4.60". `quote` is what the money is read as (US$ unless the trip says another). */
export function dollars(amount, rate, quote = 'US$') {
  const usd = amount * rate;
  if (!Number.isFinite(usd)) return '';
  // A code ("GBP") is spaced from its figure, a symbol ("US$") is not: "GBP 40.50", never "GBP40.50".
  const lead = /[A-Za-z]$/.test(quote) ? `${quote} ` : quote;
  return usd >= 100 ? `${lead}${Math.round(usd).toLocaleString('en-US')}` : `${lead}${usd.toFixed(2)}`;
}

/**
 * An amount as written, as a number, whichever way its separators go: "5,500", "45,50", "1.200", "1.234,50". The last
 * separator is a decimal point when one or two digits follow it, a thousands mark when three do (no price here has three
 * decimals). NaN when it is neither, so nothing is worked out from it. apps/trip/menu.py `amount` reads the same.
 */
export function amountOf(written) {
  const at = Math.max(written.lastIndexOf(','), written.lastIndexOf('.'));
  if (at < 0) return Number(written);
  const mark = written[at];
  const after = written.length - at - 1;
  const once = written.indexOf(mark) === at;
  const whole = (once && after <= 2 ? written.slice(0, at) : written);
  // The thousands marks left are all of one kind, three digits apart.
  if (!/^\d+$/.test(whole) && !/^\d{1,3}(,\d{3})+$/.test(whole) && !/^\d{1,3}(\.\d{3})+$/.test(whole)) return NaN;
  const digits = whole.replace(/[.,]/g, '');
  return Number(whole === written ? digits : `${digits}.${written.slice(at + 1)}`);
}

/** The text with a figure after each amount in the trip's money (MX$ unless the trip says another);
 *  unchanged without a rate. */
export function withDollars(text, rate, symbol = 'MX$', quote = 'US$') {
  if (!text || !(rate > 0)) return text;
  // The amount after the sign (€45, MX$5,500) or before it (45 €, the usual form in French and German).
  const amounts = new RegExp(`${escape(symbol)}\\s?(\\d+(?:[.,]\\d+)*)|(\\d+(?:[.,]\\d+)*)\\s?${escape(symbol)}(?![\\w$])`, 'g');
  return String(text).replace(amounts, (whole, before, after) => {
    const amount = amountOf(before ?? after);
    return Number.isFinite(amount) && amount > 0 ? `${whole} (≈${dollars(amount, rate, quote)})` : whole;
  });
}
