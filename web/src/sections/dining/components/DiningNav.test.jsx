import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LaunchLink, PlacesSwitch, screenOf, tabOf, TABS } from './DiningNav.jsx';

describe('Date Night’s tabs', () => {
  it('are three: Discoveries and Launch are inside them (2027-01-01)', () => {
    expect(TABS.map((t) => t.label)).toEqual(['Tracker', 'Board', 'Restaurants']);
  });

  it.each([
    ['', '', ''],
    ['#tracker?night=2026-12-29', '', ''],
    ['#board?drop=12', '#board', '#board'],
    ['#launchpad', '#launchpad', '#board'],
    ['#launchpad?restaurant=12', '#launchpad', '#board'],
    ['#/admin', '#admin', '#admin'],
    ['#admin?discovery=4', '#admin', '#admin'],
    ['#discoveries', '#discoveries', '#admin'],
    ['#/discoveries', '#discoveries', '#admin'],
  ])('an old address still opens its screen: %s', (route, at, tab) => {
    expect(screenOf(route)).toBe(at);
    expect(tabOf(route)).toBe(tab);
  });
});

describe('the ways in', () => {
  it('the switch goes to the other list, and a second press on the one shown does nothing', () => {
    const go = vi.fn();
    render(<PlacesSwitch screen="#admin" go={go} />);
    fireEvent.click(screen.getByRole('button', { name: 'Your list', pressed: true }));
    expect(go).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Discoveries', pressed: false }));
    expect(go).toHaveBeenCalledWith('#discoveries');
  });

  it('Launch is a link to that restaurant’s countdown, and a plain tap switches the screen itself', () => {
    const go = vi.fn();
    render(<LaunchLink restaurantId={12} name="Torrisi" go={go} />);
    const link = screen.getByRole('link', { name: 'Launch countdown for Torrisi' });
    expect(link.getAttribute('href')).toBe('/dining#launchpad?restaurant=12');
    fireEvent.click(link);
    expect(go).toHaveBeenCalledWith('#launchpad?restaurant=12');
  });
});
