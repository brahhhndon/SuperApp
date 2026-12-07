/**
 * The theme module.
 *
 * Most of what is worth testing here is failure: storage that throws rather
 * than returns, a stored value that is not one of the three, and the two states
 * that are easy to collapse into one — "dark" and "following a dark system" are
 * the same pixels and must not be the same stored value, because only one of
 * them follows the phone when it changes at sunset.
 */
import { afterEach, describe, expect, it } from 'vitest';
import {
  THEMES,
  THEME_KEY,
  applyTheme,
  nextTheme,
  readTheme,
  resolveTheme,
  writeTheme,
} from './theme.js';

/** A store that throws on every access, which is a private window. */
const hostile = {
  getItem() { throw new DOMException('denied'); },
  setItem() { throw new DOMException('denied'); },
  removeItem() { throw new DOMException('denied'); },
};

const memory = (initial = {}) => {
  const data = { ...initial };
  return {
    getItem: (k) => (k in data ? data[k] : null),
    setItem: (k, v) => { data[k] = String(v); },
    removeItem: (k) => { delete data[k]; },
    data,
  };
};

afterEach(() => {
  document.documentElement.removeAttribute('data-theme');
  document.head.innerHTML = '';
});

describe('reading a stored choice', () => {
  it('defaults to following the system', () => {
    expect(readTheme(memory())).toBe('system');
  });

  it('reads a stored choice back', () => {
    expect(readTheme(memory({ [THEME_KEY]: 'light' }))).toBe('light');
    expect(readTheme(memory({ [THEME_KEY]: 'dark' }))).toBe('dark');
  });

  it('treats an unrecognized value as system rather than trusting it', () => {
    // The value is whatever is in a store this app does not own exclusively,
    // and it ends up in an attribute selector. "sepia" would stamp
    // `data-theme="sepia"`, which matches neither theme block — so the page
    // would resolve to the dark base while the button claimed something else.
    expect(readTheme(memory({ [THEME_KEY]: 'sepia' }))).toBe('system');
    expect(readTheme(memory({ [THEME_KEY]: '' }))).toBe('system');
  });

  it('survives a store that throws instead of returning', () => {
    // `localStorage` is not present-or-absent: the *getter* throws in a private
    // window and wherever site data is blocked. An unreadable store is not an
    // error, it means nobody has chosen.
    expect(readTheme(hostile)).toBe('system');
  });

  it('survives a store that refuses to be written', () => {
    expect(() => writeTheme('dark', hostile)).not.toThrow();
  });
});

describe('writing a choice', () => {
  it('stores an explicit choice', () => {
    const store = memory();
    writeTheme('dark', store);
    expect(store.data[THEME_KEY]).toBe('dark');
  });

  it('removes the key rather than storing the word system', () => {
    // `system` is the absence of a choice. Storing it would work, but it makes
    // "never chose" and "chose to follow" two different values that have to
    // behave identically forever.
    const store = memory({ [THEME_KEY]: 'light' });
    writeTheme('system', store);
    expect(THEME_KEY in store.data).toBe(false);
  });
});

describe('the cycle', () => {
  it('visits all three and returns to the start', () => {
    const seen = [];
    let t = 'system';
    for (let i = 0; i < THEMES.length; i += 1) { seen.push(t); t = nextTheme(t); }
    expect(seen).toEqual(THEMES);
    expect(t).toBe('system');
  });

  it('recovers from a value outside the cycle', () => {
    expect(THEMES).toContain(nextTheme('sepia'));
  });
});

describe('what the reader is actually looking at', () => {
  it('reports the system appearance while following the system', () => {
    // The button says "Auto", which names the setting and not the appearance,
    // so the accessible label has to say which one that currently is.
    expect(resolveTheme('system', true)).toBe('light');
    expect(resolveTheme('system', false)).toBe('dark');
  });

  it('ignores the system once a choice is made', () => {
    expect(resolveTheme('dark', true)).toBe('dark');
    expect(resolveTheme('light', false)).toBe('light');
  });
});

describe('stamping the document', () => {
  it('stamps an explicit choice and unstamps system', () => {
    const root = document.documentElement;
    applyTheme('light', root);
    expect(root.getAttribute('data-theme')).toBe('light');
    applyTheme('system', root);
    // Not `data-theme="system"`: the un-stamped state is what
    // `prefers-color-scheme` governs, and an attribute matching neither theme
    // block would silently resolve to the dark base.
    expect(root.hasAttribute('data-theme')).toBe(false);
  });

  it('does nothing at all without a document', () => {
    expect(() => applyTheme('dark', null)).not.toThrow();
  });

  it('frees the address bar from its media query on an explicit choice', () => {
    // An installed app paints the status bar from these tags. The two of them
    // cover `system` by themselves, but an explicit light choice on a dark OS
    // still matches the dark tag — so the page would go light under a black
    // status bar, which is the thing that most makes an installed app stop
    // looking installed.
    document.head.innerHTML = `
      <meta name="theme-color" content="#0D0E10" media="(prefers-color-scheme: dark)" data-for-scheme="dark">
      <meta name="theme-color" content="#FCFDFF" media="(prefers-color-scheme: light)" data-for-scheme="light">`;
    applyTheme('light', document.documentElement);
    const tags = [...document.querySelectorAll('meta[name="theme-color"]')];
    expect(tags.every((t) => !t.hasAttribute('media'))).toBe(true);

    // ...and hands the decision back when the reader returns to Auto, rather
    // than leaving both tags pinned to the color they were last set to.
    applyTheme('system', document.documentElement);
    expect(tags.map((t) => t.getAttribute('media'))).toEqual([
      '(prefers-color-scheme: dark)',
      '(prefers-color-scheme: light)',
    ]);
  });

  it('does not invent a meta tag that the page does not have', () => {
    expect(() => applyTheme('dark', document.documentElement)).not.toThrow();
    expect(document.querySelectorAll('meta[name="theme-color"]')).toHaveLength(0);
  });
});
