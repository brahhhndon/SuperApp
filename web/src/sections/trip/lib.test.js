import { describe, expect, it } from 'vitest';
import {
  ago, bookingOf, countdown, dayLabel, directionsUrl, eventOf, findingOf, hostOf, isPast, isStale,
  linkify, localDate, localIso, minuteOf, nowAndNext, openNowLabel, openOf, plainLabel, recallPlan,
  rememberPlan, runOutcome, runProgress, stopTarget, tripActive, tripRange, untilLabel, walkLabel,
  worstOpen, zonedNow, changesLabel, bookingLinks, stopBookingLinks, bookedStops, mapGroups, byRecommendation, linkProps, opensApp,
  routeUrl, initialTab, initialDay, zonesOf, metersLabel, bookingProgress, uberUrl, leaveBy, eveningBooking,
  mapsOpenIn, setMapsOpenIn, citymapperUrl, nothingChanged, explorePlaces, EXPLORE_DEFAULTS, honors, closedOn, hoursFor, needsBackup, durationLabel,
  splitSentences,
} from './lib.js';

describe('dates are the dates they say', () => {
  it('a bare ISO date is a local calendar day, not UTC midnight', () => {
    // In New York, new Date('2026-10-23') is Thursday evening.
    const d = localDate('2026-10-23');
    expect([d.getFullYear(), d.getMonth(), d.getDate()]).toEqual([2026, 9, 23]);
    expect(dayLabel('2026-10-23')).toBe('Fri Oct 23');
    expect(dayLabel('2026-11-02')).toBe('Mon Nov 2');
  });

  it('nothing parseable is nothing', () => {
    expect(localDate('undated')).toBeNull();
    expect(dayLabel(null)).toBe('');
  });

  it('a range', () => {
    expect(tripRange({ start: '2026-10-23', end: '2026-11-02' })).toBe('Fri Oct 23 – Mon Nov 2');
    expect(tripRange({ start: '2026-10-23', end: '2026-10-23' })).toBe('Fri Oct 23');
    expect(tripRange({})).toBe('');
  });
});

describe('the countdown', () => {
  const trip = { start: '2026-10-23', end: '2026-11-02' };
  it.each([
    ['2026-10-13', '10 days to go'],
    ['2026-10-22', 'Tomorrow'],
    ['2026-10-23', 'Day 1 of 11'],
    ['2026-11-02', 'Day 11 of 11'],
    ['2026-11-03', 'Over'],
  ])('on %s it says %s', (today, expected) => {
    expect(countdown(trip, today)).toBe(expected);
  });

  it('crosses the clocks going back without losing a day', () => {
    // US clocks change on Nov 1, inside this trip. Rounding, not flooring,
    // is what keeps a 23-hour day from counting as zero.
    expect(countdown({ start: '2026-10-30', end: '2026-11-03' }, '2026-11-02')).toBe('Day 4 of 5');
  });
});

describe('freshness', () => {
  const now = new Date('2026-10-13T15:00:00Z');
  it.each([
    ['2026-10-13T14:59:40Z', 'just now'],
    ['2026-10-13T14:50:00Z', '10 min ago'],
    ['2026-10-13T12:00:00Z', '3 h ago'],
    ['2026-10-12T14:00:00Z', 'yesterday'],
    ['2026-10-10T15:00:00Z', '3 days ago'],
    [null, 'never'],
    ['garbage', 'never'],
  ])('%s is %s', (stamp, expected) => {
    expect(ago(stamp, now)).toBe(expected);
  });

  it('stale after thirty minutes, and when there is nothing', () => {
    expect(isStale('2026-10-13T14:40:00Z', now)).toBe(false);
    expect(isStale('2026-10-13T14:20:00Z', now)).toBe(true);
    expect(isStale(null, now)).toBe(true);
  });
});

describe('labels', () => {
  it('drops the research emoji and keeps the word', () => {
    expect(plainLabel('🥇 Must')).toBe('Must');
    expect(plainLabel('⭐ Standout')).toBe('Standout');
    expect(plainLabel('Roma Norte')).toBe('Roma Norte');
    expect(plainLabel(null)).toBe('');
  });

  it('every status has a label, and an unknown one falls back rather than throwing', () => {
    expect(bookingOf('late').tone).toBe('critical');
    expect(bookingOf('something new').label).toBe('No window');
    expect(openOf('closed').tone).toBe('critical');
    expect(openOf(undefined).label).toBe('Unchecked');
  });

  it('a stop is marked by its worst place', () => {
    expect(worstOpen([{ status: 'open' }, { status: 'closed' }]).status).toBe('closed');
    expect(worstOpen([])).toBeNull();
    expect(worstOpen('not an array')).toBeNull();
  });
});

