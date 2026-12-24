/** A new page opens at its top with focus on its heading; Back, tabs and typing are left alone. */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useEffect, useState } from 'react';
import { Link, MemoryRouter, Route, Routes, useLocation, useNavigate, useNavigationType } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useRouteArrival } from './routeArrival.js';

function Late() {
  const [ready, setReady] = useState(false);
  useEffect(() => { const t = setTimeout(() => setReady(true), 200); return () => clearTimeout(t); }, []);
  return ready ? <h1>Late</h1> : <p>Loading</p>;
}
function Frame() {
  const { pathname } = useLocation();
  const navigate = useNavigate();
  useRouteArrival(pathname, useNavigationType());
  return (
    <>
      <Link to="/b">B</Link><Link to="/late">Late</Link><Link to="/a#two">Tab</Link>
      <button type="button" onClick={() => navigate(-1)}>Back</button>
      <input aria-label="Field" onKeyDown={(e) => { if (e.key === 'Enter') navigate('/b'); }} />
      <main id="main" tabIndex={-1}>
        <Routes>
          <Route path="/a" element={<h1>A</h1>} />
          <Route path="/b" element={<h1>B</h1>} />
          <Route path="/late" element={<Late />} />
        </Routes>
      </main>
    </>
  );
}
const show = () => render(<MemoryRouter initialEntries={['/a']}><Frame /></MemoryRouter>);
const link = (name) => { const el = screen.getByRole('link', { name }); act(() => el.focus()); fireEvent.click(el); return el; };

beforeEach(() => {
  vi.stubGlobal('scrollY', 600);
  vi.stubGlobal('scrollTo', vi.fn());
});
afterEach(() => vi.unstubAllGlobals());

describe('arriving on a page', () => {
  it('scrolls to the top and focuses the heading; the first load and Back do neither', () => {
    show();
    expect(document.body).toHaveFocus();
    link('B');
    expect(screen.getByRole('heading', { name: 'B' })).toHaveFocus();
    expect(scrollTo).toHaveBeenCalledTimes(1);
    const back = screen.getByRole('button', { name: 'Back' });
    act(() => back.focus());
    fireEvent.click(back);
    expect(screen.getByRole('heading', { name: 'A' })).toBeInTheDocument();
    expect(back).toHaveFocus();
    expect(scrollTo).toHaveBeenCalledTimes(1);
  });

  it('a tab in the address is not a new page', () => {
    show();
    const tab = link('Tab');
    expect(tab).toHaveFocus();
    expect(scrollTo).not.toHaveBeenCalled();
  });

  it('waits for a heading that comes with the page’s data', async () => {
    show();
    link('Late');
    expect(screen.getByRole('main')).toHaveFocus();
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Late' })).toHaveFocus());
  });

  it('does not take focus from a field', () => {
    show();
    const field = screen.getByRole('textbox');
    act(() => field.focus());
    fireEvent.keyDown(field, { key: 'Enter' });
    expect(screen.getByRole('heading', { name: 'B' })).toBeInTheDocument();
    expect(field).toHaveFocus();
  });
});
