/**
 * The command palette: what it offers, how it narrows, and that choosing
 * does the thing. The dialog is the real Base UI one, in jsdom.
 */
import { SECTIONS } from './sections.js';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import Palette from './Palette.jsx';
import { findItems, goItems, narrow, paletteGroups, readRecent, remember, score } from './paletteItems.js';
import { searchEverything } from './api.js';

vi.mock('./api.js', () => ({ searchEverything: vi.fn() }));

beforeEach(() => { localStorage.clear(); vi.clearAllMocks(); });

describe('what it offers', () => {
  it('every section and its tabs, with the G shortcuts', () => {
    const go = goItems();
    expect(go.find((x) => x.label === 'Recipe Box')).toMatchObject({ href: '/kitchen', keys: 'g r' });
    expect(go.find((x) => x.label === 'Recipe Box: This week').href).toBe('/kitchen#week');
    expect(go.find((x) => x.label === 'Trip: Book').href).toBe('/trip#book');
    expect(go.find((x) => x.label === 'Date Night: Restaurants').href).toBe('/dining#admin');
  });

  it('lists each section\'s tabs in the order its own tab row draws them', () => {
    // The palette kept its own copy and fell behind when Date Night and
    // Career reordered theirs (Nov 6); both now read sections.js.
    const tabsFor = (name) => goItems().filter((x) => x.label.startsWith(`${name}: `)).map((x) => x.label.slice(name.length + 2));
    expect(tabsFor('Date Night')).toEqual(['Board', 'Launch', 'Restaurants', 'Discoveries']);
    // Inside a tab since 2027-01-01, and still a word away here, at the addresses they had.
    expect(goItems().find((x) => x.id === 'go-dining-launchpad').href).toBe('/dining#launchpad');
    expect(goItems().find((x) => x.id === 'go-dining-discoveries').href).toBe('/dining#discoveries');
    expect(tabsFor('Career')).toEqual(['History', 'Tailor', 'Coach', 'Talks', 'Compare', 'Identity']);
    expect(goItems().find((x) => x.label === 'Career: Identity').href).toBe('/career#identity');
    expect(goItems().find((x) => x.label === 'Money: Activity').href).toBe('/money#activity');
  });

  it('narrows by the starts of words first, accents aside', () => {
    expect(narrow(goItems(), 'this week')[0].label).toBe('Recipe Box: This week');
    expect(narrow(goItems(), 'rest')[0].label).toBe('Date Night: Restaurants');
    expect(score({ label: 'Café de Tacuba' }, 'cafe')).toBe(0);
    expect(score({ label: 'Today' }, 'zzz')).toBeNull();
  });

  it('turns search results into Find items, word matches before meaning', () => {
    const found = findItems({ results: {
      kitchen: [{ title: 'Salmon bowls', subtitle: 'Dinner', kind: 'recipe', href: '/kitchen?open=r1' }],
      trip: [{ title: 'El Califa', subtitle: 'Condesa', kind: 'place', how: 'meaning' },
        { title: 'Orinoco', subtitle: 'Roma Norte', kind: 'place' }],
    } });
    expect(found.map((x) => x.label)).toEqual(['Salmon bowls', 'Orinoco', 'El Califa']);
    expect(found[0].href).toBe('/kitchen?open=r1');
    expect(found[2]).toMatchObject({ similar: true, href: '/trip' });
  });

  it('empty, it leads with what was picked recently; Find is never remembered', () => {
    remember('go-kitchen-week');
    remember('find-trip-place-Orinoco');
    remember('go-trip');
    expect(readRecent()).toEqual(['go-trip', 'go-kitchen-week']);
    const groups = paletteGroups({ query: '' });
    expect(groups[0].value).toBe('Recent');
    expect(groups[0].items.map((x) => x.label)).toEqual(['Trip', 'Recipe Box: This week']);
  });

  it('empty, it lists every section, and no page of the app about itself', () => {
    const go = paletteGroups({ query: '', recent: [] }).find((g) => g.value === 'Go to');
    expect(go.items.map((x) => x.label)).toEqual(['Today', 'Search', ...SECTIONS.map((s) => s.name)]);
    expect(paletteGroups({ query: 'speed' })[0].items[0].label).toBe('Speed');
  });

  it.each([['shopping', 'Recipe Box: List'], ['bills', 'Money: Recurring'], ['resume', 'Career: Tailor']])(
    'finds %s, a word its label does not have', (word, label) => {
      expect(paletteGroups({ query: word })[0].items[0].label).toBe(label);
    });

  it('finds the theme under "display"', () => {
    const groups = paletteGroups({ query: 'display', actions: { cycleTheme: () => {} } });
    expect(groups.find((g) => g.value === 'Do').items[0].label).toBe('Switch theme');
  });

  it('every other word belongs to an item there is', () => {
    expect(goItems().filter((x) => x.also)).toHaveLength(10);
  });
});