describe('research labels', () => {
  it('a finding and an event always have a label', () => {
    expect(findingOf('problem').tone).toBe('critical');
    expect(findingOf('something new').label).toBe('Check failed');
    expect(eventOf('time-differs').tone).toBe('warning');
    expect(eventOf(undefined).label).toBe('Not on your plan');
  });

  it('progress counts the one in hand, and never past the total', () => {
    expect(runProgress({ state: 'running', total: 12, done: 3 }, 'places')).toBe('Checking 4 of 12 places…');
    expect(runProgress({ state: 'running', total: 12, done: 12 }, 'places')).toBe('Checking 12 of 12 places…');
    expect(runProgress({ state: 'running', total: 0, done: 0 }, 'places')).toBe('Starting…');
    expect(runProgress({ state: 'done' }, 'places')).toBeNull();
  });

  it('a finished run says how it went', () => {
    const now = new Date('2026-10-13T15:00:00Z');
    expect(runOutcome({ state: 'done', finished_at: '2026-10-13T14:50:00Z', summary: '2 agrees' }, now))
      .toBe('Checked 10 min ago — 2 agrees.');
    expect(runOutcome({ state: 'failed', error: 'locked' }, now)).toBe('The last check failed: locked');
    expect(runOutcome(null, now)).toBe('');
  });

  it('a source is named by its site', () => {
    expect(hostOf('https://www.timeoutmexico.mx/x')).toBe('timeoutmexico.mx');
    expect(hostOf('not a url')).toBe('');
  });
});


describe('on the ground', () => {
  const stop = (name, starts, extra = {}) => ({ name, starts, ends: starts == null ? null : starts + 60,
    date: '2026-10-27', optional: false, ...extra });
  const tuesday = [{ date: '2026-10-27', stops: [
    stop('Chapultepec Castle', 540),
    stop('Museo de Antropología', 660),
    stop('Contramar', 840, { optional: true }),
    stop('Rosetta lunch', 885),
    stop('Baltra Bar', 1170),
    stop('Tacos after', null),
  ] }];

  it('the phone’s own date and minute', () => {
    const at = new Date(2026, 9, 27, 23, 5);
    expect(localIso(at)).toBe('2026-10-27');
    expect(minuteOf(at)).toBe(23 * 60 + 5);
  });

  it('only during the trip', () => {
    const trip = { start: '2026-10-23', end: '2026-11-02' };
    expect(tripActive(trip, '2026-10-22')).toBe(false);
    expect(tripActive(trip, '2026-10-23')).toBe(true);
    expect(tripActive(trip, '2026-11-02')).toBe(true);
    expect(tripActive(trip, '2026-11-03')).toBe(false);
  });

  it('now, and the next planned stop, passing over an optional one', () => {
    const { now, next, minutesToNext } = nowAndNext(tuesday, '2026-10-27', 700);
    expect(now.name).toBe('Museo de Antropología');
    expect(next.name).toBe('Rosetta lunch');
    expect(minutesToNext).toBe(185);
  });

  it('a canceled stop is never now or next (Oct 25: Handshake)', () => {
    const day = [{ date: '2026-10-26', stops: [
      { name: 'Handshake speakeasy', starts: 1350, ends: 1440, booking: { status: 'cancelled' } },
      { name: 'Nightcap', starts: 1380, optional: true, booking: { status: 'none-needed' } },
    ] }];
    expect(nowAndNext(day, '2026-10-26', 1300).next.name).toBe('Nightcap');
    expect(nowAndNext(day, '2026-10-26', 1360).now).toBeNull();
  });

  it('between stops there is no now, only next', () => {
    const { now, next } = nowAndNext(tuesday, '2026-10-27', 1000);
    expect(now).toBeNull();
    expect(next.name).toBe('Baltra Bar');
  });

  it('after the last timed stop there is nothing to point at', () => {
    expect(nowAndNext(tuesday, '2026-10-27', 1300)).toEqual({ now: null, next: null, minutesToNext: null });
    expect(nowAndNext(tuesday, '2026-10-28', 600).next).toBeNull();
  });

  it('a stop that runs past midnight is still now after it, and not past (review, Dec 24 2026)', () => {
    const days = [{ date: '2026-10-30', stops: [{ name: 'Mezcal bar', date: '2026-10-30', starts: 1380, ends: 1560 }] },
      { date: '2026-10-31', stops: [{ name: 'Breakfast', date: '2026-10-31', starts: 540 }] }];
    const { now, next } = nowAndNext(days, '2026-10-31', 60);
    expect([now.name, next.name]).toEqual(['Mezcal bar', 'Breakfast']);
    expect(nowAndNext(days, '2026-10-31', 120).now).toBeNull();
    expect(isPast(days[0].stops[0], '2026-10-31', 60)).toBe(false);
    expect(isPast(days[0].stops[0], '2026-10-31', 120)).toBe(true);
    expect(isPast(days[0].stops[0], '2026-11-01', 60)).toBe(true);
  });

  it('counts down in words', () => {
    expect(untilLabel(40)).toBe('in 40 min');
    expect(untilLabel(125)).toBe('in 2 h 5 min');
    expect(untilLabel(120)).toBe('in 2 h');
  });

  it('a stop is past once it has ended, or its day has', () => {
    expect(isPast(stop('x', 540), '2026-10-27', 650)).toBe(true);
    expect(isPast(stop('x', 540), '2026-10-27', 560)).toBe(false);
    expect(isPast(stop('x', 540), '2026-10-28', 0)).toBe(true);
    expect(isPast(stop('x', null), '2026-10-27', 1400)).toBe(false);
  });
});

