/**
 * A screen that throws shows its own card, the frame around it keeps working,
 * and going somewhere else clears it.
 */
import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Boundary from './Boundary.jsx';

function Broken({ when }) {
  if (when) throw new Error("Cannot read properties of null (reading 'sorted')");
  return <p>The screen</p>;
}

function Frame() {
  const [where, setWhere] = useState('/money#activity');
  return (
    <>
      <nav><button type="button" onClick={() => setWhere('/home')}>Home tab</button></nav>
      <Boundary resetKey={where}>
        <Broken when={where === '/money#activity'} />
      </Boundary>
    </>
  );
}

beforeEach(() => { vi.spyOn(console, 'error').mockImplementation(() => {}); });
afterEach(() => { vi.restoreAllMocks(); });

describe('a screen that stops working', () => {
  it('shows its card in place of the screen, and the frame stays', () => {
    render(<Frame />);
    expect(screen.getByRole('alert')).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'This screen stopped working' })).toBeTruthy();
    expect(screen.getByText(/reading 'sorted'/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Home tab' })).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Today' }).getAttribute('href')).toBe('/today');
  });

  it('clears when you go somewhere else', () => {
    render(<Frame />);
    fireEvent.click(screen.getByRole('button', { name: 'Home tab' }));
    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByText('The screen')).toBeTruthy();
  });

  it('says so in the console, with where it happened', () => {
    render(<Frame />);
    expect(console.error.mock.calls.some((c) => c[0] === 'A screen stopped working:')).toBe(true);
  });

  it('around the whole app, says the app and offers a reload', () => {
    render(<Boundary whole><Broken when /></Boundary>);
    expect(screen.getByRole('heading', { name: 'The app stopped working' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Reload' })).toBeTruthy();
  });
});
