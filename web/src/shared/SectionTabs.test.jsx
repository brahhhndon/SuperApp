/**
 * A section's tabs: one look, and the tab in the address. What is pinned:
 * the hash wins on arrival, then the device's memory, then the first; a
 * choice writes the hash without a history entry; a link inside the app to
 * another tab is followed, even when the section is already open.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, useNavigate } from 'react-router';
import { beforeEach, describe, expect, it } from 'vitest';
import SectionTabs, { useHashTab } from './SectionTabs.jsx';

const TABS = [{ id: 'box', label: 'Box' }, { id: 'make', label: 'Make something' }, { id: 'week', label: 'This week', count: 2 }];

function Section() {
  const [tab, choose] = useHashTab(TABS.map((t) => t.id), { storageKey: 'test.tab' });
  const navigate = useNavigate();
  return (
    <>
      <SectionTabs label="Recipe Box" tabs={TABS} current={tab} onChoose={choose} />
      <button type="button" onClick={() => navigate('/kitchen#week')}>A link to This week</button>
    </>
  );
}

const paint = () => render(<MemoryRouter><Section /></MemoryRouter>);
const tab = (name) => screen.getByRole('button', { name: new RegExp(`^${name}`) });

beforeEach(() => {
  localStorage.clear();
  history.replaceState(null, '', '/kitchen');
});

describe('SectionTabs', () => {
  it('starts on the first, marks the chosen one, and shows a count', () => {
    paint();
    expect(tab('Box')).toHaveAttribute('aria-current', 'page');
    expect(tab('This week')).toHaveTextContent('This week2');
    expect(screen.getByRole('navigation', { name: 'Recipe Box' })).toBeTruthy();
  });

  it('a choice goes in the hash and the device remembers it, with no new history entry', () => {
    paint();
    const entries = history.length;
    fireEvent.click(tab('Make something'));
    expect(tab('Make something')).toHaveAttribute('aria-current', 'page');
    expect(location.hash).toBe('#make');
    expect(localStorage.getItem('test.tab')).toBe('make');
    expect(history.length).toBe(entries);
  });

  it('arrives on the hash first, then the remembered tab', () => {
    localStorage.setItem('test.tab', 'week');
    history.replaceState(null, '', '/kitchen#make');
    paint();
    expect(tab('Make something')).toHaveAttribute('aria-current', 'page');
  });

  it('a remembered tab when the address names none', () => {
    localStorage.setItem('test.tab', 'week');
    paint();
    expect(tab('This week')).toHaveAttribute('aria-current', 'page');
  });

  it('follows a link inside the app to another tab while open', () => {
    paint();
    fireEvent.click(screen.getByRole('button', { name: 'A link to This week' }));
    expect(tab('This week')).toHaveAttribute('aria-current', 'page');
  });
});
