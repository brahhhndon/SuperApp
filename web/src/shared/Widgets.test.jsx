import { render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Widgets from './Widgets.jsx';

const ANSWER = {
  date: '2026-11-07',
  hero: { kind: 'dining', label: 'Tonight', title: 'A surprise', time: '7:30pm', href: '/dining' },
  tiles: {
    today: { line: 'Nothing needs you', href: '/today', quiet: true },
    dining: { line: 'Lilia, Sat Nov 14', href: '/dining' },
    kitchen: { line: 'Cacio e pepe tomorrow', href: '/kitchen' },
    city: { line: 'No saved events', href: '/city', quiet: true },
    trip: { line: 'Mexico City in 12 days', href: '/trip' },
  },
};
const json = (body) => ({ ok: true, status: 200, statusText: 'OK', json: () => Promise.resolve(body) });

afterEach(() => vi.restoreAllMocks());

describe('the widgets page', () => {
  it('shows each size with what it would say now', async () => {
    globalThis.fetch = vi.fn(async () => json(ANSWER));
    render(<Widgets />);
    const small = (await screen.findByText('Small')).closest('figure');
    expect(within(small).getByText('A surprise')).toBeTruthy();
    expect(within(small).queryByText(/Date Night/)).toBeNull();
    const large = screen.getByText('Large').closest('figure');
    expect(within(large).getByText('Mexico City in 12 days')).toBeTruthy();
    expect(globalThis.fetch.mock.calls[0][0]).toBe('/api/widgets');
  });

  it('says how to add one, and that Money stays in the app', async () => {
    globalThis.fetch = vi.fn(async () => json(ANSWER));
    render(<Widgets />);
    expect(screen.getByRole('heading', { name: 'Home Screen widgets' })).toBeTruthy();
    expect(screen.getByText(/Money and Career stay in the app/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Copy the script' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Open it' })).toHaveAttribute('href', '/widgets/superapp-widget.js');
    await screen.findByText('Small');
  });

  it('says how a widget gets in away from Tailscale, and where the secret is kept', async () => {
    globalThis.fetch = vi.fn(async () => json(ANSWER));
    render(<Widgets />);
    expect(screen.getByRole('heading', { name: 'Away from Tailscale' })).toBeTruthy();
    expect(screen.getByText('CF_ACCESS_SERVICE_TOKENS')).toBeTruthy();
    expect(screen.getByText(/keeps them in its Keychain, not in the script/)).toBeTruthy();
    await screen.findByText('Small');
  });
});
