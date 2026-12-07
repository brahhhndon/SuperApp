/**
 * What the research pass checked about a place (Places: Payment, Walk-in,
 * Order this, Holiday hours, Verified, Verify notes): the chips, the
 * Día de Muertos line, and the two Explore filters built on them.
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { explorePlaces, isMuertosDay, needsLook, placeFacts } from './lib.js';
import { PlaceFacts } from './parts.jsx';

const base = { id: 'p', name: 'Place', type: 'Restaurants', tier: 'must', score: 9 };

describe('placeFacts', () => {
  it('says how to pay and whether to book, and nothing for Unknown', () => {
    expect(placeFacts({ ...base, payment: 'Cash only', walk_in: 'Walk-in only' }).map((f) => f.label))
      .toEqual(['Cash only', 'Walk-in only']);
    expect(placeFacts({ ...base, payment: 'Cards (cash preferred)', walk_in: 'Either' }).map((f) => f.label))
      .toEqual(['Cards, cash preferred', 'Walk in or book']);
    // The server turns "Unknown" into null; a literal one is shown as nothing too.
    expect(placeFacts({ ...base, payment: null, walk_in: 'Unknown' })).toEqual([]);
  });

  it('a checked sight with no Payment is free; an unchecked one says nothing', () => {
    const sight = { ...base, type: 'Sights & museums', payment: null };
    expect(placeFacts({ ...sight, verified: '2026-10-21' }).map((f) => f.label)).toEqual(['Free']);
    expect(placeFacts(sight)).toEqual([]);
    expect(placeFacts({ ...base, payment: null, verified: '2026-10-21' })).toEqual([]);
  });
});

describe('Día de Muertos hours', () => {
  it('are for Oct 31, Nov 1 and Nov 2 only', () => {
    expect(['2026-10-30', '2026-10-31', '2026-11-01', '2026-11-02', '2026-11-03'].map(isMuertosDay))
      .toEqual([false, true, true, true, false]);
  });

  it('show when set, and say unconfirmed when not — never "regular hours"', () => {
    const { rerender } = render(<PlaceFacts place={{ ...base, holiday_hours: 'Sat Oct 31 13:00–18:00; closed Nov 2' }} date="2026-11-01" />);
    expect(screen.getByText('Sat Oct 31 1:00pm–6:00pm; closed Nov 2')).toBeInTheDocument();
    rerender(<PlaceFacts place={{ ...base, holiday_hours: '' }} date="2026-11-02" />);
    expect(screen.getByText('Día de Muertos hours unconfirmed')).toBeInTheDocument();
    rerender(<PlaceFacts place={{ ...base, holiday_hours: '' }} date="2026-10-27" />);
    expect(screen.queryByText(/Día de Muertos/)).toBeNull();
  });

  it('what to order shows on its own', () => {
    render(<PlaceFacts place={{ ...base, order_this: 'Tuna tostadas; pavlova' }} date="2026-10-27" />);
    expect(screen.getByText('Tuna tostadas; pavlova')).toBeInTheDocument();
  });
});

describe('Explore: Cash only and No reservations', () => {
  const places = [
    { ...base, id: 'a', name: 'Taquería', payment: 'Cash only', walk_in: 'Walk-in only' },
    { ...base, id: 'b', name: 'Bistro', payment: 'Cards', walk_in: 'Book ahead' },
    { ...base, id: 'c', name: 'Cantina', payment: 'Cash only', walk_in: 'Either' },
  ];
  it('narrow to what the research says', () => {
    expect(explorePlaces(places, { scope: 'all', cashOnly: true }).map((p) => p.id).sort()).toEqual(['a', 'c']);
    expect(explorePlaces(places, { scope: 'all', walkInOnly: true }).map((p) => p.id)).toEqual(['a']);
  });
});

describe('Explore: Needs a look', () => {
  it('finds what the notes flag, not a schedule that mentions a closed day', () => {
    const notes = (verify_notes) => ({ ...base, verify_notes });
    expect(needsLook(notes('ERROR: Booking link page says Not available on OpenTable (Oct 21 2026).'))).toBe(true);
    expect(needsLook(notes('Closed for good per Google (May 2026).'))).toBe(true);
    expect(needsLook(notes('Moved to Álvaro Obregón 120 in 2025.'))).toBe(true);
    expect(needsLook(notes('Possible duplicate of Cocina la Abuela.'))).toBe(true);
    expect(needsLook(notes('Hours: Mon–Sat 14:00–21:30, Closed: Sun (matches).'))).toBe(false);
    expect(needsLook(notes(''))).toBe(false);
    const places = [notes('Possible duplicate of X'), { ...notes('fine'), id: 'q' }];
    expect(explorePlaces(places, { scope: 'all', needsLook: true }).map((p) => p.verify_notes)).toEqual(['Possible duplicate of X']);
  });
});
