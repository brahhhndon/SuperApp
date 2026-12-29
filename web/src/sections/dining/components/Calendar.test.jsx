/**
 * The nights to come as a list, for a phone: the same days the grid draws, as rows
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
    render(<Calendar month={MONTH} selected="2026-10-21" scanDates={[]} onSelect={onSelect}
      onPrev={() => {}} onNext={() => {}} canPrev canNext />);
    const list = screen.getByRole('list', { name: 'October 2026, as a list' });
    const rows = within(list).getAllByRole('listitem');
    expect(rows).toHaveLength(4);                                   // the 17th is over
    expect(rows[0]).toHaveTextContent('Today');
    expect(rows[0]).toHaveTextContent('3 fast-selling spots still winnable');
    expect(rows[1]).toHaveTextContent('Work dinner');
    // A busy night opens too: its block is taken off in the night's panel, and
    // one marked by mistake could not be reached to undo it (2026-12-24).
    await userEvent.click(within(rows[1]).getByRole('button'));
    expect(onSelect).toHaveBeenLastCalledWith(MONTH.days[2]);
    const cell = (n) => within(document.querySelector('.dn-grid')).getByText(n).closest('button');
    expect(cell('19')).toBeEnabled();
    expect(cell('17')).toBeDisabled();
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

  it('runs two weeks from today across the month’s end, and more on a tap', async () => {
    const days = (month, from, to, over = {}) => Array.from({ length: to - from + 1 }, (_, i) => ({
      date: `${month}-${String(from + i).padStart(2, '0')}`, day: from + i, is_past: false, block_type: null, winnable: 0, selectable: true, ...over,
    }));
    const months = [
      { month_name: 'December', year: 2026, month: 12, lead_blanks: 2, days: [...days('2026-12', 20, 26, { is_past: true }), ...days('2026-12', 27, 31)] },
      { month_name: 'January', year: 2027, month: 1, lead_blanks: 5, days: days('2027-01', 1, 31) },
    ];
    render(<Calendar month={months[0]} months={months} selected={null} scanDates={[]} onSelect={() => {}}
      onPrev={() => {}} onNext={() => {}} canPrev={false} canNext />);
    const rows = () => [...document.querySelectorAll('.dn-agenda-row')];
    expect(screen.getByRole('heading', { name: 'Next 14 nights' })).toBeInTheDocument();
    expect(rows()).toHaveLength(14);
    expect(rows().at(-1)).toHaveTextContent('Sat9');
    expect(rows().filter((r) => r.classList.contains('is-weekend')).map((r) => r.textContent.slice(0, 4)))
      .toEqual(['Fri1', 'Sat2', 'Fri8', 'Sat9']);
    await userEvent.click(screen.getByRole('button', { name: 'Show more nights' }));
    await userEvent.click(screen.getByRole('button', { name: 'Show more nights' }));
    expect(rows()).toHaveLength(36);
    expect(screen.queryByRole('button', { name: 'Show more nights' })).toBeNull();
  });
});
