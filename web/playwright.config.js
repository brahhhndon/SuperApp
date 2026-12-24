// Playwright for SuperApp (phase 1.7).
//
// Every run is against the demo copy: a production build served by `vite
// preview` with SUPERAPP_SEED=demo, so pages show fictional data in real
// states (web/demo/). The browser clock is frozen to the day the demo was
// recorded (e2e/fixtures.js).
//
// Screenshot baselines are made only inside the pinned Docker image
// mcr.microsoft.com/playwright:v1.64.1-noble (the CI job "Playwright
// baselines"), never on a Mac, and are committed only once the owner approves
// them. Until a baseline exists its screenshot test is skipped, not failed.
import { defineConfig } from '@playwright/test';

const webkitSizes = [
  { name: 'phone-393', width: 393, height: 852, dpr: 3, mobile: true },
  { name: 'medium-834', width: 834, height: 1194, dpr: 2, mobile: false },
  { name: 'expanded-1024', width: 1024, height: 768, dpr: 2, mobile: false },
  { name: 'large-1280', width: 1280, height: 800, dpr: 2, mobile: false },
  { name: 'xl-1860-1x', width: 1860, height: 1080, dpr: 1, mobile: false },
  { name: 'xl-2560-1x', width: 2560, height: 1440, dpr: 1, mobile: false },
];
const chromiumSizes = [
  { name: 'laptop-1440', width: 1440, height: 900, dpr: 2 },
  { name: 'laptop-2560', width: 2560, height: 1440, dpr: 1 },
];
const themes = ['light', 'dark'];

// Not every spec needs all 16 projects (review, 2026-11-20: 2,592 tests, and
// main's e2e job ran into its 45 minutes). What a spec checks decides where it
// runs:
//   - the layout at a size, and color (axe's contrast, the screenshots):
//     every project. routes, panels, visual.
//   - the layout at a size, but not color: the light projects only.
//   - neither: one WebKit phone and one Chromium laptop, which between them
//     are both of the app's shapes (a phone opens on Home; a computer goes
//     back where it was, restore.spec.js) and both engines.
//   - the network, not the page: the laptop only. It has the most tabs on
//     screen (the sidebar's and the section's).
// A new spec runs everywhere until it is listed here.
const LIGHT_ONLY = ['sweep', 'transitions', 'sheets', 'tabs', 'reach', 'focus'];
const ONE_PHONE_ONE_LAPTOP = ['find', 'offline', 'restore', 'today', 'colors'];
const LAPTOP_ONLY = ['no-notion'];
const PHONE = 'webkit-phone-393-light';
const LAPTOP = 'chromium-laptop-1440-light';
const specs = (names) => names.map((n) => `**/${n}.spec.js`);
function ignoredOn(name, theme) {
  return [
    ...(theme === 'light' ? [] : specs(LIGHT_ONLY)),
    ...(name === PHONE || name === LAPTOP ? [] : specs(ONE_PHONE_ONE_LAPTOP)),
    ...(name === LAPTOP ? [] : specs(LAPTOP_ONLY)),
  ];
}

const projects = [
  ...webkitSizes.flatMap((s) => themes.map((t) => ({
    name: `webkit-${s.name}-${t}`,
    testIgnore: ignoredOn(`webkit-${s.name}-${t}`, t),
    use: {
      browserName: 'webkit',
      viewport: { width: s.width, height: s.height },
      deviceScaleFactor: s.dpr,
      isMobile: s.mobile,
      hasTouch: s.mobile,
      colorScheme: t,
    },
  }))),
  ...chromiumSizes.flatMap((s) => themes.map((t) => ({
    name: `chromium-${s.name}-${t}`,
    testIgnore: ignoredOn(`chromium-${s.name}-${t}`, t),
    use: {
      browserName: 'chromium',
      viewport: { width: s.width, height: s.height },
      deviceScaleFactor: s.dpr,
      colorScheme: t,
    },
  }))),
];

// PW_PORT lets a second checkout (a git worktree) run its own copy: with
// reuseExistingServer, a run on 4174 tests whatever is already serving there,
// which on Oct 29 was another worktree's branch, and both runs "passed".
const PORT = Number(process.env.PW_PORT) || 4174;

export default defineConfig({
  testDir: 'e2e',
  snapshotPathTemplate: '{testDir}/__screenshots__/{projectName}/{testFilePath}/{arg}{ext}',
  fullyParallel: true,
  // Two in CI. A private repo's runner has two cores, where Playwright's
  // default of half of them is one worker, and 912 tests one at a time ran
  // past the job's 30 minutes on 2026-10-28 (604 done, none failed). Most of a
  // test is waiting on the page, so two share two cores.
  workers: process.env.CI ? 2 : undefined,
  retries: 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: `http://localhost:${PORT}`,
    timezoneId: 'America/New_York',
    locale: 'en-US',
    trace: 'retain-on-failure',
    serviceWorkers: 'block',
    // Motion on, as the owner uses the app: the sheets' slide and the other
    // transform paths are where WebKit's sheet bugs were (Nov 1), and a suite
    // under reduced motion tested only the fade. find.spec.js alone turns
    // motion off, for the Queens flake (second review, 2026-11-20).
    // `animations: 'disabled'` below is for screenshots only.
  },
  expect: {
    toHaveScreenshot: { animations: 'disabled', caret: 'hide', maxDiffPixels: 0 },
  },
  webServer: {
    command: 'npm run demo:preview',
    port: PORT,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
  projects,
});
