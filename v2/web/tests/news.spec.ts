/** The browser tier for the News screen: 1187 x 800, light and dark, under the door's own CSP, against a mocked door with
 * the invented week of `src/news/news.sample.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import type { Answer, Card, Stored } from '../src/news/data';

const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'news', 'news.sample.json'), 'utf8')) as {
  board: Answer;
  stock: Record<string, Stored>;
  call: Record<string, Card>;
};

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

async function open(page: Page, theme: 'light' | 'dark', query: string) {
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route(/\/api\/v1\/proxy\/api\/news\/v2$/, (r) => r.fulfill(json(sample.board)));
  await page.route(/\/api\/v1\/proxy\/api\/news\/v2\/picker$/, (r) => r.fulfill(json({ ok: true, names: [{ ticker: 'AAAA', name: 'Example Corp' }] })));
  await page.route(/\/api\/v1\/proxy\/api\/news\/headlines\?/, (r) => r.fulfill(json({ ok: true, rows: [] })));
  await page.route(/\/api\/v1\/proxy\/api\/news\/ticker\/AAAA$/, (r) => r.fulfill(json({ ok: true, ...sample.stock.AAAA })));
  await page.route(/\/api\/v1\/proxy\/api\/news\/call\/AAAA$/, (r) => r.fulfill(json({ ok: true, card: sample.call.AAAA })));
  await page.route(/\/api\/v1\/proxy\/api\/watchlists$/, (r) => r.fulfill(json({ ok: true, lists: [] })));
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
  await page.goto(`/?view=board&board=module_news&now=2027-03-10T12:00:00Z${query}`);
  await expect(page.locator('.rc-nw-top')).toBeVisible();
}

/** The parts whose text does not fit their box; a closed quote is not on the screen. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-nw :is(h2, h3, h4, p, dt, dd, li, .rc-segment, .rc-button, summary)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

const VIEWS = [
  ['economic', '', '[data-rc="news-highlight"]'], ['fda', '&tab=fda', '[data-rc="news-calendar"] li'],
  ['earnings', '&tab=earn', '[data-rc="news-calendar"] li'], ['ipo', '&tab=ipo', '[data-rc="news-calendar"] li'],
  ['headlines', '&page=heads', '[data-rc="news-market"] li'], ['stock', '&page=heads&ticker=AAAA', '[data-rc="news-call"] li'],
] as const;
for (const theme of ['light', 'dark'] as const) {
  test(`every News view fits 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    for (const [name, query, there] of VIEWS) {
      await open(page, theme, query);
      await expect(page.locator(there).first(), name).toBeVisible();
      expect(await cut(page), name).toEqual([]);
      expect(await sideways(page), name).toBeLessThanOrEqual(0);
      await page.screenshot({ path: join(SHOTS, `news-${name}-${theme}.png`), fullPage: true });
      expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp), name).toEqual([]);
    }
  });
}
