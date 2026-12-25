/**
 * Hide amounts (roadmap X16): the eye blurs every amount in Money on this
 * device, screen readers don't read a hidden figure, and Money blurs whole
 * while the app is in the background.
 */
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { markAll, resetHidden, scrub, setHidden, unmarkAll, useHideAmounts } from './hideAmounts.js';

function Probe() {
  const [hidden, toggle] = useHideAmounts();
  return (
    <div className="section-money">
      <button type="button" aria-pressed={hidden} onClick={toggle}>Hide amounts</button>
      <ul>
        <li><span className="money-row-name">Whole Foods</span><span className="money-row-amount">$84.20</span></li>
      </ul>
      <p className="money-dim">Spending was $1,204, $96 more than usual.</p>
      <button type="button" className="btn">Count as one $2,500 payment</button>
      <button type="button" aria-label="Groceries: $420, see its year">Groceries</button>
      <p className="money-dim">No figures here.</p>
    </div>
  );
}

beforeEach(() => {
  resetHidden();
});
afterEach(() => {
  resetHidden();
  document.documentElement.removeAttribute('data-money-away');
});

// Review Nov 15: a field's value is no text node and options were skipped, so the cushion,
// each target and Funded by's balances stayed readable; share and coin counts too.
function Fields() {
  const [, toggle] = useHideAmounts();
  return (
    <div className="section-money">
      <button type="button" onClick={toggle}>Hide amounts</button>
      <label>Cushion kept back <input inputMode="decimal" defaultValue="500" /></label>
      <label>Funded by <select defaultValue="a"><option value="a">Savings · $12,400</option></select></label>
      <label>Where <select defaultValue="x"><option value="x">Any card</option></select></label>
      <p className="money-row-sub">12.5 shares</p>
      <p className="money-row-sub">0.25 BTC · 3 ETH</p>
      <p className="money-dim">SQ *BLUE BOTTLE 0423 NEW YORK NY</p>
    </div>
  );
}

describe('hide amounts in fields, menus and counts', () => {
  it('marks amount fields and menus that list a figure, and holdings’ counts', async () => {
    render(<Fields />);
    fireEvent.click(screen.getByRole('button', { name: 'Hide amounts' }));
    const cushion = screen.getByLabelText('Cushion kept back');
    await waitFor(() => expect(cushion.hasAttribute('data-amt')).toBe(true));
    // A field keeps its own label.
    expect(cushion.hasAttribute('aria-label')).toBe(false);
    expect(screen.getByLabelText('Funded by').hasAttribute('data-amt')).toBe(true);
    expect(screen.getByLabelText('Where').hasAttribute('data-amt')).toBe(false);
    expect(screen.getByText('12.5 shares').hasAttribute('data-amt')).toBe(true);
    expect(screen.getByText('0.25 BTC · 3 ETH').hasAttribute('data-amt')).toBe(true);
    expect(screen.getByText(/BLUE BOTTLE/).hasAttribute('data-amt')).toBe(false);
    expect(scrub('Bought 5 shares at $150.00')).toBe('Bought hidden amount at hidden amount');
    fireEvent.click(screen.getByRole('button', { name: 'Hide amounts' }));
    await waitFor(() => expect(cushion.hasAttribute('data-amt')).toBe(false));
  });
});

