/**
 * The token system's invariants.
 *
 * The design rule is "a component never hardcodes a color or a font — it reads
 * a token, and the token is what changes per section." That rule is only worth
 * anything if every section actually fills every slot: a missing one falls back
 * to whatever `:root` happens to say, which is dining's palette, and the result
 * is one section rendering with another's colors. That is invisible in review
 * and obvious to whoever opens the page.
 *
 * Read from the source rather than the browser because jsdom does not resolve
 * custom properties across an external stylesheet. The parsing here is crude on
 * purpose — a real CSS parser would be a dependency to check three blocks.
 */
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import { SECTIONS } from './sections.js';

// Resolved from the project root rather than `import.meta.url`: under vitest's
// jsdom environment that is not a file: URL, and `fileURLToPath` refuses it.
const read = (name) => readFileSync(resolve(process.cwd(), 'src/shared', name), 'utf8');
const css = read('tokens.css');
const paletteCss = read('palette.css');
/* palette.css's own :root: every scale step as a literal, dark and light. */
const paletteRoot = (() => {
  const m = /^:root \{/m.exec(paletteCss);
  return paletteCss.slice(m.index + m[0].length, paletteCss.indexOf('}', m.index));
})();
const paletteHex = (name) => {
  const m = new RegExp(`${name}:\\s*(#[0-9A-Fa-f]{6});`).exec(paletteRoot);
  if (!m) throw new Error(`palette.css has no literal ${name}`);
  return m[1];
};
const shellCss = read('shell.css');
const indexHtml = readFileSync(resolve(process.cwd(), 'index.html'), 'utf8');
const themeJs = read('theme.js');
const manifest = JSON.parse(
  readFileSync(resolve(process.cwd(), 'public/manifest.webmanifest'), 'utf8'),
);

/* `:root`'s own block. Anchored at the start of a line because the file's prose
   says ":root" several times before the selector appears, and matching the first
   occurrence of the text would read a comment and then the next brace it found. */
const rootBody = (() => {
  const m = /^:root \{/m.exec(css);
  if (!m) throw new Error('tokens.css has no :root block');
  const open = m.index + m[0].length - 1;
  return css.slice(open + 1, css.indexOf('}', open));
})();

/** The declarations inside one selector's block. */
function blockFor(selector) {
  const start = css.indexOf(selector);
  if (start === -1) return null;
  const open = css.indexOf('{', start);
  const close = css.indexOf('}', open);
  return css.slice(open + 1, close);
}

function definedTokens(block) {
  return new Set([...block.matchAll(/(--[a-z0-9-]+)\s*:/g)].map((m) => m[1]));
}

/** Every slot a component may rely on. */
const SEMANTIC_TOKENS = [
  '--ground',
  '--surface',
  '--surface-2',
  '--rule',
  '--ink',
  '--ink-dim',
  '--accent',
  '--positive',
  '--warning',
  '--critical',
  '--font-display',
];

/**
 * Nothing in tokens.css differs between sections any more.
 *
 * Each section used to state its own accent here. Since the palette became
 * generated (docs/DESIGN.md §1), a section's whole difference is which scale
 * `--tone-N` points at, and that lives in palette.css. A section block in
 * tokens.css may still map a ported stylesheet's own names (`--brass`,
 * `--k-*`), but never a shared slot: that would be a section quietly
 * reintroducing its own ground and pulling apart from the others.
 */
describe('one design, three accents', () => {
  for (const section of SECTIONS) {
    it(`${section.id} paints with its own scale and overrides no shared slot`, () => {
      const start = paletteCss.indexOf(`[data-section='${section.id}'] {`);
      expect(start, `palette.css has no block for ${section.id}`).toBeGreaterThan(-1);
      const tones = definedTokens(paletteCss.slice(start, paletteCss.indexOf('}', start)));
      expect([...tones].sort()).toEqual(
        Array.from({ length: 12 }, (_, i) => `--tone-${i + 1}`).sort());

      const block = blockFor(`[data-section='${section.id}']`);
      const defined = block ? definedTokens(block) : new Set();
      const drifted = SEMANTIC_TOKENS.filter((t) => defined.has(t));
      expect(drifted, `${section.id} overrides a shared token — the point of the shared set is that it is shared`).toEqual([]);
    });
  }

  it('the three accents are actually different', () => {
    // Two accents a few degrees apart is the worst distance: close enough to
    // look like a mistake rather than a choice. dining's brass and kitchen's
    // turmeric were #D9A93C and #E3A03C.
    // Read from `:root`, which is where the four accents are declared. The
    // section blocks alias them so `/today` — a page with no `[data-section]`
    // at all — can read all four, so there is no hex in a section block to
    // read any more. Checking the canonical values is the better test anyway:
    // an alias cannot collide without the thing it aliases colliding first.
    const accents = SECTIONS.map((s) => paletteHex(`--${s.id}-9`).toLowerCase());
    expect(new Set(accents).size).toBe(SECTIONS.length);
  });

  it("kitchen's card background and its separators stay distinct", () => {
    // `--k-paper` is the recipe card's background (the card is light on a dark
    // page) and `--k-paper-rule` is what is drawn on it — a 4px left border, a
    // rule above the times row, a match-bar track.
    //
    // The palette merge briefly pointed both at `--ink`, and all three
    // separators vanished. Nothing failed, nothing looked broken, they were
    // just gone.
    //
    // These were `--k-text` and `--k-text-dim`, which is the naming that made
    // the light-mode bug possible: a token called "text" was a background, so
    // following the theme with it looked obviously right and painted the card
    // near-black. The names say which surface they belong to now.
    const block = blockFor("[data-section='kitchen']");
    const value = (name) =>
      new RegExp(`${name}:\\s*([^;]+);`).exec(block)[1].trim();
    expect(value('--k-paper')).not.toBe(value('--k-paper-rule'));
    // ...and the two that went back to meaning text do follow the theme.
    expect(value('--k-text')).toBe('var(--ink)');
  });

  it(':root defines a complete set, so a section-less route still renders', () => {
    // The brief moment before the shell stamps the attribute, and now also the
    // permanent home of everything except the accent.
    const defined = definedTokens(blockFor(':root'));
    for (const token of SEMANTIC_TOKENS) expect(defined).toContain(token);
  });
});

describe('the shared scale is shared', () => {
  it('lives on :root, not in a section', () => {
    const root = definedTokens(blockFor(':root'));
    for (const token of ['--text-md', '--text-3xl', '--space-4', '--radius', '--font-body', '--font-data']) {
      expect(root).toContain(token);
    }
  });

  it('no section redefines the type scale', () => {
    // The whole point of a shared ladder is that the desktop media query moves
    // all of it at once. A section overriding one step would silently opt out.
    for (const section of SECTIONS) {
      // career and trip have no block here at all now: their palette is the
      // generated scale, and they rename nothing.
      const defined = definedTokens(blockFor(`[data-section='${section.id}']`) || '');
      const scaleOverrides = [...defined].filter((t) => t.startsWith('--text-') || t.startsWith('--space-'));
      expect(scaleOverrides, `${section.id} overrides the shared scale`).toEqual([]);
    }
  });

  it('the expanded query restates the whole ladder', () => {
    const block = desktopBlockFor('--text-');
    expect(block, 'no expanded type block').not.toBeNull();
    for (const step of ['--text-2xs', '--text-md', '--text-3xl', '--text-display']) {
      expect(block).toContain(`${step}:`);
    }
  });
});

describe('the frame grows, the text does not', () => {
  /* Two different jobs, and conflating them is the usual way a "make it use
     the screen" change goes wrong. `--shell-max` caps the frame and should
     step up on a wide monitor; `--measure` caps a line of running text at 68
     characters and must never move, because a 200-character line is unreadable
     on any monitor. */

  // Size classes by name (media.css), ordered by their threshold.
  const CLASS_AT = { '--medium': 600, '--expanded': 840, '--large': 1200, '--xl': 1600 };
  const rootSteps = [...css.matchAll(/@media \((--[a-z]+)\)\s*\{\s*:root\s*\{([^}]*)\}/g)]
    .map(([whole, name, body]) => [whole, CLASS_AT[name], body]);

  it('the frame steps up on a wide screen', () => {
    const widened = rootSteps.filter(([, , body]) => /--shell-max/.test(body));
    expect(widened.length).toBeGreaterThanOrEqual(2);

    const values = widened.map(([, at, body]) => [
      Number(at),
      Number(/--shell-max:\s*(\d+)px/.exec(body)[1]),
    ]).sort((a, b) => a[0] - b[0]);

    // Each step is wider than the one below it, and all of them beat the base.
    const base = Number(/--shell-max:\s*(\d+)px/.exec(blockFor(':root'))[1]);
    expect(values[0][1]).toBeGreaterThan(base);
    values.forEach(([, width], i) => {
      if (i > 0) expect(width).toBeGreaterThan(values[i - 1][1]);
    });
  });

  it('no breakpoint widens the reading measure', () => {
    const offenders = rootSteps
      .filter(([, , body]) => /--measure/.test(body))
      .map(([, at]) => at);
    expect(offenders).toEqual([]);
  });

  it('the sections read the frame token rather than hardcoding a width', () => {
    /* Each section used to cap its own container at a literal — kitchen at
       1000px, city at 1100 — so widening the token did nothing at all. Found
       by measuring the rendered page rather than by reading the stylesheet:
       the token said 1680 and the recipe grid was 964 wide. */
    const sectionCss = SECTIONS.map((s) => [
      s.id,
      readFileSync(resolve(process.cwd(), `src/sections/${s.id}/styles.css`), 'utf8'),
    ]);
    const missing = sectionCss
      .filter(([, text]) => !/--shell-max/.test(text))
      .map(([id]) => id);
    expect(missing).toEqual([]);
  });
});

describe('sections do not disagree with the registry', () => {
  it('every section in the registry has a palette, and vice versa', () => {
    const inCss = [...paletteCss.matchAll(/\[data-section='([a-z-]+)'\]/g)].map((m) => m[1]);
    expect(new Set(inCss)).toEqual(new Set(SECTIONS.map((s) => s.id)));
  });
});

describe('the chrome stays put', () => {
  it('the nav uses the shared body face, not the section display face', () => {
    // Using --font-display made the whole nav change typeface between sections
    // — Bodoni on dining, Bricolage on kitchen — so the frame shifted every
    // time the contents did. Caught by looking at it, kept honest here.
    const block = shellCss.slice(shellCss.indexOf('.shell-tab-name'));
    const rule = block.slice(0, block.indexOf('}'));
    expect(rule).toContain('var(--font-body)');
    expect(rule).not.toContain('var(--font-display)');
  });

  it('the shell reads tokens rather than hardcoding colors', () => {
    // Any hex outside a token definition is a color that will be wrong in two
    // of the three sections.
    const hexes = shellCss.match(/#[0-9a-fA-F]{3,8}\b/g) || [];
    expect(hexes).toEqual([]);
  });
});

describe('section stylesheets are scoped to their wrapper, not the document', () => {
  const read = (name) => readFileSync(resolve(process.cwd(), 'src/sections', name, 'styles.css'), 'utf8');

  for (const section of ['dining', 'kitchen']) {
    it(`${section} prefixes every selector with .section-${section}`, () => {
      const css = read(section).replace(/\/\*[\s\S]*?\*\//g, '');
      const selectors = [...css.matchAll(/(?:^|\}|\{)\s*([^{}@]+?)\s*\{/gm)]
        .flatMap((m) => m[1].split(',').map((s) => s.trim()))
        .filter((s) => s && !/^(from|to|\d+%)$/.test(s));
      const unscoped = selectors.filter((s) => !s.startsWith(`.section-${section}`));
      expect(unscoped).toEqual([]);
    });

    it(`${section} defines no document-level rules`, () => {
      // html, body and * belong to tokens.css. A section redefining them would
      // apply everywhere and win by load order rather than by intent.
      const css = read(section);
      expect(css).not.toMatch(/(^|\})\s*(html|body|\*)\s*[,{]/);
    });
  }

  it('the scope is a wrapper class, never [data-section]', () => {
    // They look equivalent and are not. [data-section] sits on <html>, so
    // scoping rules there matches the whole document — and kitchen styles bare
    // input, select and textarea, which would then reach the shell's chrome.
    // Verified in a browser: outside .section-kitchen those stay at browser
    // defaults, inside they pick up kitchen's plum.
    for (const section of ['dining', 'kitchen']) {
      expect(read(section)).not.toContain('[data-section=');
    }
  });

  it('kitchen still styles bare form elements, which is why scoping matters', () => {
    // If this stops being true the risk is gone, and so is the reason for the
    // wrapper class — worth knowing rather than silently over-engineering.
    expect(read('kitchen')).toMatch(/\.section-kitchen\s+(input|textarea|select)/);
  });
});

/* The rule at the top of tokens.css says a component never hardcodes a color
 * or a font. Nothing checked the font half, and kitchen's ported stylesheet
 * broke it 36 times — so changing `--font-display` moved the body text and left
 * every heading, pill and data label on the old face. The app looked like it had
 * two typographic systems because it did.
 *
 * `inherit` is allowed: it is a deliberate "whatever my parent uses", not a
 * second source of truth. A bare generic (`monospace`) is allowed for the same
 * reason — it names a class of face, not a face. */
describe('no section hardcodes a typeface', () => {
  // Comments are stripped before scanning. This guard read the raw file and a
  // prose comment that happened to contain the words `font-family: inherit`
  // failed it — an instrument matching its own explanation, which this repo has
  // now done four times. A comment is not a declaration.
  const sectionCss = (id) =>
    readFileSync(resolve(process.cwd(), `src/sections/${id}/styles.css`), 'utf8')
      .replace(/\/\*[\s\S]*?\*\//g, '');

  const ALLOWED = new Set(['inherit', 'monospace', 'sans-serif', 'serif']);

  const hardcoded = (text) =>
    [...text.matchAll(/font-family:\s*([^;}]+)/g)]
      .map((m) => m[1].trim())
      .filter((value) => !value.startsWith('var(--') && !ALLOWED.has(value));

  SECTIONS.forEach((section) => {
    it(`${section.id} reads a font token rather than naming a face`, () => {
      expect(hardcoded(sectionCss(section.id))).toEqual([]);
    });
  });

  it('the shell does too', () => {
    expect(hardcoded(shellCss)).toEqual([]);
  });

  /* The faces are named in exactly one place, and that place also has to load
   * them. A family declared in `--font-*` with no @font-face renders as the
   * fallback and nobody notices until they look at it next to a browser that
   * has it installed. Self-hosted since phase 1.3, so the file has to exist
   * too: a typo'd `src` is the same silent fallback. */
  it('every family the tokens name has a self-hosted @font-face', () => {
    const faces = Object.fromEntries([...css.matchAll(
      /@font-face \{[^}]*font-family: '([^']+)';[^}]*src: url\('\.\/([^']+)'\) format\('woff2'\);/g,
    )].map((m) => [m[1], m[2]]));
    const declared = [...css.matchAll(/--font-[a-z]+:\s*'([^']+)'/g)].map((m) => m[1]);
    expect(declared.length).toBeGreaterThan(0);
    declared.forEach((family) => {
      expect(faces[family], `${family} has no @font-face`).toBeTruthy();
      expect(existsSync(resolve(process.cwd(), 'src/shared', faces[family])), faces[family]).toBe(true);
    });
    expect(css, 'a third-party font host is back').not.toMatch(/fonts\.googleapis/);
  });

  it('index.html preloads exactly the text face, and the file exists', () => {
    const preloads = [...indexHtml.matchAll(/<link rel="preload" href="([^"]+)" as="font"/g)].map((m) => m[1]);
    expect(preloads).toEqual(['/src/shared/fonts/Geist-Latin.woff2']);
    expect(existsSync(resolve(process.cwd(), preloads[0].slice(1)))).toBe(true);
  });

  /* Hue separation, stated as a number. The file used to carry brass, terracotta
   * and ember — all inside forty degrees — which reads as one color used three
   * times rather than as three decisions. */
  it('the section accents are genuinely different hues', () => {
    const hue = (hex) => {
      const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
      const max = Math.max(r, g, b);
      const min = Math.min(r, g, b);
      if (max === min) return 0;
      const d = max - min;
      const h =
        max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
      return ((h * 60) + 360) % 360;
    };
    const accents = SECTIONS.map((s) => [s.id, hue(paletteHex(`--${s.id}-9`))]);
    accents.forEach(([a, ha]) =>
      accents.forEach(([b, hb]) => {
        if (a >= b) return;
        const apart = Math.min(Math.abs(ha - hb), 360 - Math.abs(ha - hb));
        expect(apart, `${a} and ${b} are ${apart.toFixed(0)}° apart`).toBeGreaterThan(40);
      }),
    );
  });
});

/* Eleven distinct radius literals lived in the section stylesheets — 1, 2, 3, 4,
 * 6, 8, 10, 12, 20, 99 and 999px — against three tokens that twenty declarations
 * in the whole app used. Three of the eleven were the same intent, "fully
 * rounded", spelled three ways in three different stylesheets.
 *
 * Nothing was deciding them, and inconsistent radii are most of what "assembled
 * rather than designed" looks like. */
describe('corners come off a scale', () => {
  const sectionCss = (id) =>
    readFileSync(resolve(process.cwd(), `src/sections/${id}/styles.css`), 'utf8');

  const literals = (text) =>
    [...text.matchAll(/border-radius:\s*([^;}]+)/g)]
      .map((m) => m[1].trim())
      .filter((v) => /\d+px/.test(v));

  SECTIONS.forEach((section) => {
    it(`${section.id} names no raw pixel radius`, () => {
      expect(literals(sectionCss(section.id))).toEqual([]);
    });
  });

  it('the shell does too', () => {
    expect(literals(shellCss)).toEqual([]);
  });

  it('the scale is defined once, on :root', () => {
    const root = blockFor(':root');
    ['--radius-xs', '--radius-sm', '--radius', '--radius-lg', '--radius-pill']
      .forEach((token) => expect(root).toContain(`${token}:`));
  });

  it('only one step is a pill, so a card can never accidentally be one', () => {
    const root = blockFor(':root');
    const pills = [...root.matchAll(/(--radius[a-z-]*):\s*(\d+)px/g)]
      .filter(([, , px]) => Number(px) > 100)
      .map(([, name]) => name);
    expect(pills).toEqual(['--radius-pill']);
  });
});

/* ── Two themes ────────────────────────────────────────────────────────────
 *
 * Light mode's whole risk is that it is invisible in review: the dark page is
 * what anyone looking at the app sees, so a slot that resolves wrongly in light
 * mode renders white on white for whoever has that preference and nobody else
 * ever meets it. Every guard here exists because of a specific way that already
 * happened while this was being written.
 */
describe('light and dark resolve as complete sets', () => {
  /** The body of each selector that means "light". */
  const lightBlocks = [...css.matchAll(
    /(?:@media \(prefers-color-scheme: light\) \{\s*:root:not\(\[data-theme='dark'\]\)|:root\[data-theme='light'\]) \{([\s\S]*?)\n\s*\}/g,
  )].map((m) => m[1]);

  it('there are exactly two selectors that mean light', () => {
    // A reader has three states, not two: an explicit stamp, and the default
    // which stamps nothing and is separated only by `prefers-color-scheme`.
    // Styling only the stamp leaves every reader on the system default — which
    // is most of them — seeing the dark palette whatever their OS says.
    expect(lightBlocks).toHaveLength(2);
  });

  it('the two light blocks are identical', () => {
    // Written once and emitted twice. This is the repo's single most repeated
    // bug — two constants that must agree and don't — and here it would mean
    // the toggle and the OS preference producing different pages.
    expect(lightBlocks[0]).toBe(lightBlocks[1]);
  });

  it('neither light block contains a color', () => {
    // A hex inside a theme block is the classic unreadable-page bug: the
    // un-stamped state never matches that selector, so the value is defined
    // only for readers who pressed the button. Both blocks must be nothing but
    // aliases onto tokens that `:root` already holds.
    lightBlocks.forEach((block) => {
      const literals = block.match(/#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(/g) || [];
      expect(literals, 'a theme block must alias, never declare').toEqual([]);
    });
  });

  it('every token the light blocks alias is defined, and none is orphaned', () => {
    const aliased = new Set(
      [...lightBlocks[0].matchAll(/var\(--([a-z0-9-]+-light)\)/g)].map((m) => m[1]),
    );
    const defined = new Set(
      [...css.matchAll(/^\s*--([a-z0-9-]+-light)\s*:/gm)].map((m) => m[1]),
    );
    const undefinedAliases = [...aliased].filter((t) => !defined.has(t));
    const unusedValues = [...defined].filter((t) => !aliased.has(t));
    // An alias onto nothing does not fail loudly: `var()` with no value makes
    // the whole declaration invalid at computed-value time, so the slot falls
    // back to its dark value and light mode is subtly half-applied.
    expect(undefinedAliases, 'aliased but never defined').toEqual([]);
    // The other direction is the one that bites: a light value nobody reads is
    // a slot that silently stayed dark.
    expect(unusedValues, 'defined but never aliased — that slot stays dark').toEqual([]);
  });

  it('every semantic color slot is a step of a generated scale', () => {
    // The light theme follows from the scales: palette.css re-points every
    // `--x-N` onto `--x-N-light`. So a slot follows the theme exactly when it
    // names a scale step, and a literal here would be the one value that
    // stays dark. (palette.test.js checks that every step has its light twin.)
    const STEP = /^var\(--(tone|neutral|good|warning|critical|info|dining|kitchen|city|career|trip)-\d{1,2}\)$/;
    SEMANTIC_TOKENS
      .filter((t) => t !== '--font-display')
      .forEach((token) => {
        const m = new RegExp(`${token}:\\s*([^;]+);`).exec(rootBody);
        expect(m, `${token} is not on :root`).not.toBeNull();
        expect(m[1].trim(), `${token} is not a palette step`).toMatch(STEP);
      });
  });

  it("kitchen's card follows the theme", () => {
    // The recipe card was paper in both themes (a fixed `-light` step), which
    // made it the brightest surface in the app at night (section audit,
    // 2026-11-06). It now reads the theme-following semantic surface, so it is
    // never a light slab on the dark page, and still never the page text: the
    // first version of this pointed `--k-paper-ink` at `--k-ground`, which in
    // light mode was near-white on near-white.
    const kitchen = blockFor("[data-section='kitchen']");
    const value = (name) => new RegExp(`${name}:\\s*([^;]+);`).exec(kitchen)?.[1].trim();
    // Wave 3 (2026-11-23) raised it one step, as every elevated card: still the theme's own.
    expect(value('--k-paper')).toBe('var(--surface-raised)');
    expect(value('--k-paper-ink')).toBe('var(--ink)');
    expect(value('--k-paper-rule')).toBe('var(--rule)');
    // No fixed-theme step anywhere in the card's family.
    expect(kitchen).not.toMatch(/--k-paper[\w-]*:\s*var\(--[a-z]+-\d+-light\)/);
  });
});

describe('no stylesheet hardcodes a color', () => {
  // The rule at the top of tokens.css has always said a component never
  // hardcodes a color. Nothing enforced it, and there were 87 violations —
  // which mattered far more than it sounds, because most of them had gone
  // *stale*: city's accent tints were all `rgba(232,97,42,...)`, the ember this
  // palette retired, and kitchen's validator banners tinted the turmeric and
  // the sage it replaced two accents ago. A hardcoded color does not just
  // resist theming; it stops matching the thing beside it and no one notices.
  const strip = (text) => text.replace(/\/\*[\s\S]*?\*\//g, '');
  const sheets = {
    ...Object.fromEntries(
      SECTIONS.map((s) => [s.id, strip(
        readFileSync(resolve(process.cwd(), 'src/sections', s.id, 'styles.css'), 'utf8'),
      )]),
    ),
    shell: strip(shellCss),
  };

  // Named colors count. The first version of this guard looked for `#hex`,
  // `rgb()` and `hsl()` — which is what a hardcoded color looks like when you
  // picture one — and city had six `color: white` that it reported as clean.
  // Five of them were white on an accent fill, measuring 2.82:1, so the hole in
  // the guard was hiding both a theming bug and an accessibility one.
  const NAMED = [
    'white', 'black', 'red', 'green', 'blue', 'gray', 'grey', 'silver', 'orange',
    'yellow', 'purple', 'pink', 'brown', 'navy', 'teal', 'olive', 'lime', 'aqua',
    'fuchsia', 'maroon', 'cyan', 'magenta', 'gold', 'beige', 'ivory', 'tan',
  ].join('|');
  const LITERAL = new RegExp(
    `#[0-9a-fA-F]{3,8}\\b|\\brgba?\\([^)]*\\)|\\bhsla?\\([^)]*\\)|:\\s*(?:${NAMED})\\b`,
    'g',
  );

  for (const [name, sheet] of Object.entries(sheets)) {
    it(`${name} reads color from tokens only`, () => {
      const literals = sheet.match(LITERAL) || [];
      expect(literals, `${name} hardcodes ${literals.length} color(s)`).toEqual([]);
    });
  }

  it('the guard itself catches a named color', () => {
    // The hole above was invisible precisely because the guard was green, so
    // this asserts the instrument rather than the code. `transparent` and
    // `currentColor` are not colors in this sense and must stay allowed —
    // the first widened regex rejected both and failed four real rules.
    expect('a { color: white; }'.match(LITERAL)).not.toBeNull();
    expect('a { background: #fff; }'.match(LITERAL)).not.toBeNull();
    expect('a { background: rgba(0,0,0,.3); }'.match(LITERAL)).not.toBeNull();
    expect('a { background: transparent; }'.match(LITERAL)).toBeNull();
    expect('a { border-color: currentColor; }'.match(LITERAL)).toBeNull();
    expect('a { color: var(--ink); }'.match(LITERAL)).toBeNull();
    // `color-mix(... , transparent)` is the idiom this whole conversion uses.
    expect('a { background: color-mix(in srgb, var(--accent) 15%, transparent); }'
      .match(LITERAL)).toBeNull();
  });
});

/**
 * The wider-screen block for a given ladder.
 *
 * Type and spacing each step up in their own `@media (--expanded)` block. A
 * regex that took "the first one" once silently read the spacing block when
 * the second was added, so this finds the block by what it contains.
 */
function desktopBlockFor(prefix) {
  for (const m of css.matchAll(/@media \(--[a-z]+\) \{\n\s*:root \{\n([\s\S]*?)\n {2}\}/g)) {
    if (m[1].includes(prefix)) return m[1];
  }
  return null;
}

/** Each `--text-*` step's value as px at a given root size: `max(Apx, Brem)`. */
function ladderAt(block, root) {
  return Object.fromEntries([...block.matchAll(/(--text-[a-z0-9]+):\s*max\((\d+)px,\s*([0-9.]+)rem\);/g)]
    .map(([, name, floor, rem]) => [name, Math.max(Number(floor), Number(rem) * root)]));
}

describe('every font-size reads the ladder', () => {
  // The ladder moves as one at 820px, so a raw pixel size does not merely sit
  // off the scale — it opts that rule out of the desktop bump entirely. 207
  // declarations did, against 116 that read a token, and the result was 22
  // distinct sizes where the scale has 10.
  //
  // It was not cosmetic. kitchen and city had frozen the *phone* values as
  // literals, so at 1440px their small text rendered at 9.5–11.5px — sizes
  // meant for a phone held at arm's length — while dining, the one section
  // ported onto the tokens rather than scoped from legacy CSS, rendered
  // 14.5–17.5px. That is a large part of why dining looked like the finished
  // one and the other three did not.
  const sheets = {
    ...Object.fromEntries(SECTIONS.map((s) => [s.id,
      readFileSync(resolve(process.cwd(), 'src/sections', s.id, 'styles.css'), 'utf8')])),
    shell: shellCss,
  };
  const strip = (t) => t.replace(/\/\*[\s\S]*?\*\//g, '');

  for (const [name, sheet] of Object.entries(sheets)) {
    it(`${name} sets no font-size in raw pixels`, () => {
      const raw = strip(sheet).match(/font-size:\s*[0-9.]+px/g) || [];
      expect(raw, `${name} has ${raw.length} off-ladder font-size(s)`).toEqual([]);
    });
  }

  it('the two ladders have the same steps, each floored and in rem', () => {
    // The expanded query restates the whole scale. A step defined in one and
    // not the other keeps its compact value on a monitor, silently, and only
    // for the rules that happened to use that step.
    const compact = ladderAt(rootBody, 17);
    const expanded = ladderAt(desktopBlockFor('--text-'), 16);
    expect(Object.keys(compact).length).toBeGreaterThan(8);
    expect(Object.keys(expanded).sort()).toEqual(
      Object.keys(compact).filter((k) => k !== '--text-input').sort());
    // Every declared step was parsed: none is a bare px or an unfloored rem.
    const declared = (block) => (block.match(/--text-[a-z0-9]+(?=:)/g) || []).length;
    expect(Object.keys(compact)).toHaveLength(declared(rootBody));
  });

  it('nothing is ever below 11px, at any iPhone text size', () => {
    // 14px is the iPhone's smallest text size, 23px its largest standard one.
    for (const root of [14, 16, 17, 23]) {
      for (const block of [rootBody, desktopBlockFor('--text-')]) {
        Object.entries(ladderAt(block, root)).forEach(([step, px]) => {
          expect(px, `${step} at a ${root}px root`).toBeGreaterThanOrEqual(11);
        });
      }
    }
  });

  it('every input is at least 16px, so iOS never zooms on focus', () => {
    for (const root of [14, 16, 17]) {
      expect(ladderAt(rootBody, root)['--text-input']).toBeGreaterThanOrEqual(16);
    }
  });

  it('the ladder lands on DESIGN.md\'s sizes at its own root', () => {
    const at17 = ladderAt(rootBody, 17);
    const at16 = ladderAt(desktopBlockFor('--text-'), 16);
    const round = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, Math.round(v)]));
    expect(round(at17)).toMatchObject({
      '--text-2xs': 11, '--text-xs': 13, '--text-sm': 15, '--text-md': 17, '--text-lg': 20,
      '--text-xl': 22, '--text-2xl': 26, '--text-3xl': 32, '--text-display': 48, '--text-step': 21,
    });
    expect(round(at16)).toMatchObject({
      '--text-2xs': 11, '--text-xs': 12, '--text-sm': 13, '--text-md': 15, '--text-lg': 17,
      '--text-xl': 20, '--text-2xl': 26, '--text-3xl': 34, '--text-display': 56, '--text-step': 22,
    });
  });

  /* Large and XL restate only the steps rows and cards are made of (the
     audit, Nov 6: 12px row subtext on a 27" 1440p screen). Each is read as
     the expanded ladder with its own steps laid over it, which is what the
     cascade does. */
  const typeBlockAt = (cls) => {
    for (const m of css.matchAll(new RegExp(`@media \\(${cls}\\) \\{\\n\\s*:root \\{\\n([\\s\\S]*?)\\n {2}\\}`, 'g'))) {
      if (m[1].includes('--text-')) return m[1];
    }
    return null;
  };
  const ladderFrom = (classes, root) => Object.assign({},
    ladderAt(desktopBlockFor('--text-'), root), ...classes.map((c) => ladderAt(typeBlockAt(c), root)));

  it('Large and XL step the reading sizes up, to DESIGN.md\'s sizes', () => {
    const round = (o) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, Math.round(v)]));
    expect(round(ladderFrom(['--large'], 16))).toMatchObject({
      '--text-2xs': 11, '--text-xs': 13, '--text-sm': 14, '--text-md': 16, '--text-lg': 18,
      '--text-xl': 20, '--text-2xl': 26, '--text-3xl': 34, '--text-display': 56, '--text-step': 22,
    });
    expect(round(ladderFrom(['--large', '--xl'], 16))).toMatchObject({
      '--text-2xs': 12, '--text-xs': 14, '--text-sm': 15, '--text-md': 17, '--text-lg': 20,
      '--text-xl': 22, '--text-2xl': 28, '--text-3xl': 34, '--text-display': 56, '--text-step': 22,
    });
  });

  it('every step only grows with the window, stays floored and in rem', () => {
    for (const cls of ['--large', '--xl']) {
      const block = typeBlockAt(cls);
      expect(block, `no ${cls} type block`).not.toBeNull();
      // Every declared step was parsed: none is a bare px or an unfloored rem.
      expect(Object.keys(ladderAt(block, 16))).toHaveLength((block.match(/--text-[a-z0-9]+(?=:)/g) || []).length);
    }
    for (const root of [14, 15, 16, 19]) {
      const expanded = ladderAt(desktopBlockFor('--text-'), root);
      const large = ladderFrom(['--large'], root);
      const xl = ladderFrom(['--large', '--xl'], root);
      for (const step of Object.keys(expanded)) {
        expect(large[step], `${step} at Large`).toBeGreaterThanOrEqual(expanded[step]);
        expect(xl[step], `${step} at XL`).toBeGreaterThanOrEqual(large[step]);
        expect(large[step]).toBeGreaterThanOrEqual(11);
      }
    }
  });
});

describe('every spacing reads the ladder', () => {
  // 731 spacing declarations were written as literals, in 27 distinct values
  // against a seven-step scale — and the scale had no 2, 6 or 10, which were a
  // third of all the spacing in the app. So a third of it *could not* be
  // expressed on the scale, which is the actual mechanism behind a layout
  // reading as assembled rather than designed: nothing was deciding the
  // spacing, because the thing meant to decide it had no vocabulary for the
  // sizes a dense listings UI needs.
  //
  // It is also what the density setting stands on. With every padding on a
  // token, "show me more at once" is eleven declarations.
  const sheets = {
    ...Object.fromEntries(SECTIONS.map((s) => [s.id,
      readFileSync(resolve(process.cwd(), 'src/sections', s.id, 'styles.css'), 'utf8')])),
    shell: shellCss,
  };
  const strip = (t) => t.replace(/\/\*[\s\S]*?\*\//g, '');
  const SPACING = /\b(?:padding|margin|gap|row-gap|column-gap)(?:-top|-bottom|-left|-right)?\s*:[^;}]*?[0-9]+px/g;

  for (const [name, sheet] of Object.entries(sheets)) {
    it(`${name} sets no padding, margin or gap in raw pixels`, () => {
      const raw = strip(sheet).match(SPACING) || [];
      expect(raw, `${name} has ${raw.length} off-ladder spacing value(s)`).toEqual([]);
    });
  }

  it('the guard would catch a literal', () => {
    // Asserting the instrument, not the code: every one of the rules above is
    // green, which is exactly the state a broken guard is also in.
    expect('.a { padding: 7px 3px; }'.match(SPACING)).not.toBeNull();
    expect('.a { gap: 10px }'.match(SPACING)).not.toBeNull();
    expect('.a { margin-top: 4px; }'.match(SPACING)).not.toBeNull();
    expect('.a { padding: var(--space-2) 0; }'.match(SPACING)).toBeNull();
    expect('.a { margin: 0 auto; }'.match(SPACING)).toBeNull();
    // Not a spacing property, and not this guard's business.
    expect('.a { border-radius: 4px; }'.match(SPACING)).toBeNull();
    expect('.a { width: 280px; }'.match(SPACING)).toBeNull();
  });
});

describe('every weight reads a role', () => {
  /* 59 declarations across five hardcoded numbers, against one token — the
   * same shape as the sizes, the spacing and the easing before them.
   *
   * It matters more than consistency here because the face is *variable*:
   * Geist is served with a `400 800` axis, so the display weight can come down
   * as the display size goes up (see the desktop block in tokens.css). That
   * correction is one declaration only while every heading reads the token; a
   * literal `700` anywhere opts that rule out of it silently.
   */
  const sheets = {
    ...Object.fromEntries(SECTIONS.map((s) => [s.id,
      readFileSync(resolve(process.cwd(), 'src/sections', s.id, 'styles.css'), 'utf8')])),
    shell: shellCss,
  };
  const strip = (t) => t.replace(/\/\*[\s\S]*?\*\//g, '');

  for (const [name, sheet] of Object.entries(sheets)) {
    it(`${name} sets no numeric font-weight`, () => {
      const raw = strip(sheet).match(/font-weight:\s*\d+/g) || [];
      expect(raw, `${name} has ${raw.length} hardcoded weight(s)`).toEqual([]);
    });
  }

  it('the four roles are defined once, on :root', () => {
    ['--weight-body', '--weight-medium', '--weight-strong', '--weight-display']
      .forEach((token) => expect(rootBody, `${token} is missing`).toContain(`${token}:`));
  });

  it('the display weight is lighter on a desktop than on a phone', () => {
    // The optical correction. If these ever match, the declaration in the
    // desktop block has become decoration.
    const phone = parseInt(/--weight-display:\s*(\d+)/.exec(rootBody)[1], 10);
    const desktop = parseInt(/--weight-display:\s*(\d+)/.exec(desktopBlockFor('--text-'))[1], 10);
    expect(desktop).toBeLessThan(phone);
    // ...and still inside the axis the font actually ships.
    expect(desktop).toBeGreaterThanOrEqual(400);
  });

  it('every weight used is inside the variable axis the @font-face declares', () => {
    // A weight outside it is silently clamped by the browser, so the rule
    // renders at a weight nobody chose.
    const axis = /font-family: 'Geist';[^}]*font-weight: (\d+) (\d+);/.exec(css);
    expect(axis, 'the Geist @font-face no longer declares a weight range').not.toBeNull();
    const [lo, hi] = [parseInt(axis[1], 10), parseInt(axis[2], 10)];
    [...css.matchAll(/--weight-[a-z-]+:\s*(\d+)/g)].forEach((m) => {
      const w = parseInt(m[1], 10);
      expect(w, `${m[0]} is outside ${lo}–${hi}`).toBeGreaterThanOrEqual(lo);
      expect(w).toBeLessThanOrEqual(hi);
    });
  });
});

describe('no declaration is silently dropped', () => {
  /* `-var(--space-4)` is invalid CSS: the unary minus cannot apply to a `var()`
   * substitution, so the browser throws the *whole declaration* away. Verified
   * against the browser's own parser, which rejects it and keeps
   * `calc(var(--space-4) * -1)`.
   *
   * It is the worst shape of CSS bug — no error anywhere, the rule simply does
   * not exist. The spacing sweep that put every margin on the ladder emitted it
   * for four negative margins, and city's event hero lost its bleed and
   * overflowed its card by 40px for a day before anyone looked.
   */
  const sheets = {
    ...Object.fromEntries(SECTIONS.map((s) => [s.id,
      readFileSync(resolve(process.cwd(), 'src/sections', s.id, 'styles.css'), 'utf8')])),
    shell: shellCss,
    tokens: css,
  };

  for (const [name, sheet] of Object.entries(sheets)) {
    it(`${name} never negates a var directly`, () => {
      const bad = sheet.replace(/\/\*[\s\S]*?\*\//g, '').match(/-var\(/g) || [];
      expect(bad, `${name} has ${bad.length} dropped declaration(s) — use calc(var(…) * -1)`)
        .toEqual([]);
    });
  }

  it('the guard tells the broken form from the working one', () => {
    const find = (t) => (t.match(/-var\(/g) || []).length;
    expect(find('margin: -var(--space-4);')).toBe(1);
    expect(find('margin: calc(var(--space-4) * -1);')).toBe(0);
    // A hyphenated token name is not a negation.
    expect(find('color: var(--ink-dim);')).toBe(0);
  });
});

describe('liquid glass is token-governed and accessible', () => {
  /* Wave A UX (iOS 27 Liquid Glass): floating capsules, translucent sidebar,
   * Live Pill, and the command palette may use frosted glass from `--glass-filter`
   * inside `@supports (backdrop-filter: blur(1px))`, always paired with solid
   * fallbacks under Reduce Transparency and Increase Contrast. No section
   * stylesheet may set `backdrop-filter`. */
  const strip = (t) => t.replace(/\/\*[\s\S]*?\*\//g, '');
  const sheets = {
    ...Object.fromEntries(SECTIONS.map((s) => [s.id,
      readFileSync(resolve(process.cwd(), 'src/sections', s.id, 'styles.css'), 'utf8')])),
    shell: shellCss,
    tokens: css,
  };
  /** The selector of every rule that sets a backdrop-filter, and its value. */
  const blurs = (sheet) => [...strip(sheet).matchAll(/([^{}]+)\{([^{}]*)\}/g)]
    .flatMap(([, sel, body]) => [...body.matchAll(/backdrop-filter\s*:\s*([^;]+);/g)]
      .map((m) => ({ sel: sel.trim().replace(/\s+/g, ' '), value: m[1].trim() })));

  for (const [name, sheet] of Object.entries(sheets)) {
    if (name === 'shell') continue;
    it(`${name} sets no backdrop-filter`, () => {
      expect(strip(sheet).match(/backdrop-filter\s*:/g) || []).toEqual([]);
    });
  }

  it('shell.css blurs only glass surfaces, from the token, and bar/dock only when scrolled', () => {
    const found = blurs(shellCss);
    expect(found.length).toBeGreaterThan(0);
    const ALLOWED = /^(\.palette|:root\[data-scrolled\] \.shell-bar|:root\[data-scrolled\] \.shell-dock|\.shell-bar|\.shell-dock|\.shell-side|\.live-pill|\.handoff-toast)$/;
    for (const { sel, value } of found) {
      for (const one of sel.split(',').map((x) => x.trim())) expect(one).toMatch(ALLOWED);
      expect(value).toMatch(/^(var\(--glass-filter\)|none)$/);
    }
    const glassBlock = /@supports \(backdrop-filter: blur\(1px\)\) \{([\s\S]*?)\n\}/.exec(strip(shellCss))?.[1] || '';
    expect(glassBlock).toContain(':root[data-scrolled] .shell-bar');
    expect(glassBlock).toContain(':root[data-scrolled] .shell-dock');
    expect(glassBlock).not.toContain('.live-pill-popover');
  });

  it('the glass has a solid fallback: no support, Reduce Transparency, Increase Contrast', () => {
    const plain = strip(shellCss);
    expect(plain).toMatch(/@supports \(backdrop-filter: blur\(1px\)\) \{[\s\S]*?backdrop-filter: var\(--glass-filter\);/);
    const off = /@media \(prefers-reduced-transparency: reduce\), \(prefers-contrast: more\) \{([\s\S]*?)\n\}/.exec(plain);
    expect(off, 'the solid fallback block').not.toBeNull();
    expect(off[1]).toMatch(/backdrop-filter: none;/);
    expect(off[1]).toMatch(/background: var\(--frame-bg\);/);
    const tokenOff = /@media \(prefers-reduced-transparency: reduce\), \(prefers-contrast: more\) \{([\s\S]*?\n\})/.exec(strip(css));
    expect(tokenOff, 'tokens.css solid glass token fallback').not.toBeNull();
    expect(tokenOff[1]).toMatch(/--glass-capsule:\s*var\(--frame-bg\);/);
    // After the glass, so it wins.
    expect(plain.indexOf(off[0])).toBeGreaterThan(plain.indexOf('@supports (backdrop-filter'));
    // Blur radius under 16px (rules/css.md), and never in a transition.
    const radius = Number(/--glass-filter:\s*blur\((\d+(?:\.\d+)?)px\)/.exec(css)[1]);
    expect(radius).toBeLessThan(16);
    expect(plain).not.toMatch(/transition[^;]*backdrop-filter/);
  });

  it('the guard would catch one', () => {
    expect(strip('.a { -webkit-backdrop-filter: blur(4px); }').match(/backdrop-filter\s*:/g)).toHaveLength(1);
    expect(strip('/* backdrop-filter: blur(4px) */').match(/backdrop-filter\s*:/g)).toBeNull();
  });

  it('the page body keeps the neutral frame color for iOS status bar tinting', () => {
    expect(css).toMatch(/html, body \{[^}]*background: var\(--frame-bg\);/);
    expect(rootBody).toMatch(/--frame-bg:\s*var\(--neutral-1\);/);
    expect(shellCss).toMatch(/\.shell-status-cap\s*\{[^}]*background:\s*var\(--frame-bg\);/);
  });

  it('shell-main creates no stacking context below bar/dock and section-tab animates only opacity/transform', () => {
    const mainBlock = /\.shell-main\s*\{([^}]*)\}/.exec(strip(shellCss))?.[1] || '';
    expect(mainBlock).not.toMatch(/z-index\s*:/);
    const tabBlock = /\.section-tab\s*\{([^}]*)\}/.exec(strip(shellCss))?.[1] || '';
    expect(tabBlock).not.toMatch(/transition[^;]*(?:background-color|box-shadow)/);
  });

  it('defines the surface depth and Liquid Glass tokens on :root', () => {
    const defined = definedTokens(blockFor(':root'));
    for (const token of [
      '--surface-inset', '--surface-raised', '--edge-sheen', '--shadow-hero', '--rail-line',
      '--glass-capsule', '--glass-card', '--glass-rim', '--ambient-glow', '--pill-slide',
    ]) {
      expect(defined).toContain(token);
    }
  });

  it('sticky chrome sets scroll padding from its heights', () => {
    expect(css).toMatch(/scroll-padding-top: calc\(var\(--topbar-h\)/);
    expect(css).toMatch(/scroll-padding-bottom: calc\(var\(--dock-h\)/);
    expect(rootBody).toContain('--topbar-h:');
    expect(rootBody).toContain('--dock-h:');
  });
});

describe('motion comes from the tokens', () => {
  const strip = (t) => t.replace(/\/\*[\s\S]*?\*\//g, '');
  const all = [css, shellCss, ...SECTIONS.map((s) =>
    readFileSync(resolve(process.cwd(), 'src/sections', s.id, 'styles.css'), 'utf8'))].map(strip);

  it('DESIGN.md §4 values', () => {
    const value = (name) => new RegExp(`${name}:\\s*([^;]+);`).exec(rootBody)?.[1].trim();
    expect(value('--dur-instant')).toBe('0ms');
    expect(value('--dur-fast')).toBe('150ms');
    expect(value('--dur-base')).toBe('200ms');
    expect(value('--dur-sheet')).toBe('280ms');
    expect(value('--ease-out')).toBe('cubic-bezier(0.2, 0.8, 0.2, 1)');
    expect(value('--ease-spring')).toBe('var(--ease-out)');
    expect(css).toMatch(/@supports \(transition-timing-function: linear\(0, 1\)\) \{\s*:root \{\s*--ease-spring: linear\(/);
  });

  it('every transition reads a duration token', () => {
    const raw = all.flatMap((t) => [...t.matchAll(/transition(?:-duration)?:\s*([^;}]+)/g)]
      .map((m) => m[1].trim())
      // The reduced-motion override is the one deliberate literal.
      .filter((v) => /\d(?:ms|s)\b/.test(v) && v !== '0.01ms !important'));
    expect(raw).toEqual([]);
  });

  it('nothing transitions `all`', () => {
    const bad = all.flatMap((t) => t.match(/transition(?:-property)?:\s*all\b/g) || []);
    expect(bad).toEqual([]);
  });

  it('only retired names would fail: no stylesheet reads one', () => {
    const retired = all.flatMap((t) => t.match(/var\(--(?:dur|dur-slow|ease|ease-emphasized)\)/g) || []);
    expect(retired).toEqual([]);
  });

  it('reduced motion stops loops as well as shortening them', () => {
    const block = /@media \(prefers-reduced-motion: reduce\) \{([\s\S]*?)\n\}/.exec(css)[1];
    expect(block).toContain('animation-iteration-count: 1 !important');
    expect(block).toContain('transition-duration: 0.01ms !important');
  });
});

describe('the categorical palette is distinguishable', () => {
  const hue = (hex) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
    const max = Math.max(r, g, b);
    const min = Math.min(r, g, b);
    if (max === min) return null;           // neutral — has no hue to compare
    const d = max - min;
    const h = max === r ? ((g - b) / d) % 6 : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return ((h * 60) + 360) % 360;
  };
  const cats = (suffix) =>
    [...rootBody.matchAll(new RegExp(`--cat-([a-z]+)${suffix}:\\s*(#[0-9A-Fa-f]{6})`, 'g'))]
      .map((m) => [m[1], hue(m[2])])
      .filter(([, h]) => h !== null);

  for (const [label, suffix] of [['dark', ''], ['light', '-light']]) {
    it(`the ${label} category hues are at least 22° apart`, () => {
      // Meetup and Outdoor were 5.8° apart — the brass/turmeric collision
      // again, except here the two colors are two *different categories*
      // rendered side by side in the same filter row.
      const set = cats(suffix);
      expect(set.length).toBeGreaterThan(5);
      set.forEach(([a, ha]) =>
        set.forEach(([b, hb]) => {
          if (a >= b) return;
          const apart = Math.min(Math.abs(ha - hb), 360 - Math.abs(ha - hb));
          expect(apart, `${a} and ${b} are ${apart.toFixed(0)}° apart`).toBeGreaterThan(22);
        }),
      );
    });

    it(`the ${label} category hues stay clear of city's accent`, () => {
      // These chips only ever appear inside city, and a chip the color of the
      // accent reads as selected rather than as a category.
      const accent = hue(paletteHex(`--city-9${suffix}`));
      cats(suffix).forEach(([name, h]) => {
        const apart = Math.min(Math.abs(h - accent), 360 - Math.abs(h - accent));
        expect(apart, `${name} is ${apart.toFixed(0)}° from city's accent`).toBeGreaterThan(20);
      });
    });
  }
});

describe('the address bar follows the page', () => {
  it('both theme-color tags match --ground for their scheme', () => {
    // It said `#12121A` for months, under a comment claiming to match
    // `--ground` — the warm violet-black this palette replaced. An installed
    // app paints its status bar from this tag and nothing else, so the one
    // value asserting it matched the ground was the only one that did not.
    const tags = [...indexHtml.matchAll(
      /<meta name="theme-color" content="(#[0-9A-Fa-f]{6})"\s*\n?\s*media="\(prefers-color-scheme: (dark|light)\)"/g,
    )].map((m) => [m[2], m[1].toUpperCase()]);
    // The frame's ground is the neutral scale's step 1 (`--tint-base`).
    expect(rootBody).toMatch(/--tint-base:\s*var\(--neutral-1\);/);
    expect(Object.fromEntries(tags)).toEqual({
      dark: paletteHex('--neutral-1').toUpperCase(),
      light: paletteHex('--neutral-1-light').toUpperCase(),
    });
  });

  it("the manifest's colors match the dark ground", () => {
    // The third copy of `#12121A`. The manifest paints the splash screen and
    // the install card, so an installed app opened from the home screen flashed
    // the retired violet-black before the page it was launching had any say.
    // There is no per-scheme form of these fields, so they take the dark ground
    // — which is what this app is, with light as the other way to read it.
    const ground = paletteHex('--neutral-1').toUpperCase();
    expect(manifest.theme_color.toUpperCase()).toBe(ground);
    expect(manifest.background_color.toUpperCase()).toBe(ground);
  });

  it('the pre-paint script agrees with theme.js', () => {
    // The stamp has to be on `<html>` before the first frame or a reader who
    // chose light gets a flash of the dark page at every launch, so those two
    // lines are inline and cannot import the module. That makes them the one
    // piece of theme logic that exists twice, which is exactly the shape of
    // bug this repo keeps finding — hence a test rather than a comment.
    const key = /THEME_KEY = '([^']+)'/.exec(themeJs)[1];
    const script = /<script>([\s\S]*?)<\/script>/.exec(indexHtml)[1];
    expect(script).toContain(`'${key}'`);
    expect(script).toContain('data-theme');
    // `system` stamps nothing, so only the two explicit values appear.
    const explicit = /THEMES = \[([^\]]+)\]/.exec(themeJs)[1]
      .match(/'([a-z]+)'/g).map((q) => q.replace(/'/g, ''))
      .filter((t) => t !== 'system');
    explicit.forEach((value) => expect(script).toContain(`'${value}'`));
    expect(script).not.toContain("'system'");
  });

  describe('the pre-paint script, run, paints the person looking (review 2026-11-11: `q` was read before it was set)', () => {
    const script = /<script>([\s\S]*?)<\/script>/.exec(indexHtml)[1];
    const run = (store) => {
      const set = {};
      const document = { documentElement: { setAttribute: (k, v) => { set[k] = v; } } };
      const localStorage = { getItem: (k) => (k in store ? store[k] : null) };
      // eslint-disable-next-line no-new-func
      new Function('document', 'localStorage', script)(document, localStorage);
      return set;
    };

    it("the owner's own keys are the plain ones", () => {
      expect(run({ 'super-app:theme': 'light', 'super-app:density': 'compact' }))
        .toEqual({ 'data-theme': 'light', 'data-density': 'compact' });
    });

    it("the partner is painted from her own keys, not his", () => {
      const set = run({ 'super-app:person': 'partner', 'super-app:theme': 'light', 'partner:super-app:theme': 'dark',
        'partner:super-app:density': 'compact', 'partner:super-app:text-size': 'large' });
      expect(set['data-theme']).toBe('dark');
      expect(set['data-density']).toBe('compact');
      expect(set['data-text-size']).toBe('large');
    });

    it('the partner with nothing of her own set is painted with nothing, not with his', () => {
      expect(run({ 'super-app:person': 'partner', 'super-app:theme': 'light', 'super-app:density': 'compact' })).toEqual({});
    });
  });
});

describe('stacking is a closed scale', () => {
  it('the roles are defined once, in ascending order', () => {
    const order = ['--z-behind', '--z-base', '--z-raised', '--z-sticky', '--z-frame', '--z-float', '--z-dock',
      '--z-sheet', '--z-popover', '--z-modal', '--z-toast'];
    const values = order.map((name) => {
      const m = new RegExp(`${name}:\\s*(-?\\d+);`).exec(rootBody);
      expect(m, `${name} is not on :root`).not.toBeNull();
      return Number(m[1]);
    });
    values.forEach((v, i) => { if (i) expect(v, order[i]).toBeGreaterThan(values[i - 1]); });
  });

  it('every z-index in a stylesheet names a role', () => {
    // stylelint enforces this too; the test keeps it true with or without the hook.
    const strip = (t) => t.replace(/\/\*[\s\S]*?\*\//g, '');
    const sheets = [shellCss, ...SECTIONS.map((s) =>
      readFileSync(resolve(process.cwd(), 'src/sections', s.id, 'styles.css'), 'utf8'))];
    const raw = sheets.flatMap((t) => strip(t).match(/z-index:\s*-?\d+/g) || []);
    expect(raw).toEqual([]);
  });

  it('a sticky section bar is always under the frame, and a menu over it', () => {
    const z = (name) => Number(new RegExp(`${name}:\\s*(\\d+);`).exec(rootBody)[1]);
    // NYC Today's header at 100 once sat over the Display menu at 50.
    expect(z('--z-sticky')).toBeLessThan(z('--z-frame'));
    expect(z('--z-popover')).toBeGreaterThan(z('--z-frame'));
  });
});


describe('a page container is not a word a section uses for a state', () => {
  // The Today screen's container was `.today` (a max width, auto margins,
  // padding and a link style), and Recipe Box marks the current day of the
  // week `.weekday.today`: on the phone that day's row shrank to its words and
  // sat in the middle (Oct 29). Date Night's agenda rows carry `today` too.
  const STATES = ['today', 'on', 'open', 'active', 'selected', 'current', 'sel'];
  for (const [name, text] of [['tokens.css', css], ['shell.css', shellCss]]) {
    it(`${name} styles no bare state class`, () => {
      const bare = STATES.filter((s) => new RegExp(`(^|[\\s,}])\\.${s}(?![-\\w])`, 'm').test(text));
      expect(bare).toEqual([]);
    });
  }
});

// Fields iOS draws itself ignore min-height (iPhone simulator, Oct 29), and
// Playwright's WebKit cannot show how iOS sizes them, so these rules are what
// stands between a select and 38px under a finger.
describe('fields iOS draws are 44 under a finger', () => {
  const touch = [...css.matchAll(/@media not \(--fine\) \{([\s\S]*?)\n\}/g)].map((m) => m[1]).join('\n');
  it('a select gets padding that makes up 44, as a floor under every section', () => {
    expect(touch).toMatch(/select \{ padding-block: max\(var\(--space-0-5\), calc\(\(var\(--row-h-sm\) - 1lh - 2px\) \/ 2\)\) !important; \}/);
  });
  it('a date or time field gets padding, not a block size iOS would add to', () => {
    const button = read('button.css');
    expect(button).toMatch(/input\[type="date"\][^{]*\{\s*padding-block: var\(--space-1-5\);/);
    expect(button).not.toMatch(/:where\(select[^)]*\)\s*\{\s*block-size/);
  });
});

describe('no stylesheet reads an undefined CSS custom property', () => {
  const RUNTIME_TOKENS = new Set([
    '--shell-bar-h', '--section-tabs-h', '--kb-inset',
    '--share-me', '--share-partner', '--share-both', '--swatch',
    '--drawer-swipe-progress', '--drawer-snap-point-offset',
    '--drawer-swipe-movement-y', '--drawer-swipe-movement-x',
  ]);
  function collectCss(dir, prefix = '') {
    const out = [];
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const nextRel = prefix ? `${prefix}/${entry.name}` : entry.name;
      const full = resolve(dir, entry.name);
      if (entry.isDirectory()) out.push(...collectCss(full, nextRel));
      else if (entry.isFile() && entry.name.endsWith('.css')) out.push([nextRel, readFileSync(full, 'utf8')]);
    }
    return out;
  }
  const allSheets = collectCss(resolve(process.cwd(), 'src'));
  const defined = new Set();
  for (const [, text] of allSheets) {
    const clean = text.replace(/\/\*[\s\S]*?\*\//g, '');
    for (const m of clean.matchAll(/(--[a-z0-9-]+)\s*:/gi)) defined.add(m[1]);
  }

  it('every var(--token) without a fallback resolves to a defined token or runtime prop', () => {
    const unknown = [];
    for (const [name, text] of allSheets) {
      const clean = text.replace(/\/\*[\s\S]*?\*\//g, '');
      for (const m of clean.matchAll(/var\(\s*(--[a-z0-9-]+)\s*(,)?/gi)) {
        if (!defined.has(m[1]) && !RUNTIME_TOKENS.has(m[1]) && !m[2]) {
          unknown.push(`${name}: ${m[1]}`);
        }
      }
    }
    expect(unknown).toEqual([]);
  });
});
