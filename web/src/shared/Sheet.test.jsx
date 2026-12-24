/**
 * The shared sheet (Sheet.jsx): a titled dialog with a visible Close, closed
 * by Close, Escape and Back, and never so modal that an Undo toast beside
 * it is out of reach.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import Sheet from './Sheet.jsx';

function Harness({ onClose = () => {} }) {
  const [open, setOpen] = useState(true);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)}>Open</button>
      <div role="status"><button type="button">Undo</button></div>
      <Sheet open={open} onClose={() => { onClose(); setOpen(false); }} title="Contramar" titleId="t">
        <p>Tuna tostadas.</p>
      </Sheet>
    </>
  );
}

describe('the sheet', () => {
  it('is a dialog named by its title, with a visible Close', async () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    const sheet = await screen.findByRole('dialog', { name: 'Contramar' });
    expect(sheet).toHaveTextContent('Tuna tostadas.');
    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(onClose).toHaveBeenCalled();
  });

  it('Escape closes it', async () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    await screen.findByRole('dialog', { name: 'Contramar' });
    fireEvent.keyDown(document.activeElement || document.body, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();
  });

  it('Back closes it rather than leaving the page', async () => {
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    await screen.findByRole('dialog', { name: 'Contramar' });
    // jsdom runs Back as two queued tasks, not at once; waited for, not slept on. A fixed 50ms
    // was too short whenever the event loop was slow (the late-effects run, Nov 20).
    act(() => { globalThis.history.back(); });
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  it('leaves the page beside it reachable, so a toast’s Undo can be tapped', async () => {
    render(<Harness />);
    await screen.findByRole('dialog', { name: 'Contramar' });
    expect(screen.getByRole('button', { name: 'Undo' })).toBeInTheDocument();
  });

  it('is named by its title when nothing gives it an id', async () => {
    render(<Sheet open onClose={() => {}} title="More"><p>Trip</p></Sheet>);
    expect(await screen.findByRole('dialog', { name: 'More' })).toBeInTheDocument();
  });
});