describe('notes you can tap', () => {
  const kinds = (text) => linkify(text).filter((p) => p.type !== 'text').map((p) => [p.type, p.href]);

  it('Em: a phone number and an email', () => {
    expect(kinds('RECONFIRM 48h ahead (by Mon Oct 26): +52 55 5010 2030 / reservas@em.example.'))
      .toEqual([['tel', 'tel:+525550102030'], ['email', 'mailto:reservas@em.example']]);
  });

  it('Voraz: a WhatsApp number opens WhatsApp', () => {
    expect(kinds('Kitchen closes 11pm. WhatsApp +52 1 55 5010 4050. Aguascalientes 93, Roma Sur.'))
      .toEqual([['whatsapp', 'https://wa.me/5215550104050']]);
  });

  it('Rosetta: both kinds in one sentence', () => {
    expect(kinds('Contacts: +52 55 5010 6070, WhatsApp +52 55 5010 8090.')).toEqual([
      ['tel', 'tel:+525550106070'], ['whatsapp', 'https://wa.me/525550108090']]);
  });

  it('order numbers, prices and codes are not phone numbers', () => {
    expect(kinds('OpenTable #2100000147, 2 people')).toEqual([]);
    expect(kinds('Ticketmaster order #43-10000/MXC, MX$506 total (2 × MX$200 + fees)')).toEqual([]);
    expect(kinds('Tock TOCK-R-EXAMPLE1, 2 at the kitchen counter')).toEqual([]);
  });

  it('a link keeps the sentence’s full stop outside it', () => {
    const parts = linkify('Book at https://www.voraz.com/booking/.');
    expect(parts.find((p) => p.type === 'url').href).toBe('https://www.voraz.com/booking/');
    expect(parts.map((p) => p.value).join('')).toBe('Book at https://www.voraz.com/booking/.');
  });

  it('nothing in, nothing out', () => {
    expect(linkify(null)).toEqual([]);
  });
});

const MX = { city: 'Ciudad de México' };       // Mexico City's own `mapCity` (tripConfig.js)

describe('directions', () => {
  const params = (url) => Object.fromEntries(new URL(url).searchParams);

  it('to the business when its place id is known', () => {
    const p = params(directionsUrl({ name: 'Bijou Drinkery Room', google_place_id: 'ChIJabc' }, 'walking', MX));
    expect(p).toEqual({ api: '1', travelmode: 'walking', destination: 'Bijou Drinkery Room, Ciudad de México',
      destination_place_id: 'ChIJabc' });
  });

  it('to an address, then to a name and neighborhood', () => {
    expect(params(directionsUrl({ name: 'Em', address: 'Av. Ámsterdam 76, Condesa' }, 'walking', MX)).destination)
      .toBe('Av. Ámsterdam 76, Condesa, Ciudad de México');
    expect(params(directionsUrl({ name: 'Molino El Pujol', zone: 'Condesa (home)' }, 'walking', MX)).destination)
      .toBe('Molino El Pujol, Condesa, Ciudad de México');
  });

  it('ends with the trip’s own city, and with none when the address already says where it is', () => {
    const to = (target, city) => params(directionsUrl(target, 'walking', { city })).destination;
    expect(to({ name: 'A Cevicheria', neighborhood: 'Príncipe Real' }, 'Lisbon, Portugal')).toBe('A Cevicheria, Príncipe Real, Lisbon, Portugal');
    expect(to({ name: 'A Cevicheria' }, '')).toBe('A Cevicheria');                                  // never another trip's
    expect(to({ address: 'Rua Exemplo 1, Lisboa, Portugal' }, 'Lisbon, Portugal')).toBe('Rua Exemplo 1, Lisboa, Portugal');
    // A day out of town: the trip's city after a whole address would send him back to it.
    expect(to({ address: '1 Rue Exemple, 78000 Versailles' }, 'Paris')).toBe('1 Rue Exemple, 78000 Versailles');
    expect(to({ address: '1 Rue Exemple' }, 'Paris')).toBe('1 Rue Exemple, Paris');
    expect(new URL(routeUrl([{ name: 'Louvre' }], 'Paris')).searchParams.get('destination')).toBe('Louvre, Paris');
    expect(new URL(bookingLinks({ name: 'Cervejaria', texts: ['OpenTable.'], city: 'Lisbon, Portugal' })[0].href).search)
      .toBe('?q=Cervejaria%20OpenTable%20Lisbon');
  });

  it('a stop with neither a place nor an address has nowhere to send you', () => {
    expect(stopTarget({ name: 'Get faces painted', places: [] })).toBeNull();
    expect(directionsUrl(null)).toBeNull();
  });

  it('the stop’s own address beats the place’s', () => {
    const target = stopTarget({ name: 'Lunch at Rosetta', address: 'Colima 166, Roma Norte',
      places: [{ name: 'Restaurante Rosetta', address: null }] });
    expect(target.address).toBe('Colima 166, Roma Norte');
  });
});

