/**
 * Every route and every tab inside it, at this project's size, checked for
 * the kinds of problem the owner found on the phone on 2026-10-25 — anywhere in
 * the app, not only where he happened to look:
 *
 *   scrollers      a row that scrolls sideways with no fade to say so
 *   noWayHome      a phone screen with no way back to Home (it replaced the dock)
 *   underPill      something fixed to the screen that the Add/Search pill covers or
 *                  is covered by (the trip's Undo notice was, 2026-10-28)
 *   clock24        a 24-hour time in the words on screen (the app is 12-hour)
 *   clockStyle     a time not written the app's way, "8:00pm": "8pm", "8:00 PM",
 *                  "8 p.m." (NYC and Date Night said "8:00 PM" beside Home's
 *                  "8pm" until Oct 29)
 *   longText       one paragraph of three or more sentences and 280+ characters
 *   misaligned     a row of label-and-number stats whose numbers do not line up
 *   pageWide       the page wider than the screen
 *   unclickable    a tab that cannot be pressed (covered, or not pressable in 3s)
 *   unlabeled      a field whose only name is its placeholder, which goes as soon as
 *                  something is typed (axe accepts one; Career had five, Dec 31)
 *   smallTargets   under a mouse, a button or field under 24px (This week's × was
 *                  12 x 13, Dec 31)
 *   pastEdge       anything past the screen's right edge that is not in a row
 *                  that scrolls: a bar fixed to the screen never widens the
 *                  page, so pageWide missed Recipe Box's Export at 23px (Oct 29)
 *
 * Trip is swept twice: before the trip, like every other test, and on a day of
 * it, when the Plan tab grows Now and Around me. Its chip row made the page
 * 411px wide on a 393px phone on Oct 25 and no test was looking on that day.
 *
 * What it finds is also written to test-results/sweep-<project>.json.
 */
import { mkdirSync, writeFileSync } from 'node:fs';
import { ROUTES, UNPICTURED, calm, expect, open, test } from './fixtures.js';

const TABS = '[role="tab"], .section-tab, .shell-side-tab, .k-tab';

