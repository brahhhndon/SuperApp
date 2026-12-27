/** "No phone gets your alerts" on Today (usability review, Dec 27 2026). */
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const push = vi.hoisted(() => ({
  support: vi.fn(), enable: vi.fn(async () => ({})), sendTest: vi.fn(async () => ({ sent: 1 })), api: { get: vi.fn() },
}));
const device = vi.hoisted(() => ({ deviceClass: vi.fn() }));
vi.mock('./push.js', () => push);
vi.mock('./device.js', async (real) => ({ ...(await real()), ...device }));

const { default: AlertsOff } = await import('./AlertsOff.jsx');
const { setViewer } = await import('./viewer.js');

const title = () => screen.queryByRole('heading', { name: 'No phone gets your alerts' });
const settled = () => new Promise((done) => { setTimeout(done, 20); });

beforeEach(() => {
  localStorage.clear();
  vi.clearAllMocks();
  push.support.mockReturnValue({ ok: true });
  device.deviceClass.mockReturnValue('phone');
  push.api.get.mockResolvedValue({ configured: true, subscriptions: 0 });
});
afterEach(() => { setViewer({ person: 'owner' }); });

describe('the notice', () => {
  it('turns alerts on, then sends a test', async () => {
    const user = userEvent.setup();
    render(<AlertsOff />);
    await user.click(await screen.findByRole('button', { name: 'Turn on alerts' }));
    expect(push.enable).toHaveBeenCalledTimes(1);
    await user.click(await screen.findByRole('button', { name: 'Send a test' }));
    expect(await screen.findByRole('status')).toHaveTextContent('Sent.');
  });

  it('a refusal says why and leaves the button', async () => {
    push.enable.mockRejectedValueOnce(new Error('Notifications were not allowed.'));
    const user = userEvent.setup();
    render(<AlertsOff />);
    await user.click(await screen.findByRole('button', { name: 'Turn on alerts' }));
    expect(await screen.findByRole('status')).toHaveTextContent('not allowed');
    expect(screen.getByRole('button', { name: 'Turn on alerts' })).toBeEnabled();
  });

  it('blocked in Settings says where, with no button that cannot work', async () => {
    push.support.mockReturnValue({ ok: false, reason: 'denied', how: 'Allow them in Settings.' });
    render(<AlertsOff />);
    expect(await screen.findByText(/Allow them in Settings/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Turn on alerts' })).toBeNull();
  });

  it('Not now hides it for two weeks', async () => {
    const user = userEvent.setup();
    const { unmount } = render(<AlertsOff />);
    await user.click(await screen.findByRole('button', { name: 'Not now' }));
    expect(title()).toBeNull();
    unmount();
    render(<AlertsOff />);
    await settled();
    expect(title()).toBeNull();
    expect(push.api.get).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['a phone has them', () => push.api.get.mockResolvedValue({ configured: true, subscriptions: 1 })],
    ['the server cannot send', () => push.api.get.mockResolvedValue({ configured: false, subscriptions: 0 })],
    ['the read failed', () => push.api.get.mockRejectedValue(new Error('offline'))],
    ['this is a computer', () => device.deviceClass.mockReturnValue('computer')],
    ['this browser cannot take them', () => push.support.mockReturnValue({ ok: false, reason: 'install', how: 'x' })],
  ])('draws nothing when %s', async (_, set) => {
    set();
    render(<AlertsOff />);
    await waitFor(settled);
    expect(title()).toBeNull();
  });

  it('is the owner’s only', async () => {
    setViewer({ person: 'partner' });
    render(<AlertsOff />);
    await settled();
    expect(push.api.get).not.toHaveBeenCalled();
    expect(title()).toBeNull();
  });
});