describe('near me', () => {
  it('walking time admits when it is approximate', () => {
    expect(walkLabel({ walk_min: 6, approximate: false })).toBe('6 min walk');
    expect(walkLabel({ walk_min: 6, approximate: true })).toBe('≈6 min walk');
  });

  it('open-now never claims what it does not know', () => {
    expect(openNowLabel({ status: 'open', closing_soon: false }).label).toBe('Open now');
    expect(openNowLabel({ status: 'open', closing_soon: true, minutes_left: 25 }).label).toBe('Closes in 25 min');
    expect(openNowLabel({ status: 'outside' }).label).toBe('Closed now');
    expect(openNowLabel({ status: 'unknown' }).label).toBe('Hours unknown');
    expect(openNowLabel(undefined).label).toBe('Hours unknown');
  });
});

describe('the copy kept for no signal', () => {
  it('round-trips, and survives a broken store', () => {
    const store = new Map();
    const fake = { setItem: (k, v) => store.set(k, v), getItem: (k) => store.get(k) ?? null };
    rememberPlan({ trip: { name: 'Mexico City' } }, fake);
    expect(recallPlan(fake).plan.trip.name).toBe('Mexico City');
    const broken = { setItem: () => { throw new Error('quota'); }, getItem: () => '{not json' };
    expect(() => rememberPlan({}, broken)).not.toThrow();
    expect(recallPlan(broken)).toBeNull();
  });
});


describe('the trip’s clock', () => {
  it('is Mexico City’s, wherever the phone is', () => {
    // 11:00 UTC on the morning of the flight: 07:00 in New York, 05:00 in Mexico City.
    const at = new Date('2026-10-23T11:00:00Z');
    expect(zonedNow('America/Mexico_City', at)).toEqual({ iso: '2026-10-23', minute: 300 });
    // Late on Saturday in Mexico City is already Sunday in UTC.
    expect(zonedNow('America/Mexico_City', new Date('2026-11-01T04:30:00Z')))
      .toEqual({ iso: '2026-10-31', minute: 22 * 60 + 30 });
  });

  it('falls back to the phone’s own clock for a zone it cannot use', () => {
    const at = new Date(2026, 9, 27, 9, 5);
    expect(zonedNow('Mars/Olympus_Mons', at)).toEqual({ iso: '2026-10-27', minute: 545 });
    expect(zonedNow(undefined, at)).toEqual({ iso: '2026-10-27', minute: 545 });
  });
});

describe('what a refresh brought in', () => {
  it('says nothing changed when nothing did', () => {
    expect(changesLabel({ itinerary: { added: 0, changed: 0, removed: 0 }, places: { added: 0, changed: 0, removed: 0 }, stops: [] }))
      .toBe('Already up to date with Notion.');
  });

  it('counts and names the stops', () => {
    expect(changesLabel({ itinerary: { added: 1, changed: 2, removed: 0 }, places: { added: 0, changed: 1, removed: 0 },
      stops: ['Hugo wine bar', 'Voraz', 'Ballet Folklórico', 'Sartoria'] }))
      .toBe('From Notion: 1 stop added, 2 stops changed, 1 place changed — Hugo wine bar, Voraz, Ballet Folklórico….');
  });

  it('the first read, and nothing at all', () => {
    expect(changesLabel({ first: true })).toBe('Read the trip from Notion.');
    expect(changesLabel(null)).toBe('');
  });
});


