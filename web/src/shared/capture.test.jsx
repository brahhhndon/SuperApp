/**
 * Add: file a capture, check the card, save, undo.
 *
 * The server is stood in for. What is pinned: nothing is written by filing;
 * the card is labeled AI and every field can be changed; changing the kind
 * carries the words over; Save offers Undo, and Undo brings the card back;
 * when Claude cannot answer the card still lets you file it by hand.
 */

import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Capture from './Capture.jsx';
import { capture } from './api.js';
import { api as kitchen } from '../sections/kitchen/api.js';

vi.mock('./api.js', () => ({ capture: { get: vi.fn(), post: vi.fn(), upload: vi.fn() } }));
vi.mock('../sections/kitchen/api.js', () => ({ api: { addShoppingItem: vi.fn(), removeShoppingItem: vi.fn() } }));

const filed = (over = {}) => ({
  id: 'c1', status: 'draft', text: 'Dhamaka on the LES, Blake says get the goat',
  filed: { kind: 'restaurant', kind_name: 'Restaurant', confidence: 0.92, ask: false, how: 'model',
    title: 'Dhamaka', why: 'A restaurant to try.', match: null,
    fields: { name: 'Dhamaka', neighborhood: 'LES', cuisine: 'Indian', note: 'Get the goat.' } },
  ...over,
});

const paint = () => render(<MemoryRouter><Capture /></MemoryRouter>);
const field = () => screen.getByRole('textbox', { name: 'What to add' });

beforeEach(() => {
  vi.clearAllMocks();
  capture.get.mockResolvedValue({ items: [] });
});

