/**
 * Filter chips: pressed state on the button itself, one choice by default
 * (a second tap clears it), several with `multiple`, and "Any" for none.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import FilterChips from './FilterChips.jsx';

const OPTIONS = [{ id: 'casual', label: 'Casual' }, { id: 'date', label: 'Date night', count: 4 }];

function Harness({ multiple = false, initial = multiple ? [] : '' }) {
  const [value, setValue] = useState(initial);
  return (
    <>
      <FilterChips label="Occasion" anyLabel="Any" options={OPTIONS} value={value} onChange={setValue}
        multiple={multiple} />
      <output>{JSON.stringify(value)}</output>
    </>
  );
}

const pressed = (name) => screen.getByRole('button', { name }).getAttribute('aria-pressed');

describe('FilterChips', () => {
  it('names its group by the label', () => {
    render(<Harness />);
    expect(screen.getByRole('group', { name: 'Occasion' })).toBeTruthy();
  });

  it('chooses one, and a second tap clears it back to Any', () => {
    render(<Harness />);
    expect(pressed('Any')).toBe('true');
    fireEvent.click(screen.getByRole('button', { name: 'Casual' }));
    expect(pressed('Casual')).toBe('true');
    expect(pressed('Any')).toBe('false');
    fireEvent.click(screen.getByRole('button', { name: 'Casual' }));
    expect(pressed('Any')).toBe('true');
  });

  it('with multiple, toggles each in the options own order', () => {
    render(<Harness multiple />);
    fireEvent.click(screen.getByRole('button', { name: /Date night/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Casual' }));
    expect(document.querySelector('output').textContent).toBe('["casual","date"]');
    fireEvent.click(screen.getByRole('button', { name: 'Any' }));
    expect(document.querySelector('output').textContent).toBe('[]');
  });

  it('shows a count beside the label', () => {
    render(<Harness />);
    expect(screen.getByRole('button', { name: 'Date night 4' })).toBeTruthy();
  });
});

describe('a count of 0 (2026-11-06)', () => {
  const options = [{ id: 'thai', label: 'Thai', count: 6 }, { id: 'nordic', label: 'Nordic', count: 0 },
    { id: 'casual', label: 'Casual' }];

  it('isn’t shown, but a pill without a count is', () => {
    render(<FilterChips label="Cuisine" anyLabel="Any" options={options} value="" onChange={() => {}} />);
    expect(screen.getByRole('button', { name: 'Thai 6' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Casual' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Nordic/ })).toBeNull();
  });

  it('stays while it’s chosen, so it can be cleared', () => {
    render(<FilterChips label="Cuisine" anyLabel="Any" options={options} value="nordic" onChange={() => {}} />);
    expect(screen.getByRole('button', { name: 'Nordic 0' })).toHaveAttribute('aria-pressed', 'true');
  });

  it('a row with nothing to pick isn’t drawn', () => {
    const { container } = render(<FilterChips label="Meal" anyLabel="Any"
      options={[{ id: 'brunch', label: 'Brunch', count: 0 }]} value="" onChange={() => {}} />);
    expect(container.textContent).toBe('');
  });
});
