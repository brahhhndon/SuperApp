/**
 * The README's pictures (docs/images/readme/), taken from the demo copy.
 *
 *   npm --prefix web run demo:preview &          # serves it on 4174
 *   node web/scripts/readme-shots.mjs [name…]    # all, or only hero, phones, money…
 *
 * Every page opens at 18:30 on the demo's recorded day, as in the e2e suite, so
 * a picture changes only when the app or the demo data does. PW_PORT names
 * another port, README_OUT another folder. These are for people to look at: the
 * approved baselines the tests compare with are web/e2e/__screenshots__.
 */
import { readFileSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { chromium, webkit } from '@playwright/test';
import { demoNow, loadDemo } from '../demo/plugin.js';

const BASE = `http://localhost:${process.env.PW_PORT || 4174}`;
const OUT = process.env.README_OUT || fileURLToPath(new URL('../../docs/images/readme/', import.meta.url));
const NOW = demoNow(loadDemo().today);
const FONT = readFileSync(new URL('../src/shared/fonts/Geist-Latin.woff2', import.meta.url)).toString('base64');

const PAGES = {
  today: '/today', dining: '/dining', kitchen: '/kitchen', city: '/city', money: '/money', trip: '/trip', career: '/career',
};
const PHONES = [['today', 'Today'], ['dining', 'Date Night'], ['kitchen', 'Recipe Box'], ['money', 'Money']];
/** The trip opens on its arrival day, which has one stop: show the full one. */
const FIRST = { trip: (page) => page.getByRole('button', { name: /Sun.*8/ }).first().click() };
const DESKTOP = { width: 1440, height: 862 };
const PHONE = { width: 430, height: 878 };      // a 430x932 iPhone, less its status bar

const only = process.argv.slice(2);
const wanted = (name) => !only.length || only.includes(name);

/** What a set-up copy shows. The demo has no Google account to connect, and
    the reminder to connect one is not what these pictures are of. */
async function calendarConnected(page) {
  await page.route('**/api/dining/first-screen', async (route) => {
    const body = await (await route.fetch()).json();
    body.status = { ...body.status, authorized: true };
    await route.fulfill({ json: body });
  });
}

async function capture(browser, path, theme, phone, before) {
  const context = await browser.newContext({
    viewport: phone ? PHONE : DESKTOP,
    deviceScaleFactor: 2,
    isMobile: phone,
    hasTouch: phone,
    colorScheme: theme,
    timezoneId: 'America/New_York',
    locale: 'en-US',
    serviceWorkers: 'block',
    reducedMotion: 'reduce',
  });
  const page = await context.newPage();
  await page.clock.setFixedTime(NOW);
  await calendarConnected(page);
  // iOS's default text size, which the Mac's WebKit reads as 13px (e2e/fixtures.js).
  if (phone) {
    await page.addInitScript(() => document.addEventListener('DOMContentLoaded', () => {
      const style = document.createElement('style');
      style.textContent = ':root { font-size: 17px !important; }';
      document.documentElement.append(style);
    }));
  }
  await page.goto(BASE + path);
  await page.locator('h1').first().waitFor({ state: 'attached' });
  await page.waitForLoadState('networkidle');
  await page.evaluate(() => document.fonts.ready);
  if (before) await before(page);
  await page.waitForTimeout(400);
  const png = await page.screenshot({ animations: 'disabled', caret: 'hide' });
  await context.close();
  return `data:image/png;base64,${png.toString('base64')}`;
}

const LOOK = {
  light: { bg: 'linear-gradient(155deg, #eef1f6, #e4e8f1 55%, #efe6f2)', bar: '#f1f3f7', field: '#e2e6ec', text: '#4b5565', line: '#d5dae2', status: '#fcfdff', ink: '#000' },
  dark: { bg: 'linear-gradient(155deg, #0d1017, #131824 55%, #1d1626)', bar: '#1b1f28', field: '#2a303c', text: '#aab3c2', line: '#2c323e', status: '#0e1116', ink: '#fff' },
};

const windowFrame = (img, path, l, { left, top, width }) => `
  <div style="position:absolute;left:${left}px;top:${top}px;width:${width}px;border-radius:14px;overflow:hidden;border:1px solid ${l.line};box-shadow:0 24px 50px -18px rgba(20,28,50,.4)">
    <div style="height:38px;background:${l.bar};display:flex;align-items:center;justify-content:center;position:relative;border-bottom:1px solid ${l.line}">
      <span style="position:absolute;left:14px;display:flex;gap:8px">${['#ff5f57', '#febc2e', '#28c840'].map((c) => `<i style="width:12px;height:12px;border-radius:50%;background:${c}"></i>`).join('')}</span>
      <span style="background:${l.field};color:${l.text};font-size:13px;padding:5px 60px;border-radius:7px">superapp.home${path}</span>
    </div>
    <img src="${img}" style="display:block;width:100%">
  </div>`;

/** `width` is the whole phone's; the screen inside keeps the iPhone's shape. */
const phoneFrame = (img, l, { left, top, width }) => {
  const s = (width - 20) / PHONE.width;
  return `
  <div style="position:absolute;left:${left}px;top:${top}px;width:${width}px;box-sizing:border-box;padding:10px;background:#1b1d21;border-radius:${62 * s + 10}px;box-shadow:0 22px 44px -14px rgba(20,28,50,.5)">
    <div style="border-radius:${62 * s}px;overflow:hidden;background:${l.status}">
      <div style="height:${54 * s}px;position:relative;color:${l.ink}">
        <b style="position:absolute;left:${52 * s}px;top:${19 * s}px;font-size:${17 * s}px;line-height:1.2;font-weight:600">6:30</b>
        <i style="position:absolute;left:50%;top:${11 * s}px;width:${125 * s}px;height:${36 * s}px;margin-left:${-62.5 * s}px;border-radius:${18 * s}px;background:#000"></i>
        <svg style="position:absolute;right:${34 * s}px;top:${22 * s}px;height:${13 * s}px" viewBox="0 0 78 13" fill="currentColor">
          <rect y="8" width="3" height="4" rx="1"/><rect x="5" y="6" width="3" height="6" rx="1"/><rect x="10" y="3" width="3" height="9" rx="1"/><rect x="15" width="3" height="12" rx="1"/>
          <path d="M34 2.4c2.300 0 4.400.9 6 2.400l1.200-1.300A10.500 10.500 0 0 0 34 .6c-2.800 0-5.300 1.100-7.200 2.900L28 4.800a8.700 8.700 0 0 1 6-2.400Zm0 4c1.200 0 2.300.500 3.200 1.200l1.200-1.300A6.500 6.500 0 0 0 34 4.600c-1.700 0-3.200.6-4.400 1.700l1.200 1.300A4.700 4.700 0 0 1 34 6.400Zm0 5.600 2-2.200a2.900 2.900 0 0 0-4 0Z"/>
          <rect x="50.500" y=".500" width="23" height="11.500" rx="3.500" fill="none" stroke="currentColor" opacity=".4"/><rect x="52" y="2" width="20" height="8.500" rx="2.200"/><rect x="75" y="4" width="1.500" height="4" rx=".7" opacity=".5"/>
        </svg>
      </div>
      <img src="${img}" style="display:block;width:100%">
    </div>
  </div>`;
};

async function compose(browser, name, theme, width, height, body) {
  const page = await browser.newPage({ viewport: { width, height }, deviceScaleFactor: 2 });
  await page.setContent(`<style>
    @font-face { font-family: Geist; src: url(data:font/woff2;base64,${FONT}); font-weight: 100 900 }
    * { box-sizing: border-box } body { margin: 0; font-family: Geist; position: relative; overflow: hidden;
    width: ${width}px; height: ${height}px; background: ${LOOK[theme].bg} }</style>${body}`);
  await page.evaluate(() => Promise.all([document.fonts.ready, ...[...document.images].map((i) => i.decode())]));
  await page.screenshot({ path: `${OUT}/${name}-${theme}.jpg`, type: 'jpeg', quality: 86 });
  await page.close();
  console.log(`${name}-${theme}.jpg`);
}

mkdirSync(OUT, { recursive: true });
const desk = await chromium.launch();
const ios = await webkit.launch();
try {
  for (const theme of ['light', 'dark']) {
    const l = LOOK[theme];
    for (const [name, path] of Object.entries(PAGES)) {
      if (!wanted(name)) continue;
      const img = await capture(desk, path, theme, false, FIRST[name]);
      await compose(desk, name, theme, 1120, 740, windowFrame(img, path, l, { left: 40, top: 34, width: 1040 }));
    }
    if (wanted('hero')) {
      const [wide, tall] = await Promise.all([capture(desk, '/today', theme, false), capture(ios, '/today', theme, true)]);
      await compose(desk, 'hero', theme, 1280, 760,
        windowFrame(wide, '/today', l, { left: 50, top: 48, width: 1030 }) + phoneFrame(tall, l, { left: 950, top: 122, width: 280 }));
    }
    if (wanted('phones')) {
      const shots = await Promise.all(PHONES.map(([name]) => capture(ios, PAGES[name], theme, true)));
      await compose(desk, 'phones', theme, 1280, 740, shots.map((img, i) => {
        const left = 46 + i * 306;
        return `${phoneFrame(img, l, { left, top: 62, width: 270 })}<span style="position:absolute;left:${left}px;width:270px;top:640px;text-align:center;font-size:16px;font-weight:500;color:${l.text}">${PHONES[i][1]}</span>`;
      }).join(''));
    }
  }
} finally {
  await Promise.all([desk.close(), ios.close()]);
}