describe('booking links, from the trip’s own notes', () => {
  const labels = (links) => links.map((l) => [l.label, l.href]);

  it('a bare OpenTable path in How to book becomes a page link', () => {
    expect(labels(bookingLinks({ name: 'Plonk',
      texts: ['OpenTable (opentable.com.mx/r/plonk-ciudad-de-mexico); a few days ahead.'] })))
      .toEqual([['OpenTable', 'https://opentable.com.mx/r/plonk-ciudad-de-mexico']]);
  });

  it('the Link column first, then WhatsApp and Instagram from the notes', () => {
    const links = bookingLinks({ name: 'Bar Mauro', link: 'https://wa.me/525550201030',
      texts: ['Reservations by WhatsApp +52 55 5020 1030 (from their Instagram bio, @barmauromx).'] });
    expect(labels(links)).toEqual([
      ['WhatsApp', 'https://wa.me/525550201030'],
      ['Instagram', 'https://www.instagram.com/barmauromx/'],
    ]);
  });

  it('a platform named without a link is a search, and says so', () => {
    const [link] = bookingLinks({ name: 'Restaurante Rosetta', texts: ['OpenTable (Rosetta Mexico).'] });
    expect(link.label).toBe('Find on OpenTable');
    expect(link.kind).toBe('search');
    expect(decodeURIComponent(link.href)).toContain('Restaurante Rosetta OpenTable');
  });

  it('an email is not a website', () => {
    expect(labels(bookingLinks({ name: 'Em', texts: ['RECONFIRM: +52 55 5010 2030 / reservas@em.example.'] })))
      .toEqual([]);
  });

  it('Tock and Ticketmaster are named for what they are', () => {
    expect(bookingLinks({ name: 'Em', link: 'https://www.exploretock.com/em' })[0].label).toBe('Tock');
    expect(bookingLinks({ name: 'Siembra', link: 'https://www.meitre.app/restaurant/siembra' })[0].label).toBe('Meitre');
    expect(bookingLinks({ name: 'Lucha', link: 'https://www.ticketmaster.com.mx/event/1400648FE60154AC' })[0].label)
      .toBe('Ticketmaster');
  });

  it('a stop gathers its own link, its notes and its places', () => {
    const links = stopBookingLinks({ name: 'Swap-in: Pujol or Quintonil', notes: 'call Quintonil +52 55 5020 4050',
      places: [{ name: 'Pujol', how_to_book: 'Reservar button on pujol.com.mx' }] });
    expect(labels(links)).toEqual([['pujol.com.mx', 'https://pujol.com.mx']]);
  });

  it('names each place’s link when a stop has more than one place', () => {
    const links = stopBookingLinks({ name: 'Handshake speakeasy', link: 'https://www.opentable.com/r/handshake-speakeasy-juarez',
      places: [
        { name: 'Handshake Speakeasy', booking_link: 'https://www.opentable.com/r/handshake-speakeasy-juarez' },
        { name: 'Licorería Limantour', booking_link: 'https://www.opentable.com/r/licoreria-limantour-ciudad-de-mexico' },
      ] });
    expect(links.map((l) => l.label)).toEqual(['OpenTable', 'Licorería Limantour']);
  });
});

describe('what is booked', () => {
  it('in date and time order, and only the confirmed ones', () => {
    const days = [{ stops: [
      { name: 'Voraz', date: '2026-10-31', starts: 1320, booking_state: 'Booked' },
      { name: 'Ballet', date: '2026-10-31', starts: 1140, booking_state: 'Booked' },
      { name: 'Bar Mauro', date: '2026-10-24', starts: 1110, booking_state: 'To book' },
      { name: 'Flight', date: '2026-10-23', starts: 370, booking_state: 'Booked' },
    ] }];
    expect(bookedStops(days).map((s) => s.name)).toEqual(['Flight', 'Ballet', 'Voraz']);
  });
});

describe('the map’s groups', () => {
  const places = [
    { name: 'Pujol', kind: 'eat', tier: 'must', days: ['2026-10-28'], open: 'closed' },
    { name: 'Bijou', kind: 'drink', tier: 'worth', days: ['2026-10-23'], open: 'open' },
    { name: 'Café', kind: 'coffee', tier: 'none', days: [], open: 'unknown' },
  ];

  it('by rating, the strongest drawn on top', () => {
    expect(mapGroups(places, { mode: 'rating' }).map((p) => [p.name, p.group])).toEqual([
      ['Café', 'none'], ['Bijou', 'worth'], ['Pujol', 'must']]);
  });

  it('by day, the chosen day stands out and the rest recede', () => {
    const groups = Object.fromEntries(mapGroups(places, { mode: 'day', day: '2026-10-23' }).map((p) => [p.name, p.group]));
    expect(groups).toEqual({ Pujol: 'planned', Bijou: 'today', Café: 'other' });
  });

  it('filters by kind, open now, and planned only', () => {
    expect(mapGroups(places, { kinds: ['drink'] }).map((p) => p.name)).toEqual(['Bijou']);
    expect(mapGroups(places, { openOnly: true }).map((p) => p.name)).toEqual(['Bijou']);
    expect(mapGroups(places, { plannedOnly: true }).map((p) => p.name).sort()).toEqual(['Bijou', 'Pujol']);
  });
});


describe('friends first', () => {
  const places = [
    { name: 'Research Must', rec: 'research', tier: 'must', standout: false },
    { name: 'Blake and Casey', rec: 'two', tier: 'none', standout: false },
    { name: 'Avery alone', rec: 'lead', tier: 'nearby', standout: false },
    { name: 'All three', rec: 'all3', tier: 'none', standout: false },
    { name: 'Avery and Blake', rec: 'two_lead', tier: 'worth', standout: false },
    { name: 'Casey alone', rec: 'one', tier: 'must', standout: false },
  ];

  it('more lists first, Avery breaking ties, research last', () => {
    expect([...places].sort(byRecommendation).map((p) => p.name)).toEqual([
      'All three', 'Avery and Blake', 'Blake and Casey', 'Avery alone', 'Casey alone', 'Research Must']);
  });

  it('is what the map colors by unless asked otherwise', () => {
    const groups = Object.fromEntries(mapGroups(places.map((p) => ({ ...p, kind: 'eat', days: [], open: 'unknown' })))
      .map((p) => [p.name, p.group]));
    expect(groups['Avery alone']).toBe('lead');
    expect(groups['Research Must']).toBe('research');
  });
});


