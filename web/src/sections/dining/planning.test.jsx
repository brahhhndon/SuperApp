/** Planning over a night: the question, and the Undo (2026-12-28). */
import { useLayoutEffect } from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import api from './api.js';
import { drafts, tableKey } from './drafts.js';
import { usePlanning } from './planning.jsx';

vi.mock('./api.js', () => ({
  default: { plansNow: vi.fn(), plan: vi.fn(), updatePlan: vi.fn(), deletePlan: vi.fn(), createHold: vi.fn(), confirmPlan: vi.fn() },
}));
const viewer = vi.hoisted(() => ({ partner: false }));
vi.mock('../../shared/viewer.js', async (actual) => ({ ...(await actual()), isPartner: () => viewer.partner }));

const DATE = '2027-01-02';
const BOOKED = {
  id: 5, date: DATE, date_label: 'Sat Jan 2', restaurant_id: 1, custom_name: null, display_name: 'Don Angie',
  status: 'confirmed', reservation_time: '19:30', notes: 'By the window', calendar_event_id: null, surprise: false,
};
const PLANNED = { ...BOOKED, status: 'planned', reservation_time: null, notes: null };
const ROLOS = { id: 2, name: 'Rolo’s' };

const say = vi.fn();
const onChanged = vi.fn();
let planning;
function Host() {
  const mine = usePlanning({ say, onChanged });
  useLayoutEffect(() => { planning = mine; });
  return mine.ask;
}
const arrive = () => render(<MemoryRouter><Host /></MemoryRouter>);
const lastUndo = () => say.mock.lastCall[2];

beforeEach(() => {
  vi.clearAllMocks();
  viewer.partner = false;
  onChanged.mockResolvedValue();
  api.plan.mockResolvedValue({ id: 9, date_label: 'Sat Jan 2' });
  api.updatePlan.mockResolvedValue({});
  api.deletePlan.mockResolvedValue(null);
  api.createHold.mockResolvedValue({});
});

