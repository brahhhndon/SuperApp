import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useLocation } from 'react-router';
import diningBoardFixture from '../test/fixtures/dining-board.json';
import LivePill, { LivePillView, sortTimersSoonest } from './LivePill.jsx';
import HandoffHost, { HandoffToastView, clientId, deviceLabel, sendHandoff } from './Handoff.jsx';
import { __testing as clockTesting } from './store/clock.js';
import { __testing as liveTesting, setLiveDrop } from './store/live.js';
import { __testing as timersTesting, startTimer } from './store/timers.js';

describe('Wave A: LivePill and Handoff', () => {
  afterEach(() => {
    vi.useRealTimers();
    cleanup();
    timersTesting.reset();
    liveTesting.reset();
    clockTesting.reset();
    vi.restoreAllMocks();
  });

  it('LivePillView renders nothing when idle and shows timer controls when expanded', async () => {
    const { container } = render(<LivePillView mode="idle" />);
    expect(container.firstChild).toBeNull();

    const onAddMinute = vi.fn();
    const onStop = vi.fn();
    const onClose = vi.fn();
    render(
      <LivePillView
        mode="timer"
        label="Pasta"
        clock="08:15"
        expanded
        timers={[{ id: 't1', name: 'Pasta', endsAt: 500_000, done: false }]}
        nowMs={5000}
        onClose={onClose}
        onAddMinute={onAddMinute}
        onStop={onStop}
      />,
    );

    expect(screen.getByRole('button', { name: 'Pasta 08:15' })).toBeInTheDocument();
    expect(await screen.findByRole('dialog', { name: 'Live activity' })).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: '+1 min for Pasta' }));
    expect(onAddMinute).toHaveBeenCalledWith('t1');
    fireEvent.click(screen.getByRole('button', { name: 'Stop Pasta' }));
    expect(onStop).toHaveBeenCalledWith('t1');

    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });

  it('LivePillView navigates to Drop Mode using real board key from server fixture', async () => {
    const onOpenRoute = vi.fn();
    const drop = diningBoardFixture.next;
    expect(drop.key).toBeTruthy();

    render(
      <LivePillView
        mode="drop"
        label={drop.restaurant_name}
        clock="05:00"
        expanded
        drop={drop}
        onOpenRoute={onOpenRoute}
      />,
    );

    await screen.findByRole('dialog', { name: 'Live activity' });
    fireEvent.click(screen.getByRole('button', { name: 'Open Drop Mode' }));
    expect(onOpenRoute).toHaveBeenCalledWith(`/dining#board?drop=${encodeURIComponent(drop.key)}`);
  });

  it('sortTimersSoonest leads with the soonest timer and LivePill does not poll /api/home', () => {
    const nowMs = Date.now();
    const ordered = sortTimersSoonest([
      { id: 'slow', name: 'Roast', endsAt: nowMs + 900_000, done: false },
      { id: 'soon', name: 'Sauce', endsAt: nowMs + 120_000, done: false },
    ], nowMs);
    expect(ordered.map((t) => t.id)).toEqual(['soon', 'slow']);

    const fetchSpy = vi.fn().mockResolvedValue({ ok: true, json: async () => diningBoardFixture });
    vi.stubGlobal('fetch', fetchSpy);
    setLiveDrop(diningBoardFixture.next);
    startTimer({ name: 'Roast', seconds: 900, at: nowMs });
    startTimer({ name: 'Sauce', seconds: 120, at: nowMs });

    render(
      <MemoryRouter initialEntries={['/today']}>
        <LivePill />
      </MemoryRouter>,
    );

    const trigger = screen.getByRole('button', { name: '2 timers 2:00' });
    expect(trigger).toBeInTheDocument();
    expect(fetchSpy.mock.calls.some(([url]) => String(url).includes('/api/home'))).toBe(false);
  });

  it('HandoffHost never auto-navigates and navigates only when Open is clicked', async () => {
    function PathProbe() {
      const loc = useLocation();
      return <span data-testid="path-probe">{`${loc.pathname}${loc.hash}`}</span>;
    }

    render(
      <MemoryRouter initialEntries={['/today']}>
        <PathProbe />
        <HandoffHost />
      </MemoryRouter>,
    );

    // Ignore events from the same tab client_id.
    act(() => {
      window.dispatchEvent(new CustomEvent('superapp:handoff', {
        detail: { client_id: clientId(), path: '/kitchen', title: 'Recipe Box' },
      }));
    });
    expect(screen.queryByRole('status')).toBeNull();
    expect(screen.getByTestId('path-probe')).toHaveTextContent('/today');

    // Remote handoff never auto-navigates even when nothing is focused; shows toast with Open.
    act(() => {
      window.dispatchEvent(new CustomEvent('superapp:handoff', {
        detail: { client_id: 'other-tab', path: '/dining#board', title: 'Airport Board', device: 'iPhone' },
      }));
    });
    expect(screen.getByRole('status')).toHaveTextContent('From your iPhone: Airport Board');
    expect(screen.getByTestId('path-probe')).toHaveTextContent('/today');

    fireEvent.click(screen.getByRole('button', { name: 'Open' }));
    expect(screen.getByTestId('path-probe')).toHaveTextContent('/dining#board');

    // sendHandoff surfaces feedback on success and failure.
    const okFetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ok: true, hid: 1 }) });
    vi.stubGlobal('fetch', okFetch);
    await act(async () => {
      await sendHandoff({ path: '/today', title: 'Today' });
    });
    expect(screen.getByRole('status')).toHaveTextContent('Sent to your other screen');

    const failFetch = vi.fn().mockResolvedValue({ ok: false, status: 500 });
    vi.stubGlobal('fetch', failFetch);
    await act(async () => {
      await sendHandoff({ path: '/today', title: 'Today' });
    });
    expect(screen.getByRole('status')).toHaveTextContent('Could not send screen');
  });

  it('LivePill closes on first trigger click and returns focus on Escape (U1)', async () => {
    const nowMs = Date.now();
    startTimer({ name: 'Bread', seconds: 300, at: nowMs });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ next: null }) }));

    render(
      <MemoryRouter initialEntries={['/today']}>
        <LivePill />
      </MemoryRouter>,
    );

    const trigger = screen.getByRole('button', { name: 'Bread 5:00' });
    trigger.focus();
    fireEvent.click(trigger);
    expect(await screen.findByRole('dialog', { name: 'Live activity' })).toBeInTheDocument();
    expect(trigger).toHaveAttribute('aria-expanded', 'true');

    // Second click on the trigger closes the popup on the first tap without re-opening.
    fireEvent.mouseDown(trigger);
    fireEvent.pointerDown(trigger);
    fireEvent.click(trigger);
    expect(screen.queryByRole('dialog', { name: 'Live activity' })).toBeNull();
    expect(trigger).toHaveAttribute('aria-expanded', 'false');

    // Re-open, move focus inside, and press Escape: focus returns to trigger.
    fireEvent.click(trigger);
    const addBtn = await screen.findByRole('button', { name: '+1 min for Bread' });
    addBtn.focus();
    expect(document.activeElement).toBe(addBtn);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog', { name: 'Live activity' })).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it('LivePill stays idle without ticking a 1s clock when drop is >30 min away, and wakes up at threshold (N1)', () => {
    vi.useFakeTimers();
    const t0 = Date.UTC(2026, 10, 20, 14, 0, 0);
    vi.setSystemTime(t0);
    clockTesting.reset();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ next: null }) }));

    // 45 minutes out: outside the 30-min drop window.
    setLiveDrop({
      key: 'distant-drop',
      restaurant_name: 'Tatiana',
      drop_at_utc: new Date(t0 + 45 * 60_000).toISOString(),
    });

    render(
      <MemoryRouter initialEntries={['/today']}>
        <LivePill />
      </MemoryRouter>,
    );

    expect(screen.queryByRole('button')).toBeNull();
    expect(clockTesting.running()).toBe(false);
    expect(vi.getTimerCount()).toBeGreaterThan(0);

    act(() => { vi.advanceTimersByTime(10_000); });
    expect(clockTesting.running()).toBe(false);

    // Advance into the 30-min drop window (15m + 50ms wakeup fires): pill appears and clock starts.
    act(() => { vi.advanceTimersByTime(15 * 60_000 + 100); });
    act(() => { vi.advanceTimersByTime(1000); });
    expect(clockTesting.running()).toBe(true);
    expect(screen.getByRole('button', { name: /Tatiana/ })).toBeInTheDocument();
  });

  it('deviceLabel distinguishes iPhone, iPad, and Mac (H4)', () => {
    expect(deviceLabel({ userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)' }, { matchMedia: () => ({ matches: true }) })).toBe('iPhone');
    expect(deviceLabel({ userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', maxTouchPoints: 5 }, { matchMedia: () => ({ matches: false }), innerWidth: 834, innerHeight: 1194 })).toBe('iPad');
    expect(deviceLabel({ userAgent: 'Mozilla/5.0 (iPad; CPU OS 18_0)' }, { matchMedia: () => ({ matches: false }), innerWidth: 834, innerHeight: 1194 })).toBe('iPad');
    expect(deviceLabel({ userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)', maxTouchPoints: 0 }, { matchMedia: () => ({ matches: true }) })).toBe('Mac');
  });

  it('HandoffToastView formats cleanly', () => {
    const onDismiss = vi.fn();
    render(<HandoffToastView pending={{ path: '/trip', title: 'Mexico City' }} onDismiss={onDismiss} />);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(onDismiss).toHaveBeenCalled();
  });
});
