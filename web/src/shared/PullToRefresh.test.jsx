/**
 * Pull to refresh, shared since Oct 26 (Today, Date Night, the trip): a pull
 * from the top past the threshold refreshes once on release; a short pull or
 * one that starts below the top does not.
 */
import { act, fireEvent, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import PullToRefresh from './PullToRefresh.jsx';
import { PULL_THRESHOLD } from './pull.js';

const touch = (type, y) => fireEvent[type](window, { touches: type === 'touchEnd' ? [] : [{ clientY: y }] });

afterEach(() => { window.scrollY = 0; });

describe('PullToRefresh', () => {
  it('refreshes once on release after a long enough pull, saying so as it goes', () => {
    const onRefresh = vi.fn();
    const { container } = render(<PullToRefresh onRefresh={onRefresh} />);
    act(() => { touch('touchStart', 100); touch('touchMove', 100 + PULL_THRESHOLD * 2 + 10); });
    expect(container.textContent).toBe('Release to refresh');
    act(() => touch('touchEnd'));
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(container.textContent).toBe('');
  });

  it('a short pull does nothing', () => {
    const onRefresh = vi.fn();
    const { container } = render(<PullToRefresh onRefresh={onRefresh} />);
    act(() => { touch('touchStart', 100); touch('touchMove', 130); });
    expect(container.textContent).toBe('Pull to refresh');
    act(() => touch('touchEnd'));
    expect(onRefresh).not.toHaveBeenCalled();
  });

  it('a pull that starts below the top of the page is a scroll', () => {
    const onRefresh = vi.fn();
    window.scrollY = 300;
    render(<PullToRefresh onRefresh={onRefresh} />);
    act(() => { touch('touchStart', 100); touch('touchMove', 400); touch('touchEnd'); });
    expect(onRefresh).not.toHaveBeenCalled();
  });
});
