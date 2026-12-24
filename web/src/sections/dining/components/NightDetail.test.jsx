/**
 * The night's own line and its Escape key (2026-12-24): a booked night says its
 * time, one day is one day, a place with no release rule is not "Not this
 * night", and Escape closes the sheet but never empties the docked panel.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import NightDetail from './NightDetail.jsx';

const NIGHT = {
  date: '2026-09-11', date_label: 'Fri Sep 11', days_out: 1, block: null, plan: null, scans: [],
  alarm: [], open_now: [], out: [], clashes: [],
};
const show = (night, props = {}) => render(
  <NightDetail night={{ ...NIGHT, ...night }} openBuckets={{}} openCards={{}} toggleBucket={() => {}} toggleCard={() => {}}
    onClose={() => {}} {...props} />);

it('a booked night says its time, and one only planned says it is not booked', () => {
  const { container, unmount } = show({ plan: { id: 1, display_name: 'Torrisi', reservation_time: '19:30', status: 'planned' } });
  expect(container).toHaveTextContent('Booked: Torrisi at 7:30pm.');
  expect(container).toHaveTextContent(/1 day out/);
  unmount();
  expect(show({ plan: { id: 1, display_name: 'Torrisi', status: 'planned' } }).container).toHaveTextContent('Not booked yet');
});

it('a place with no release rule is in a group of its own', () => {
  const row = { restaurant: { id: 1, name: 'Unsaid' }, window: { state: 'unknown' }, verdict: { cls: '', head: 'Release time not known' } };
  show({ out: [row] });
  expect(screen.getByRole('button', { name: /Release time not known/ })).toHaveTextContent('1');
});

describe('Escape', () => {
  it('closes the sheet', () => {
    const onClose = vi.fn();
    show({}, { onClose });
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('leaves the docked panel of a wide screen alone', () => {
    const onClose = vi.fn();
    show({}, { onClose, docked: true });
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(onClose).not.toHaveBeenCalled();
  });
});