describe('links that open iPhone apps', () => {
  const iphone = { userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15', platform: 'iPhone', maxTouchPoints: 5 };
  const ipadAsMac = { userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', platform: 'MacIntel', maxTouchPoints: 5 };
  const laptop = { userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', platform: 'MacIntel', maxTouchPoints: 0 };

  it.each([
    ['https://www.google.com/maps/dir/?api=1&destination=Contramar', true],
    ['https://www.opentable.com.mx/r/maximo-mexico', true],
    ['https://opentable.com.mx/r/plonk-ciudad-de-mexico', true],
    ['https://www.instagram.com/barmauromx/', true],
    ['https://wa.me/525550201030', true],
    ['https://resy.com/cities/mexico-city-mexico/venues/somewhere', true],
    // Not claimed by their apps, per the association files on Apple's CDN.
    ['https://www.ticketmaster.com.mx/event/1400648FE60154AC', false],
    ['https://www.exploretock.com/rosetta', false],
    ['https://www.google.com/search?q=Rosetta+OpenTable', false],
    ['https://www.notion.so/abc', false],
  ])('%s opens an app: %s', (href, expected) => {
    expect(opensApp(href)).toBe(expected);
  });

  it('on an iPhone, an app link stays in the tab so iOS hands it to the app', () => {
    expect(linkProps('https://www.google.com/maps/dir/?api=1&destination=x', iphone)).toEqual({});
    expect(linkProps('https://www.google.com/maps/dir/?api=1&destination=x', ipadAsMac)).toEqual({});
    expect(linkProps('https://www.notion.so/abc', iphone)).toEqual({ target: '_blank', rel: 'noreferrer' });
  });

  it('on a laptop, every link opens its own tab', () => {
    expect(linkProps('https://www.google.com/maps/dir/?api=1&destination=x', laptop))
      .toEqual({ target: '_blank', rel: 'noreferrer' });
  });
});

describe('directions on an iPhone', () => {
  const rosetta = { name: 'Restaurante Rosetta', neighborhood: 'Roma Norte', google_place_id: 'ChIJrosetta', lat: 19.42, lon: -99.16 };

  it('goes through the Google Maps app by its own scheme, named not pinned', () => {
    const url = directionsUrl(rosetta, 'transit', { app: true, ...MX });
    expect(url).toBe('comgooglemaps://?daddr=Restaurante%20Rosetta%2C%20Roma%20Norte%2C%20Ciudad%20de%20M%C3%A9xico&directionsmode=transit');
    expect(opensApp(url)).toBe(true);
    expect(linkProps(url, { userAgent: 'iPhone' })).toEqual({});
  });

  it('on the web keeps the place id', () => {
    const url = new URL(directionsUrl(rosetta, 'walking', { app: false }));
    expect(url.host).toBe('www.google.com');
    expect(url.searchParams.get('destination_place_id')).toBe('ChIJrosetta');
  });

  it('an iPhone defaults to the app, a laptop to the web, and the phone can choose', () => {
    const store = new Map();
    const storage = { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
    expect(mapsOpenIn(storage, { userAgent: 'iPhone' })).toBe('app');
    expect(mapsOpenIn(storage, { userAgent: 'Macintosh', platform: 'MacIntel', maxTouchPoints: 0 })).toBe('web');
    setMapsOpenIn('web', storage);
    expect(mapsOpenIn(storage, { userAgent: 'iPhone' })).toBe('web');
    setMapsOpenIn('apple', storage);
    expect(mapsOpenIn(storage, { userAgent: 'iPhone' })).toBe('apple');
  });

  it('Apple Maps, when chosen, gets the place named with its area', () => {
    const store = new Map([['trip.maps', 'apple']]);
    const before = globalThis.localStorage;
    Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: { getItem: (k) => store.get(k) ?? null, setItem: () => {} } });
    try {
      const url = new URL(directionsUrl(rosetta, 'transit', MX));
      expect(url.host).toBe('maps.apple.com');
      expect(url.searchParams.get('destination')).toBe('Restaurante Rosetta, Roma Norte, Ciudad de México');
      expect(url.searchParams.get('mode')).toBe('transit');
    } finally {
      Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: before });
    }
  });

  it('Citymapper only to an exact pin', () => {
    expect(new URL(citymapperUrl(rosetta)).searchParams.get('endcoord')).toBe('19.42,-99.16');
    expect(citymapperUrl({ ...rosetta, approximate: true })).toBeNull();
  });
});

