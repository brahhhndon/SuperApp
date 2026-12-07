/**
 * The month as a list, for a phone: the same days the grid draws, as rows
 * that say what each night is. Which of the two is shown is CSS; both are in
 * the document, so what is checked is that the list says what the cells say
 * and selects as they do.
 */
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import Calendar from './Calendar.jsx';

const MONTH = {
  month_name: 'October', year: 2026, lead_blanks: 4,
  days: [
    { date: '2026-10-17', day: 17, is_past: true, block_type: null, winnable: 2, selectable: false },
    { date: '2026-10-18', day: 18, is_today: true, is_past: false, block_type: null, winnable: 3, selectable: true },
    { date: '2026-10-19', day: 19, is_past: false, block_type: 'busy', block_label: 'Work dinner', winnable: 0, selectable: false },
    { date: '2026-10-20', day: 20, is_past: false, block_type: null, planned_name: 'Torrisi', winnable: 0, selectable: true },
    { date: '2026-10-21', day: 21, is_past: false, block_type: null, winnable: 0, selectable: true },
  ],
};

describe('the month as a list', () => {
  it('lists the nights to come, each saying what it is', async () => {
    const onSelect = vi.fn();
    render(<Calendar month={MONTH} selected="2026-10-21" scanMode={false} scanDates={[]} onSelect={onSelect}
      onPrev={() => {}} onNext={() => {}} canPrev canNext />);
    const list = screen.getByRole('list', { name: 'October 2026, as a list' });
    const rows = within(list).getAllByRole('listitem');
    expect(rows).toHaveLength(4);                                   // the 17th is over
    expect(rows[0]).toHaveTextContent('Today');
    expect(rows[0]).toHaveTextContent('3 fast-selling spots still winnable');
    expect(rows[1]).toHaveTextContent('Work dinner');
    expect(within(rows[1]).getByRole('button')).toBeDisabled();
    expect(rows[2]).toHaveTextContent('Torrisi');
    // Planned is a status in a word, with its check drawn in the pill. Not
    // "Booked": the day does not know the reservation time, and Planned
    // nights says "Not booked yet" for a night without one.
    const planned = rows[2].querySelector('.status-pill');
    expect(planned).toHaveTextContent('Planned');
    expect(planned).not.toHaveTextContent('Booked');
    expect(planned).toHaveClass('is-info');
    // Free reads as available (good), never in the section's accent.
    expect(rows[0].querySelector('.status-pill')).toHaveTextContent('Free');
    expect(rows[0].querySelector('.status-pill')).toHaveClass('is-good');
    expect(within(rows[3]).getByRole('button')).toHaveAttribute('aria-pressed', 'true');
    await userEvent.click(within(rows[0]).getByRole('button'));
    expect(onSelect).toHaveBeenCalledWith(MONTH.days[1]);
  });

  it('in scan mode a busy night can be queued too', () => {
    render(<Calendar month={MONTH} selected={null} scanMode scanDates={[]} onSelect={() => {}}
      onPrev={() => {}} onNext={() => {}} canPrev canNext />);
    const list = screen.getByRole('list', { name: 'October 2026, as a list' });
    expect(within(within(list).getAllByRole('listitem')[1]).getByRole('button')).toBeEnabled();
  });
});
