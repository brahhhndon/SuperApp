/**
 * Links that an iPhone app takes over, for every section.
 *
 * Checked against each service's association file as Apple's CDN serves it to
 * phones (2026-10-18): Google Maps claims /maps, OpenTable its /r/ pages, Resy
 * its venue pages, Instagram profiles, WhatsApp wa.me. On an iPhone such a
 * link opens in the same tab — iOS hands that tap straight to the app, while a
 * new tab loads the website first, which then asks permission. Everything
 * else keeps its own tab so the screen you were on stays put. A custom scheme
 * (comgooglemaps:) is the app's own and nothing else answers it.
 */

export function isAppleMobile(nav = globalThis.navigator) {
  if (!nav) return false;
  if (/iPhone|iPad|iPod/i.test(nav.userAgent || '')) return true;
  return nav.platform === 'MacIntel' && Number(nav.maxTouchPoints) > 1;
}

const APP_LINKS = [
  (u) => /(^|\.)google\.[a-z.]+$/i.test(u.hostname) && u.pathname.startsWith('/maps'),
  (u) => /^maps\.google\./i.test(u.hostname),
  (u) => /(^|\.)opentable\.[a-z.]+$/i.test(u.hostname) && u.pathname.startsWith('/r/'),
  (u) => /(^|\.)resy\.com$/i.test(u.hostname) && /^\/cities\/[^/]+\/venues\//.test(u.pathname),
  (u) => /(^|\.)instagram\.com$/i.test(u.hostname),
  (u) => /^wa\.me$/i.test(u.hostname),
  // Citymapper claims every path (checked on Apple's CDN, 2026-10-22); Apple
  // Maps' own links are the system's, which iOS always hands to Maps.
  (u) => /(^|\.)citymapper\.com$/i.test(u.hostname),
  (u) => /^maps\.apple\.com$/i.test(u.hostname),
];

export function opensApp(href) {
  if (/^comgooglemaps:/i.test(href || '')) return true;
  try {
    const url = new URL(href);
    return APP_LINKS.some((claims) => claims(url));
  } catch {
    return false;
  }
}

/** The anchor attributes for a link: none on an iPhone for an app-claimed one. */
export function linkProps(href, nav = globalThis.navigator) {
  if (isAppleMobile(nav) && opensApp(href)) return {};
  return { target: '_blank', rel: 'noreferrer' };
}

// ── Getting there ───────────────────────────────────────────────────────────
//
// The link builder (ARCHITECTURE.md §6): every outbound "get there" link, for
// every section, from one target —
//
//   { name, address, area, lat, lon, google_place_id, approximate }
//
// plus the city it is in. A name with its area and city is a search each
// app resolves well; a place id lands on the business itself; coordinates
// are a last resort for the maps, and only used when they are exact
// (`approximate`: rounded to about a kilometer).

export const MODES = ['walking', 'transit', 'driving', 'bicycling'];

const hasPin = (t) => t?.lat != null && t?.lon != null;
const exactPin = (t) => hasPin(t) && !t.approximate;

/** The destination as words a maps app resolves: the address, or the name, its area and the city. */
export function destinationText(target, city = '') {
  if (!target) return null;
  if (target.address) return [target.address, city].filter(Boolean).join(', ');
  if (target.name) return [target.name, target.area, city].filter(Boolean).join(', ');
  if (hasPin(target)) return `${target.lat},${target.lon}`;
  return null;
}

/**
 * Google Maps directions. The universal link (developers.google.com/maps/
 * documentation/urls/get-started, `/maps/dir/?api=1`) takes the place id;
 * the app's own scheme (…/urls/ios-urlscheme, `comgooglemaps://?daddr=`)
 * takes no place ids, so the destination is named.
 */
export function googleDirections(target, { mode = 'walking', city = '', app = false } = {}) {
  const travel = MODES.includes(mode) ? mode : 'walking';
  const text = destinationText(target, city);
  if (!text) return null;
  if (app) return `comgooglemaps://?daddr=${encodeURIComponent(text)}&directionsmode=${travel}`;
  const params = new URLSearchParams({ api: '1', travelmode: travel });
  if (target.google_place_id) {
    params.set('destination', [target.name, city].filter(Boolean).join(', '));
    params.set('destination_place_id', target.google_place_id);
  } else {
    params.set('destination', text);
  }
  return `https://www.google.com/maps/dir/?${params.toString()}`;
}

/**
 * Walking (or another mode's) directions through several stops in order,
 * from wherever the phone is. Google's limits: nine waypoints, and
 * `waypoint_place_ids` only alongside `waypoints`, one for one — so they are
 * sent only when every stop has one.
 */
export const WAYPOINT_LIMIT = 9;
export function googleRoute(stops, { mode = 'walking', city = '' } = {}) {
  const list = (stops || []).filter((s) => s?.name).slice(0, WAYPOINT_LIMIT + 1);
  if (!list.length) return null;
  const named = (s) => [s.name, s.area, city].filter(Boolean).join(', ');
  const last = list[list.length - 1];
  const via = list.slice(0, -1);
  const params = new URLSearchParams({ api: '1', travelmode: MODES.includes(mode) ? mode : 'walking', destination: named(last) });
  if (last.google_place_id) params.set('destination_place_id', last.google_place_id);
  if (via.length) {
    params.set('waypoints', via.map(named).join('|'));
    if (via.every((s) => s.google_place_id)) params.set('waypoint_place_ids', via.map((s) => s.google_place_id).join('|'));
  }
  return `https://www.google.com/maps/dir/?${params.toString()}`;
}

/**
 * Apple Maps directions, by Apple's unified URLs (developer.apple.com/
 * documentation/mapkit/unified-map-urls, iOS 18.4 and macOS 15.4 on):
 * `maps.apple.com/directions?destination=…&mode=…`, mode one of driving,
 * walking, transit or cycling. Apple's place ids are not Google's, so the
 * destination is named; an exact pin is used only when there is no name.
 */
export function appleDirections(target, { mode = 'walking', city = '' } = {}) {
  const travel = { walking: 'walking', transit: 'transit', driving: 'driving', bicycling: 'cycling' }[mode] || 'walking';
  const text = target?.address || target?.name
    ? destinationText(target, city)
    : exactPin(target) ? `${target.lat},${target.lon}` : null;
  if (!text) return null;
  return `https://maps.apple.com/directions?${new URLSearchParams({ destination: text, mode: travel }).toString()}`;
}

/**
 * Citymapper transit directions from where the phone is
 * (citymapper.com/news/2386): `endcoord` is required, `endname` and
 * `endaddress` are what it shows. The https link opens the app where it is
 * installed. Needs an exact pin: a point a kilometer off is a different stop.
 */
export function citymapperDirections(target) {
  if (!exactPin(target)) return null;
  const params = new URLSearchParams({ endcoord: `${target.lat},${target.lon}` });
  if (target.name) params.set('endname', target.name);
  if (target.address) params.set('endaddress', target.address);
  return `https://citymapper.com/directions?${params.toString()}`;
}

/**
 * An Uber to the target, from wherever the phone is. Uber's universal link
 * (developer.uber.com, "Deep links"): m.uber.com/looking with the drop-off as
 * JSON in `drop[0]`; a phone without the app is sent to the store. A pin is
 * needed, so a place with no coordinates gets no Uber.
 */
export function uberRide(target) {
  if (!hasPin(target)) return null;
  const drop = JSON.stringify({ latitude: target.lat, longitude: target.lon });
  return `https://m.uber.com/looking?drop%5B0%5D=${encodeURIComponent(drop)}`;
}
