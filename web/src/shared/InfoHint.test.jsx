/**
 * The `?` panel stays inside the screen (shared/InfoHint.jsx): a panel that would hang past
 * either side of a phone is slid back to the 16px margin; one that fits is left alone.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import InfoHint from './InfoHint.jsx';

function rect(left, width) {
  return { left, right: left + width, width, top: 0, bottom: 100, height: 100, x: left, y: 0, toJSON() {} };
}

function openAt(left, width = 320) {
  vi.spyOn(document.documentElement, 'clientWidth', 'get').mockReturnValue(430);
  const spy = vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(rect(left, width));
  render(<InfoHint label="What APR means" title="APR">The yearly rate.</InfoHint>);
  fireEvent.click(screen.getByRole('button', { name: 'What APR means' }));
  spy.mockRestore();
  return screen.getByRole('dialog', { name: 'APR' });
}

describe('InfoHint keeps its panel on screen', () => {
  afterEach(() => vi.restoreAllMocks());

  it('slides a panel past the right edge back inside', () => {
    const panel = openAt(126); // right edge 446, past 430 - 16
    expect(panel.style.getPropertyValue('--info-hint-shift')).toBe('-32px');
  });

  it('slides a panel past the left edge back inside', () => {
    const panel = openAt(4);
    expect(panel.style.getPropertyValue('--info-hint-shift')).toBe('12px');
  });

  it('leaves a panel that fits alone', () => {
    const panel = openAt(40);
    expect(panel.style.getPropertyValue('--info-hint-shift')).toBe('');
  });
});
