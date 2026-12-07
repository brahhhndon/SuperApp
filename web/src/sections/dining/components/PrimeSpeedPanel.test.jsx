/**
 * "Worth checking next".
 *
 * `prime_speed` needs three observations before a tier can move, and every scan
 * is typed in by a person. The proposals above this list group the scans table,
 * so they can only ever describe restaurants that *already* have scans — the
 * ones sitting on none were absent from the panel entirely, which is exactly
 * where a check is worth most.
 */
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import PrimeSpeedPanel from './PrimeSpeedPanel.jsx';

const REPORT = {
  applied: false,
  changed: 0,
  note: 'Nothing would move yet.',
  proposals: [
    {
      restaurant_id: 1, restaurant_name: 'Chez Ma Tante',
      current_prime_speed_tier: 2, proposed_prime_speed_tier: 3,
      sample_size: 4, confidence: 'fair', reason: '4 scans, 80% available.',
      would_change: true, window_days: 365, breakdown: { open: 3, partial: 1 },
    },
  ],
  gaps: [
    {
      restaurant_id: 9, restaurant_name: 'Torrisi', starred: true,
      scans: 0, needed: 3, reason: 'Never checked — one look starts the record.',
    },
    {
      restaurant_id: 10, restaurant_name: 'Fausto', starred: false,
      scans: 2, needed: 1, reason: '2 scans so far; 1 more before the tier can move.',
    },
  ],
};

async function open(user) {
  await user.click(screen.getByRole('button', { name: /what the scans have taught/i }));
}

describe('the gaps list', () => {
  it('names restaurants with no scans at all', async () => {
    const user = userEvent.setup();
    render(<PrimeSpeedPanel report={REPORT} onRefresh={vi.fn()} onApply={vi.fn()} />);
    await open(user);

    const section = screen.getByText(/worth checking next/i).closest('.dn-primegaps');
    expect(within(section).getByText(/Torrisi/)).toBeTruthy();
  });

  it('says how far off each one is', async () => {
    const user = userEvent.setup();
    render(<PrimeSpeedPanel report={REPORT} onRefresh={vi.fn()} onApply={vi.fn()} />);
    await open(user);

    const section = screen.getByText(/worth checking next/i).closest('.dn-primegaps');
    expect(within(section).getByText('0/3 scans')).toBeTruthy();
    expect(within(section).getByText('2/3 scans')).toBeTruthy();
  });

  it('marks the shortlist, because that is where the effort belongs', async () => {
    const user = userEvent.setup();
    render(<PrimeSpeedPanel report={REPORT} onRefresh={vi.fn()} onApply={vi.fn()} />);
    await open(user);

    const section = screen.getByText(/worth checking next/i).closest('.dn-primegaps');
    expect(within(section).getByText(/★ Torrisi/)).toBeTruthy();
    expect(within(section).queryByText(/★ Fausto/)).toBeNull();
  });

  it('keeps the proposals separate from the gaps', async () => {
    // Two different statements: one says what the record shows, the other says
    // there is no record yet.
    const user = userEvent.setup();
    render(<PrimeSpeedPanel report={REPORT} onRefresh={vi.fn()} onApply={vi.fn()} />);
    await open(user);

    const section = screen.getByText(/worth checking next/i).closest('.dn-primegaps');
    expect(within(section).queryByText(/Chez Ma Tante/)).toBeNull();
    expect(screen.getByText(/Chez Ma Tante/)).toBeTruthy();
  });

  it('says nothing when every restaurant has enough scans', async () => {
    const user = userEvent.setup();
    render(
      <PrimeSpeedPanel report={{ ...REPORT, gaps: [] }} onRefresh={vi.fn()} onApply={vi.fn()} />,
    );
    await open(user);
    expect(screen.queryByText(/worth checking next/i)).toBeNull();
  });

  it('survives a server that sends no gaps field at all', async () => {
    // An older container after a partial deploy. `report.gaps` is undefined,
    // and `.map` on undefined would blank the whole panel.
    const user = userEvent.setup();
    const { gaps, ...withoutGaps } = REPORT;
    render(<PrimeSpeedPanel report={withoutGaps} onRefresh={vi.fn()} onApply={vi.fn()} />);
    await open(user);
    expect(screen.getByText(/Chez Ma Tante/)).toBeTruthy();
    expect(screen.queryByText(/worth checking next/i)).toBeNull();
  });
});