function inspect() {
  const out = { pageWide: [], pastEdge: [], scrollers: [], noWayHome: [], underPill: [], clock24: [], clockStyle: [], longText: [], misaligned: [], shortTargets: [], smallTargets: [], unlabeled: [] };
  // 0. The page itself wider than the screen: everything scrolls sideways.
  if (document.documentElement.scrollWidth > document.documentElement.clientWidth + 1) {
    out.pageWide.push(`${document.documentElement.scrollWidth} in ${document.documentElement.clientWidth}`);
  }
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none';
  };
  const name = (el) => `${el.tagName.toLowerCase()}${el.id ? `#${el.id}` : ''}${typeof el.className === 'string' && el.className ? `.${el.className.trim().split(/\s+/).slice(0, 3).join('.')}` : ''}`;

  const scrolls = (el) => {
    for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
      if (getComputedStyle(p).overflowX !== 'visible') return true;
    }
    return false;
  };
  for (const el of document.querySelectorAll('body *')) {
    if (!visible(el)) continue;
    const cs = getComputedStyle(el);
    if (el.getBoundingClientRect().right > window.innerWidth + 0.5 && !scrolls(el)) out.pastEdge.push(name(el));
    // 1. A row that scrolls sideways with nothing to say so.
    if (/(auto|scroll)/.test(cs.overflowX) && el.scrollWidth > el.clientWidth + 2 && !el.hasAttribute('data-scroll-hint')
      && !el.closest('.shell-nav')) {
      out.scrollers.push(`${name(el)} (${el.scrollWidth} in ${el.clientWidth})`);
    }
    // 4. One block of running text with nothing to break it.
    // Only the element's own words, not its children's: a row of chips is not a paragraph.
    if (/^(P|DD|LI|DIV|SPAN|BLOCKQUOTE)$/.test(el.tagName)) {
      const own = [...el.childNodes].filter((c) => c.nodeType === 3 || (c.nodeType === 1 && /^(A|STRONG|EM|B|I|SPAN|TIME)$/.test(c.tagName)))
        .map((c) => c.textContent).join('').trim();
      const sentences = own.split(/[.!?](\s|$)/).filter((t) => t && t.trim().length > 3).length;
      if (own.length > 280 && sentences >= 3 && !el.closest('input, textarea, code, pre')) out.longText.push(`${name(el)}: ${own.slice(0, 80)}… (${own.length})`);
    }
    // 5. A row of label-and-number pairs whose numbers do not line up.
    if (el.tagName === 'DL' && /flex|grid/.test(cs.display)) {
      const dds = [...el.querySelectorAll(':scope > div > dd:first-of-type')].filter(visible);   // the number, not a note under it
      const rows = new Map();
      for (const dd of dds) {
        const item = dd.parentElement.getBoundingClientRect();
        const key = Math.round(item.top);
        rows.set(key, [...(rows.get(key) || []), Math.round(dd.getBoundingClientRect().bottom)]);
      }
      for (const bottoms of rows.values()) {
        if (bottoms.length > 1 && Math.max(...bottoms) - Math.min(...bottoms) > 3) out.misaligned.push(`${name(el)} (${bottoms.join(',')})`);
      }
    }
  }
  // 2. On a phone, the 5-slot bottom tab bar must be visible on every screen
  //    (except while the on-screen keyboard is up, when fixed bottom bars hide).
  if (window.innerWidth < 600 && !document.documentElement.hasAttribute('data-keyboard')) {
    const dock = document.querySelector('.shell-dock');
    if (!dock || !visible(dock)) out.noWayHome.push(window.location.pathname);
  }
  // 2b. Anything fixed to the screen that overlaps the bottom tab bar:
  //     every fixed bottom element (footbar, timer tray, toast) stands clear.
  const dock = document.querySelector('.shell-dock');
  if (dock && visible(dock)) {
    const p = dock.getBoundingClientRect();
    for (const el of document.querySelectorAll('body *')) {
      if (dock.contains(el) || el.contains(dock) || !visible(el)) continue;
      const cs = getComputedStyle(el);
      if (cs.position !== 'fixed' || cs.pointerEvents === 'none') continue;
      const r = el.getBoundingClientRect();
      // Full-screen layers (a sheet's viewport, a modal) cover everything by design.
      if (r.width >= window.innerWidth - 1 && r.height >= window.innerHeight - 1) continue;
      if (r.left < p.right && r.right > p.left && r.top < p.bottom - 0.5 && r.bottom > p.top + 0.5) out.underPill.push(name(el));
    }
  }
  // 2c. Under a finger, a button or field under 44px, on every tab rather
  //     than only the first (routes.spec.js): This week's "+ add", the tab's
  //     one action, was 38 x 22 (Oct 29). Filter chips are 36 by design, and
  //     the × inside an ingredient pill 28 (kitchen/styles.css says why).
  if (matchMedia('(pointer: coarse)').matches) {
    for (const el of document.querySelectorAll('main button, main select, main input, main a.btn')) {
      if (!visible(el) || el.matches('.chip, .pick, .sort-chip, .source-chip, .clear-all, .ics-link, .more-link, .have button')) continue;
      if (el.matches('input') && /^(checkbox|radio|range|color|file|hidden)$/.test(el.type)) continue;
      // A native select: see routes.spec.js.
      if (el.matches('select') && getComputedStyle(el).appearance !== 'none') continue;
      let r = el.getBoundingClientRect();
      const after = getComputedStyle(el, '::after');
      if (after.content !== 'none' && after.position === 'absolute' && el.offsetParent) r = el.offsetParent.getBoundingClientRect();
      if (r.height < 43.5) out.shortTargets.push(`${name(el)} ${Math.round(r.width)}×${Math.round(r.height)} "${(el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 24)}"`);
    }
  }
  // 2d. The same under a mouse, at WCAG 2.5.8's 24px. A checkbox is as big as
  //     its label; a link or an "edit" inside a sentence is exempt.
  if (matchMedia('(pointer: fine)').matches) {
    for (const el of document.querySelectorAll('main button, main select, main input, main a[href]')) {
      if (!visible(el) || getComputedStyle(el).display === 'inline' || el.matches('.career-inline-edit, .visually-hidden')) continue;
      let r = (el.matches('input') && el.closest('label') ? el.closest('label') : el).getBoundingClientRect();
      const after = getComputedStyle(el, '::after');
      if (after.content !== 'none' && after.position === 'absolute' && el.offsetParent) r = el.offsetParent.getBoundingClientRect();
      if (r.height < 23.5 || r.width < 23.5) out.smallTargets.push(`${name(el)} ${Math.round(r.width)}×${Math.round(r.height)} "${(el.textContent || el.getAttribute('aria-label') || '').trim().slice(0, 24)}"`);
    }
  }
  // 2e. A field named only by its placeholder.
  for (const el of document.querySelectorAll('input:not([type="hidden"]), select, textarea')) {
    if (visible(el) && !el.labels?.length && !el.hasAttribute('aria-label') && !el.hasAttribute('aria-labelledby')) {
      out.unlabeled.push(`${name(el)} "${el.placeholder || ''}"`);
    }
  }
  // 3. A 24-hour time in the words on screen.
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const clock = /(?<![\d:T.\-/])(?:[01]\d|2[0-3]):[0-5]\d(?!\d|:\d)(?!\s?[ap]\.?m)/i;   // ":" then a space is punctuation, not seconds
  const twelveHourAny = /(?<![\d:.])\d{1,2}(?::[0-5]\d)?\s?(?:[ap]m|[ap]\.m\.)(?![a-z])/gi;
  let node;
  while ((node = walker.nextNode())) {
    const p = node.parentElement;
    // A countdown ("12:34" left on a cook timer) is a length, not a time of
    // day; countdowns are marked role="timer" (CLAUDE.md rule 8).
    if (!p || !visible(p) || p.closest('input, textarea, select, option, code, pre, script, style, .states-swatch, [role="timer"]')) continue;
    const m = clock.exec(node.textContent);
    if (m) out.clock24.push(`${name(p)}: …${node.textContent.slice(Math.max(0, m.index - 30), m.index + 20)}…`);
    // A time standing alone with no am/pm is a raw clock whatever its hour:
    // the Plan's time column said "9:00" on Oct 26, which the pattern above
    // (two-digit hours only, since "8:30" in prose is often already evening)
    // let through.
    else if (/^~?\d{1,2}:[0-5]\d$/.test(node.textContent.trim())) out.clock24.push(`${name(p)}: ${node.textContent.trim()}`);
    // A 12-hour time written some other way: the app's is "8:00pm", always
    // the minutes, lowercase, no space (shared/time.js, core/clock.py).
    for (const t of node.textContent.matchAll(twelveHourAny)) {
      if (!/^\d{1,2}:[0-5]\d(am|pm)$/.test(t[0])) {
        out.clockStyle.push(`${name(p)}: …${node.textContent.slice(Math.max(0, t.index - 30), t.index + 20)}…`);
      }
    }
  }
  for (const k of Object.keys(out)) out[k] = [...new Set(out[k])];
  return out;
}