function Where() {
  const location = useLocation();
  return <p data-testid="where">{location.pathname}{location.hash}</p>;
}

function paint(actions = {}) {
  const onOpenChange = vi.fn();
  render(
    <MemoryRouter initialEntries={['/today']}>
      <Routes><Route path="*" element={<><Where /><Palette open onOpenChange={onOpenChange} actions={actions} /></>} /></Routes>
    </MemoryRouter>,
  );
  return onOpenChange;
}

describe('the palette', () => {
  it('Enter goes to the highlighted item and closes', async () => {
    const onOpenChange = paint();
    const input = await screen.findByRole('combobox', { name: 'Go to, find or do' });
    await userEvent.type(input, 'this week');
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/kitchen#week'));
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('a verb runs', async () => {
    const cycleTheme = vi.fn();
    paint({ cycleTheme });
    await userEvent.type(await screen.findByRole('combobox', { name: 'Go to, find or do' }), 'theme');
    await userEvent.keyboard('{Enter}');
    expect(cycleTheme).toHaveBeenCalledTimes(1);
  });

  it('finds across sections from the server, after a pause', async () => {
    searchEverything.mockResolvedValue({ results: { kitchen: [{ title: 'Salmon bowls', subtitle: 'Dinner',
      kind: 'recipe', href: '/kitchen?open=r1' }] } });
    paint();
    await userEvent.type(await screen.findByRole('combobox', { name: 'Go to, find or do' }), 'salmon');
    const option = await screen.findByRole('option', { name: /Salmon bowls/ });
    expect(searchEverything).toHaveBeenCalledWith('salmon', expect.anything());
    fireEvent.click(option);
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/kitchen'));
  });

  const type = async (words) => userEvent.type(await screen.findByRole('combobox', { name: 'Go to, find or do' }), words);

  it('says the search failed instead of "Nothing matches"', async () => {
    searchEverything.mockRejectedValue(new Error('offline'));
    paint();
    await type('zzzz');
    expect(await screen.findByText('The search didn’t work, so only pages and actions are listed.')).toBeTruthy();
    expect(screen.queryByText(/Nothing matches/)).toBeNull();
  });

  it('says it beside pages that do match, and drops it once a search works', async () => {
    searchEverything.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({ results: {} });
    paint();
    await type('recipe');
    expect(await screen.findByText(/The search didn’t work/)).toBeTruthy();
    expect(screen.getByRole('option', { name: /Recipe Box: This week/ })).toBeTruthy();
    await type(' box');
    await waitFor(() => expect(searchEverything).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByText(/The search didn’t work/)).toBeNull());
  });

  it('names a section that could not be searched, and claims no match only when all could', async () => {
    searchEverything.mockResolvedValueOnce({ results: {}, errors: { kitchen: 'x', trip: 'y' } }).mockResolvedValue({ results: {}, errors: {} });
    paint();
    await type('zzzz');
    expect(await screen.findByText('Recipe Box and Trip could not be searched.')).toBeTruthy();
    expect(screen.queryByText(/Nothing matches/)).toBeNull();
    await type('z');
    expect(await screen.findByText('Nothing matches. Search looks further.')).toBeTruthy();
  });

  it('claims nothing while the answer is on its way', async () => {
    searchEverything.mockReturnValue(new Promise(() => {}));
    paint();
    await type('zzzz');
    expect(await screen.findByText('Looking…')).toBeTruthy();
    expect(screen.queryByText(/Nothing matches/)).toBeNull();
  });

  it('Escape asks to close', async () => {
    const onOpenChange = paint();
    await screen.findByRole('combobox', { name: 'Go to, find or do' });
    await act(async () => { await userEvent.keyboard('{Escape}'); });
    expect(onOpenChange).toHaveBeenCalledWith(false);
    expect(within(document.body).queryByText('nothing')).toBeNull();
  });
});
