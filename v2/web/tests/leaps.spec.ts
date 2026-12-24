/** The browser tier for the LEAPS screen: 1187 x 800, light and dark, under the door's own CSP, against a mocked door
 * with the invented sessions of `src/leaps/leaps.sample.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

type Answer = { rows: Array<Record<string, unknown>> };
const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'leaps', 'leaps.sample.json'), 'utf8')) as { newest: Answer; uw: Answer };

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

async function open(page: Page, theme: 'light' | 'dark', query = '', newest: Answer = sample.newest) {
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route(/\/api\/v1\/proxy\/api\/leaps\/v2/, (r) => r.fulfill(json(r.request().url().includes('2026-11-30') ? sample.uw : newest)));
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
  await page.goto(`/?view=board&board=module_leaps&now=2026-12-23T22:00:00Z${query}`);
  await expect(page.locator('.rc-lp .rc-table')).toBeVisible();
}

/** The cells and lines whose text does not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-lp :is(.rc-td, .rc-td-figure, .rc-td-detail, .rc-th-cell, .rc-th-label, .rc-segment, .rc-chip, p)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

const VIEWS = [['contracts', ''], ['uw', '&session=2026-11-30'], ['names', '&tab=names'], ['prints', '&session=2026-11-30&tab=prints&floor=100000']] as const;
for (const theme of ['light', 'dark'] as const) {
  test(`every LEAPS view fits 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    for (const [name, query] of VIEWS) {
      await open(page, theme, query);
      expect(await cut(page), name).toEqual([]);
      expect(await sideways(page), name).toBeLessThanOrEqual(0);
      await page.screenshot({ path: join(SHOTS, `leaps-${name}-${theme}.png`) });
      expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp), name).toEqual([]);
    }
  });
}

test('every row of a long session is reached by scrolling, and the columns stand still (LE5)', async ({ page }) => {
  const one = sample.newest.rows[0];
  const rows = Array.from({ length: 1000 }, (_, i) => ({ ...one, sym: `S${i}`, vol: 1000 - i, con: `Call ${i} · 17 Dec 2027`, roll: i === 900 ? one.roll : null, out: false }));
  await open(page, 'light', '', { ...sample.newest, rows });
  await expect(page.locator('[data-rc="leaps-counts"]')).toContainText('1,000 contracts');
  const lefts = () => page.evaluate(() => [...document.querySelectorAll('.rc-lp .rc-th-cell')].map((e) => Math.round(e.getBoundingClientRect().left)));
  const before = await lefts();
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await expect(page.getByText('Call 999 · 17 Dec 2027')).toBeVisible();
  expect(await lefts()).toEqual(before);
});
