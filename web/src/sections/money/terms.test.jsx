/**
 * Money's words, explained where they're shown: a `?` beside a label opens its plain-words meaning, and
 * closes with Escape, focus back on the `?`.
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { Term, TERMS } from './terms.jsx';

afterEach(cleanup);

describe('Term', () => {
  it('opens the meaning beside the label, and closes it with Escape', () => {
    render(<dl><div><dt><Term id="apr">Rate (APR)</Term></dt><dd>24.99%</dd></div></dl>);
    expect(screen.getByText('Rate (APR)')).toBeTruthy();
    const button = screen.getByRole('button', { name: 'What “APR” means' });
    fireEvent.click(button);
    expect(screen.getByRole('dialog', { name: 'APR' }).textContent).toMatch(/yearly interest rate/);
    fireEvent.keyDown(document, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(button);
  });

  it('leaves a label alone when it has no meaning written', () => {
    render(<p><Term id="nope">Kind</Term></p>);
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('says every meaning in a sentence or two of plain words', () => {
    for (const [id, t] of Object.entries(TERMS)) {
      expect(t.title, id).toBeTruthy();
      expect(t.body.length, id).toBeLessThan(240);
      expect(t.body.endsWith('.'), id).toBe(true);
    }
  });
});
