/**
 * Back closes an open sheet, and a sheet closed any other way leaves no
 * entry behind. jsdom's history is real enough: pushState and back() fire
 * popstate like a browser's.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { StrictMode, useState } from 'react';
import { describe, expect, it } from 'vitest';
import { BrowserRouter, Link, useLocation, useNavigationType } from 'react-router';
import { useBackCloses, useSkipClosedSheets } from './useBackCloses.js';

function Sheet() {
  const [open, setOpen] = useState(false);
  const [why, setWhy] = useState('');
  useBackCloses(open, (reason) => { setWhy(reason); setOpen(false); });
  return (
    <>
      <p data-testid="state">{open ? 'open' : 'closed'} {why}</p>
      <button type="button" onClick={() => setOpen(true)}>Open</button>
      <button type="button" onClick={() => setOpen(false)}>Close</button>
    </>
  );
}
// A sheet that keeps itself open on Back (one with an unsaved change asks first).
function Stays() {
  const [open, setOpen] = useState(false);
  const [asked, setAsked] = useState(0);
  useBackCloses(open, (reason, back) => { setAsked((n) => n + 1); back?.cancel?.(); });
  return (
    <>
      <p data-testid="state">{open ? 'open' : 'closed'} {asked}</p>
      <button type="button" onClick={() => setOpen(true)}>Open</button>
      <button type="button" onClick={() => setOpen(false)}>Close</button>
    </>
  );
}
const press = (name) => fireEvent.click(screen.getByRole('button', { name }));
const state = () => screen.getByTestId('state').textContent;

const tick = () => new Promise((r) => setTimeout(r, 20));

describe('a sheet and the Back button', () => {
  it('opening adds one entry; Back closes the sheet', async () => {
    render(<StrictMode><Sheet /></StrictMode>);
    const start = history.length;
    act(() => press('Open'));
    await act(tick);
    expect(history.length).toBe(start + 1);                 // one entry, StrictMode or not
    expect(state()).toContain('open');
    await act(async () => { history.back(); await tick(); });
    await waitFor(() => expect(state()).toBe('closed back'));
  });

  it('closed by its own button, the entry is taken back out', async () => {
    render(<Sheet />);
    act(() => press('Open'));
    await act(tick);
    const marker = history.state?.sheet;
    expect(marker).toBeTruthy();
    act(() => press('Close'));
    await act(tick);
    await waitFor(() => expect(history.state?.sheet).toBeUndefined());
  });

  it('keeps the router\'s own state on the entry', async () => {
    history.replaceState({ usr: null, key: 'k1', idx: 3 }, '');
    render(<Sheet />);
    act(() => press('Open'));
    await act(tick);
    expect(history.state).toMatchObject({ key: 'k1', idx: 3 });
    act(() => press('Close'));
    await act(tick);
  });

  // Review Nov 20 (L2): a declined Back spent the entry, and the next Back left the page.
  it('a sheet that stays open on Back gets its entry back, so the next Back asks again', async () => {
    render(<Stays />);
    act(() => press('Open'));
    await act(tick);
    const start = history.length;
    // Waited for, not a fixed tick: jsdom runs a Back as more than one turn of the event loop, and on a
    // busy machine (the late-effects run) a 20ms tick ends first.
    await act(async () => { history.back(); });
    await waitFor(() => expect(state()).toBe('open 1'));
    await waitFor(() => expect(history.state?.sheet).toBeTruthy());
    await act(async () => { history.back(); });
    await waitFor(() => expect(state()).toBe('open 2'));
    await waitFor(() => expect(history.state?.sheet).toBeTruthy());
    expect(history.length).toBe(start);
    // That the sheet's own Close then takes its entry out is the test above's job.
    act(() => press('Close'));
    await act(tick);
  });
});

function Linked() {
  const [open, setOpen] = useState(false);
  const location = useLocation();
  useBackCloses(open, () => setOpen(false));
  useSkipClosedSheets(location, useNavigationType());
  return (
    <>
      <p data-testid="at">{location.pathname}</p>
      <button type="button" onClick={() => setOpen(true)}>Open</button>
      {open && <Link to="/b" onClick={() => setOpen(false)}>Open in B</Link>}
      <Link to="/a">A</Link>
    </>
  );
}

describe('a link followed from inside a sheet', () => {
  it('leaves no dead press of Back behind it, and Forward still works', async () => {
    history.pushState(null, '', '/z');
    render(<BrowserRouter><Linked /></BrowserRouter>);
    const at = () => screen.getByTestId('at').textContent;
    // Waited for, not a fixed tick: the hook's own step back comes only once the page has drawn, which
    // the late-effects run holds back.
    const go = async (step, page, onSheet = false) => {
      await act(async () => { history.go(step); await tick(); });
      await waitFor(() => {
        expect(at()).toBe(page);
        expect(Boolean(history.state?.sheet)).toBe(onSheet);
      });
      await act(tick);
    };
    const follow = async (name, page) => {
      await act(async () => { fireEvent.click(screen.getByRole('link', { name })); await tick(); });
      await waitFor(() => expect(at()).toBe(page));
      await act(tick);
    };
    await follow('A', '/a');
    act(() => press('Open'));
    await act(tick);
    await follow('Open in B', '/b');
    await go(-1, '/a');
    await go(1, '/a', true);
    await go(1, '/b');
    await go(-1, '/a');
    await go(-1, '/z');
    expect(at()).toBe('/z');
  });
});
