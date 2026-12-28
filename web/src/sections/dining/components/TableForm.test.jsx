/** "We have a table": a booking already made, typed onto a night (2026-12-28). */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import api from '../api.js';
import TableForm, { placeNames, placeTyped } from './TableForm.jsx';

vi.mock('../api.js', () => ({ default: { restaurants: vi.fn() } }));

const PLACES = [
  { id: 1, name: 'Don Angie', neighborhood: 'West Village' },
  { id: 2, name: 'Joe’s', neighborhood: 'Greenpoint' },
  { id: 3, name: 'Joe’s', neighborhood: 'Midtown' },
  { id: 4, name: 'Shut', neighborhood: 'Midtown', closed: true },
];
beforeEach(() => { vi.clearAllMocks(); api.restaurants.mockResolvedValue(PLACES); });

describe('the place typed', () => {
  const places = placeNames(PLACES);
  it('is the one on the list, whatever its case', () => {
    expect(placeTyped('  don  angie ', places)).toEqual({ id: 1, name: 'Don Angie' });
    expect(placeTyped('Joe’s, Midtown', places)).toEqual({ id: 3, name: 'Joe’s' });
  });
  it('is only a name when the list has none, or cannot tell which', () => {
    expect(placeTyped('Sal’s', places)).toEqual({ name: 'Sal’s' });
    expect(placeTyped('Joe’s', places)).toEqual({ name: 'Joe’s' });
    expect(placeTyped('Shut', places)).toEqual({ name: 'Shut' });
  });
});

it('saves the place and the time, and needs both', async () => {
  const onSave = vi.fn().mockResolvedValueOnce(false).mockResolvedValue(true);
  const user = userEvent.setup();
  render(<TableForm onSave={onSave} />);
  await user.click(screen.getByRole('button', { name: 'We have a table' }));
  await waitFor(() => expect(document.querySelectorAll('datalist option')).toHaveLength(3));
  await user.click(screen.getByRole('button', { name: 'Save' }));
  expect(onSave).not.toHaveBeenCalled();
  await user.type(screen.getByLabelText('Where'), 'Don Angie');
  fireEvent.change(screen.getByLabelText('Time'), { target: { value: '19:30' } });
  await user.click(screen.getByRole('button', { name: 'Save' }));
  expect(onSave).toHaveBeenCalledExactlyOnceWith({ id: 1, name: 'Don Angie' }, '19:30');
  // It was not saved, so what was typed is still there.
  await waitFor(() => expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled());
  expect(screen.getByLabelText('Where')).toHaveValue('Don Angie');
  await user.click(screen.getByRole('button', { name: 'Save' }));
  expect(await screen.findByRole('button', { name: 'We have a table' })).toBeInTheDocument();
});

it('Back closes the form alone, and the keyboard is on the button that opened it', async () => {
  const user = userEvent.setup();
  render(<TableForm onSave={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'We have a table' }));
  await waitFor(() => expect(window.history.state?.sheet).toBeTruthy());
  await act(async () => {
    const gone = new Promise((resolve) => { window.addEventListener('popstate', resolve, { once: true }); });
    window.history.back();
    await gone;
  });
  expect(await screen.findByRole('button', { name: 'We have a table' })).toHaveFocus();
});

it('takes no typing while it saves, which the save would drop', async () => {
  let finish;
  const onSave = vi.fn(() => new Promise((resolve) => { finish = resolve; }));
  const user = userEvent.setup();
  render(<TableForm night="2026-12-29" onSave={onSave} />);
  await user.click(screen.getByRole('button', { name: 'We have a table' }));
  await user.type(screen.getByLabelText('Where'), 'Sal’s');
  await user.click(screen.getByRole('button', { name: 'Save' }));
  expect(screen.getByLabelText('Where')).toBeDisabled();
  expect(screen.getByLabelText('Time')).toBeDisabled();
  await act(async () => { finish(false); });
  expect(screen.getByLabelText('Where')).toBeEnabled();
});
