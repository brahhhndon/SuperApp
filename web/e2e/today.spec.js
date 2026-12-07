/**
 * Today's sentence (server/brief.py) comes in the day's own answer, so it is
 * on screen with the day rather than arriving after it and pushing it down
 * (Lighthouse measured that shift as CLS 0.0203 against a 0.02 budget).
 */
import { demo, expect, open, test } from './fixtures.js';

test('the day in one sentence leads Today, drawn with the day', async ({ page }) => {
  const asked = [];
  page.on('request', (request) => asked.push(new URL(request.url()).pathname));
  await open(page, { path: '/today', ready: '.today-sentence' });
  const recorded = demo.responses[`GET /api/day/${demo.today}?brief=true`].brief.sentence;
  await expect(page.locator('.today-sentence')).toHaveText(recorded);
  expect(asked).not.toContain('/api/brief');
});
