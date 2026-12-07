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

/** The text with a figure after each amount in the trip's money (MX$ unless the trip says another);
 *  unchanged without a rate. */
export function withDollars(text, rate, symbol = 'MX$', quote = 'US$') {
  if (!text || !(rate > 0)) return text;
  // The amount after the sign (€45, MX$5,500) or before it (45 €, the usual form in French and German).
  const amounts = new RegExp(`${escape(symbol)}\\s?(\\d[\\d,]*(?:\\.\\d+)?)|(\\d[\\d,]*(?:\\.\\d+)?)\\s?${escape(symbol)}(?![\\w$])`, 'g');
  return String(text).replace(amounts, (whole, before, after) => {
    const amount = Number((before ?? after).replace(/,/g, ''));
    return Number.isFinite(amount) && amount > 0 ? `${whole} (≈${dollars(amount, rate, quote)})` : whole;
  });
}
