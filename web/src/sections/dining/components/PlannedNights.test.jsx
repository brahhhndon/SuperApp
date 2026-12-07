import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import PlannedNights from './PlannedNights.jsx';

const plan = (over) => ({
  id: 1, date: '2026-11-14', date_label: 'Sat Nov 14', display_name: 'Le Bernardin', status: 'planned',
  calendar_event_id: null, reservation_time: null, surprise: false, ...over,
});

const renderPlans = (plans, onSurprise = vi.fn()) => {
  render(<PlannedNights plans={plans} googleReady onJump={() => {}} onRemove={() => {}} onHold={() => {}}
    onRemoveHold={() => {}} onConfirm={async () => {}} onSurprise={onSurprise} busyId={null} />);
  return onSurprise;
};

describe('a surprise night', () => {
  it('is switched on and off from the row, and says so in words, not color ("Surprise ✓")', () => {
    const onSurprise = renderPlans([plan(), plan({ id: 2, date: '2026-11-21', display_name: 'Lilia', surprise: true })]);
    const [first, second] = screen.getAllByRole('button', { name: /^Surprise/ });
    expect(first).toHaveAttribute('aria-pressed', 'false');
    expect(second).toHaveAttribute('aria-pressed', 'true');
    expect(second).toHaveTextContent('Surprise ✓');
    fireEvent.click(first);
    expect(onSurprise).toHaveBeenCalledWith(expect.objectContaining({ id: 1 }), true);
    fireEvent.click(second);
    expect(onSurprise).toHaveBeenLastCalledWith(expect.objectContaining({ id: 2 }), false);
  });
});
