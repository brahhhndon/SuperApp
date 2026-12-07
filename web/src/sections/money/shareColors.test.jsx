/**
 * Display › Section colors › Who paid colors (ShareColors.jsx, 2026-11-11): each person picks the colors
 * of mine / the partner's / joint, on their own profile.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const PARTNER = { person: 'partner', known: true, ownerName: 'Robin', sections: ['today', 'money'] };
const OWNER = { person: 'owner', known: true, ownerName: 'Robin', sections: ['today', 'money', 'career'] };

async function load(person = OWNER) {
  vi.resetModules();
  const viewer = await import('../../shared/viewer.js');
  viewer.setViewer(person);
  const lib = await import('./lib.js');
  lib.setPartnerName('Jordan');
  const { default: ShareColorsPicker } = await import('./ShareColors.jsx');
  return { ShareColorsPicker, viewer };
}

const row = (name) => screen.getByRole('radiogroup', { name: `${name} color` });
const radio = (group, name) => within(group).getByRole('radio', { name });

beforeEach(() => localStorage.clear());
afterEach(() => { cleanup(); localStorage.clear(); document.documentElement.removeAttribute('style'); vi.unstubAllGlobals(); });

describe('the rows', () => {
  it('are the three shares in words, the viewer’s own first, with the default chosen', async () => {
    const { ShareColorsPicker } = await load();
    render(<ShareColorsPicker initial={{}} save={() => Promise.resolve()} />);
    const groups = screen.getAllByRole('radiogroup').map((g) => g.getAttribute('aria-label'));
    expect(groups).toEqual(['My accounts color', 'Jordan’s accounts color', 'Joint accounts color']);
    for (const name of ['My accounts', 'Jordan’s accounts', 'Joint accounts']) {
      expect(radio(row(name), `${name}: the default color`).getAttribute('aria-checked')).toBe('true');
    }
    expect(screen.getByRole('button', { name: 'Reset to default colors' })).toHaveProperty('disabled', true);
  });

  it('offer Default, twelve swatches and gray, each with its name', async () => {
    const { ShareColorsPicker } = await load();
    render(<ShareColorsPicker initial={{}} save={() => Promise.resolve()} />);
    expect(within(row('My accounts')).getAllByRole('radio')).toHaveLength(14);
    expect(radio(row('Joint accounts'), 'Joint accounts: Violet')).toBeTruthy();
    expect(radio(row('Joint accounts'), /Joint accounts: Gray/)).toBeTruthy();
  });

  it('read from her side for his partner: hers first, and still the person’s own keys', async () => {
    const { ShareColorsPicker } = await load(PARTNER);
    const save = vi.fn(() => Promise.resolve());
    render(<ShareColorsPicker initial={{}} save={save} />);
    expect(screen.getAllByRole('radiogroup').map((g) => g.getAttribute('aria-label')))
      .toEqual(['My accounts color', 'Robin’s accounts color', 'Joint accounts color']);
    fireEvent.click(radio(row('My accounts'), 'My accounts: Amber'));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ 'share-partner': 'amber' }));   // hers is `partner` on both screens
  });
});

describe('a pick', () => {
  it('saves the whole set with the section colors as this device has them, and says so', async () => {
    localStorage.setItem('super-app:accents', JSON.stringify({ dining: 'teal' }));
    const { ShareColorsPicker } = await load();
    const save = vi.fn(() => Promise.resolve());
    const onSaved = vi.fn();
    render(<ShareColorsPicker initial={{}} save={save} onSaved={onSaved} />);
    fireEvent.click(radio(row('My accounts'), 'My accounts: Violet'));
    expect(save).toHaveBeenCalledWith({ dining: 'teal', 'share-me': 'violet' });
    expect(radio(row('My accounts'), 'My accounts: Violet').getAttribute('aria-checked')).toBe('true');
    expect(radio(row('My accounts'), 'My accounts: Violet').textContent).toContain('✓');        // never color alone
    await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Saved for every device.'));
    expect(onSaved).toHaveBeenCalledWith({ 'share-me': 'violet' });
  });

  it('paints at once on the root, before the server answers', async () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));                  // never answers
    const { ShareColorsPicker } = await load();
    render(<ShareColorsPicker initial={{}} />);
    fireEvent.click(radio(row('Jordan’s accounts'), 'Jordan’s accounts: Amber'));
    expect(document.documentElement.style.getPropertyValue('--share-partner')).toBe('var(--swatch-amber-9)');
    expect(radio(row('Jordan’s accounts'), 'Jordan’s accounts: Amber').getAttribute('aria-checked')).toBe('true');
  });

  it('says so when the server did not answer, and keeps the pick here', async () => {
    const { ShareColorsPicker } = await load();
    render(<ShareColorsPicker initial={{}} save={() => Promise.reject(new Error('offline'))} />);
    fireEvent.click(radio(row('Joint accounts'), 'Joint accounts: Rose'));
    await waitFor(() => expect(screen.getByRole('status').textContent).toMatch(/Saved on this device/));
    expect(radio(row('Joint accounts'), 'Joint accounts: Rose').getAttribute('aria-checked')).toBe('true');
  });

  it('goes back to a share’s default from its Default chip, leaving the others as picked', async () => {
    const { ShareColorsPicker } = await load();
    const save = vi.fn(() => Promise.resolve());
    render(<ShareColorsPicker initial={{ 'share-me': 'violet', 'share-both': 'rose' }} save={save} />);
    fireEvent.click(radio(row('My accounts'), 'My accounts: the default color'));
    expect(save).toHaveBeenCalledWith({ 'share-both': 'rose' });
  });

  it('resets all three, and leaves the section colors alone', async () => {
    localStorage.setItem('super-app:accents', JSON.stringify({ trip: 'sky', 'share-me': 'violet' }));
    const { ShareColorsPicker } = await load();
    const save = vi.fn(() => Promise.resolve());
    render(<ShareColorsPicker initial={{ 'share-me': 'violet', 'share-partner': 'amber' }} save={save} />);
    fireEvent.click(screen.getByRole('button', { name: 'Reset to default colors' }));
    expect(save).toHaveBeenCalledWith({ trip: 'sky' });
    await waitFor(() => expect(screen.getByRole('status').textContent).toBe('Back to the default colors.'));
    expect(screen.getByRole('button', { name: 'Reset to default colors' })).toHaveProperty('disabled', true);
  });
});

describe('no two shares of one color', () => {
  it('refuses a color another share holds, and says whose', async () => {
    const { ShareColorsPicker } = await load();
    const save = vi.fn(() => Promise.resolve());
    render(<ShareColorsPicker initial={{ 'share-me': 'violet' }} save={save} />);
    const taken = radio(row('Jordan’s accounts'), 'Jordan’s accounts: Violet, in use for My accounts');
    expect(taken.getAttribute('aria-disabled')).toBe('true');
    fireEvent.click(taken);
    expect(save).not.toHaveBeenCalled();
  });

  it('counts a default as holding its nearest color: Money’s teal, sky for hers, gray for joint', async () => {
    const { ShareColorsPicker } = await load();
    render(<ShareColorsPicker initial={{}} save={() => Promise.resolve()} />);
    expect(radio(row('Jordan’s accounts'), /Jordan’s accounts: Teal, in use for My accounts/).getAttribute('aria-disabled')).toBe('true');
    expect(radio(row('My accounts'), /My accounts: Sky, in use for Jordan’s accounts/).getAttribute('aria-disabled')).toBe('true');
    expect(radio(row('My accounts'), /My accounts: Gray, in use for Joint accounts/).getAttribute('aria-disabled')).toBe('true');
    expect(radio(row('My accounts'), 'My accounts: Violet').getAttribute('aria-disabled')).toBeNull();
  });

  it('lets a color go once the share that held it moves on', async () => {
    const { ShareColorsPicker } = await load();
    const save = vi.fn(() => Promise.resolve());
    render(<ShareColorsPicker initial={{ 'share-me': 'violet' }} save={save} />);
    fireEvent.click(radio(row('My accounts'), 'My accounts: Amber'));
    const free = radio(row('Jordan’s accounts'), 'Jordan’s accounts: Violet');
    expect(free.getAttribute('aria-disabled')).toBeNull();
    fireEvent.click(free);
    expect(save).toHaveBeenLastCalledWith({ 'share-me': 'amber', 'share-partner': 'violet' });
  });
});

describe('the sample', () => {
  it('says the three colors in words, so it is never color alone', async () => {
    const { ShareColorsPicker } = await load();
    render(<ShareColorsPicker initial={{ 'share-me': 'violet' }} save={() => Promise.resolve()} />);
    expect(screen.getByRole('img', { name: /Sample: My accounts Violet, Jordan’s accounts Sky, Joint accounts Gray/ })).toBeTruthy();
  });
});
