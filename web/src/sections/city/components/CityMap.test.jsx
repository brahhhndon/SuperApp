/**
 * The map screen in jsdom, with the map wrapper faked (mapEngine.js is the
 * only file that touches MapLibre): which pins it draws, what a tap opens,
 * the venues it asks the server to place, and "Near me" asking for a
 * location only when tapped.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const engine = vi.hoisted(() => ({ last: null, options: null }));
vi.mock('./mapEngine.js', () => ({
  createMap: (container, options) => {
    engine.options = options;
    engine.last = { setPins: vi.fn(), fit: vi.fn(), showMe: vi.fn(), destroy: vi.fn(), resize: vi.fn() };
    return engine.last;
  },
}));

const located = vi.hoisted(() => ({ calls: [], answers: [] }));
vi.mock('../api.js', () => ({
  locateVenues: vi.fn(async (venues) => {
    located.calls.push(venues);
    return located.answers.shift() || { pins: venues.map(() => null), pending: 0 };
  }),
}));

const { default: CityMap } = await import('./CityMap.jsx');

const ev = (title, over = {}) => ({ title, event_key: `k-${title}`, venue: 'Elsewhere', address: '', category: 'Music', ...over });

beforeEach(() => { located.calls.length = 0; located.answers.length = 0; });
afterEach(() => { vi.useRealTimers(); delete globalThis.navigator.geolocation; });

describe('the map screen', () => {
  it('draws one pin per place, frames them, and opens a place’s events', () => {
    const onPick = vi.fn();
    const events = [
      ev('A', { lat: 40.7066, lon: -73.9232 }), ev('B', { lat: 40.7066, lon: -73.9232 }),
      ev('C', { venue: 'Bell House', lat: 40.6735, lon: -73.9916 }),
    ];
    render(<CityMap events={events} onPick={onPick} me={null} onMe={() => {}} />);
    const drawn = engine.last.setPins.mock.calls.at(-1)[0];
    expect(drawn.features).toHaveLength(2);
    expect(engine.last.fit).toHaveBeenCalledWith([[-73.9916, 40.6735], [-73.9232, 40.7066]]);
    act(() => engine.options.onPick(drawn.features[0].properties.id));
    expect(onPick.mock.calls[0][0].map((e) => e.title)).toEqual(['A', 'B']);
    expect(screen.getByText(/3 of 3 on the map/)).toBeInTheDocument();
    expect(located.calls).toEqual([]);          // nothing to place
  });

  it('asks the server to place the rest, and again while it is still looking', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    located.answers.push(
      { pins: [null], pending: 1 },
      { pins: [{ lat: 40.7191, lon: -73.9504, origin: 'osm' }], pending: 0 },
    );
    render(<CityMap events={[ev('Union', { venue: 'Union Pool' }), ev('Gone', { venue: 'Gone', geo: 'none' })]}
      onPick={() => {}} me={null} onMe={() => {}} />);
    await waitFor(() => expect(located.calls).toHaveLength(1));
    expect(located.calls[0]).toEqual([{ venue: 'Union Pool', address: '' }]);
    expect(await screen.findByText(/placing more/)).toBeInTheDocument();
    await act(async () => { vi.advanceTimersByTime(5000); });
    await waitFor(() => expect(located.calls).toHaveLength(2));
    await waitFor(() => expect(screen.getByText(/1 of 2 on the map · 1 without a place/)).toBeInTheDocument());
    expect(engine.last.setPins.mock.calls.at(-1)[0].features).toHaveLength(1);
  });

  it('stops asking after a few tries', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    for (let i = 0; i < 10; i += 1) located.answers.push({ pins: [null], pending: 3 });
    render(<CityMap events={[ev('X', { venue: 'Somewhere' })]} onPick={() => {}} me={null} onMe={() => {}} />);
    for (let i = 0; i < 6; i += 1) await act(async () => { vi.advanceTimersByTime(5000); });
    expect(located.calls).toHaveLength(4);       // the first ask and three more
  });

  it('asks where you are only when Near me is tapped', async () => {
    const getCurrentPosition = vi.fn((ok) => ok({ coords: { latitude: 40.6782, longitude: -73.9442 } }));
    globalThis.navigator.geolocation = { getCurrentPosition };
    const onMe = vi.fn();
    const { rerender } = render(<CityMap events={[ev('Near', { lat: 40.68, lon: -73.945 })]} onPick={() => {}} me={null} onMe={onMe} />);
    expect(getCurrentPosition).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: /near me/i }));
    expect(getCurrentPosition).toHaveBeenCalledTimes(1);
    expect(onMe).toHaveBeenCalledWith([-73.9442, 40.6782]);
    expect(engine.last.showMe).toHaveBeenCalledWith([-73.9442, 40.6782]);
    rerender(<CityMap events={[ev('Near', { lat: 40.68, lon: -73.945 })]} onPick={() => {}} me={[-73.9442, 40.6782]} onMe={onMe} />);
    expect(screen.getByText(/1 within a mile of you/)).toBeInTheDocument();
  });

  it('says so when the location is refused', () => {
    globalThis.navigator.geolocation = { getCurrentPosition: (_ok, fail) => fail({ code: 1 }) };
    render(<CityMap events={[]} onPick={() => {}} me={null} onMe={() => {}} />);
    fireEvent.click(screen.getByRole('button', { name: /near me/i }));
    expect(screen.getByRole('status')).toHaveTextContent(/Couldn’t find where you are/);
  });
});
