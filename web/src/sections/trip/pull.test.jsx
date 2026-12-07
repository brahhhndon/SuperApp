import { act, fireEvent, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { usePullToRefresh } from './pull.js';

describe('pull to refresh', () => {
  it('refreshes once on release past the threshold, from the top of the page', () => {
    const refresh = vi.fn();
    const { result } = renderHook(() => usePullToRefresh(refresh, { threshold: 60 }));
    act(() => { fireEvent.touchStart(globalThis, { touches: [{ clientY: 100 }] }); });
    act(() => { fireEvent.touchMove(globalThis, { touches: [{ clientY: 160 }] }); });
    expect(result.current.pull).toBe(30);           // damped by half, not ready yet
    expect(result.current.ready).toBe(false);
    act(() => { fireEvent.touchMove(globalThis, { touches: [{ clientY: 260 }] }); });
    expect(result.current).toEqual({ pull: 60, ready: true });
    act(() => { fireEvent.touchEnd(globalThis); });
    expect(refresh).toHaveBeenCalledTimes(1);
    expect(result.current.pull).toBe(0);
  });

  it('a short pull, or one from mid-page, does nothing', () => {
    const refresh = vi.fn();
    renderHook(() => usePullToRefresh(refresh, { threshold: 60 }));
    act(() => { fireEvent.touchStart(globalThis, { touches: [{ clientY: 100 }] }); });
    act(() => { fireEvent.touchMove(globalThis, { touches: [{ clientY: 150 }] }); });
    act(() => { fireEvent.touchEnd(globalThis); });
    globalThis.scrollY = 300;
    act(() => { fireEvent.touchStart(globalThis, { touches: [{ clientY: 100 }] }); });
    act(() => { fireEvent.touchMove(globalThis, { touches: [{ clientY: 400 }] }); });
    act(() => { fireEvent.touchEnd(globalThis); });
    globalThis.scrollY = 0;
    expect(refresh).not.toHaveBeenCalled();
  });

  it('is off while a refresh is running', () => {
    const refresh = vi.fn();
    renderHook(() => usePullToRefresh(refresh, { threshold: 60, enabled: false }));
    act(() => { fireEvent.touchStart(globalThis, { touches: [{ clientY: 100 }] }); });
    act(() => { fireEvent.touchMove(globalThis, { touches: [{ clientY: 400 }] }); });
    act(() => { fireEvent.touchEnd(globalThis); });
    expect(refresh).not.toHaveBeenCalled();
  });
});
