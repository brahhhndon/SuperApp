/**
 * Alerts in the Display menu (phase 2.8): on and off for this device, which
 * kinds come (kept by the server per subscription), and a test.
 */
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const push = vi.hoisted(() => ({
  support: vi.fn(() => ({ ok: true })),
  prefs: vi.fn(),
  enable: vi.fn(async () => ({})),
  disable: vi.fn(async () => true),
  sendTest: vi.fn(async () => ({ sent: 1 })),
}));
vi.mock('./push.js', () => push);

const { default: AlertSettings } = await import('./AlertSettings.jsx');

const ON = {
  brief: 'on', releases: 'both', timers: 'on', trip: 'on', follows: 'on',
  needs_bills: 'on', needs_charges: 'on', needs_recurring: 'on', needs_pace: 'on', needs_banks: 'on', needs_sync: 'on',
  quiet: '22-8',
};

beforeEach(() => {
  Object.values(push).forEach((fn) => fn.mockClear());
  push.support.mockReturnValue({ ok: true });
});

describe('alerts on this device', () => {
  it('says how to get them where they cannot come yet', () => {
    push.support.mockReturnValue({ ok: false, how: 'On an iPhone, alerts need the app on the Home Screen.' });
    render(<AlertSettings />);
    expect(screen.getByText(/Home Screen/)).toBeInTheDocument();
    expect(push.prefs).not.toHaveBeenCalled();
  });

  it('offers to turn them on, then shows the kinds', async () => {
    push.prefs.mockResolvedValueOnce(null).mockResolvedValue(ON);
    const user = userEvent.setup();
    render(<AlertSettings />);
    await user.click(await screen.findByRole('button', { name: 'Turn on alerts' }));
    expect(push.enable).toHaveBeenCalled();
    expect(await screen.findByRole('radiogroup', { name: 'Trip days' })).toBeInTheDocument();
    expect(screen.getByRole('status')).toHaveTextContent('Alerts are on');
  });

  it('a kind switched off is sent to the server, and its answer shown', async () => {
    push.prefs.mockResolvedValue(ON);
    const user = userEvent.setup();
    render(<AlertSettings />);
    const releases = await screen.findByRole('radiogroup', { name: 'Table releases' });
    push.prefs.mockResolvedValue({ ...ON, releases: 'off' });
    await user.click(within(releases).getByRole('radio', { name: 'Off' }));
    expect(push.prefs).toHaveBeenCalledWith({ releases: 'off' });
    await waitFor(() => expect(within(releases).getByRole('radio', { name: 'Off' })).toHaveAttribute('aria-checked', 'true'));
  });

  it('offers the last call alone, now that the server sends it', async () => {
    push.prefs.mockResolvedValue({ ...ON, releases: 't2' });
    const user = userEvent.setup();
    render(<AlertSettings />);
    const releases = await screen.findByRole('radiogroup', { name: 'Table releases' });
    expect(within(releases).getByRole('radio', { name: 'T−2 only' })).toHaveAttribute('aria-checked', 'true');
    expect(within(releases).getByRole('radio', { name: 'Both' })).toHaveAttribute('aria-checked', 'false');
    expect(within(releases.parentElement).getByText(/15 minutes and 2 minutes before/)).toBeInTheDocument();
    push.prefs.mockResolvedValue(ON);
    await user.click(within(releases).getByRole('radio', { name: 'Both' }));
    expect(push.prefs).toHaveBeenCalledWith({ releases: 'both' });
  });

  it('a refused change puts back what the server has, and says why', async () => {
    push.prefs.mockResolvedValue(ON);
    const user = userEvent.setup();
    render(<AlertSettings />);
    const trip = await screen.findByRole('radiogroup', { name: 'Trip days' });
    push.prefs.mockImplementation(async (changes) => {
      if (changes) throw new Error('No connection. Try again when you’re back online.');
      return ON;
    });
    await user.click(within(trip).getByRole('radio', { name: 'Off' }));
    await waitFor(() => expect(within(trip).getByRole('radio', { name: 'On' })).toHaveAttribute('aria-checked', 'true'));
    expect(screen.getByRole('status')).toHaveTextContent('No connection');
  });

  it('sends a test, and turns off', async () => {
    push.prefs.mockResolvedValue(ON);
    const user = userEvent.setup();
    render(<AlertSettings />);
    await user.click(await screen.findByRole('button', { name: 'Send a test' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Sent');
    await user.click(screen.getByRole('button', { name: 'Turn off' }));
    expect(await screen.findByRole('button', { name: 'Turn on alerts' })).toBeInTheDocument();
  });

  it('Needs you comes in kinds, each a switch, and says what the lock screen shows (X4)', async () => {
    push.prefs.mockResolvedValue(ON);
    const user = userEvent.setup();
    render(<AlertSettings />);
    const needs = await screen.findByRole('group', { name: 'Needs you' });
    const charges = within(needs).getByRole('button', { name: 'Charges' });
    expect(charges).toHaveAttribute('aria-pressed', 'true');
    expect(within(needs).getByText(/names no shop, person or amount/)).toBeInTheDocument();
    push.prefs.mockResolvedValue({ ...ON, needs_charges: 'off' });
    await user.click(charges);
    expect(push.prefs).toHaveBeenCalledWith({ needs_charges: 'off' });
    // The switch shows its new state at once and stays disabled until the server answers: waited for
    // both, or the next tap lands on a disabled button (the late-effects run, Nov 20).
    await waitFor(() => {
      const now = within(needs).getByRole('button', { name: 'Charges' });
      expect(now).toHaveAttribute('aria-pressed', 'false');
      expect(now).toBeEnabled();
    });
    push.prefs.mockResolvedValue(ON);
    await user.click(within(needs).getByRole('button', { name: 'Charges' }));
    expect(push.prefs).toHaveBeenLastCalledWith({ needs_charges: 'on' });
  });

  it('quiet hours start at 10pm to 8am and can move or go off', async () => {
    push.prefs.mockResolvedValue(ON);
    const user = userEvent.setup();
    render(<AlertSettings />);
    const quiet = await screen.findByRole('radiogroup', { name: 'Quiet hours' });
    expect(within(quiet).getByRole('radio', { name: '10pm–8am' })).toHaveAttribute('aria-checked', 'true');
    expect(within(quiet.parentElement).getByText(/wait until morning/)).toBeInTheDocument();
    push.prefs.mockResolvedValue({ ...ON, quiet: 'off' });
    await user.click(within(quiet).getByRole('radio', { name: 'Off' }));
    expect(push.prefs).toHaveBeenCalledWith({ quiet: 'off' });
    await waitFor(() => expect(within(quiet).getByRole('radio', { name: 'Off' })).toHaveAttribute('aria-checked', 'true'));
  });

  it('turning on is a tap, and asks for nothing before it', async () => {
    push.prefs.mockResolvedValue(null);
    render(<AlertSettings />);
    expect(await screen.findByRole('button', { name: 'Turn on alerts' })).toBeInTheDocument();
    expect(push.enable).not.toHaveBeenCalled();
    expect(screen.queryByRole('group', { name: 'Needs you' })).toBeNull();
  });
});
