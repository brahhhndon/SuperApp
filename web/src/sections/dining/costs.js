import { useEffect, useSyncExternalStore } from 'react';
import { clientFor } from '../../shared/api.js';
import { isPartner } from '../../shared/viewer.js';

/**
 * What a place costs, against what is safe to spend (server/nights.py).
 *
 * Money ties each dinner's charge to its night, so a place you have been to
 * says what it usually came to. One you haven't says a guess from its price
 * tier, and says it is a guess. Once a bank is connected, the line adds what
 * is safe to spend until payday, so picking a place shows one against the
 * other. A surprise's charge is private in Money and is never counted here.
 */
const nights = clientFor('nights');

// A dinner for two at each tier, before Money has seen a real bill there.
export const TIER_GUESS = { $: 50, $$: 100, $$$: 200, $$$$: 350 };

const usd = (n) => `$${Math.round(n).toLocaleString('en-US')}`;
const shortDate = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });

/** { amount, how: 'usual' | 'guess', visits } or null when there is nothing to go on. */
export function placeCost(restaurant, costs) {
  const usual = costs?.places?.[String(restaurant.id)];
  if (usual) return { amount: usual.usual, how: 'usual', visits: usual.visits };
  const guess = TIER_GUESS[restaurant.price_tier];
  return guess ? { amount: guess, how: 'guess', visits: 0 } : null;
}

/**
 * "Usually $138 here · leaves $274 of the $412 safe to spend until Nov 12",
 * or "About $100 for two, a guess from $$", or null. A night after payday
 * says so instead: what is safe until payday says nothing about it (seen in
 * the browser on Nov 2, a Nov 15 night weighed against "until Nov 13").
 */
export function budgetLine(restaurant, costs, night = null) {
  const cost = placeCost(restaurant, costs);
  if (!cost) return null;
  const said = cost.how === 'usual'
    ? `Usually ${usd(cost.amount)} here${cost.visits > 1 ? ` (${cost.visits} visits)` : ''}`
    : `About ${usd(cost.amount)} for two, a guess from ${restaurant.price_tier}`;
  const safe = costs?.safe;
  if (!safe) return said;
  const until = shortDate(safe.payday);
  if (night && night > safe.payday) return `${said} · after payday on ${until}`;
  if (safe.safe <= 0) return `${said} · nothing is safe to spend until ${until}`;
  if (cost.amount > safe.safe) return `${said} · more than the ${usd(safe.safe)} safe to spend until ${until}`;
  return `${said} · leaves ${usd(safe.safe - cost.amount)} of the ${usd(safe.safe)} safe to spend until ${until}`;
}

const listeners = new Set();
let answer = null;
let asked = false;

function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
const read = () => answer;

/** For tests. */
export function resetCosts() {
  answer = null;
  asked = false;
}

/** Asked once per visit and shared by every card; null until it answers or if it can't. */
export function useNightCosts() {
  const costs = useSyncExternalStore(subscribe, read, read);
  useEffect(() => {
    // What is safe to spend is the owner's (/api/nights/costs is refused to his partner), so her
    // cards never ask and say the price tier's guess.
    if (asked || isPartner()) return;
    asked = true;
    nights.get('/costs').then((body) => {
      answer = body;
      for (const fn of listeners) fn();
    }).catch(() => {
      // Money unreachable: the cards say a guess from the price tier instead.
      asked = false;
    });
  }, []);
  return costs;
}
