/** The browser tier for the Portfolio screen (#1818): 1187 x 800, light and dark, under the door's own CSP, against a mocked
 * door with the invented report of `src/portfolio/portfolio.sample.json`. The live screen is never opened by a test. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

const sample = readFileSync(join(import.meta.dirname, '..', 'src', 'portfolio', 'portfolio.sample.json'), 'utf8');

/** `v2/door/app.py` `_csp()` with no Grafana origin. */
const CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self'",
  "img-src 'self' data:",
  "font-src 'self'",
  "connect-src 'self'",
  "frame-src 'none'",
  "frame-ancestors 'none'",
  "base-uri 'none'",
  "form-action 'none'",
].join('; ');

const SHOTS = process.env.RC_SHOTS_DIR ?? join(import.meta.dirname, '..', 'shots');

async function open(page: Page, theme: 'light' | 'dark') {
  await page.route(/\/api\/v1\/proxy\/api\/portfolio\/v2/, (r) => r.fulfill({ status: 200, contentType: 'application/json', body: sample }));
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
  await page.goto('/?view=board&board=module_portfolio&now=2026-12-24T09:20:00Z');
  await expect(page.locator('.rc-pf-table')).toBeVisible();
}

/** The cells and lines whose text does not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-pf :is(th, td, p, h2, b, small, .rc-tile *, .rc-segment)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

for (const theme of ['light', 'dark'] as const) {
  test(`the Portfolio fits 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    await open(page, theme);
    await expect(page.locator('[data-rc="portfolio-value"] canvas')).toBeVisible();
    await expect(page.getByText('Sample data')).toBeVisible();
    expect(await cut(page)).toEqual([]);
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: join(SHOTS, `portfolio-top-${theme}.png`) });
    await page.locator('[data-rc="panel-footer"]').scrollIntoViewIfNeeded();
    await page.screenshot({ path: join(SHOTS, `portfolio-end-${theme}.png`) });
    expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
  });
}

test('the toolbar buttons of Portfolio stand on one line (VD1)', async ({ page }) => {
  await open(page, 'light');
  const middles = await page.locator('.rc-toolbar button:not(.rc-views-list button), .rc-toolbar summary').evaluateAll((all) =>
    all.map((el) => el.getBoundingClientRect()).filter((r) => r.height > 0).map((r) => r.top + r.height / 2));
  expect(middles.length).toBeGreaterThan(1);
  expect(Math.max(...middles) - Math.min(...middles)).toBeLessThanOrEqual(0.5);
});
