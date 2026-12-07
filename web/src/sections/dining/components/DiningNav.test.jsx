import { describe, expect, it } from 'vitest';
import { TABS } from './DiningNav.jsx';

describe('Date Night’s tabs', () => {
  it('puts Restaurants before Discoveries (2026-11-06)', () => {
    expect(TABS.map((t) => t.label)).toEqual(['Tracker', 'Board', 'Restaurants', 'Discoveries', 'Launch']);
  });
});
