/**
 * Focus goes back to what opened a sheet, in Safari too (opener.js), and stays inside what is
 * open. Safari does not focus a button when it is pressed: the press focuses the nearest
 * focusable box, `<main>`. `safariPress` does the same here; e2e/focus.spec.js does it in WebKit.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { installKeyboard } from './keyboard.js';
import { installOpener } from './opener.js';
import Sheet from './Sheet.jsx';
import { useFullScreenDialog } from './useFullScreenDialog.js';

let stops;
beforeEach(() => {
  // A touch screen, where a focused text field reads as an open keyboard.
  vi.stubGlobal('matchMedia', (q) => ({ matches: q === '(pointer: coarse)', addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal('visualViewport', Object.assign(new EventTarget(), { height: window.innerHeight, offsetTop: 0 }));
  stops = [installOpener(), installKeyboard()];
});
afterEach(() => {
  stops.forEach((stop) => stop());
  vi.unstubAllGlobals();
});

function safariPress(el) {
  fireEvent.pointerDown(el);
  const box = el.parentElement.closest('[tabindex="-1"]');
  act(() => { if (box) box.focus(); else document.activeElement?.blur(); });
  fireEvent.click(el);
}
const button = (name) => screen.getByRole('button', { name });
const gone = () => waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

function Cover({ onClose }) {
  const box = useFullScreenDialog({ onClose });
  return (
    <div ref={box} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Cover">
      <button type="button" onClick={onClose}>Done</button>
      <button type="button">Next</button>
    </div>
  );
}

function Page() {
  const [open, setOpen] = useState(null);
  const [cards, setCards] = useState(['Soup', 'Stew']);
  const [cover, setCover] = useState(false);
  return (
    <>
      <main id="main" tabIndex={-1}>
        <input aria-label="Search recipes" />
        {cards.map((c) => <button type="button" key={c} onClick={() => setOpen(c)}>{c}</button>)}
      </main>
      <div role="status" style={{ position: 'fixed' }}><button type="button">Undo</button></div>
      <Sheet open={open === 'Soup' || open === 'Stew'} onClose={() => setOpen(null)} title={open || ''} titleId="one" dismissible={!cover}>
        <button type="button" onClick={() => { setCards(['Stew']); setOpen(null); }}>Delete</button>
        <button type="button" onClick={() => setOpen('more')}>More</button>
        <button type="button" onClick={() => setCover(true)}>Cook</button>
        <button type="button">Save</button>
      </Sheet>
      <Sheet open={open === 'more'} onClose={() => setOpen(null)} title="More of it" titleId="two"><p>More.</p></Sheet>
      {cover && <Cover onClose={() => setCover(false)} />}
    </>
  );
}

describe('closing a sheet, as Safari presses', () => {
  it('gives focus to the control that opened it, not to Search, and the bottom bar stays', async () => {
    render(<Page />);
    safariPress(button('Soup'));
    await screen.findByRole('dialog', { name: 'Soup' });
    safariPress(button('Close'));
    await gone();
    await waitFor(() => expect(button('Soup')).toHaveFocus());
    expect(document.documentElement).not.toHaveAttribute('data-keyboard');
  });

  it('an opener that has left the page gives way to the page, never to a text field', async () => {
    render(<Page />);
    safariPress(button('Soup'));
    await screen.findByRole('dialog', { name: 'Soup' });
    safariPress(button('Delete'));
    await gone();
    await waitFor(() => expect(screen.getByRole('main')).toHaveFocus());
    expect(document.documentElement).not.toHaveAttribute('data-keyboard');
  });

  it('a sheet opened from another gives focus to what opened the first', async () => {
    render(<Page />);
    safariPress(button('Stew'));
    await screen.findByRole('dialog', { name: 'Stew' });
    safariPress(button('More'));
    await screen.findByRole('dialog', { name: 'More of it' });
    await waitFor(() => expect(screen.getAllByRole('dialog')).toHaveLength(1));
    safariPress(button('Close'));
    await gone();
    await waitFor(() => expect(button('Stew')).toHaveFocus());
  });

  it('does not take focus from a field that already has it', async () => {
    render(<Page />);
    safariPress(button('Soup'));
    const sheet = await screen.findByRole('dialog', { name: 'Soup' });
    safariPress(button('Close'));
    const search = screen.getByRole('textbox', { name: 'Search recipes' });
    act(() => search.focus());
    await waitFor(() => expect(sheet).not.toBeInTheDocument());
    await act(() => Promise.resolve());
    expect(search).toHaveFocus();
  });
});

describe('Tab in a sheet', () => {
  it('goes round through a toast’s Undo and never closes the sheet or reaches the page behind', async () => {
    const user = userEvent.setup();
    render(<Page />);
    await user.click(button('Soup'));
    const sheet = await screen.findByRole('dialog', { name: 'Soup' });
    await waitFor(() => expect(sheet).toHaveFocus());
    act(() => button('Save').focus());
    await user.tab();
    expect(button('Undo')).toHaveFocus();
    await user.tab();
    expect(button('Close')).toHaveFocus();
    await user.tab({ shift: true });
    expect(button('Undo')).toHaveFocus();
    await user.tab({ shift: true });
    expect(button('Save')).toHaveFocus();
    expect(sheet).toBeInTheDocument();
    // Having been outside and back, it still hands focus back.
    await user.keyboard('{Escape}');
    await gone();
    await waitFor(() => expect(button('Soup')).toHaveFocus());
  });

  it('a Tab that goes past the ends (Safari’s passes over buttons) comes back in, and the sheet stays', async () => {
    render(<Page />);
    fireEvent.click(button('Soup'));
    const sheet = await screen.findByRole('dialog', { name: 'Soup' });
    await waitFor(() => expect(sheet).toHaveFocus());
    act(() => button('Save').focus());
    // Where the browser's own Tab goes after the sheet's last control: Base UI's guard.
    await act(async () => { sheet.parentElement.querySelector('.sheet ~ [data-base-ui-focus-guard]').focus(); });
    expect(sheet).toBeInTheDocument();
    expect(sheet).toHaveFocus();
  });
});

describe('a view over the whole screen', () => {
  it('takes focus, keeps Tab inside, and Escape closes it alone, back to its button', async () => {
    const user = userEvent.setup();
    render(<Page />);
    await user.click(button('Soup'));
    const sheet = await screen.findByRole('dialog', { name: 'Soup' });
    await waitFor(() => expect(sheet).toHaveFocus());
    await user.click(button('Cook'));
    expect(screen.getByRole('dialog', { name: 'Cover' })).toHaveFocus();
    await user.tab();
    expect(button('Done')).toHaveFocus();
    await user.tab({ shift: true });
    expect(button('Next')).toHaveFocus();
    await user.tab();
    expect(button('Done')).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog', { name: 'Cover' })).toBeNull();
    expect(sheet).toBeInTheDocument();
    await waitFor(() => expect(button('Cook')).toHaveFocus());
    // The sheet under it is still in the Tab order.
    await user.tab();
    expect(button('Save')).toHaveFocus();
  });
});
