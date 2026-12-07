/**
 * Phase 2 exit: no Notion calls from the browser (docs/phases/phase-2-data-
 * and-structure.md). Every route and every tab in it, with the network
 * watched: a request to any Notion host fails the run. Links that open a page
 * in Notion are navigation the person chooses, not calls, and are not
 * followed here. The lint rule (eslint.config.js) refuses the client library
 * and the API's address in source; this catches whatever reaches the wire.
 */
import { ROUTES, calm, expect, open, test } from './fixtures.js';

const NOTION = /(^|\.)notion\.(so|com|site)$/i;
const TABS = '[role="tab"], .section-tab, .shell-side-tab, .k-tab';

test('the browser never calls Notion, on any route or tab', async ({ page }) => {
  test.setTimeout(240_000);
  const calls = [];
  page.on('request', (request) => {
    const host = new URL(request.url()).hostname;
    if (NOTION.test(host)) calls.push(`${request.method()} ${request.url()}`);
  });
  // A tab that could not be pressed was passed over, and the run passed
  // without ever making that tab's requests (review, 2026-11-20).
  const missed = [];
  calm.watch(page);
  for (const route of ROUTES) {
    await open(page, route);
    const tabs = page.locator(TABS);
    for (let i = 0; i < await tabs.count(); i += 1) {
      const tab = tabs.nth(i);
      if (!(await tab.isVisible())) continue;
      // A tab that is a link to elsewhere is still navigation inside the app.
      try {
        await tab.click({ timeout: 3000 });
      } catch {
        missed.push(`${route.name} › ${(await tab.innerText().catch(() => `tab ${i}`)).trim()}`);
        continue;
      }
      await calm(page);
    }
  }
  expect(missed, 'tabs that could not be pressed, so their requests were never made').toEqual([]);
  expect(calls, 'requests from the browser to Notion').toEqual([]);
});
