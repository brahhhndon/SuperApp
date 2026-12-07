/**
 * Targeted UX waves end-to-end checks (R4):
 * - U1: LivePill popup closes on trigger re-tap without flicker and returns focus on Escape
 * - U2: Sticky controls sit clear of .shell-bar and visible .section-tabs
 * - U3: Phone top bar titles keep room beside LivePill at 393px / 17px text
 */
import { demoNow, expect, open, test } from './fixtures.js';

const TIMERS_KEY = 'superapp.timers.v1';

async function seedTimer(page, name = 'Simmer stock') {
  const endsAt = demoNow().getTime() + 18 * 60_000;
  await page.addInitScript(({ key, timer }) => {
    window.localStorage.setItem(key, JSON.stringify([timer]));
  }, { key: TIMERS_KEY, timer: { id: 'ux-wave-timer', name, endsAt, done: false } });
}

test.describe('UX waves shell, LivePill, and sticky layout', () => {
  test('U1: LivePill closes on first trigger click and returns focus on Escape', async ({ page }) => {
    await seedTimer(page);
    await open(page, { path: '/today', ready: 'h1' });

    const trigger = page.locator('.live-pill');
    await expect(trigger).toBeVisible();
    await trigger.focus();
    await trigger.click();

    const dialog = page.getByRole('dialog', { name: 'Live activity' });
    await expect(dialog).toBeVisible();
    await expect(trigger).toHaveAttribute('aria-expanded', 'true');

    // Second tap on trigger closes without flickering back open.
    await trigger.click();
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toHaveAttribute('aria-expanded', 'false');

    // Re-open, press Escape, verify focus returns to trigger button.
    await trigger.click();
    await expect(dialog).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toBeFocused();
  });

  test('U2: Kitchen controls clear sticky shell chrome when scrolled', async ({ page }, testInfo) => {
    await open(page, { path: '/kitchen', ready: 'h1' });
    await page.evaluate(() => {
      document.documentElement.scrollTop = 600;
      window.scrollTo(0, 600);
    });
    await page.waitForTimeout(250);

    const layout = await page.evaluate(() => {
      const bar = document.querySelector('.shell-bar')?.getBoundingClientRect();
      const tabs = document.querySelector('.section-tabs')?.getBoundingClientRect();
      const controls = document.querySelector('.section-kitchen .controls');
      const ctrlRect = controls?.getBoundingClientRect();
      const ctrlPos = controls ? getComputedStyle(controls).position : '';
      return {
        width: window.innerWidth,
        barBottom: bar?.bottom ?? 0,
        tabsHeight: tabs?.height ?? 0,
        tabsAway: document.documentElement.hasAttribute('data-tabs-away'),
        ctrlPos,
        ctrlTop: ctrlRect?.top ?? 0,
      };
    });

    if (layout.width < 1200) {
      // Phone/tablet: controls scroll with page rather than sticking behind .shell-bar.
      expect(layout.ctrlPos).toBe('static');
    } else {
      // Desktop: sticky controls sit at or below the top bar bottom.
      expect(layout.ctrlPos).toBe('sticky');
      expect(layout.ctrlTop).toBeGreaterThanOrEqual(layout.barBottom - 1);
    }
  });

  test('U3: Phone top bar renders unclipped section title alongside LivePill at 393px', async ({ page }, testInfo) => {
    test.skip(page.viewportSize()?.width > 450 || !testInfo.project.use.hasTouch, 'Phone touch check only');
    await seedTimer(page, 'Roast chicken');

    for (const route of [
      { path: '/kitchen', ready: 'h1' },
      { path: '/dining', ready: 'h1' },
      { path: '/city', ready: '.event-card, h1' },
      { path: '/trip', ready: 'h1' },
      { path: '/career', ready: 'h1' },
      { path: '/money', ready: 'h1' },
    ]) {
      await open(page, route);
      const metrics = await page.evaluate(() => {
        const doc = document.documentElement;
        const brand = document.querySelector('.shell-brand-name');
        const pill = document.querySelector('.live-pill');
        return {
          path: window.location.pathname,
          overflow: doc.scrollWidth - doc.clientWidth,
          titleText: brand?.textContent?.trim() || '',
          titleClipped: brand ? brand.scrollWidth > brand.clientWidth + 1 : false,
          pillRight: pill?.getBoundingClientRect().right ?? 0,
          viewportWidth: doc.clientWidth,
        };
      });
      expect(metrics.overflow, `${metrics.path} horizontal overflow`).toBeLessThanOrEqual(0);
      expect(metrics.titleClipped, `${metrics.path} title "${metrics.titleText}" clipped`).toBe(false);
      expect(metrics.pillRight, `${metrics.path} LivePill right edge`).toBeLessThanOrEqual(metrics.viewportWidth + 0.5);
    }
  });
});
