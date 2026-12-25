/** The browser tier for the ticker page: 1187 x 800, light and dark, under the door's own CSP, against a mocked door with
 * the answers of `src/ticker/ticker.sample.json`, which are the route's own (`app/tests/company_rows.py`). */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

const read = (path: string) => JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', path), 'utf8'));
type Name = 'full' | 'alone' | 'turnaround' | 'unknown' | 'broken';
const sample = read('ticker/ticker.sample.json') as Record<Name, { ticker: string }>;
const models = read('financials/financials.sample.json').nord as object;
const news = read('news/news.sample.json') as { stock: { AAAA: object }; call: { AAAA: object } };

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

async function open(page: Page, theme: 'light' | 'dark', name: Name) {
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  const asked: string[] = [];
  page.on('request', (r) => {
    const path = new URL(r.url()).pathname.replace('/api/v1/proxy/api/', '');
    if (/^(company|financials|news|watchlists)/.test(path)) asked.push(path);
  });
  await page.route(/\/api\/v1\/proxy\/api\/company\/v2/, (r) => r.fulfill(json(sample[name])));
  await page.route(/\/api\/v1\/proxy\/api\/financials\/v2\?/, (r) => r.fulfill(json({ ...models, ok: true })));
  await page.route(/\/api\/v1\/proxy\/api\/news\/ticker\//, (r) => r.fulfill(json({ ok: true, ...news.stock.AAAA })));
  await page.route(/\/api\/v1\/proxy\/api\/news\/call\//, (r) => r.fulfill(json({ ok: true, card: news.call.AAAA })));
  await page.route(/\/api\/v1\/proxy\/api\/watchlists$/, (r) => r.fulfill(json({ ok: true, lists: [{ id: 'core', name: 'Core', count: 1, tickers: ['NWND'] }] })));
  // The page under the door's CSP: the HTML answer carries the header the door sends.
  await page.route(/\/\?view=ticker/, async (r) => {
    const res = await r.fetch();
    await r.fulfill({ response: res, headers: { ...res.headers(), 'content-security-policy': CSP } });
  });
  await page.addInitScript((t) => {
    window.localStorage.setItem('rc-theme', t);
    (window as unknown as { __csp: string[] }).__csp = [];
    document.addEventListener('securitypolicyviolation', (e) => (window as unknown as { __csp: string[] }).__csp.push(`${e.violatedDirective} ${e.blockedURI}`));
  }, theme);
  await page.setViewportSize({ width: 1187, height: 800 });
  await page.goto(`/?view=ticker&ticker=${sample[name].ticker}&now=2026-12-23T09:00:00Z`);
  await expect(page.locator(name === 'unknown' ? '.rc-tk [data-rc="notice"]' : '.rc-tk-cards').first()).toBeVisible();
  return asked;
}

/** The texts that do not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-tk :is(dt, dd, li, h1, p, .rc-chip, .rc-tile-value, .rc-segment, .rc-notice)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));

for (const theme of ['light', 'dark'] as const) {
  test(`every state of the ticker page fits 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    for (const name of ['full', 'alone', 'turnaround', 'unknown', 'broken'] as const) {
      await open(page, theme, name);
      if (name !== 'unknown') await expect(page.locator('.rc-tk-card[data-board="module_financials"]')).toContainText('$64.48');
      expect(await cut(page), name).toEqual([]);
      expect(await page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth), name).toBeLessThanOrEqual(0);
      await page.screenshot({ path: join(SHOTS, `ticker-${name}-${theme}.png`), fullPage: true });
      expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp), name).toEqual([]);
      await page.unrouteAll();
    }
  });
}

test('the page opens in five reads of its own, draws the chart, and Back returns from a board', async ({ page }) => {
  const asked = await open(page, 'dark', 'full');
  await expect(page.locator('[data-rc="ticker-chart"] canvas')).toBeVisible();
  await expect(page.locator('.rc-tk-card[data-board="module_news"]')).toContainText('Earnings call 2026Q4');
  expect(asked.sort()).toEqual(['company/v2', 'financials/v2', 'news/call/NWND', 'news/ticker/NWND', 'watchlists']);
  await page.getByRole('link', { name: 'Open LEAPS' }).click();
  await expect(page).toHaveURL(/view=board&board=module_leaps&tab=names&query=NWND$/);
  await page.goBack();
  await expect(page.locator('[data-rc="ticker-head"]')).toContainText('Northwind Semiconductor');
});