describe('getting there and leaving on time', () => {
  it('an Uber needs a pin, and carries it the way Uber documents', () => {
    expect(uberUrl({ name: 'Nowhere' })).toBeNull();
    const url = new URL(uberUrl({ lat: 19.41, lon: -99.17 }));
    expect(url.origin + url.pathname).toBe('https://m.uber.com/looking');
    expect(JSON.parse(url.searchParams.get('drop[0]'))).toEqual({ latitude: 19.41, longitude: -99.17 });
  });

  it('leave-by is the start less the walk less five minutes', () => {
    const stop = { starts: 885, places: [{ lat: 19.42, lon: -99.16 }] };
    const plan = leaveBy(stop, { lat: 19.42, lon: -99.1505 }, 800);   // ~1 km east
    expect(plan.walk).toBe(16);
    expect(plan.leave).toBe(885 - 16 - 5);
    expect(plan.slack).toBe(plan.leave - 800);
    expect(leaveBy(stop, null, 800)).toBeNull();
    expect(leaveBy({ starts: null, places: [] }, { lat: 1, lon: 1 }, 800)).toBeNull();
  });

  it('the evening booking is the latest booked stop from five o’clock', () => {
    const booked = (name, starts) => ({ name, starts, booking: { status: 'booked' } });
    const day = { stops: [booked('Lunch', 840), booked('Show', 1140), booked('Dinner', 1320), { name: 'Bar', starts: 1380, booking: { status: 'open' } }] };
    expect(eveningBooking(day).name).toBe('Dinner');
    expect(eveningBooking({ stops: [booked('Lunch', 840)] }).name).toBe('Lunch');
    expect(eveningBooking({ stops: [] })).toBeNull();
  });
});

describe('the explorer’s helpers', () => {
  it('a route stops at Google’s nine waypoints, and sends place ids only when every waypoint has one', () => {
    const stops = Array.from({ length: 12 }, (_, i) => ({ name: `Stop ${i}`, google_place_id: i === 3 ? null : `id${i}` }));
    const url = new URL(routeUrl(stops));
    expect(url.searchParams.get('waypoints').split('|')).toHaveLength(9);
    expect(url.searchParams.get('destination')).toMatch(/^Stop 9/);
    expect(url.searchParams.has('waypoint_place_ids')).toBe(false);
    expect(url.searchParams.get('destination_place_id')).toBe('id9');
    expect(routeUrl([])).toBeNull();
  });

  it('opens on the tab in the address, then the one last used, then the plan', () => {
    const store = (v) => ({ getItem: () => v });
    expect(initialTab('#book', store('explore'))).toBe('book');
    expect(initialTab('', store('explore'))).toBe('explore');
    expect(initialTab('#nonsense', store('also nonsense'))).toBe('plan');
  });

  it('opens on today during the trip, else the day last looked at', () => {
    const dates = ['2026-10-23', '2026-10-24'];
    expect(initialDay(dates, '2026-10-24', '2026-10-23')).toBe('2026-10-24');
    expect(initialDay(dates, '2026-10-18', '2026-10-24')).toBe('2026-10-24');
    expect(initialDay(dates, '2026-10-18', 'gone')).toBe('2026-10-23');
  });

  it('home’s zone first, then the busiest', () => {
    const zones = zonesOf([{ zone: 'Roma Norte' }, { zone: 'Roma Norte' }, { zone: 'Condesa (home)' }, { zone: 'Polanco' }]);
    expect(zones.map((z) => z.zone)).toEqual(['Condesa (home)', 'Roma Norte', 'Polanco']);
  });

  it('distances read as a walk when they are one', () => {
    expect(metersLabel(260)).toBe('260 m · 4 min walk');
    expect(metersLabel(1800)).toBe('1.8 km · 29 min walk');
    expect(metersLabel(3500)).toBe('3.5 km');
  });

  it('counts bookings by what Notion says, not by urgency', () => {
    const days = [{ stops: [{ booking_state: 'Booked' }, { booking_state: 'To book' }, { booking_state: 'No booking needed' }] }];
    expect(bookingProgress(days)).toEqual({ done: 1, total: 2 });
  });
});

