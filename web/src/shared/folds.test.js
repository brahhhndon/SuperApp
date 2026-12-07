import { renderHook, act } from '@testing-library/react';
import { resetFolds, useFold } from './folds.js';

describe('folds', () => {
  beforeEach(() => {
    globalThis.localStorage.clear();
    resetFolds();
  });

  it('brings Trip\'s folds from before they were shared, once', () => {
    // What a phone that folded Trip's cards before 2026-10-28 has stored.
    globalThis.localStorage.setItem('trip.folded.v1', JSON.stringify({ reminders: true, around: false }));
    const { result } = renderHook(() => [useFold('trip:reminders')[0], useFold('trip:around')[0], useFold('trip:events')[0]]);
    expect(result.current).toEqual([false, true, true]);
  });

  it('remembers a fold under its own key, and the shared map wins over Trip\'s old one', () => {
    globalThis.localStorage.setItem('trip.folded.v1', JSON.stringify({ reminders: true }));
    const { result } = renderHook(() => useFold('trip:reminders'));
    expect(result.current[0]).toBe(false);
    act(() => result.current[1]());
    expect(result.current[0]).toBe(true);
    expect(JSON.parse(globalThis.localStorage.getItem('superapp.folded.v1'))).toEqual({ 'trip:reminders': false });
  });

  it('opens by default, or folded when asked, until the reader decides', () => {
    const { result } = renderHook(() => [useFold('dining:alarms', false), useFold('today:trip')]);
    expect(result.current[0][0]).toBe(false);
    expect(result.current[1][0]).toBe(true);
    act(() => result.current[0][1]());
    expect(result.current[0][0]).toBe(true);
  });

  it('works without storage', () => {
    const real = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
    Object.defineProperty(globalThis, 'localStorage', { configurable: true, get() { throw new Error('blocked'); } });
    try {
      resetFolds();
      const { result } = renderHook(() => useFold('career:contact'));
      act(() => result.current[1]());
      expect(result.current[0]).toBe(false);
    } finally {
      Object.defineProperty(globalThis, 'localStorage', real);
    }
  });
});