/**
 * Press a tab the way a person does: in view, holding still for two frames, nothing over it, then
 * a real click at its middle. Returns why it couldn't be pressed, or nothing.
 *
 * Not `tab.click()`: in WebKit its wait for "stable" took 2 to 12 seconds on a page as long as the
 * States catalog, whose tabs never moved while frames kept coming every 16ms (Dec 2026). The tabs
 * were filed as unclickable. The patience here is 180 frames, 3 seconds as before, and is counted
 * in frames because some tests hold the clock still.
 */
async function pressTab(page, tab) {
  const at = await tab.evaluate(async (el) => {
    const frame = () => new Promise((done) => { requestAnimationFrame(done); });
    const place = () => { const r = el.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].join(); };
    let why = '';
    for (let n = 0; n < 180; n += 1) {
      const was = place();
      await frame();
      if (!el.isConnected) return { why: 'it went away' };
      if (place() !== was) { why = 'it keeps moving'; continue; }
      if (el.matches(':disabled, [aria-disabled="true"]')) { why = 'it is disabled'; continue; }
      const r = el.getBoundingClientRect();
      const x = r.x + r.width / 2;
      const y = r.y + r.height / 2;
      const top = document.elementFromPoint(x, y);
      if (top && el.contains(top)) return { x, y };
      why = top ? `<${top.tagName.toLowerCase()} class="${top.getAttribute('class') || ''}"> is over it` : 'it is off the screen';
      // Out of view, or under a bar that stays put: the middle of the screen is clear of both.
      el.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
    }
    return { why };
  });
  if (at.why) return at.why;
  await page.mouse.click(at.x, at.y);
  return '';
}

