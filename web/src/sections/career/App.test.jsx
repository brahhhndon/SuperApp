/**
 * Career's tabs: five at most (DESIGN.md §6), in the spec's order, with the
 * two pages visited least, Compare and Identity, under More (owner,
 * 2026-11-06). Their addresses still work: #identity lands on Identity,
 * inside More.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import CareerApp from './App.jsx';

vi.mock('../../shared/api.js', () => ({
  career: {
    get: vi.fn(async (path) => (path === '/stats'
      ? { roles: 1, achievements: 2, unverified: 0, dated: 0, to_review: 0 }
      : { profile: { full_name: 'Alex Rivera' }, roles: [{ id: 1 }] })),
  },
}));
vi.mock('./components/Coach.jsx', () => ({ default: () => <p>Coach page</p> }));
vi.mock('./components/Tailor.jsx', () => ({ default: () => <input aria-label="Tailor page" /> }));
vi.mock('./components/History.jsx', () => ({ default: () => <p>History page</p> }));
vi.mock('./components/Talks.jsx', () => ({ default: () => <p>Talks page</p> }));
vi.mock('./components/Compare.jsx', () => ({ default: () => <p>Compare page</p> }));
vi.mock('./components/Identity.jsx', () => ({ default: () => <p>Identity page</p> }));

async function paint(hash = '') {
  history.replaceState(null, '', `/career${hash}`);
  render(<MemoryRouter initialEntries={[`/career${hash}`]}><CareerApp /></MemoryRouter>);
  return screen.findByRole('navigation', { name: 'Career sections' });
}

const tab = (name) => screen.getByRole('button', { name });

beforeEach(() => localStorage.clear());

describe('Career tabs', () => {
  it('are five, in the spec’s order, and a first visit lands on Coach as before', async () => {
    const nav = await paint();
    expect([...nav.querySelectorAll('.section-tab')].map((t) => t.textContent))
      .toEqual(['History', 'Tailor', 'Coach', 'Talks', 'More']);
    expect(tab('Coach')).toHaveAttribute('aria-current', 'page');
    expect(await screen.findByText('Coach page')).toBeTruthy();
  });

  it('an old #identity link lands on Identity, inside More', async () => {
    await paint('#identity');
    expect(tab('More')).toHaveAttribute('aria-current', 'page');
    expect(tab('Identity')).toHaveAttribute('aria-pressed', 'true');
    expect(await screen.findByText('Identity page')).toBeTruthy();
  });

  it('More opens on Compare, then on whichever of the two was last open', async () => {
    await paint();
    fireEvent.click(tab('More'));
    expect(location.hash).toBe('#compare');
    expect(await screen.findByText('Compare page')).toBeTruthy();
    fireEvent.click(tab('Identity'));
    expect(location.hash).toBe('#identity');
    fireEvent.click(tab('Talks'));
    fireEvent.click(tab('More'));
    expect(location.hash).toBe('#identity');
  });

  it('a link to #more opens on the page last open in More, and says so in the address', async () => {
    localStorage.setItem('career.more', 'identity');
    await paint('#more');
    expect(tab('More')).toHaveAttribute('aria-current', 'page');
    expect(await screen.findByText('Identity page')).toBeTruthy();
    expect(location.hash).toBe('#identity');
  });

  it('More remembers a page reached by its old link', async () => {
    await paint('#identity');
    await screen.findByText('Identity page');
    fireEvent.click(tab('Talks'));
    fireEvent.click(tab('More'));
    expect(location.hash).toBe('#identity');
  });

  it('Tailor keeps what was pasted while you look at another tab', async () => {
    await paint();
    expect(screen.queryByLabelText('Tailor page')).toBeNull();
    fireEvent.click(tab('Tailor'));
    fireEvent.change(await screen.findByLabelText('Tailor page'), { target: { value: 'A posting' } });
    fireEvent.click(tab('History'));
    expect(screen.getByLabelText('Tailor page')).not.toBeVisible();
    fireEvent.click(tab('Tailor'));
    expect(screen.getByLabelText('Tailor page')).toBeVisible();
    expect(screen.getByLabelText('Tailor page')).toHaveValue('A posting');
  });
});