describe('planning a night', () => {
  it('a free night is planned at once, with nothing to undo', async () => {
    api.plansNow.mockResolvedValue([]);
    arrive();
    await act(() => planning.plan(ROLOS, DATE));
    expect(api.plan).toHaveBeenCalledExactlyOnceWith({ date: DATE, restaurant_id: 2 });
    expect(say).toHaveBeenCalledExactlyOnceWith('Rolo’s is planned for Sat Jan 2.', false, null);
    expect(onChanged).toHaveBeenCalled();
  });

  it('a booked night is asked about first, and keeping it writes nothing', async () => {
    api.plansNow.mockResolvedValue([BOOKED]);
    const user = userEvent.setup();
    arrive();
    await act(() => planning.plan(ROLOS, DATE));
    expect(await screen.findByRole('dialog', { name: 'Don Angie is booked for 7:30pm' })).toBeInTheDocument();
    await user.click(screen.getAllByRole('button', { name: 'Keep Don Angie' }).at(-1));
    await waitFor(() => expect(planning.asking).toBe(false));
    expect(api.plan).not.toHaveBeenCalled();
  });

  it('replacing it offers Undo, which brings back the place, the time and the notes', async () => {
    api.plansNow.mockResolvedValue([BOOKED]);
    const user = userEvent.setup();
    arrive();
    await act(() => planning.plan(ROLOS, DATE));
    await user.click(await screen.findByRole('button', { name: 'Replace with Rolo’s' }));
    await waitFor(() => expect(say).toHaveBeenCalledWith(
      'Rolo’s is planned for Sat Jan 2, in place of Don Angie.', false, expect.objectContaining({ label: 'Undo' })));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());   // the question is closed by then
    await act(() => lastUndo().run());
    expect(api.updatePlan).toHaveBeenCalledExactlyOnceWith(5, {
      restaurant_id: 1, custom_name: null, status: 'confirmed', notes: 'By the window', reservation_time: '19:30',
      left_as: { restaurant_id: 2, custom_name: null, status: 'planned', notes: null, reservation_time: null },
    });
    expect(say).toHaveBeenLastCalledWith('Don Angie is back.', false, null);
  });

  it('a night only planned is replaced without a question, with Undo', async () => {
    api.plansNow.mockResolvedValue([PLANNED]);
    arrive();
    await act(() => planning.plan(ROLOS, DATE));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(api.plan).toHaveBeenCalledTimes(1);
    expect(lastUndo().label).toBe('Undo');
  });

  it('a replacement that saved but could not reach the calendar still offers Undo', async () => {
    api.plansNow.mockResolvedValueOnce([PLANNED]).mockResolvedValue([{ ...PLANNED, restaurant_id: 2 }]);
    api.plan.mockRejectedValue(new Error('Saved, but the calendar still shows the old plan'));
    arrive();
    await act(() => planning.plan(ROLOS, DATE));
    expect(say).toHaveBeenLastCalledWith(expect.stringMatching(/^Saved, but/), true, expect.objectContaining({ label: 'Undo' }));
  });

  it('an Undo of a night changed since says so, and is not offered again', async () => {
    api.plansNow.mockResolvedValue([PLANNED]);
    api.updatePlan.mockRejectedValueOnce(Object.assign(new Error('That night was changed since, so it was left as it is.'), { status: 409 }));
    arrive();
    await act(() => planning.plan(ROLOS, DATE));
    onChanged.mockClear();
    await act(() => lastUndo().run());
    expect(say).toHaveBeenLastCalledWith('That night was changed since, so it was left as it is.', true, null);
    expect(onChanged).toHaveBeenCalled();
  });

  it('an Undo that failed is offered again with why', async () => {
    api.plansNow.mockResolvedValue([PLANNED]);
    api.updatePlan.mockRejectedValueOnce(new Error('offline'));
    arrive();
    await act(() => planning.plan(ROLOS, DATE));
    await act(() => lastUndo().run());
    expect(say).toHaveBeenLastCalledWith('Could not undo that: offline', true, expect.objectContaining({ label: 'Undo' }));
    await act(() => lastUndo().run());
    expect(say).toHaveBeenLastCalledWith('Don Angie is back.', false, null);
  });

  it('a surprise is not the partner’s to be asked about: the server answers', async () => {
    viewer.partner = true;
    api.plansNow.mockResolvedValue([{ id: 5, date: DATE, date_label: 'Sat Jan 2', display_name: 'Busy', restaurant_id: null, status: 'planned', locked: true }]);
    api.plan.mockRejectedValue(new Error('That evening is already taken.'));
    arrive();
    await act(() => planning.plan(ROLOS, DATE));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(say).toHaveBeenLastCalledWith('That evening is already taken.', true, null);
  });
});