async function sweep(page, routes, { rootPx } = {}) {
  const report = {};
  calm.watch(page);
  for (const route of routes) {
    await open(page, route);
    // Inline and important: it has to beat the fixture's 17px, which is a
    // stylesheet placed after the head and so wins any tie there.
    if (rootPx) {
      await page.evaluate((px) => document.documentElement.style.setProperty('font-size', `${px}px`, 'important'), rootPx);
      await calm(page);
    }
    // The States catalog's sample links go to real pages, which have their own turn here. Following
    // the first one left the catalog, and the tabs after it were never pressed.
    if (route.name === 'states') {
      await page.evaluate(() => window.addEventListener('click', (event) => {
        if (event.target.closest?.('a[href]')) event.preventDefault();
      }));
    }
    const views = [['(first)', await page.evaluate(inspect)]];
    const tabs = page.locator(TABS);
    const n = await tabs.count();
    for (let i = 0; i < n; i += 1) {
      const tab = tabs.nth(i);
      if (!(await tab.isVisible())) continue;
      const label = (await tab.innerText()).trim().replace(/\s+/g, ' ');
      // A tab that cannot be pressed is a finding, not a tab to skip: the
      // sweep used to inspect the page it was already on and file that under
      // this tab's name, "no problems" (review, 2026-11-20). Covered by a
      // sheet or the foot bar, or still not pressable after 3s, a person
      // cannot reach it either.
      const why = await pressTab(page, tab);
      if (why) {
        views.push([label, { unclickable: [`${label}: ${why}`] }]);
        continue;
      }
      await calm(page);
      views.push([label, await page.evaluate(inspect)]);
    }
    report[route.name] = Object.fromEntries(views.filter(([, v]) => Object.values(v).some((list) => list.length)));
  }
  return report;
}

function check(report, file) {
  mkdirSync('test-results', { recursive: true });
  writeFileSync(`test-results/${file}.json`, JSON.stringify(report, null, 2));
  expect(report, 'problems found on screen (route → tab → kind → where)').toEqual(
    Object.fromEntries(Object.keys(report).map((k) => [k, {}])),
  );
}

test('every route and tab reads right @sweep', async ({ page }, info) => {
  test.setTimeout(240_000);
  check(await sweep(page, [...ROUTES, ...UNPICTURED]), `sweep-${info.project.name}`);
});

// The iPhone's Text Size at its largest step before the accessibility sizes
// (23px). At that size Career's figures and Date Night's last tab ran off the
// screen while every test, at 17, passed (Oct 29).
test('every route and tab reads right at a large iPhone text size @sweep', async ({ page }, info) => {
  test.skip(!info.project.use.hasTouch, 'the iPhone setting');
  test.setTimeout(240_000);
  check(await sweep(page, ROUTES, { rootPx: 23 }), `sweep-large-text-${info.project.name}`);
});

// The largest accessibility Text Size, 53px: nothing wider than the screen on
// any real page or tab (the States catalog is a demo of parts, and iOS draws
// its date field wider than any limit there). Before Oct 29 an email widened
// Career to 618pt and a dozen buttons, chips and goals ran off the screen.
test('every route and tab fits the screen at the largest accessibility Text Size @sweep', async ({ page }, info) => {
  test.skip(!info.project.use.hasTouch, 'the iPhone setting');
  test.setTimeout(240_000);
  const report = await sweep(page, ROUTES.filter((r) => r.name !== 'states'), { rootPx: 53 });
  const wide = {};
  for (const [route, views] of Object.entries(report)) {
    for (const [view, kinds] of Object.entries(views)) {
      const found = [...(kinds.pageWide || []), ...(kinds.pastEdge || []), ...(kinds.unclickable || [])];
      if (found.length) wide[`${route} › ${view}`] = found;
    }
  }
  expect(wide).toEqual({});
});

test('the trip reads right on a day of it @sweep', async ({ page, browserName }, info) => {
  test.setTimeout(180_000);
  // Sun Oct 25, 2026, noon in Mexico City (UTC−6): Now, Around me, the day's own heading.
  await page.clock.setFixedTime(new Date('2026-10-25T18:00:00Z'));
  const trip = ROUTES.filter((r) => r.name === 'trip');
  const report = await sweep(page, trip);
  // Every phone-sized project here is WebKit, and the overflow of Oct 25 was
  // Chromium's alone (WebKit sized the grid column differently). So Chromium
  // also looks at a phone's width.
  if (browserName === 'chromium') {
    await page.setViewportSize({ width: 393, height: 852 });
    for (const [route, views] of Object.entries(await sweep(page, trip))) report[`${route} at 393`] = views;
  }
  check(report, `sweep-trip-day-${info.project.name}`);
});