describe('the research pass of 2026-10-22', () => {
  it('Explore filters on Good for, Open late and Michelin', () => {
    const places = [
      { id: 'a', name: 'A', tier: 'must', good_for: ['Dinner', 'Late night'], open_late: true, michelin: [] },
      { id: 'b', name: 'B', tier: 'must', good_for: ['Breakfast'], open_late: false, michelin: ['Bib Gourmand'] },
      { id: 'c', name: 'C', tier: 'must' },
    ];
    const ids = (f) => explorePlaces(places, { ...EXPLORE_DEFAULTS, scope: 'all', sort: 'az', ...f }).map((p) => p.id);
    expect(ids({ goodFor: 'Late night' })).toEqual(['a']);
    expect(ids({ openLate: true })).toEqual(['a']);
    expect(ids({ michelin: true })).toEqual(['b']);
    expect(ids({})).toEqual(['a', 'b', 'c']);
  });

  it('honors: Michelin as written, each 50 Best ranking as its own badge', () => {
    expect(honors({ michelin: ['★★'], fifty_best: "World's 50 Best Restaurants 2025 #3 · Latin America's 50 Best 2025 #7 (2025 = latest)" })
      .map((h) => h.label)).toEqual(['Michelin ★★', 'World’s 50 Best #3', 'Latin America’s 50 Best #7']);
    expect(honors({ michelin: ['Bib Gourmand'], fifty_best: '' }).map((h) => h.label)).toEqual(['Bib Gourmand']);
    expect(honors({ fifty_best: 'Listed, 51–100' }).map((h) => h.label)).toEqual(['50 Best']);
    expect(honors({})).toEqual([]);
  });

  it('closed days and holiday hours by date', () => {
    const p = { closed_days: ['10-26', '11-02'], hours: 'Tue-Sun 13:00-23:00', holiday_hours: 'Nov 1: 13:00-18:00' };
    expect(closedOn(p, '2026-10-26')).toBe(true);
    expect(closedOn(p, '2026-10-27')).toBe(false);
    expect(closedOn(p, null)).toBe(false);
    expect(hoursFor(p, '2026-11-01')).toEqual({ text: 'Nov 1: 13:00-18:00', holiday: true });
    expect(hoursFor(p, '2026-10-30')).toEqual({ text: 'Tue-Sun 13:00-23:00', holiday: false });
    expect(hoursFor({ ...p, holiday_hours: '' }, '2026-11-01').holiday).toBe(false);
  });

  it('a backup shows on an hours warning, or outdoors when rain is at even odds', () => {
    const s = (extra) => ({ backup: 'Plan B', setting: 'Indoor', hours_check: { state: 'open' }, ...extra });
    expect(needsBackup(s({ hours_check: { state: 'closed' } }), null)).toBe(true);
    expect(needsBackup(s({ setting: 'Outdoor' }), { rain: 50 })).toBe(true);
    expect(needsBackup(s({ setting: 'Outdoor' }), { rain: 49 })).toBe(false);
    expect(needsBackup(s({ setting: 'Mixed' }), { rain: 90 })).toBe(false);
    expect(needsBackup(s({ backup: '', hours_check: { state: 'warning' } }), null)).toBe(false);
  });

  it('durations read the way people say them', () => {
    expect([durationLabel(45), durationLabel(60), durationLabel(150), durationLabel(null)])
      .toEqual(['45 min', '1 h', '2 h 30 min', '']);
  });
});

describe('next is the next by the clock', () => {
  it('even when Notion\'s Order puts a later stop first', () => {
    // Mon Oct 26: Pulquería is order 3 at 2:45pm; Bellas Artes order 5 at 2pm.
    const day = { date: '2026-10-26', stops: [
      { id: 'p', name: 'Pulquería', starts: 885 },
      { id: 'b', name: 'Bellas Artes', starts: 840 },
    ] };
    const { next, minutesToNext } = nowAndNext([day], '2026-10-26', 830);
    expect(next.id).toBe('b');
    expect(minutesToNext).toBe(10);
  });
});

describe('a sync that brought nothing', () => {
  const none = { added: 0, changed: 0, removed: 0 };
  it('is nothing only when every source says so, and never on the first read', () => {
    expect(nothingChanged({ itinerary: none, places: none, days: none, stops: [], first: false })).toBe(true);
    expect(nothingChanged({ itinerary: none, places: none, days: { ...none, changed: 1 }, stops: [] })).toBe(false);
    expect(nothingChanged({ itinerary: none, first: true })).toBe(false);
    expect(nothingChanged(null)).toBe(false);
    expect(nothingChanged({ stops: [], first: false })).toBe(false);   // no sources at all: unknown
  });
});

describe('sentences, as the phone showed them', () => {
  it('does not cut after a lowercase abbreviation or inside a bracket (Oct 26)', () => {
    const warning = 'Most museums (incl. Bellas Artes) are closed Mondays. Food tour starts 11:00 sharp at the '
      + 'Bellas Artes main entrance, no late arrivals: leave Ciudadela by 10:40. Em already reconfirmed (WhatsApp, Oct 24).';
    expect(splitSentences(warning)).toEqual([
      'Most museums (incl. Bellas Artes) are closed Mondays.',
      'Food tour starts 11:00 sharp at the Bellas Artes main entrance, no late arrivals: leave Ciudadela by 10:40.',
      'Em already reconfirmed (WhatsApp, Oct 24).',
    ]);
    expect(splitSentences('Walk approx. Ten minutes. Then lunch.')).toEqual(['Walk approx. Ten minutes.', 'Then lunch.']);
    expect(splitSentences('Closed (renovation. Reopens Nov.) Go elsewhere.')).toEqual([
      'Closed (renovation. Reopens Nov.) Go elsewhere.']);
  });
});

