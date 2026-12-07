/**
 * The page's big title in the bar once scrolled past (pageTitle.js): only
 * when it says more than the bar already does, and never a page's title on
 * the next page.
 */
import { act, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { saysMore, usePageTitle } from './pageTitle.js';

describe('saysMore', () => {
  it('a date or a city says more; the section name again does not', () => {
    expect(saysMore('Wed Oct 29', 'Today')).toBe(true);
    expect(saysMore('Mexico City', 'Trip')).toBe(true);
    expect(saysMore('The Recipe Box', 'Recipe Box')).toBe(false);
    expect(saysMore('Date Night', 'Date Night')).toBe(false);
    expect(saysMore('', 'Today')).toBe(false);
  });
});

describe('usePageTitle', () => {
  const real = globalThis.IntersectionObserver;
  afterEach(() => { globalThis.IntersectionObserver = real; });

  it('reports the heading once it has gone up under the bar', () => {
    let fire = null;
    globalThis.IntersectionObserver = class {
      constructor(cb) { fire = cb; }
      observe() {}
      disconnect() {}
    };
    function Probe() {
      const { title, past } = usePageTitle('/today');
      return <p data-testid="probe">{past ? `bar: ${title}` : 'page'}</p>;
    }
    render(<main id="main"><h1>Wed Oct 29</h1><Probe /></main>);
    expect(screen.getByTestId('probe')).toHaveTextContent('page');
    act(() => { fire([{ isIntersecting: false, boundingClientRect: { top: -40 } }]); });
    expect(screen.getByTestId('probe')).toHaveTextContent('bar: Wed Oct 29');
    act(() => { fire([{ isIntersecting: true, boundingClientRect: { top: 120 } }]); });
    expect(screen.getByTestId('probe')).toHaveTextContent('page');
  });
});