// Every prose field Notion sends, with 24-hour times in it. The demo copy's
// words had none, so the clock check above had nothing to catch while the
// phone showed "9:00" and "Opens 10:00 (closes 18:00–19:00" (Oct 26). This
// puts a 24-hour time into every free-text string the trip, Today and
// Needs-you receive, so any screen that shows Notion's words raw is found.
// Names, places and the server's own messages are left alone: a time does
// not turn up in them, and marking every one buried the real findings.
const SKIP_KEYS = new RegExp('^(id|url|href|link|date|start|end|day|today|status|kind|tone|tz|time_zone|zone|type|'
  + 'source|key|section|level|lat|lon|name|stop|place|area|neighborhood|cuisine|categories|label|detail|reason|'
  + 'error|message|reasons|trip_name|title|who|platform)$', 'i');
function withClocks(value, key = '') {
  if (Array.isArray(value)) return value.map((v) => withClocks(v, key));
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, withClocks(v, k)]));
  }
  // The Time column as Notion has it on the phone: a bare "9:00". The demo's
  // stops leave Time and Notes empty, which is why nothing was ever caught.
  if (key === 'time' && typeof value === 'string') return '9:00';
  if (key === 'notes' && value === '') return 'Opens 10:00 (closes 18:00–19:00).';
  if (typeof value === 'string' && !SKIP_KEYS.test(key) && value.includes(' ') && value.length > 8
      && !/^https?:/.test(value)) {
    return `${value} (18:00–19:00)`;
  }
  return value;
}

test('Notion\'s words read 12-hour wherever they are shown @sweep', async ({ page }, info) => {
  test.setTimeout(180_000);
  await page.clock.setFixedTime(new Date('2026-10-26T16:00:00Z'));
  await page.route(/\/api\/(trip\/|day\/|attention)/, async (route) => {
    if (route.request().method() !== 'GET') return route.continue();
    const response = await route.fetch();
    let body;
    try { body = await response.json(); } catch { return route.fulfill({ response }); }
    return route.fulfill({ response, json: withClocks(body) });
  });
  const routes = ROUTES.filter((r) => ['trip', 'today'].includes(r.name));
  const report = await sweep(page, routes);
  // Only the clock check: the longer words make other checks (long text) noisy.
  const clocks = Object.fromEntries(Object.entries(report).map(([route, views]) => [route,
    Object.fromEntries(Object.entries(views).filter(([, v]) => v.clock24?.length || v.unclickable?.length)
      .map(([tab, v]) => [tab, v.unclickable || v.clock24]))]));
  mkdirSync('test-results', { recursive: true });
  writeFileSync(`test-results/sweep-clocks-${info.project.name}.json`, JSON.stringify(clocks, null, 2));
  expect(clocks, 'a 24-hour time from Notion shown as typed (route → tab → where)').toEqual(
    Object.fromEntries(Object.keys(clocks).map((k) => [k, {}])));
});


// The sweep's wait after a tab: a tab drawn by a lazy chunk showed its
// Suspense fallback while no fetch was open, and the sweep filed "Loading the
// places…" as Explore, no problems (second review, 2026-11-20). With the
// chunk held back, calm() must still wait for Explore itself.
test('the wait after a tab covers a lazy tab\'s code @sweep', async ({ page }) => {
  await page.route('**/assets/Explore-*.js', async (route) => {
    await new Promise((done) => setTimeout(done, 1500));
    await route.continue();
  });
  calm.watch(page);
  await open(page, ROUTES.find((r) => r.name === 'trip'));
  const explore = page.locator(TABS).filter({ hasText: 'Explore', visible: true }).first();
  await explore.click();
  await calm(page);
  expect(await page.getByText('Loading the places…').count()).toBe(0);
  // Read at once, as the sweep's inspect() does: no waiting here.
  expect(await page.locator('section.trip-explore').count()).toBe(1);
});