describe('a table already booked', () => {
  it('any name is recorded with its time, as booked', async () => {
    api.plansNow.mockResolvedValue([]);
    arrive();
    await act(() => planning.plan({ name: 'Sal’s' }, DATE, '19:30'));
    expect(api.plan).toHaveBeenCalledExactlyOnceWith({ date: DATE, custom_name: 'Sal’s', reservation_time: '19:30', status: 'confirmed' });
    expect(say).toHaveBeenLastCalledWith('Sal’s is booked for Sat Jan 2 at 19:30.', false, null);
  });

  it('at the place already planned, it only adds the time, and Undo takes it off', async () => {
    api.plansNow.mockResolvedValue([{ ...PLANNED, notes: 'By the window' }]);
    api.confirmPlan.mockResolvedValue({});
    arrive();
    await act(() => planning.plan({ id: 1, name: 'Don Angie' }, DATE, '20:00'));
    expect(api.plan).not.toHaveBeenCalled();
    expect(api.confirmPlan).toHaveBeenCalledExactlyOnceWith(5, { reservation_time: '20:00' });
    await act(() => lastUndo().run());
    expect(api.updatePlan).toHaveBeenCalledExactlyOnceWith(5, expect.objectContaining({ status: 'planned', reservation_time: null, notes: 'By the window' }));
  });

  it('a time saved whose calendar did not follow can still be undone, and a failure says it was not saved', async () => {
    api.plansNow.mockResolvedValue([PLANNED]);
    api.confirmPlan.mockRejectedValueOnce(new Error('Saved 20:00 for Don Angie, but the calendar event wasn\'t updated: x'));
    arrive();
    let done;
    await act(async () => { done = await planning.plan({ id: 1, name: 'Don Angie' }, DATE, '20:00'); });
    expect(done).toBe(true);
    expect(lastUndo().label).toBe('Undo');
    api.confirmPlan.mockRejectedValueOnce(new Error('No connection'));
    await act(async () => { done = await planning.plan({ id: 1, name: 'Don Angie' }, DATE, '20:00'); });
    expect(done).toBe(false);
  });

  it.each([false, true])('Got it? and Change time offer the same Undo, for them both (partner: %s)', async (partner) => {
    viewer.partner = partner;
    api.plansNow.mockResolvedValue([{ ...BOOKED, notes: 'Changed since' }]);
    api.confirmPlan.mockResolvedValue({});
    arrive();
    await act(() => planning.confirm(BOOKED, '20:15'));
    expect(api.confirmPlan).toHaveBeenCalledExactlyOnceWith(5, { reservation_time: '20:15' });
    expect(say).toHaveBeenLastCalledWith('Booked 20:15.', false, expect.objectContaining({ label: 'Undo' }));
    await act(() => lastUndo().run());
    expect(api.updatePlan).toHaveBeenCalledExactlyOnceWith(5, {
      restaurant_id: 1, custom_name: null, status: 'confirmed', notes: 'Changed since', reservation_time: '19:30',
      left_as: { restaurant_id: 1, custom_name: null, status: 'confirmed', notes: 'Changed since', reservation_time: '20:15' },
    });
    expect(say.mock.lastCall[0]).toBe('Put back as it was.');
  });

  it('Got it? on a night that is another place by now, or gone, records nothing', async () => {
    arrive();
    api.plansNow.mockResolvedValue([{ ...PLANNED, restaurant_id: 2, display_name: 'Rolo’s' }]);
    await act(() => planning.confirm(PLANNED, '20:15'));
    expect(say).toHaveBeenLastCalledWith('That night is Rolo’s now, so nothing was changed.', true, null);
    api.plansNow.mockResolvedValue([]);
    await act(() => planning.confirm(PLANNED, '20:15'));
    expect(say).toHaveBeenLastCalledWith('Don Angie isn’t planned any more, so nothing was changed.', true, null);
    expect(api.confirmPlan).not.toHaveBeenCalled();
    expect(onChanged).toHaveBeenCalledTimes(2);
  });

  it('over another booking it asks, and keeps its time through the question', async () => {
    api.plansNow.mockResolvedValue([BOOKED]);
    const user = userEvent.setup();
    arrive();
    drafts.set(tableKey(DATE), { initial: {}, typed: { name: 'Sal’s' } });
    await act(() => planning.plan({ name: 'Sal’s' }, DATE, '18:00'));
    expect(drafts.size).toBe(1);
    await user.click(await screen.findByRole('button', { name: 'Replace with Sal’s' }));
    await waitFor(() => expect(api.plan).toHaveBeenCalledExactlyOnceWith(
      { date: DATE, custom_name: 'Sal’s', reservation_time: '18:00', status: 'confirmed' }));
    await waitFor(() => expect(drafts.size).toBe(0));      // recorded: the form’s typing is done with
    await waitFor(() => expect(onChanged).toHaveBeenCalled());   // the question is closed by then
  });
});

