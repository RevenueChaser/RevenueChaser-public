/** The browser tier for the two lists of companies (#3544, #3545): 1187 x 800, light and dark, under the door's own CSP,
 * against a mocked door with the invented runs of `src/lists/lists.sample.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import { CSP } from './csp';

const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'lists', 'lists.sample.json'), 'utf8')) as Record<'boards' | 'volatility', object>;
const SHOTS = process.env.RC_SHOTS_DIR ?? join(import.meta.dirname, '..', 'shots');
const LISTS = [['boards', 'module_on_boards', 'On several boards'], ['volatility', 'module_volatility', 'Volatility']] as const;

async function open(page: Page, list: (typeof LISTS)[number], theme: 'light' | 'dark') {
  await page.route(/\/api\/v1\/proxy\/api\/(on-boards|volatility)\/v2/, (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(sample[list[0]]) }));
  await page.route(/\/\?view=board/, async (r) => {
    const res = await r.fetch();
    await r.fulfill({ response: res, headers: { ...res.headers(), 'content-security-policy': CSP } });
  });
  await page.addInitScript((t) => {
    window.localStorage.setItem('rc-theme', t);
    (window as unknown as { __csp: string[] }).__csp = [];
    document.addEventListener('securitypolicyviolation', (e) => (window as unknown as { __csp: string[] }).__csp.push(`${e.violatedDirective} ${e.blockedURI}`));
  }, theme);
  await page.setViewportSize({ width: 1187, height: 800 });
  await page.goto(`/?view=board&board=${list[1]}&now=2026-12-23T09:00:00Z`);
  await expect(page.getByRole('table', { name: list[2] })).toBeVisible();
}

/** The words that do not fit their box; a long company name ends in dots, as on every board. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-ls :is(.rc-th, .rc-td-figure, .rc-tile-label, .rc-tile-comparison, .rc-segment, p, select)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));

for (const list of LISTS)
  for (const theme of ['light', 'dark'] as const) {
    test(`${list[2]} fits 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
      mkdirSync(SHOTS, { recursive: true });
      await open(page, list, theme);
      expect(await cut(page)).toEqual([]);
      expect(await page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth)).toBeLessThanOrEqual(0);
      await page.screenshot({ path: join(SHOTS, `list-${list[0]}-${theme}.png`) });
      expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
    });
  }
