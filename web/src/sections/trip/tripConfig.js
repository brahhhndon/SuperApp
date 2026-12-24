import { createContext } from 'react';

/**
 * What the trip on screen says about itself: its money and its map (the plan's `config`, from the
 * trip's own row, apps/trip/config.py). The screen used to carry Mexico City's pesos and its
 * stay's pin; now a Paris trip reads euros and Paris's pin. Without a `config` (an older server) it
 * is Mexico City's, as it always was.
 *
 * Its own module so the map, which loads separately, can read it too (as editing.js does).
 */
/** The friends whose lists the places carry when the server names none (TRIP_FRIENDS, apps/trip/rating.py). */
export const DEFAULT_FRIENDS = ['Avery', 'Blake', 'Casey'];

export const MEXICO_CITY = {
  home: [19.43260, -99.13320],            // a central point (the Zócalo); a trip sets its own stay
  center: [19.4195, -99.1650],            // between Condesa, Roma and Juárez
  mapCity: 'Ciudad de México',            // what a maps search of a place here ends with
  code: 'MXN', word: 'Pesos', symbol: 'MX$', quote: 'US$',
  language: 'Spanish', spanish: true, units: 'imperial', emergency: '911', plug: null,
  isDefault: true,                        // Mexico City's: its Día de Muertos hours, its Spanish menus and driver card
  muertos: true,                          // and its Muertos tab
  friends: DEFAULT_FRIENDS,               // whose lists the places carry, the lead first
};

export const TripConfigContext = createContext(MEXICO_CITY);

const capitalize = (text) => (text ? text.charAt(0).toUpperCase() + text.slice(1) : text);

/** "USD" → "US$"; any other currency is shown by its code. */
export const quoteLabel = (code) => (!code || code === 'USD' ? 'US$' : code);

/** The plan's `config` as the screen uses it. */
export function fromPlan(config) {
  if (!config) return MEXICO_CITY;
  // Both halves of a pin, as numbers: a null is not a 0 (Number(null) is 0, the middle of the Atlantic).
  const half = (value) => (value === null || value === undefined || value === '' ? NaN : Number(value));
  const lat = half(config.home?.lat);
  const lon = half(config.home?.lon);
  const home = Number.isFinite(lat) && Number.isFinite(lon) ? [lat, lon] : MEXICO_CITY.home;
  return {
    home,
    // Mexico City keeps the middle it has always opened on; any other trip opens on its stay.
    center: config.is_default ? MEXICO_CITY.center : home,
    // The trip's own city, for directions and searches; with none known, none: never another trip's.
    mapCity: config.map_city || (config.is_default ? MEXICO_CITY.mapCity : ''),
    code: config.currency || MEXICO_CITY.code,
    word: capitalize(config.currency_word) || MEXICO_CITY.word,
    symbol: config.currency_symbol || MEXICO_CITY.symbol,
    quote: quoteLabel(config.fx_quote),
    // Whether this is the trip the app was built around: Día de Muertos and Spanish belong to it alone (review M5).
    isDefault: Boolean(config.is_default),
    // What the trip's country and language say (apps/trip/country.py): a Spanish-speaking trip gets the driver card
    // and Spanish menus too, whichever trip it is.
    language: config.language || (config.is_default ? 'Spanish' : null),
    spanish: /^spanish\b|^español\b|^castilian\b/i.test(config.language || '') || Boolean(config.is_default),
    units: config.units || null,
    // Whether Día de Muertos is this trip's (Mexico over Oct 31 to Nov 2, apps/trip/config.py): the Muertos tab.
    muertos: config.muertos ?? Boolean(config.is_default),
    emergency: config.emergency || null,
    plug: config.plug || null,
    // The friends whose lists the places carry (TRIP_FRIENDS), the lead first.
    friends: Array.isArray(config.friends) && config.friends.length ? config.friends : DEFAULT_FRIENDS,
  };
}