describe('taking a night off', () => {
  const HELD = { ...BOOKED, calendar_event_id: 'evt', surprise: true };

  it('Undo brings the night back whole, its hold and its surprise too', async () => {
    api.plansNow.mockResolvedValue([]);
    arrive();
    await act(() => planning.remove(HELD));
    expect(api.deletePlan).toHaveBeenCalledExactlyOnceWith(5);
    await act(() => lastUndo().run());
    expect(api.plan).toHaveBeenCalledExactlyOnceWith({
      date: DATE, restaurant_id: 1, custom_name: null, status: 'confirmed', notes: 'By the window',
      reservation_time: '19:30', surprise: true,
    });
    expect(api.createHold).toHaveBeenCalledExactlyOnceWith(9);
  });

  it('says when the hold did not come back', async () => {
    api.plansNow.mockResolvedValue([]);
    api.createHold.mockRejectedValue(new Error('no'));
    arrive();
    await act(() => planning.remove(HELD));
    await act(() => lastUndo().run());
    expect(say).toHaveBeenLastCalledWith(expect.stringMatching(/is back, but not its calendar hold/), false, null);
  });

  it('Undo never writes over a night planned since', async () => {
    api.plansNow.mockResolvedValue([{ ...PLANNED, id: 11 }]);
    arrive();
    await act(() => planning.remove(BOOKED));
    await act(() => lastUndo().run());
    expect(api.plan).not.toHaveBeenCalled();
    expect(say).toHaveBeenLastCalledWith(expect.stringMatching(/something else is planned/), true, expect.anything());
  });

  it('the partner’s Undo leaves the owner’s calendar alone, and says the hold is not back', async () => {
    viewer.partner = true;
    api.plansNow.mockResolvedValue([]);
    arrive();
    await act(() => planning.remove({ ...BOOKED, calendar_event_id: 'evt' }));
    expect(api.deletePlan).toHaveBeenCalledExactlyOnceWith(5);
    await act(() => lastUndo().run());
    expect(api.createHold).not.toHaveBeenCalled();
    expect(say).toHaveBeenLastCalledWith(expect.stringMatching(/is back, but not its calendar hold\. .+ can add it again/), false, null);
  });
});

describe('an Undo stays on the screen until it is used or its time is up', () => {
  const undo = expect.objectContaining({ label: 'Undo' });

  it('a second tap on Remove while the first runs is the same tap', async () => {
    let finish;
    api.deletePlan.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
    arrive();
    await act(async () => {
      const first = planning.remove(BOOKED);
      await planning.remove(BOOKED);
      finish(null);
      await first;
    });
    expect(api.deletePlan).toHaveBeenCalledTimes(1);
    expect(say).toHaveBeenCalledExactlyOnceWith('Removed Don Angie.', false, undo);
  });

  it('one tapped after it is gone still reads as removed, with Undo', async () => {
    api.deletePlan.mockRejectedValue(Object.assign(new Error('No planned night with id 5'), { status: 404 }));
    arrive();
    await act(() => planning.remove(BOOKED));
    expect(say).toHaveBeenLastCalledWith('Removed Don Angie.', false, undo);
  });

  it('planning the same place again says nothing over it', async () => {
    api.plansNow.mockResolvedValueOnce([PLANNED]).mockResolvedValue([{ ...PLANNED, restaurant_id: 2 }]);
    arrive();
    await act(() => planning.plan(ROLOS, DATE));
    await act(() => planning.plan(ROLOS, DATE));
    expect(api.plan).toHaveBeenCalledTimes(1);
    expect(say).toHaveBeenCalledTimes(1);
    expect(lastUndo().label).toBe('Undo');
  });

  it('a screen that cannot refresh says so beside it', async () => {
    onChanged.mockRejectedValue(new Error('offline'));
    arrive();
    await act(() => planning.remove(BOOKED));
    expect(say).toHaveBeenLastCalledWith('Removed Don Angie. This screen couldn’t refresh.', false, undo);
  });

  it('an Undo whose calendar did not follow is still an Undo', async () => {
    api.plansNow.mockResolvedValue([PLANNED]);
    api.updatePlan.mockRejectedValue(Object.assign(new Error('Saved, but the calendar still shows the old plan: x'), { status: 502 }));
    arrive();
    await act(() => planning.plan(ROLOS, DATE));
    await act(() => lastUndo().run());
    expect(say).toHaveBeenLastCalledWith(expect.stringMatching(/^Don Angie is back\. Its calendar hold didn’t follow/), true, null);
  });
});

it('a night that cannot be checked is not planned over', async () => {
  api.plansNow.mockRejectedValue(new Error('No connection'));
  arrive();
  await act(() => planning.plan(ROLOS, DATE));
  expect(api.plan).not.toHaveBeenCalled();
  expect(say).toHaveBeenCalledExactlyOnceWith(expect.stringMatching(/nothing was changed/), true, null);
});
