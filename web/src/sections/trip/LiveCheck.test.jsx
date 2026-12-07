/**
 * Check a night on a trip place: offered only where the server says the link
 * can be asked, only for nights still ahead, one request per press, and the
 * answer shown in place of the last one.
 */
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const post = vi.fn();
vi.mock('../../shared/api.js', () => ({ trip: { post: (...args) => post(...args) } }));

const { default: LiveCheck, StopLiveCheck } = await import('./LiveCheck.jsx');
const { EditContext } = await import('./editing.js');

const PAST = '2000-01-01';
const NIGHTS = ['2099-10-27', '2099-10-28'];

function place(over = {}) {
  return {
    id: 'place-contramar', name: 'Contramar', live_check: true, last_check: '',
    booking_link: 'https://www.opentable.com/r/contramar-ciudad-de-mexico', ...over,
  };
}

function sheet(p) {
  render(
    <EditContext.Provider value={{ act: async () => {}, tripDays: [PAST, ...NIGHTS] }}>
      <LiveCheck place={p} />
    </EditContext.Provider>,
  );
}

beforeEach(() => { post.mockReset(); });

describe('Check a night', () => {
  it('asks once, for the chosen night and party, and shows the answer', async () => {
    let finish;
    post.mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
    sheet(place());
    const nights = screen.getByRole('combobox', { name: 'Night' });
    expect([...nights.options].map((o) => o.value)).toEqual(NIGHTS);
    await userEvent.selectOptions(nights, NIGHTS[1]);
    const people = screen.getByRole('spinbutton', { name: 'People' });
    await userEvent.clear(people);
    await userEvent.type(people, '4');
    await userEvent.click(screen.getByRole('button', { name: 'Check now' }));
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith('/places/place-contramar/live', { date: NIGHTS[1], party: 4 });
    expect(screen.getByRole('button', { name: 'Asking OpenTable…' })).toBeDisabled();
    finish({ date: NIGHTS[1], party: 4, slots: [{ time: '13:30' }], summary: '13:30', saved_to_notion: true,
      last_check: 'Wed Oct 28 for 4: 13:30 on OpenTable · checked Oct 24, 3:05 pm' });
    expect(await screen.findByText('13:30')).toBeInTheDocument();
    expect(screen.queryByText(/Notion wasn't updated/)).toBeNull();
  });

  it('says plainly when nothing is open', async () => {
    post.mockResolvedValue({ date: NIGHTS[0], party: 2, slots: [], summary: 'nothing', saved_to_notion: false });
    sheet(place());
    await userEvent.click(screen.getByRole('button', { name: 'Check now' }));
    expect(await screen.findByText(/Nothing open on .* for 2\./)).toBeInTheDocument();
    expect(screen.getByText(/Notion wasn't updated/)).toBeInTheDocument();
  });

  it('a listing the platform won’t book is said as that, never as nothing open', async () => {
    post.mockResolvedValue({ date: NIGHTS[0], party: 2, slots: [], listed: false, platform_name: 'OpenTable',
      note: 'Not on OpenTable: The restaurant does not take online reservations.', saved_to_notion: true });
    sheet(place());
    await userEvent.click(screen.getByRole('button', { name: 'Check now' }));
    expect(await screen.findByText(/Not bookable on OpenTable: Not on OpenTable/)).toBeInTheDocument();
    expect(screen.queryByText(/Nothing open/)).toBeNull();
  });

  it('shows why a check failed', async () => {
    post.mockRejectedValue(new Error("OpenTable didn't answer in time."));
    sheet(place());
    await userEvent.click(screen.getByRole('button', { name: 'Check now' }));
    expect(await screen.findByRole('alert')).toHaveTextContent("OpenTable didn't answer in time.");
  });

  it('is not offered where the link cannot be asked, but the last answer stays', () => {
    sheet(place({ live_check: false, last_check: 'Tue Oct 27 for 2: nothing on OpenTable' }));
    expect(screen.queryByRole('button', { name: 'Check now' })).toBeNull();
    expect(screen.getByText('Last check: Tue Oct 27 for 2: nothing on OpenTable')).toBeInTheDocument();
  });

  it('shows nothing for a place with no checkable link and no history', () => {
    const { container } = render(<LiveCheck place={place({ live_check: false })} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe('Check a night on a stop', () => {
  function stopView(stop) {
    render(
      <EditContext.Provider value={{ act: async () => {}, tripDays: [PAST, ...NIGHTS] }}>
        <StopLiveCheck stop={stop} />
      </EditContext.Provider>,
    );
  }

  it('starts on the stop’s own night, for its checkable place', () => {
    stopView({ date: NIGHTS[1], places: [{ id: 'p-walk', name: 'Bijou', live_check: false }, place()] });
    expect(screen.getByRole('combobox', { name: 'Night' })).toHaveValue(NIGHTS[1]);
    expect(screen.getByRole('group', { name: 'Check a night at Contramar' })).toBeInTheDocument();
  });

  it('is not on a booked stop or one with nothing to ask', () => {
    stopView({ date: NIGHTS[0], booking_state: 'Booked', places: [place()] });
    stopView({ date: NIGHTS[0], places: [place({ live_check: false })] });
    expect(screen.queryByRole('button', { name: 'Check now' })).toBeNull();
  });
});
