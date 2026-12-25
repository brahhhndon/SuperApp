/**
 * Screenshots of every route, compared pixel for pixel with an approved
 * baseline. Baselines are made in the pinned Docker image (the "Playwright
 * baselines" CI job) and committed only after the owner approves them; until a
 * route has one here, its test is skipped rather than failed, so the suite
 * never invents its own baseline.
 */
import { existsSync } from 'node:fs';
import { ROUTES, expect, open, test } from './fixtures.js';

// The approved baselines were made with motion on, and a picture is of the
// still page either way (`animations: 'disabled'`). Stated, so a change to the
// suite's default never changes the page these compare.
test.use({ reducedMotion: 'no-preference' });

const PART_PX = 30_000;

for (const route of ROUTES) {
  test(`${route.name} looks as approved @visual`, async ({ page }, testInfo) => {
    // Opening /__states and taking two shots of each part runs past 30s.
    test.setTimeout(90_000);
    const name = `${route.name}.png`;
    const baseline = testInfo.snapshotPath(name);
    test.skip(!existsSync(baseline) && !testInfo.config.updateSnapshots?.match?.(/all|missing|changed/),
      'no approved baseline yet');
    await open(page, route);
    // WebKit draws an empty date field with today's date from the machine's
    // clock, which page.clock does not reach, in the container's UTC. The
    // /__states capture card's empty Date said 10/29/2026 in the round-6
    // baselines and 10/30 four hours later, at every WebKit size. A filled
    // one shows the frozen demo day and stays in the picture.
    await page.evaluate(() => {
      document.querySelectorAll('input[type="date"], input[type="time"], input[type="datetime-local"], input[type="month"], input[type="week"]')
        .forEach((field) => { if (!field.value) field.dataset.readsClock = ''; });
    });
    const shot = {
      fullPage: true,
      // Anything that counts or reads the clock is masked, not trusted.
      mask: [page.locator('[role="timer"], time, .shell-live, [data-reads-clock]')],
      // A new baseline is two full-page shots that must match. /__states is
      // 15,000px tall at 2560, and on GitHub's two-core runner two shots of it
      // took longer than the default 5s (2026-10-28, four sizes failed).
      timeout: 30_000,
    };
    // The browser refuses a picture taller than 32,767px, and /__states on the
    // phone passed that (2026-12-24): a page over PART_PX is taken in parts,
    // `states.png`, `states-2.png` and so on.
    const { width, height } = await page.evaluate(() => ({
      width: document.documentElement.clientWidth, height: document.documentElement.scrollHeight,
    }));
    if (height <= PART_PX) {
      await expect(page).toHaveScreenshot(name, shot);
      return;
    }
    for (let part = 0; part * PART_PX < height; part += 1) {
      const y = part * PART_PX;
      await expect(page).toHaveScreenshot(part ? `${route.name}-${part + 1}.png` : name,
        { ...shot, clip: { x: 0, y, width, height: Math.min(PART_PX, height - y) } });
    }
  });
}
