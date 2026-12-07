// @vitest-environment node
/**
 * The opening section's chunk, preloaded from index.html (build/section-preload.js).
 * Lighthouse's mobile run showed the section's code waiting for the entry
 * bundle to load and run first; preloading it saved about 0.3 s of LCP.
 */
import { describe, expect, it } from 'vitest';
import { buildAssets, inlineScript, sectionAssets, sectionPreload } from '../../build/section-preload.js';

const bundle = {
  'assets/index-a.js': { type: 'chunk', fileName: 'assets/index-a.js', isEntry: true, imports: [] },
  'assets/dining-b.js': {
    type: 'chunk', fileName: 'assets/dining-b.js', facadeModuleId: '/w/src/sections/dining/index.jsx',
    imports: ['assets/links-c.js', 'assets/index-a.js'], viteMetadata: { importedCss: new Set(['assets/dining-d.css']) },
  },
  'assets/links-c.js': { type: 'chunk', fileName: 'assets/links-c.js', imports: [] },
};

const run = (pathname, window = {}) => {
  const added = [];
  const document = {
    head: { appendChild: (l) => added.push(`${l.rel} ${l.href}${l.crossOrigin === '' ? ' crossorigin' : ''}`) },
    createElement: () => ({}),
  };
  const fetch = (url, init) => {
    added.push(`fetch ${url} ${init.credentials} ${init.headers['X-Requested-With']}`);
    return Promise.resolve({ ok: true });
  };
  new Function('document', 'location', 'fetch', 'window', 'performance', inlineScript(sectionAssets(bundle)))(
    document, { pathname }, fetch, window, { now: () => 1 });
  return added;
};

describe('section preload', () => {
  it('preloads Money too, like every other section (review, 2026-11-20)', () => {
    const withMoney = {
      ...bundle,
      'assets/money-m.js': { type: 'chunk', fileName: 'assets/money-m.js', facadeModuleId: '/w/src/sections/money/index.jsx', imports: [] },
    };
    expect(sectionAssets(withMoney).money).toEqual({ js: ['/assets/money-m.js'], css: [] });
  });

  it('maps a section to its chunk, its shared chunks and CSS, never the entry', () => {
    const map = sectionAssets(bundle);
    expect(map.dining).toEqual({ js: ['/assets/dining-b.js', '/assets/links-c.js'], css: ['/assets/dining-d.css'] });
    expect(map['']).toEqual(map.dining);     // `/` opens Date Night
  });

  it('preloads the section in the URL, deep links included', () => {
    expect(run('/dining/restaurants')).toEqual([
      'modulepreload /assets/dining-b.js', 'modulepreload /assets/links-c.js', 'preload /assets/dining-d.css crossorigin',
      'fetch /api/dining/first-screen same-origin XMLHttpRequest']);
  });

  // One request, after the code: five, ahead of it, cost 0.3 s on HTTP/1.1
  // (Oct 22). It waits on the window for the first apiFetch of its URL.
  it('starts Date Night’s first screen after its code, and leaves it for the app', () => {
    const window = {};
    const added = run('/dining', window);
    expect(added.at(-1)).toBe('fetch /api/dining/first-screen same-origin XMLHttpRequest');
    expect(added.filter((a) => a.startsWith('fetch'))).toHaveLength(1);
    expect(Object.keys(window.__superappEarly)).toEqual(['/api/dining/first-screen']);
    expect(window.__superappEarly['/api/dining/first-screen'].at).toBe(1);
  });

  it('starts no data for `/`, which may open Home or where you were', () => {
    expect(run('/').some((a) => a.startsWith('fetch'))).toBe(false);
  });

  it('does nothing on a page it has no map for', () => {
    expect(run('/schedules')).toEqual([]);
  });

  // Vite's loader adds the chunk's stylesheet with crossOrigin '': a preload
  // in another credentials mode is not reused, and the CSS was fetched twice.
  it('preloads stylesheets in the mode Vite loads them in', () => {
    expect(run('/dining')).toContain('preload /assets/dining-d.css crossorigin');
  });
});

describe('the whole build, named for the service worker (second review, 2026-11-20)', () => {
  // public/sw.js keeps, across a deploy, only the assets the new shell names.
  const lazy = {
    ...bundle,
    'assets/Explore-e.js': { type: 'chunk', fileName: 'assets/Explore-e.js', imports: [] },
    'assets/maplibre-gl-worker-w.js': { type: 'asset', fileName: 'assets/maplibre-gl-worker-w.js' },
    'assets/Explore-e.js.map': { type: 'asset', fileName: 'assets/Explore-e.js.map' },
    'manifest.webmanifest': { type: 'asset', fileName: 'manifest.webmanifest' },
  };

  it('lists every chunk and asset under assets/, lazy ones included, and no source maps', () => {
    expect(buildAssets(lazy)).toEqual([
      '/assets/Explore-e.js', '/assets/dining-b.js', '/assets/index-a.js', '/assets/links-c.js',
      '/assets/maplibre-gl-worker-w.js',
    ]);
  });

  it('writes them into index.html beside the preload script', () => {
    const tags = sectionPreload().transformIndexHtml.handler('<html></html>', { bundle: lazy });
    const meta = tags.find((t) => t.tag === 'meta');
    expect(meta.attrs.name).toBe('superapp-assets');
    expect(meta.attrs.content.split(' ')).toContain('/assets/Explore-e.js');
    expect(meta.attrs.content.split(' ')).toContain('/assets/maplibre-gl-worker-w.js');
    expect(tags.some((t) => t.tag === 'script')).toBe(true);
  });
});
