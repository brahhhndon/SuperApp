import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SectionColorsPicker } from './SectionColors.jsx';

describe('Display › Section colors', () => {
  it('is one radio group of twelve per section, each section on its own color', () => {
    render(<SectionColorsPicker initial={{}} save={() => Promise.resolve()} />);
    const groups = screen.getAllByRole('radiogroup');
    expect(groups.map((g) => g.getAttribute('aria-label'))).toEqual([
      'Date Night color', 'Recipe Box color', 'NYC Today color', 'Career color', 'Trip color', 'Money color',
    ]);
    const dining = screen.getByRole('radiogroup', { name: 'Date Night color' });
    const radios = dining.querySelectorAll('[role="radio"]');
    expect(radios).toHaveLength(12);
    expect(dining.querySelector('[aria-checked="true"]').getAttribute('aria-label')).toBe('Rose (its own)');
  });

  it('a pick saves the whole set and marks the swatch with a check, not only a color', async () => {
    const save = vi.fn().mockResolvedValue({});
    render(<SectionColorsPicker initial={{ city: 'sky' }} save={save} />);
    const career = screen.getByRole('radiogroup', { name: 'Career color' });
    fireEvent.click(career.querySelector('[aria-label="Teal"]'));
    expect(save).toHaveBeenCalledWith({ city: 'sky', career: 'teal' });
    const chosen = career.querySelector('[aria-checked="true"]');
    expect(chosen.getAttribute('aria-label')).toBe('Teal');
    expect(chosen).toHaveTextContent('✓');
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Saved for every device.'));
  });

  it('says so when the server did not take it, and keeps the pick', async () => {
    const save = vi.fn().mockRejectedValue(new Error('offline'));
    render(<SectionColorsPicker initial={{}} save={save} />);
    fireEvent.click(screen.getByRole('radiogroup', { name: 'Trip color' }).querySelector('[aria-label="Amber"]'));
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Saved on this device'));
    expect(screen.getByRole('radiogroup', { name: 'Trip color' }).querySelector('[aria-checked="true"]')
      .getAttribute('aria-label')).toBe('Amber');
  });

  it('puts every section back on its own color', () => {
    const save = vi.fn().mockResolvedValue({});
    render(<SectionColorsPicker initial={{ dining: 'teal' }} save={save} />);
    fireEvent.click(screen.getByRole('button', { name: 'Use each section’s own' }));
    expect(save).toHaveBeenCalledWith({});
    expect(screen.getByRole('radiogroup', { name: 'Date Night color' }).querySelector('[aria-checked="true"]')
      .getAttribute('aria-label')).toBe('Rose (its own)');
  });
});


describe('Money’s share colors in the same saved set (2026-11-11)', () => {
  afterEach(() => localStorage.clear());

  it('a section’s pick keeps the share colors chosen on this device', () => {
    localStorage.setItem('super-app:accents', JSON.stringify({ 'share-me': 'violet', 'share-both': 'gray' }));
    const save = vi.fn().mockResolvedValue({});
    render(<SectionColorsPicker initial={{ city: 'sky' }} save={save} />);
    fireEvent.click(screen.getByRole('radiogroup', { name: 'Career color' }).querySelector('[aria-label="Teal"]'));
    expect(save).toHaveBeenCalledWith({ city: 'sky', career: 'teal', 'share-me': 'violet', 'share-both': 'gray' });
  });

  it('"Use each section’s own" puts the sections back and leaves the share colors as chosen', () => {
    localStorage.setItem('super-app:accents', JSON.stringify({ dining: 'teal', 'share-partner': 'amber' }));
    const save = vi.fn().mockResolvedValue({});
    render(<SectionColorsPicker initial={{ dining: 'teal', 'share-partner': 'amber' }} save={save} />);
    fireEvent.click(screen.getByRole('button', { name: 'Use each section’s own' }));
    expect(save).toHaveBeenCalledWith({ 'share-partner': 'amber' });
  });

  it('draws the section rows only: the share colors have rows of their own (money/ShareColors.jsx)', () => {
    render(<SectionColorsPicker initial={{ 'share-me': 'violet' }} save={() => Promise.resolve()} />);
    expect(screen.getAllByRole('radiogroup')).toHaveLength(6);
  });
});
