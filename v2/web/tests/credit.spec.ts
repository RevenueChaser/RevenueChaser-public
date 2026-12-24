/** The browser tier for the Credit Report screen: 1187 x 800, light and dark, under the door's own CSP, against a mocked door
 * with the invented weeks of `src/credit/credit.sample.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'credit', 'credit.sample.json'), 'utf8')) as Record<'report' | 'debts', object>;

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
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route(/\/api\/v1\/proxy\/api\/credit-report\/v2/, (r) => r.fulfill(json(r.request().url().endsWith('/debts') ? sample.debts : sample.report)));
  // The page under the door's CSP: the HTML answer carries the header the door sends.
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
  await page.goto('/?view=board&board=module_credit_report&now=2031-09-01T10:00:00Z');
  await expect(page.locator('.rc-cr-companies')).toBeVisible();
  await expect(page.locator('.rc-cr-trend')).toBeVisible();
}

/** The cells and lines whose text does not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-cr :is(th, td, p, li, .rc-tile *)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

for (const theme of ['light', 'dark'] as const) {
  test(`the Credit Report fits 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    await open(page, theme);
    expect(await cut(page)).toEqual([]);
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: join(SHOTS, `credit-top-${theme}.png`) });
    await page.locator('[data-rc="credit-ai-debt"]').scrollIntoViewIfNeeded();
    await expect(page.locator('[data-rc="credit-ai-debt"] canvas')).toBeVisible();
    await page.screenshot({ path: join(SHOTS, `credit-debt-${theme}.png`) });
    expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
  });
}
