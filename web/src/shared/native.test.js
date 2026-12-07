/**
 * The install-time pieces of native feel (DESIGN.md §7). iOS reads all of
 * these once, when the app is added to the Home Screen, so a mistake here is
 * invisible until the owner reinstalls — and then it is the first thing he sees.
 */
import { readFileSync, existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

const WEB = process.cwd();
const indexHtml = readFileSync(resolve(WEB, 'index.html'), 'utf8');
const manifest = JSON.parse(readFileSync(resolve(WEB, 'public/manifest.webmanifest'), 'utf8'));

/** Width and height from a PNG's IHDR chunk. */
function pngSize(path) {
  const buf = readFileSync(path);
  return [buf.readUInt32BE(16), buf.readUInt32BE(20)];
}

describe('launch images', () => {
  const links = [...indexHtml.matchAll(
    /<link rel="apple-touch-startup-image" href="([^"]+)"\s+media="\(device-width: (\d+)px\) and \(device-height: (\d+)px\) and \(-webkit-device-pixel-ratio: (\d)\) and \(orientation: portrait\)" \/>/g,
  )].map(([, href, w, h, dpr]) => ({ href, w: Number(w), h: Number(h), dpr: Number(dpr) }));

  it('there is one for every current iPhone size, including the owner\'s 15 Pro Max', () => {
    expect(links.length).toBeGreaterThanOrEqual(8);
    expect(links).toContainEqual(expect.objectContaining({ w: 430, h: 932, dpr: 3 }));
    expect(links).toContainEqual(expect.objectContaining({ w: 393, h: 852, dpr: 3 }));
    // Every link in the page was parsed: none is malformed and silently ignored.
    expect(links).toHaveLength((indexHtml.match(/apple-touch-startup-image/g) || []).length);
  });

  it('each file exists and is exactly the screen it claims, in pixels', () => {
    // iOS ignores a launch image whose size is not the screen's, and shows
    // white instead. The pixel size is the CSS size times the pixel ratio.
    links.forEach(({ href, w, h, dpr }) => {
      const path = resolve(WEB, 'public', href.slice(1));
      expect(existsSync(path), href).toBe(true);
      expect(pngSize(path), href).toEqual([w * dpr, h * dpr]);
    });
  });
});

describe('the page and the manifest', () => {
  it('turns off phone-number detection', () => {
    expect(indexHtml).toContain('<meta name="format-detection" content="telephone=no" />');
  });

  it('covers the whole viewport and lets the page run under the status bar', () => {
    expect(indexHtml).toContain('viewport-fit=cover');
    expect(indexHtml).toContain('<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent" />');
  });

  it('installs as a standalone app scoped to every route', () => {
    expect(manifest).toMatchObject({ id: '/', start_url: '/', scope: '/', display: 'standalone' });
  });

  it('offers Today first among the Dock shortcuts, and each one is a real route', () => {
    // `/` redirects to the first section, so a Today shortcut pointing there
    // opened Date Night. The routes are read from App.jsx and the registry.
    expect(manifest.shortcuts[0]).toMatchObject({ name: 'Today', url: '/today' });
    const app = readFileSync(resolve(WEB, 'src/App.jsx'), 'utf8');
    const sections = readFileSync(resolve(WEB, 'src/shared/sections.js'), 'utf8');
    const routes = [
      ...[...app.matchAll(/<Route path="(\/[a-z]+)"/g)].map((m) => m[1]),
      ...[...sections.matchAll(/path: '(\/[a-z]+)'/g)].map((m) => m[1]),
    ];
    expect(routes).toContain('/today');
    manifest.shortcuts.forEach((s) => expect(routes, s.url).toContain(s.url));
  });

  it('has a shortcut for every section, Money included (review, 2026-11-20)', () => {
    const sections = readFileSync(resolve(WEB, 'src/shared/sections.js'), 'utf8');
    const paths = [...sections.matchAll(/path: '(\/[a-z]+)'/g)].map((m) => m[1]);
    const shortcuts = manifest.shortcuts.map((s) => s.url);
    paths.forEach((path) => expect(shortcuts, path).toContain(path));
  });
});

describe('the screenshot baselines', () => {
  it('are rendered in the Playwright image that matches the pinned version', () => {
    // Baselines from a different Playwright (or a Mac) differ by a few pixels
    // of font rendering, and every screenshot test would then fail at once.
    const pkg = JSON.parse(readFileSync(resolve(WEB, 'package.json'), 'utf8'));
    const workflow = readFileSync(resolve(WEB, '../.github/workflows/playwright.yml'), 'utf8');
    // Every job that runs in the image: the baselines, and since 2026-10-22
    // the layout and accessibility checks too.
    const tags = [...workflow.matchAll(/mcr\.microsoft\.com\/playwright:v([\d.]+)-noble/g)].map((m) => m[1]);
    expect(tags.length).toBeGreaterThanOrEqual(2);
    for (const tag of tags) expect(pkg.devDependencies['@playwright/test']).toBe(tag);
  });
});

