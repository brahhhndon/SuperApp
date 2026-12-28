/**
 * The night's own line and its Escape key (2026-12-24): a booked night says its
 * time, one day is one day, a place with no release rule is not "Not this
 * night", and Escape closes the sheet but never empties the docked panel.
 */
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const viewer = vi.hoisted(() => ({ partner: false }));
vi.mock('../../../shared/viewer.js', async (actual) => ({ ...(await actual()), isPartner: () => viewer.partner }));
beforeEach(() => { viewer.partner = false; });

import NightDetail from './NightDetail.jsx';
import { drafts } from '../drafts.js';
import { setViewer } from '../../../shared/viewer.js';

const NIGHT = {
  date: '2026-09-11', date_label: 'Fri Sep 11', days_out: 1, block: null, plan: null, scans: [],
  alarm: [], open_now: [], out: [], clashes: [],
};
const show = (night, props = {}) => render(
  <NightDetail night={{ ...NIGHT, ...night }} openBuckets={{}} openCards={{}} toggleBucket={() => {}} toggleCard={() => {}}
    onClose={() => {}} {...props} />);

it('a booked night says its time, and one only planned says it is not booked', () => {
  const { container, unmount } = show({ plan: { id: 1, display_name: 'Torrisi', reservation_time: '19:30', status: 'planned' } });
  const lead = within(screen.getByRole('region', { name: 'The plan' }));
  expect(lead.getByText('7:30pm')).toBeInTheDocument();
  expect(lead.getByRole('heading', { name: 'Torrisi' })).toBeInTheDocument();
  expect(lead.getByText('Booked')).toBeInTheDocument();
  expect(lead.getByRole('link', { name: 'Directions to Torrisi in Maps' })).toHaveAttribute('href', expect.stringContaining('Torrisi'));
  expect(container).toHaveTextContent(/1 day out/);
  unmount();
  expect(show({ plan: { id: 1, display_name: 'Torrisi', status: 'planned' } }).container).toHaveTextContent('Not booked yet');
});

it('a place with no release rule is in a group of its own', () => {
  const row = { restaurant: { id: 1, name: 'Unsaid' }, window: { state: 'unknown' }, verdict: { cls: '', head: 'Release time not known' } };
  show({ out: [row] });
  expect(screen.getByRole('button', { name: /Release time not known/ })).toHaveTextContent('1');
});

describe('what you can probably still book', () => {
  const place = (id, name, cls) => ({ restaurant: { id, name }, window: { state: 'open' }, verdict: { cls, head: 'x' } });
  const open = { likely: true };

  it('is a list of its own, before what is gone, in the order the server gave', () => {
    show({ alarm: [place(4, 'Later', 'hot')], open_now: [place(1, 'Rolo’s', 'ok'), place(2, 'Thai Diner', ''), place(3, 'Lilia', 'cold')] },
      { openBuckets: open });
    const heads = [...document.querySelectorAll('.dn-bhead')].map((el) => el.textContent);
    expect(heads).toEqual(['›You can probably get2', '›Set an alarm1', '›Mostly gone1']);
    expect([...document.querySelectorAll('.dn-cname')].map((el) => el.textContent)).toEqual(['Rolo’s', 'Thai Diner']);
  });

  it('starts with eight and shows the rest on a tap', () => {
    show({ open_now: Array.from({ length: 11 }, (_, i) => place(i + 1, `Place ${i + 1}`, 'ok')) }, { openBuckets: open });
    expect(document.querySelectorAll('.dn-cname')).toHaveLength(8);
    fireEvent.click(screen.getByRole('button', { name: 'Show all 11' }));
    expect(document.querySelectorAll('.dn-cname')).toHaveLength(11);
  });
});

it('the plan comes first, and a booked night keeps the other places folded', () => {
  const place = (id, name) => ({ restaurant: { id, name, neighborhood: 'Greenpoint', borough: 'Brooklyn' }, window: { state: 'open' }, verdict: { cls: 'ok', head: 'x' } });
  const night = { open_now: [place(1, 'Rolo’s'), place(2, 'Thai Diner')] };
  const { unmount } = show({ ...night, plan: { id: 5, restaurant_id: 1, display_name: 'Rolo’s', reservation_time: '20:00', status: 'confirmed' } });
  const lead = screen.getByRole('region', { name: 'The plan' });
  expect(lead).toHaveTextContent('Greenpoint, Brooklyn');
  expect(lead.compareDocumentPosition(screen.getByRole('button', { name: /You can probably get/ })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole('button', { name: /You can probably get/ })).toHaveAttribute('aria-expanded', 'false');
  unmount();
  show(night);
  expect(screen.queryByRole('region', { name: 'The plan' })).toBeNull();
  expect(screen.getByRole('button', { name: /You can probably get/ })).toHaveAttribute('aria-expanded', 'true');
});

it('a partner reads the plan, records its time and may take it off', async () => {
  const onConfirm = vi.fn().mockResolvedValue();
  viewer.partner = true;
  show({ plan: { id: 5, display_name: 'Rolo’s', status: 'planned' } }, { onConfirm, onRemove: () => {} });
  const lead = within(screen.getByRole('region', { name: 'The plan' }));
  expect(lead.getByRole('button', { name: 'Remove' })).toBeInTheDocument();
  fireEvent.click(lead.getByRole('button', { name: 'Got it?' }));
  await act(async () => { fireEvent.click(lead.getByRole('button', { name: 'Confirm time' })); });
  expect(onConfirm).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 5 }), '19:00');
});

