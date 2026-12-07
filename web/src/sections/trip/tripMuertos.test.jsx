/**
 * M5 (review 2026-11-11): Día de Muertos and Spanish were wired into every trip. A Paris trip on Oct 31 to Nov 2 said
 * "Día de Muertos hours unconfirmed" on every place, and the menu was read as Spanish. Both belong to the trip the
 * plan says is Mexico City's (`config.is_default`, apps/trip/plan.py).
 */
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import MenuCard from './MenuCard.jsx';
import { FxContext } from './money.js';
import { PlaceFacts } from './parts.jsx';
import { hoursFor, temperature, tripTabs } from './lib.js';
import { WeatherStrip } from './Guide.jsx';
import { MEXICO_CITY, TripConfigContext, fromPlan } from './tripConfig.js';

const PARIS = fromPlan({ is_default: false, city: 'Paris', currency: 'EUR', currency_word: 'euros', currency_symbol: '€', fx_quote: 'USD',
  home: { lat: 48.85, lon: 2.35, label: 'Le Marais' } });
const place = { id: 'p', name: 'Chez Paul', type: 'Restaurants', tier: 'must', score: 9, hours: 'Mon-Sat 12:00-22:00', holiday_hours: '' };

describe('the config says whether a trip is Mexico City’s', () => {
  it('is Mexico City’s without a config, and for the default trip, and not for another', () => {
    expect(MEXICO_CITY.isDefault).toBe(true);
    expect(fromPlan({ is_default: true, currency: 'MXN' }).isDefault).toBe(true);
    expect(PARIS.isDefault).toBe(false);
  });
});

describe('Día de Muertos hours', () => {
  const facts = (config, date) => render(<TripConfigContext.Provider value={config}><PlaceFacts place={place} date={date} /></TripConfigContext.Provider>);

  it('are said on Oct 31 to Nov 2 for Mexico City, as before', () => {
    facts(MEXICO_CITY, '2026-11-01');
    expect(screen.getByText('Día de Muertos hours unconfirmed')).toBeInTheDocument();
  });

  it('are not said for a Paris trip on the same days', () => {
    facts(PARIS, '2026-11-01');
    expect(screen.queryByText(/Día de Muertos/)).toBeNull();
  });

  it('are not the hours shown for another trip, even when a place carries holiday hours', () => {
    const p = { ...place, holiday_hours: 'Sat Oct 31 13:00–18:00' };
    expect(hoursFor(p, '2026-10-31').holiday).toBe(true);                     // Mexico City's, as before
    expect(hoursFor(p, '2026-10-31', false)).toEqual({ text: p.hours, holiday: false });
  });
});

describe('the menu reader', () => {
  const READ = { model: 'm', read_at: '2026-10-25T20:00:00Z', items: [{ original: 'Tacos al pastor', english: 'Pork tacos', price: 85, section: 'Tacos', ask: '' }] };
  const read = async (config, fx) => {
    globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => READ, headers: { get: () => 'application/json' } }));
    render(<TripConfigContext.Provider value={config}><FxContext.Provider value={fx}><MenuCard /></FxContext.Provider></TripConfigContext.Provider>);
    await userEvent.upload(screen.getByLabelText('A photo of the menu'), new File(['x'], 'm.jpg', { type: 'image/jpeg' }));
    return screen.findByText('Tacos al pastor');
  };

  it('marks the dishes as Spanish for Mexico City, and does not for another trip', async () => {
    expect((await read(MEXICO_CITY, { rate: 0.05, symbol: 'MX$', quote: 'US$' })).getAttribute('lang')).toBe('es');
  });

  it('leaves the language of a Paris menu unmarked, rather than reading French in a Spanish voice', async () => {
    expect((await read(PARIS, { rate: 1.08, symbol: '€', quote: 'US$' })).getAttribute('lang')).toBeNull();
  });

  it('says the prices are read in the trip’s own reading money, not always dollars', async () => {
    await read({ ...PARIS }, { rate: 0.85, symbol: '€', quote: 'GBP' });
    expect(screen.getByText(/each price in GBP/)).toBeInTheDocument();
  });
});

// Review 2026-11-13 (#20): the Muertos tab showed for every trip, and the °C / °F setting did nothing.
describe('the Muertos tab', () => {
  const ids = (config, guide) => tripTabs(config, guide).map((t) => t.id);

  it('is there for Mexico City, and with no config (an older server)', () => {
    expect(ids({ is_default: true, muertos: true }, {})).toContain('muertos');
    expect(ids(undefined, {})).toContain('muertos');
  });

  it('is not there for a Paris trip', () => {
    expect(ids({ is_default: false, muertos: false }, { muertos: [] })).not.toContain('muertos');
    expect(ids({ is_default: false, muertos: false }, { muertos: [] })).toEqual(['plan', 'explore', 'book', 'more']);
  });

  it('is there for another trip the plan says Día de Muertos belongs to, or whose Notion has its events', () => {
    expect(ids({ is_default: false, muertos: true }, {})).toContain('muertos');
    expect(ids({ is_default: false, muertos: false }, { muertos: [{ name: 'Desfile' }] })).toContain('muertos');
  });

  it('follows the plan’s word in the trip’s config', () => {
    expect(fromPlan({ is_default: false, muertos: true }).muertos).toBe(true);
    expect(fromPlan({ is_default: false }).muertos).toBe(false);
    expect(fromPlan({ is_default: true }).muertos).toBe(true);
  });
});

describe('temperatures in the trip’s units', () => {
  it('turns Notion’s °F into °C on a metric trip and leaves °F alone otherwise', () => {
    expect(temperature(68, 'metric')).toBe('20°C');
    expect(temperature(50, 'metric')).toBe('10°C');
    expect(temperature(68, 'imperial')).toBe('68°F');
    expect(temperature(68, null)).toBe('68°F');
    expect(temperature(undefined, 'metric')).toBe('');
  });

  it('shows the day’s high and low in °C for a metric trip', () => {
    const strip = (config) => render(<TripConfigContext.Provider value={config}><WeatherStrip weather={{ high: 77, low: 59, rain: 10 }} /></TripConfigContext.Provider>);
    strip({ ...PARIS, units: 'metric' });
    expect(screen.getByText('25°C / 15°C')).toBeInTheDocument();
  });

  it('keeps Mexico City in °F', () => {
    render(<TripConfigContext.Provider value={MEXICO_CITY}><WeatherStrip weather={{ high: 77, low: 59 }} /></TripConfigContext.Provider>);
    expect(screen.getByText('77°F / 59°F')).toBeInTheDocument();
  });
});
