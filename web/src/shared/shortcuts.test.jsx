/**
 * The shortcut registry and the shell's shortcuts (phase 2.6;
 * capture-and-search.md): G then a letter goes to a section, `?` lists them,
 * nothing fires while typing, and single keys can be switched off.
 */
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import App from '../App.jsx';
import { __testing, keyLabels, match, register, setSingleKey } from './shortcuts.js';

const key = (k, extra = {}) => ({ key: k, target: document.body, ...extra });

describe('the registry', () => {
  afterEach(() => { __testing.reset(); setSingleKey(true); });

  it('runs a single key, and a sequence when the second key comes in time', () => {
    const one = register({ id: 'a', keys: '?', label: 'List', run: () => {} });
    const two = register({ id: 'b', keys: 'g d', label: 'Date Night', run: () => {} });
    expect(match(key('?'))?.id).toBe('a');
    expect(match(key('g'), { now: 0 })).toBeNull();
    expect(match(key('d'), { now: 500 })?.id).toBe('b');
    expect(match(key('g'), { now: 0 })).toBeNull();
    expect(match(key('d'), { now: 5000 })).toBeNull();      // too late: D alone is nothing
    one(); two();
  });

  it('ignores single keys while typing, and keeps chords', () => {
    register({ id: 'a', keys: 'g d', label: 'x', run: () => {} });
    register({ id: 'c', keys: 'mod+/', label: 'y', run: () => {} });
    const input = document.createElement('input');
    document.body.append(input);
    const editable = document.createElement('div');
    editable.setAttribute('contenteditable', 'true');
    editable.innerHTML = '<span>word</span>';
    document.body.append(editable);
    expect(match(key('g', { target: input }))).toBeNull();
    expect(match(key('d', { target: input }))).toBeNull();
    expect(match(key('g', { target: editable.firstChild }))).toBeNull();
    expect(match(key('/', { target: input, metaKey: true }))?.id).toBe('c');
    input.remove(); editable.remove();
  });

  it('switched off, single keys do nothing and chords still work', () => {
    register({ id: 'a', keys: '?', label: 'x', run: () => {} });
    register({ id: 'c', keys: 'mod+/', label: 'y', run: () => {} });
    setSingleKey(false);
    expect(match(key('?'))).toBeNull();
    expect(match(key('/', { ctrlKey: true }))?.id).toBe('c');
  });

  it('never takes the keys the Mac web app uses', () => {
    expect(() => register({ id: 'x', keys: 'mod+[', label: 'x', run: () => {} })).toThrow(/Mac web app/);
    expect(() => register({ id: 'x', keys: 'mod+,', label: 'x', run: () => {} })).toThrow(/Mac web app/);
  });

  it('writes a combination as it is pressed', () => {
    expect(keyLabels('g t', true)).toEqual(['G', 'T']);
    expect(keyLabels('mod+/', true)).toEqual(['⌘/']);
    expect(keyLabels('mod+/', false)).toEqual(['Ctrl+/']);
    expect(keyLabels('space shift+space arrowright arrowleft', true)).toEqual([
      'Space', 'ShiftSpace', '→', '←',
    ]);
  });

  it('skips Space on buttons while still allowing Arrow keys on a focused button', () => {
    register({ id: 'next', keys: 'arrowright', label: 'Next', run: () => {} });
    register({ id: 'space-next', keys: 'space', label: 'Next space', run: () => {} });
    register({ id: 'space-prev', keys: 'shift+space', label: 'Prev space', run: () => {} });
    const btn = document.createElement('button');
    document.body.append(btn);
    try {
      expect(match(key(' ', { target: btn }))).toBeNull();
      expect(match(key(' ', { target: btn, shiftKey: true }))).toBeNull();
      expect(match(key('ArrowRight', { target: btn }))?.id).toBe('next');
      expect(match(key(' ', { target: document.body }))?.id).toBe('space-next');
      expect(match(key(' ', { target: document.body, shiftKey: true }))?.id).toBe('space-prev');
      // N4: named keys with Shift held fall back to the unshifted shortcut when no shift+ binding exists.
      expect(match(key('ArrowRight', { target: btn, shiftKey: true }))?.id).toBe('next');
    } finally {
      btn.remove();
    }
  });
});

describe('the shell', () => {
  beforeEach(() => {
    // Date Night's first screen is one object (months, plans, status…): a
    // bare [] there set its months to undefined, and under load the answer
    // landed while G D still had Date Night on screen, which then threw
    // after the test (2026-11-07, a pre-commit run beside two other suites).
    const FIRST = { months: [], plans: [], status: null, alarms: [], drop_checks: [] };
    globalThis.fetch = vi.fn(async (url) => {
      const body = String(url).endsWith('/first-screen') ? FIRST : [];
      return { ok: true, status: 200, statusText: 'OK', json: () => Promise.resolve(body),
        text: () => Promise.resolve(JSON.stringify(body)) };
    });
  });
  afterEach(() => {
    setSingleKey(true);
    document.documentElement.removeAttribute('data-section');
  });

  const renderAt = (path) => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);

  it('G then a letter goes to that section', async () => {
    const user = userEvent.setup();
    renderAt('/today');
    await user.keyboard('gd');
    await waitFor(() => expect(document.documentElement).toHaveAttribute('data-section', 'dining'), { timeout: 5000 });
    await user.keyboard('gc');
    await waitFor(() => expect(document.documentElement).toHaveAttribute('data-section', 'career'), { timeout: 5000 });
  });

  it('? lists the shortcuts, and Esc closes the list', async () => {
    const user = userEvent.setup();
    renderAt('/today');
    await user.keyboard('?');
    const sheet = await screen.findByRole('dialog', { name: 'Keyboard shortcuts' });
    expect(within(sheet).getByText('Date Night')).toBeInTheDocument();
    expect(within(sheet).getByText('Show these shortcuts')).toBeInTheDocument();
    // Escape is Base UI's, listened for from an effect: the sheet is live once focus is inside it
    // (the same effect pass). Pressed before that, on a busy machine, the key was lost.
    await waitFor(() => expect(sheet).toContainElement(document.activeElement));
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog', { name: 'Keyboard shortcuts' })).toBeNull();
  });

  it('closed by ? again, focus goes back to where it was', async () => {
    const user = userEvent.setup();
    renderAt('/today');
    const search = screen.getByRole('button', { name: /Search/ });
    search.focus();
    await user.keyboard('?');
    const sheet = await screen.findByRole('dialog', { name: 'Keyboard shortcuts' });
    expect(sheet).toHaveFocus();
    await user.keyboard('?');
    expect(screen.queryByRole('dialog', { name: 'Keyboard shortcuts' })).toBeNull();
    expect(search).toHaveFocus();
  });

  it('the Display menu switches single keys off, and the list says so', async () => {
    const user = userEvent.setup();
    renderAt('/today');
    await user.click(screen.getByRole('button', { name: /Display/ }));
    // The phone's Sheet (jsdom's width) loads on the first press.
    const keys = await screen.findByRole('radiogroup', { name: 'Single-key shortcuts' });
    await user.click(within(keys).getByRole('radio', { name: 'Off' }));
    await user.keyboard('?');
    expect(screen.queryByRole('dialog', { name: 'Keyboard shortcuts' })).toBeNull();
    await user.keyboard('{Control>}/{/Control}');
    const sheet = await screen.findByRole('dialog', { name: 'Keyboard shortcuts' });
    expect(within(sheet).getByText(/Single-key shortcuts are off/)).toBeInTheDocument();
  });
});
