/**
 * Text size and page width (display.js), and the Display menu that sets them
 * with density. The first-paint script in index.html must stamp the same keys
 * and values the module does, or a reload flashes the wrong size.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import DisplayMenu from './DisplayMenu.jsx';
import {
  TEXT_SIZE_KEY, TEXT_SIZES, WIDTH_KEY, WIDTHS, applyTextSize, followsSystemTextSize,
  readTextSize, writeTextSize,
} from './display.js';

const indexHtml = readFileSync(resolve(process.cwd(), 'index.html'), 'utf8');
const tokens = readFileSync(resolve(process.cwd(), 'src/shared/tokens.css'), 'utf8');

function memory() {
  const data = new Map();
  return { getItem: (k) => data.get(k) ?? null, setItem: (k, v) => data.set(k, v), removeItem: (k) => data.delete(k) };
}

afterEach(() => {
  const root = document.documentElement;
  ['data-text-size', 'data-width', 'data-density'].forEach((a) => root.removeAttribute(a));
  try { globalThis.localStorage.clear(); } catch { /* none */ }
});

describe('text size', () => {
  it('stores the default as absence and stamps nothing for it', () => {
    const store = memory();
    writeTextSize('large', store);
    expect(readTextSize(store)).toBe('large');
    writeTextSize('normal', store);
    expect(store.getItem(TEXT_SIZE_KEY)).toBeNull();
    const root = document.createElement('html');
    applyTextSize('small', root);
    expect(root.getAttribute('data-text-size')).toBe('small');
    applyTextSize('normal', root);
    expect(root.hasAttribute('data-text-size')).toBe(false);
  });

  it('every stamped value sets a root size in tokens.css, off the iPhone path', () => {
    // The ladder is in rem, so a text size is one root font-size. It is
    // written twice: for browsers without `-apple-system-body`, and for those
    // with it that have a pointer (Safari on the Mac).
    for (const size of TEXT_SIZES.filter((s) => s !== 'normal')) {
      const rules = [...tokens.matchAll(
        new RegExp(`:root\\[data-text-size='${size}'\\] \\{ font-size: ([0-9.]+)%; \\}`, 'g'))];
      expect(rules, size).toHaveLength(2);
      expect(rules[0][1]).toBe(rules[1][1]);
    }
  });

  it('follows the iPhone only where the stylesheet does', () => {
    const win = (supports, hoverNone) => ({
      CSS: { supports: (prop, value) => supports && prop === 'font' && value === '-apple-system-body' },
      matchMedia: (q) => ({ matches: q === '(hover: none)' && hoverNone }),
    });
    expect(followsSystemTextSize(win(true, true))).toBe(true);    // iPhone
    expect(followsSystemTextSize(win(true, false))).toBe(false);  // Safari on the Mac
    expect(followsSystemTextSize(win(false, true))).toBe(false);  // another phone
    expect(followsSystemTextSize(null)).toBe(false);
    expect(tokens).toMatch(/@supports \(font: -apple-system-body\) \{\s*@media \(hover: none\)/);
  });

  it('the first-paint script stamps the same keys and values', () => {
    expect(indexHtml).toContain(`'${TEXT_SIZE_KEY}'`);
    expect(indexHtml).toContain(`'${WIDTH_KEY}'`);
    for (const size of TEXT_SIZES.filter((s) => s !== 'normal')) expect(indexHtml).toContain(`'${size}'`);
    for (const width of WIDTHS.filter((w) => w !== 'standard')) expect(indexHtml).toContain(`'${width}'`);
    expect(tokens).toContain(":root[data-width='wide']");
  });
});

describe('the Display menu', () => {
  it('sets text size, spacing and width on the page, and keeps them', async () => {
    render(<MemoryRouter><DisplayMenu /></MemoryRouter>);
    await userEvent.click(screen.getByRole('button', { name: /Display/ }));
    // On a phone (jsdom's width) the menu opens in the Sheet, which loads on
    // the first press.
    await userEvent.click(await screen.findByRole('radio', { name: 'Large' }));
    await userEvent.click(screen.getByRole('radio', { name: 'Compact' }));
    await userEvent.click(screen.getByRole('radio', { name: 'Wide' }));
    const root = document.documentElement;
    expect(root.getAttribute('data-text-size')).toBe('large');
    expect(root.getAttribute('data-density')).toBe('compact');
    expect(root.getAttribute('data-width')).toBe('wide');
    expect(screen.getByRole('radio', { name: 'Large' }).getAttribute('aria-checked')).toBe('true');
    expect(readTextSize()).toBe('large');
  });

  it('on the iPhone, says where text size is set instead of offering it', async () => {
    const supports = vi.fn((prop, value) => prop === 'font' && value === '-apple-system-body');
    vi.stubGlobal('CSS', { supports });
    vi.stubGlobal('matchMedia',
      (q) => ({ matches: q === '(hover: none)', media: q, addEventListener() {}, removeEventListener() {} }));
    try {
      render(<MemoryRouter><DisplayMenu /></MemoryRouter>);
      await userEvent.click(screen.getByRole('button', { name: /Display/ }));
      expect(await screen.findByText(/Follows your iPhone/)).toBeTruthy();
      expect(screen.queryByRole('radio', { name: 'Large' })).toBeNull();
      expect(screen.getByRole('radio', { name: 'Compact' })).toBeTruthy();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('flags a slow moment with the screen it happened on', async () => {
    const fetchMock = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ id: 1 }) }));
    vi.stubGlobal('fetch', fetchMock);
    try {
      render(<MemoryRouter initialEntries={['/kitchen/abc']}><DisplayMenu /></MemoryRouter>);
      await userEvent.click(screen.getByRole('button', { name: /Display/ }));
      await userEvent.click(await screen.findByRole('button', { name: 'That felt slow' }));
      expect(await screen.findByText(/Noted/)).toBeTruthy();
      // The menu also asks for Gmail's status (MailSettings.jsx); this is the one that sends the moment.
      const [url, init] = fetchMock.mock.calls.find(([, i]) => i?.method === 'POST');
      expect(url).toBe('/api/usage');
      expect(JSON.parse(init.body)).toMatchObject({ kind: 'friction', route: '/kitchen' });
      expect(screen.getByRole('link', { name: 'Speed on your devices' })).toHaveAttribute('href', '/vitals');
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it('closes on Escape', async () => {
    render(<MemoryRouter><DisplayMenu /></MemoryRouter>);
    await userEvent.click(screen.getByRole('button', { name: /Display/ }));
    expect(await screen.findByRole('group', { name: 'Display' })).toBeTruthy();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('group', { name: 'Display' })).toBeNull();
  });
});
