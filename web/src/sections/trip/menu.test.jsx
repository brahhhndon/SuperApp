/**
 * Read a menu (phase 4.10): a photo goes up as `photo`, the rows come back
 * grouped by heading, each price in pesos and dollars, labeled as the
 * model's reading; a failure says why and keeps the last reading.
 */
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import MenuCard, { MenuList, bySection } from './MenuCard.jsx';
import { FxContext } from './money.js';

const READ = { model: 'gemini-3.8-flash', read_at: '2026-10-25T20:00:00Z', items: [
  { original: 'Tacos al pastor', english: 'Spit-roasted pork tacos', price: 85, section: 'Tacos', ask: '' },
  { original: 'Pescado a la talla', english: 'Grilled fish', price: 520, section: 'Del mar', ask: 'sold by weight' },
  { original: 'Huachinango', english: 'Red snapper', price: null, section: 'Del mar', ask: 'market price' },
] };

function open() {
  return render(
      <FxContext.Provider value={{ rate: 0.05 }}><MenuCard /></FxContext.Provider>
  );
}

const photo = () => new File(['jpeg'], 'IMG_0001.jpg', { type: 'image/jpeg' });

afterEach(() => { vi.restoreAllMocks(); });

describe('reading a menu', () => {
  it('sends the photo and shows the dishes, with dollars and the AI label', async () => {
    const sent = [];
    globalThis.fetch = vi.fn(async (url, init) => {
      sent.push([url, init.body]);
      return { ok: true, status: 200, json: async () => READ, headers: { get: () => 'application/json' } };
    });
    open();
    await userEvent.upload(screen.getByLabelText('A photo of the menu'), photo());
    const menu = await screen.findByRole('region', { name: 'The menu, read' });
    expect(sent[0][0]).toBe('/api/trip/menu');
    expect(sent[0][1].get('photo')).toBeInstanceOf(File);
    expect(within(menu).getByText(/Read by gemini-3.8-flash/)).toBeInTheDocument();
    expect(within(menu).getByText('MX$85 · ≈US$4.25')).toBeInTheDocument();
    expect(within(menu).getByText('MX$520 · ≈US$26.00')).toBeInTheDocument();
    expect(within(menu).getByText('market price')).toBeInTheDocument();
    expect(within(menu).getByRole('heading', { name: 'Del mar' })).toBeInTheDocument();
  });

  it('says when the list is not all of the menu', () => {
    const { rerender } = render(<MenuList result={{ ...READ, partial: true }} />);
    expect(screen.getByText('Not all of it')).toBeInTheDocument();
    rerender(<MenuList result={{ ...READ, partial: false }} />);
    expect(screen.queryByText('Not all of it')).toBeNull();
  });

  it('says why when it cannot read one', async () => {
    globalThis.fetch = vi.fn(async () => ({
      ok: false, status: 400, json: async () => ({ detail: 'a menu has to be a photo (JPEG, PNG, WebP or HEIC)' }),
      headers: { get: () => 'application/json' } }));
    open();
    await userEvent.upload(screen.getByLabelText('A photo of the menu'), photo());
    expect(await screen.findByRole('alert')).toHaveTextContent('has to be a photo');
  });

  it('groups rows under their headings in the order printed', () => {
    expect(bySection(READ.items).map((g) => [g.section, g.items.length])).toEqual([['Tacos', 1], ['Del mar', 2]]);
  });
});