describe('hide amounts', () => {
  it('scrubs figures from words', () => {
    expect(scrub('Spending was $1,204.50, −$96 back')).toBe('Spending was hidden amount, hidden amount back');
  });

  it('the eye marks every amount, hides it from screen readers, and puts all of it back', async () => {
    render(<Probe />);
    const amount = screen.getByText('$84.20');
    expect(amount.hasAttribute('data-amt')).toBe(false);
    fireEvent.click(screen.getByRole('button', { name: 'Hide amounts' }));
    await waitFor(() => expect(amount.hasAttribute('data-amt')).toBe(true));
    expect(document.documentElement.hasAttribute('data-money-hide')).toBe(true);
    expect(amount.getAttribute('aria-hidden')).toBe('true');
    expect(screen.getByText(/Spending was/).getAttribute('aria-hidden')).toBe('true');
    // A control keeps its place; its name loses the figure.
    const payment = screen.getByText('Count as one $2,500 payment');
    expect(payment.getAttribute('aria-hidden')).toBeNull();
    expect(payment.getAttribute('aria-label')).toBe('Count as one hidden amount payment');
    expect(screen.getByRole('button', { name: 'Groceries: hidden amount, see its year' })).toBeTruthy();
    expect(screen.getByText('No figures here.').hasAttribute('data-amt')).toBe(false);

    fireEvent.click(screen.getByRole('button', { name: 'Hide amounts' }));
    await waitFor(() => expect(amount.hasAttribute('data-amt')).toBe(false));
    expect(amount.hasAttribute('aria-hidden')).toBe(false);
    expect(payment.hasAttribute('aria-label')).toBe(false);
    expect(screen.getByRole('button', { name: 'Groceries: $420, see its year' })).toBeTruthy();
    expect(document.documentElement.hasAttribute('data-money-hide')).toBe(false);
  });

  it('is remembered on this device', () => {
    setHidden(true);
    expect(localStorage.getItem('super-app:money-hide-amounts')).toBe('on');
    render(<Probe />);
    expect(screen.getByRole('button', { name: 'Hide amounts' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('still works when storage refuses', () => {
    const spy = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('full'); });
    try {
      render(<Probe />);
      fireEvent.click(screen.getByRole('button', { name: 'Hide amounts' }));
      expect(screen.getByRole('button', { name: 'Hide amounts' }).getAttribute('aria-pressed')).toBe('true');
    } finally {
      spy.mockRestore();
    }
  });

  it('marks what draws later, and leaves an aria-hidden it did not set', async () => {
    setHidden(true);
    const { container } = render(<Probe />);
    const late = document.createElement('span');
    late.textContent = '$12.00';
    const own = document.createElement('span');
    own.setAttribute('aria-hidden', 'true');
    own.textContent = '$5';
    container.querySelector('.section-money').append(late, own);
    await waitFor(() => expect(late.hasAttribute('data-amt')).toBe(true));
    unmarkAll();
    expect(own.getAttribute('aria-hidden')).toBe('true');
    expect(late.hasAttribute('aria-hidden')).toBe(false);
    expect(markAll()).toBeGreaterThan(0);
  });

  it('hides the figures in a chart’s own name and tooltip, and puts them back', async () => {
    const chart = (words) => (
      <div className="section-money">
        <svg role="img" aria-labelledby="t"><title id="t">{words}</title></svg>
      </div>
    );
    setHidden(true);
    const { rerender } = render(<><Probe />{chart('Net worth: $33,000 then, $34,818 at the end')}</>);
    expect(await screen.findByRole('img', { name: 'Net worth: hidden amount then, hidden amount at the end' })).toBeTruthy();
    expect(document.querySelector('svg title').textContent).not.toContain('$');
    rerender(<><Probe />{chart('Net worth: $1 then, $2 at the end')}</>);
    await waitFor(() => expect(document.querySelector('svg title').textContent).toBe('Net worth: hidden amount then, hidden amount at the end'));
    unmarkAll();
    expect(screen.getByRole('img', { name: 'Net worth: $1 then, $2 at the end' })).toBeTruthy();
  });

  // Review Nov 20: a control's scrubbed label kept its first words after React changed them.
  it('names a marked control from its words as they are now', async () => {
    setHidden(true);
    const { container } = render(<Probe />);
    const button = document.createElement('button');
    button.textContent = 'Pay $12.00 now';
    container.querySelector('.section-money').append(button);
    await waitFor(() => expect(button.getAttribute('aria-label')).toBe('Pay hidden amount now'));
    button.textContent = 'Pay $15.00 later';
    await waitFor(() => expect(button.getAttribute('aria-label')).toBe('Pay hidden amount later'));
    unmarkAll();
    expect(button.hasAttribute('aria-label')).toBe(false);
  });

  it('blurs Money whole while the app is in the background', () => {
    render(<Probe />);
    const state = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('hidden');
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    expect(document.documentElement.hasAttribute('data-money-away')).toBe(true);
    state.mockReturnValue('visible');
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    expect(document.documentElement.hasAttribute('data-money-away')).toBe(false);
    state.mockRestore();
  });
});