describe('filing', () => {
  it('sends the words and shows the card, labeled as AI, without saving anything', async () => {
    capture.post.mockResolvedValueOnce(filed());
    const user = userEvent.setup();
    paint();
    await user.type(field(), 'Dhamaka on the LES, Blake says get the goat');
    await user.click(screen.getByRole('button', { name: 'File it' }));
    const card = await screen.findByRole('group', { name: 'Filed as Restaurant' });
    expect(capture.post).toHaveBeenCalledWith('', { text: 'Dhamaka on the LES, Blake says get the goat' });
    expect(capture.post).toHaveBeenCalledTimes(1);                  // filing, not saving
    expect(within(card).getByText('AI · filed by Claude')).toBeTruthy();
    expect(within(card).getByRole('textbox', { name: 'Name' })).toHaveValue('Dhamaka');
    expect(within(card).getByText('A restaurant to try.')).toBeTruthy();
    expect(field()).toHaveValue('');
  });

  it('asks when Claude could not answer, and still files by hand', async () => {
    capture.post.mockResolvedValueOnce(filed({ filed: { ...filed().filed, kind: 'unknown', kind_name: 'Something else',
      ask: true, why: '', note: 'Claude did not answer (no key). Pick where it goes.', fields: { text: 'Dhamaka' } } }));
    const user = userEvent.setup();
    paint();
    await user.type(field(), 'Dhamaka');
    await user.click(screen.getByRole('button', { name: 'File it' }));
    expect(await screen.findByText(/Claude did not answer/)).toBeTruthy();
    expect(screen.getByText(/pick below/)).toBeTruthy();
    await user.selectOptions(screen.getByRole('combobox', { name: 'Goes to' }), 'restaurant');
    expect(screen.getByRole('textbox', { name: 'Name' })).toHaveValue('');
  });

  it('carries the words over when the kind changes', async () => {
    capture.post.mockResolvedValueOnce(filed());
    const user = userEvent.setup();
    paint();
    await user.type(field(), 'x');
    await user.click(screen.getByRole('button', { name: 'File it' }));
    await screen.findByRole('group', { name: 'Filed as Restaurant' });
    await user.selectOptions(screen.getByRole('combobox', { name: 'Goes to' }), 'recipe');
    expect(screen.getByRole('textbox', { name: 'Title' })).toHaveValue('Dhamaka');
    await user.selectOptions(screen.getByRole('combobox', { name: 'Goes to' }), 'trip_note');
    expect(screen.getByRole('textbox', { name: 'Note' })).toHaveValue('Dhamaka on the LES, Blake says get the goat');
  });

  it('says why a capture could not be filed', async () => {
    capture.post.mockRejectedValueOnce(new Error('Nothing to file: the field is empty.'));
    const user = userEvent.setup();
    paint();
    await user.type(field(), ' x');
    await user.click(screen.getByRole('button', { name: 'File it' }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/Nothing to file/);
  });
});

describe('the shopping list', () => {
  const add = async (user, words) => {
    await user.type(field(), words);
    await user.click(screen.getByRole('button', { name: 'Add to shopping list' }));
  };

  it('takes the words as typed, asks no model, and Undo takes them off again', async () => {
    kitchen.addShoppingItem.mockResolvedValueOnce({ item: { id: 'i1', text: '2 lemons' }, created: true });
    kitchen.removeShoppingItem.mockResolvedValueOnce({});
    const user = userEvent.setup();
    paint();
    expect(screen.getByRole('button', { name: 'Add to shopping list' })).toBeDisabled();
    await add(user, ' 2 lemons ');
    expect(await screen.findByRole('status')).toHaveTextContent('On the shopping list: 2 lemons.');
    expect(screen.getByRole('link', { name: 'Open' })).toHaveAttribute('href', '/kitchen#list');
    expect(kitchen.addShoppingItem).toHaveBeenCalledWith('2 lemons');
    expect(capture.post).not.toHaveBeenCalled();
    expect(field()).toHaveValue('');
    expect(field()).toHaveFocus();
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    expect(kitchen.removeShoppingItem).toHaveBeenCalledWith('i1');
    await waitFor(() => expect(field()).toHaveValue('2 lemons'));
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('adds each line on its own, and one Undo takes them all off', async () => {
    for (const [id, text] of [['i1', 'milk'], ['i2', 'eggs']]) kitchen.addShoppingItem.mockResolvedValueOnce({ item: { id, text }, created: true });
    kitchen.removeShoppingItem.mockResolvedValue({});
    const user = userEvent.setup();
    paint();
    await add(user, 'milk{Enter}eggs');
    expect(await screen.findByRole('status')).toHaveTextContent('2 things are on the shopping list.');
    expect(kitchen.addShoppingItem.mock.calls.slice(-2)).toEqual([['milk'], ['eggs']]);
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(field()).toHaveValue('milk\neggs'));
    expect(kitchen.removeShoppingItem.mock.calls.slice(-2)).toEqual([['i1'], ['i2']]);
  });

  it('keeps the lines that did not go on', async () => {
    kitchen.addShoppingItem.mockResolvedValueOnce({ item: { id: 'i1', text: 'milk' }, created: true }).mockRejectedValueOnce(new Error('You are offline'));
    const user = userEvent.setup();
    paint();
    await add(user, 'milk{Enter}eggs');
    expect(await screen.findByRole('alert')).toHaveTextContent('You are offline');
    expect(field()).toHaveValue('eggs');
    expect(screen.getByRole('status')).toHaveTextContent('On the shopping list: milk.');
    kitchen.removeShoppingItem.mockResolvedValueOnce({});
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(field()).toHaveValue('milk\neggs'));
  });

  it('says when it was there already, with no line of its own to undo', async () => {
    kitchen.addShoppingItem.mockResolvedValueOnce({ item: { id: 'i1', text: '5 lemons' }, created: false });
    const user = userEvent.setup();
    paint();
    await add(user, '4 lemons');
    expect(await screen.findByRole('status')).toHaveTextContent('On the shopping list: 5 lemons.');
    expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull();
  });

  it('keeps the words when it fails', async () => {
    kitchen.addShoppingItem.mockRejectedValueOnce(new Error('You are offline'));
    const user = userEvent.setup();
    paint();
    await add(user, 'milk');
    expect(await screen.findByRole('alert')).toHaveTextContent('You are offline');
    expect(field()).toHaveValue('milk');
  });
});

describe('a photo', () => {
  const shot = () => new File(['png'], 'IMG_0002.PNG', { type: 'image/png' });

  it('sends the photo with the words as a caption and opens the card labeled as read by Claude', async () => {
    capture.upload.mockResolvedValueOnce(filed({ text: 'from the bar', filed: { ...filed().filed, how: 'image' } }));
    const user = userEvent.setup();
    paint();
    await user.type(field(), 'from the bar');
    await user.upload(screen.getByLabelText('File a screenshot or photo'), shot());
    const card = await screen.findByRole('group', { name: 'Filed as Restaurant' });
    const [path, form] = capture.upload.mock.calls[0];
    expect(path).toBe('/image');
    expect(form.get('photo')).toBeInstanceOf(File);
    expect(form.get('caption')).toBe('from the bar');
    expect(capture.post).not.toHaveBeenCalled();                   // filing a photo saves nothing either
    expect(within(card).getByText('AI · read from the photo by Claude')).toBeTruthy();
    expect(field()).toHaveValue('');
  });

  it('says why a photo was refused', async () => {
    capture.upload.mockRejectedValueOnce(new Error('That photo is HEIC, which Claude does not read'));
    const user = userEvent.setup();
    paint();
    await user.upload(screen.getByLabelText('File a screenshot or photo'), shot());
    expect((await screen.findByRole('alert')).textContent).toMatch(/HEIC/);
    expect(capture.upload.mock.calls[0][1].get('caption')).toBeNull();
  });
});

describe('saving', () => {
  it('saves what the card says now, offers Undo, and Undo brings the card back', async () => {
    capture.post
      .mockResolvedValueOnce(filed())
      .mockResolvedValueOnce({ ...filed(), status: 'saved', saved: { label: 'Dhamaka is on the Date Night list', href: '/dining' } })
      .mockResolvedValueOnce(filed());
    const user = userEvent.setup();
    paint();
    await user.type(field(), 'x');
    await user.click(screen.getByRole('button', { name: 'File it' }));
    const name = await screen.findByRole('textbox', { name: 'Name' });
    await user.clear(name);
    await user.type(name, 'Dhamaka NYC');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(capture.post).toHaveBeenNthCalledWith(2, '/c1/save', { kind: 'restaurant',
      fields: { name: 'Dhamaka NYC', neighborhood: 'LES', borough: '', cuisine: 'Indian', price: '', michelin: '', openDays: '',
        bookingUrl: '', note: 'Get the goat.' } });
    const done = await screen.findByRole('status');
    expect(done.textContent).toMatch(/Dhamaka is on the Date Night list/);
    expect(within(done).getByRole('link', { name: 'Open' })).toHaveAttribute('href', '/dining');
    await user.click(within(done).getByRole('button', { name: 'Undo' }));
    expect(capture.post).toHaveBeenNthCalledWith(3, '/c1/undo');
    expect(await screen.findByRole('group', { name: 'Filed as Restaurant' })).toBeTruthy();
  });

  it('sends one Undo however fast it is tapped twice (review, 2026-11-20)', async () => {
    let release;
    const slow = new Promise((resolve) => { release = resolve; });
    capture.post
      .mockResolvedValueOnce(filed())
      .mockResolvedValueOnce({ ...filed(), status: 'saved', saved: { label: 'Saved to Date Night', href: '/dining' } })
      .mockImplementationOnce(() => slow.then(() => filed()))
      .mockRejectedValue(new Error('That capture is not saved.'));
    const user = userEvent.setup();
    paint();
    await user.type(field(), 'x');
    await user.click(screen.getByRole('button', { name: 'File it' }));
    await user.click(await screen.findByRole('button', { name: 'Save' }));
    const done = await screen.findByRole('status');
    const button = within(done).getByRole('button', { name: 'Undo' });
    fireEvent.click(button);
    fireEvent.click(button);
    await act(async () => { release(); await slow; });
    expect(capture.post.mock.calls.filter(([url]) => url.endsWith('/undo'))).toHaveLength(1);
    expect(screen.queryByText('That capture is not saved.')).toBeNull();
  });

  it('keeps the card open with the reason when the server will not save it', async () => {
    capture.post
      .mockResolvedValueOnce(filed({ filed: { ...filed().filed, kind: 'event', kind_name: 'Event',
        fields: { title: 'Jazz', date: '', time: '', venue: 'Vanguard', url: '' } } }))
      .mockRejectedValueOnce(new Error('An event needs its date (YYYY-MM-DD) to be saved.'));
    const user = userEvent.setup();
    paint();
    await user.type(field(), 'x');
    await user.click(screen.getByRole('button', { name: 'File it' }));
    await user.click(await screen.findByRole('button', { name: 'Save' }));
    expect((await screen.findByRole('alert')).textContent).toMatch(/needs its date/);
    expect(screen.getByRole('group', { name: 'Filed as Event' })).toBeTruthy();
  });
});

describe('a restaurant’s page', () => {
  const PAGE = { name: 'Fig & Ash', neighborhood: 'Greenpoint', borough: 'Brooklyn', cuisine: 'French', price: '$$$', michelin: '*',
    openDays: 'Tue, Wed', bookingUrl: 'https://resy.com/cities/new-york-ny/venues/fig-and-ash', note: '' };
  const open = async (match = null) => {
    capture.post.mockResolvedValueOnce(filed({ filed: { ...filed().filed, how: 'schema.org', title: PAGE.name, fields: PAGE, match } }));
    const user = userEvent.setup();
    paint();
    await user.type(field(), 'x');
    await user.click(screen.getByRole('button', { name: 'File it' }));
    return [user, within(await screen.findByRole('group', { name: 'Filed as Restaurant' }))];
  };
  const sent = async (user) => {
    capture.post.mockResolvedValueOnce({ ...filed(), status: 'saved', saved: { label: 'Saved', href: '/dining' } });
    await user.click(screen.getByRole('button', { name: 'Save' }));
    return capture.post.mock.calls[1][1].fields;
  };

  it('shows what the page says, each of it to change', async () => {
    const [user, card] = await open();
    expect(card.getByRole('combobox', { name: 'Price' })).toHaveValue('$$$');
    expect(card.getByRole('combobox', { name: 'Michelin' })).toHaveDisplayValue('★ One star');
    expect(card.getByRole('textbox', { name: 'Booking link' })).toHaveValue(PAGE.bookingUrl);
    expect(card.getByRole('button', { name: 'Tue' })).toHaveAttribute('aria-pressed', 'true');
    await user.click(card.getByRole('button', { name: 'Mon' }));
    await user.click(card.getByRole('button', { name: 'Tue' }));
    await user.selectOptions(card.getByRole('combobox', { name: 'Borough' }), '');
    expect(await sent(user)).toEqual({ ...PAGE, openDays: 'Mon, Wed', borough: '' });
  });

  it('shows only the blanks of one already saved', async () => {
    const [, card] = await open({ section: 'dining', name: 'fig & ash', blanks: ['michelin', 'bookingUrl'], note: '' });
    expect(card.getByText(/Already in Date Night: fig & ash\. These are blank there, and Save fills them in/)).toBeTruthy();
    expect(card.getByRole('combobox', { name: 'Michelin' })).toBeTruthy();
    expect(card.queryByRole('combobox', { name: 'Price' })).toBeNull();
    expect(card.queryByRole('group', { name: 'Open for dinner' })).toBeNull();
  });

  it('says when there is nothing to fill, and shows it all again under another name', async () => {
    const [user, card] = await open({ section: 'dining', name: 'Fig & Ash', blanks: [], note: 'It is saved as booking on Tock.' });
    expect(card.getByText(/It has all of these details/)).toBeTruthy();
    expect(card.getByText('It is saved as booking on Tock.')).toBeTruthy();
    await user.type(card.getByRole('textbox', { name: 'Name' }), ' Bar');
    expect(card.queryByText(/Already in Date Night/)).toBeNull();
    expect(card.getByRole('combobox', { name: 'Price' })).toHaveValue('$$$');
  });
});

describe('the tray', () => {
  it('lists drafts and kept notes; a draft opens as a card', async () => {
    capture.get.mockResolvedValue({ items: [
      filed({ id: 'd1' }),
      { id: 'k1', status: 'kept', text: 'Ask Em about the mole', filed: { kind_name: 'Trip note', title: 'Ask Em' },
        saved: { href: '/trip' } },
    ] });
    const user = userEvent.setup();
    paint();
    const tray = await screen.findByRole('region', { name: 'Waiting' });
    expect(within(tray).getByRole('link', { name: 'Open' })).toHaveAttribute('href', '/trip');
    await user.click(within(tray).getByRole('button', { name: 'File' }));
    expect(await screen.findByRole('group', { name: 'Filed as Restaurant' })).toBeTruthy();
    await waitFor(() => expect(within(screen.getByRole('region', { name: 'Waiting' })).queryByText('Dhamaka')).toBeNull());
  });
});