it('"We have a table" is on a night with no booking, for them both, and never on a surprise', () => {
  const button = () => screen.queryByRole('button', { name: 'We have a table' });
  const onTable = () => {};
  let { unmount } = show({}, { onTable });
  expect(button()).toBeInTheDocument();
  unmount();
  ({ unmount } = show({ plan: { id: 5, display_name: 'Rolo’s', reservation_time: '20:00', status: 'confirmed' } }, { onTable }));
  expect(button()).toBeNull();
  unmount();
  viewer.partner = true;
  ({ unmount } = show({}, { onTable }));
  expect(button()).toBeInTheDocument();
  unmount();
  show({ plan: { id: 5, display_name: 'Busy', status: 'planned', locked: true } }, { onTable, onConfirm: () => {} });
  expect(screen.queryByRole('button', { name: /table|Got it|time/ })).toBeNull();
});

it('says who can fill in a missing release time: the partner cannot, so it never tells them to', () => {
  const unknown = { out: [{ restaurant: { id: 1, name: 'Unsaid' }, window: { state: 'unknown' }, verdict: { cls: '', head: 'Release time not known' } }] };
  const open = { openBuckets: { unknown: true } };
  const { container, unmount } = show(unknown, open);
  expect(container).toHaveTextContent('Fill in the drop on the Restaurants screen.');
  unmount();
  try {
    setViewer({ person: 'partner', ownerName: 'Robin' });
    viewer.partner = true;
    const hers = show(unknown, open).container;
    expect(hers).toHaveTextContent('Robin can fill in the drop on the Restaurants screen.');
    expect(hers).not.toHaveTextContent('Fill in the drop');
  } finally {
    setViewer({ person: 'owner', ownerName: 'Owner' });
  }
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

describe('a table typed and not saved (2026-12-28)', () => {
  const form = () => screen.getByRole('form', { name: 'We have a table' });
  const openForm = () => fireEvent.click(screen.getByRole('button', { name: 'We have a table' }));
  const onNight = (date, onTable) => (
    <NightDetail night={{ ...NIGHT, date }} openBuckets={{}} openCards={{}} toggleBucket={() => {}} toggleCard={() => {}}
      onClose={() => {}} onTable={onTable} />);
  beforeEach(() => { drafts.clear(); });

  it('is kept for its night, and only there', () => {
    const { rerender } = render(onNight('2026-12-29', vi.fn()));
    openForm();
    fireEvent.change(within(form()).getByLabelText('Where'), { target: { value: 'Sal’s' } });
    fireEvent.change(within(form()).getByLabelText('Time'), { target: { value: '20:15' } });
    rerender(onNight('2026-12-30', vi.fn()));
    openForm();
    expect(within(form()).getByLabelText('Where')).toHaveValue('');
    expect(within(form()).getByLabelText('Time')).toHaveValue('19:00');
    rerender(onNight('2026-12-29', vi.fn()));
    openForm();
    expect(within(form()).getByLabelText('Where')).toHaveValue('Sal’s');
    expect(within(form()).getByLabelText('Time')).toHaveValue('20:15');
  });

  it('goes with Cancel, and with a save; a save that failed keeps it', async () => {
    const onTable = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
    render(onNight('2026-12-29', onTable));
    const type = () => fireEvent.change(within(form()).getByLabelText('Where'), { target: { value: 'Sal’s' } });
    openForm();
    type();
    fireEvent.click(within(form()).getByRole('button', { name: 'Cancel' }));
    openForm();
    expect(within(form()).getByLabelText('Where')).toHaveValue('');
    type();
    await act(async () => { fireEvent.submit(form()); });
    expect(within(form()).getByLabelText('Where')).toHaveValue('Sal’s');
    expect(drafts.size).toBe(1);
    await act(async () => { fireEvent.submit(form()); });
    expect(drafts.size).toBe(0);
  });
});
