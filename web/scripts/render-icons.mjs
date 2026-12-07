#!/usr/bin/env node
/**
 * Rasterize `web/public/icon-{dark,light}.svg` into every PNG icon and iOS
 * launch screen using Playwright's installed Chromium.
 *
 * Called automatically by `python3 scripts/make-icons.py`.
 */
import { mkdirSync, readFileSync, statSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium } from '@playwright/test';

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB_DIR = resolve(HERE, '..');
const PUBLIC_DIR = resolve(WEB_DIR, 'public');
const LAUNCH_DIR = resolve(PUBLIC_DIR, 'launch');

const darkSvg = readFileSync(resolve(PUBLIC_DIR, 'icon-dark.svg'), 'utf8');
const lightSvg = readFileSync(resolve(PUBLIC_DIR, 'icon-light.svg'), 'utf8');

// Ground token for launch screens (`--neutral-1`).
const paletteCss = readFileSync(resolve(WEB_DIR, 'src/shared/palette.css'), 'utf8');
const groundMatch = paletteCss.match(/--neutral-1:\s*(#[0-9A-Fa-f]{6})\s*;/);
if (!groundMatch) throw new Error('Could not read --neutral-1 from palette.css');
const GROUND = groundMatch[1];

const ICONS = [
  { name: 'icon-192.png', svg: darkSvg, size: 192, scale: 1.0 },
  { name: 'icon-192-light.png', svg: lightSvg, size: 192, scale: 1.0 },
  { name: 'icon-512.png', svg: darkSvg, size: 512, scale: 1.0 },
  { name: 'icon-maskable-512.png', svg: darkSvg, size: 512, scale: 0.78 },
  { name: 'apple-touch-icon.png', svg: darkSvg, size: 180, scale: 1.0 },
  { name: 'favicon-32.png', svg: darkSvg, size: 32, scale: 1.12 },
  { name: 'favicon-32-light.png', svg: lightSvg, size: 32, scale: 1.12 },
];

const LAUNCH_SCREENS = [
  [440, 956, 3], [430, 932, 3], [428, 926, 3], [420, 912, 3], [402, 874, 3],
  [393, 852, 3], [390, 844, 3], [375, 812, 3], [375, 667, 2],
];

function scaledSvg(svgText, scale) {
  if (Math.abs(scale - 1.0) < 1e-6) return svgText;
  const offset = (128.0 * (1.0 - scale)).toFixed(2);
  // Scale only the mark group (`<g>`), leaving the full-bleed background `<rect>` intact.
  return svgText.replace(
    '  <g>\n',
    `  <g transform="translate(${offset} ${offset}) scale(${scale.toFixed(4)})">\n`,
  );
}

function htmlForIcon(svgText) {
  return `<!doctype html>
<html>
<head><meta charset="utf-8"><style>
  html, body { margin: 0; padding: 0; width: 100%; height: 100%; overflow: hidden; }
  svg { display: block; width: 100%; height: 100%; }
</style></head>
<body>${svgText}</body>
</html>`;
}

function htmlForLaunch(svgText, markSize) {
  return `<!doctype html>
<html>
<head><meta charset="utf-8"><style>
  html, body {
    margin: 0; padding: 0; width: 100%; height: 100%;
    background: ${GROUND};
    display: flex; align-items: center; justify-content: center;
    overflow: hidden;
  }
  .mark { width: ${markSize}px; height: ${markSize}px; }
  .mark svg { display: block; width: 100%; height: 100%; }
</style></head>
<body><div class="mark">${svgText}</div></body>
</html>`;
}

mkdirSync(PUBLIC_DIR, { recursive: true });
mkdirSync(LAUNCH_DIR, { recursive: true });

const browser = await chromium.launch();
try {
  const page = await browser.newPage({ deviceScaleFactor: 1 });

  for (const { name, svg, size, scale } of ICONS) {
    await page.setViewportSize({ width: size, height: size });
    await page.setContent(htmlForIcon(scaledSvg(svg, scale)), { waitUntil: 'load' });
    const outPath = resolve(PUBLIC_DIR, name);
    await page.screenshot({ path: outPath, omitBackground: false });
    const bytes = statSync(outPath).size;
    console.log(`  ${name.padEnd(24)} ${String(size).padStart(4)}px  ${String(bytes).padStart(6)} bytes`);
  }

  for (const [w, h, dpr] of LAUNCH_SCREENS) {
    const pxW = w * dpr;
    const pxH = h * dpr;
    const mark = Math.max(96, Math.round(pxW * 0.22));
    const name = `launch-${pxW}x${pxH}.png`;
    await page.setViewportSize({ width: pxW, height: pxH });
    await page.setContent(htmlForLaunch(darkSvg, mark), { waitUntil: 'load' });
    const outPath = resolve(LAUNCH_DIR, name);
    await page.screenshot({ path: outPath, omitBackground: false });
    const bytes = statSync(outPath).size;
    console.log(`  launch/${name.padEnd(21)} ${String(pxW).padStart(4)}x${String(pxH).padEnd(4)} ${String(bytes).padStart(6)} bytes`);
  }
} finally {
  await browser.close();
}
