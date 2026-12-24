/** The browser tier for the Financials screen: 1187 x 800, light and dark, under the door's own CSP, against a
 * mocked door with the invented companies of `src/financials/financials.sample.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import type { Answer, Names } from '../src/financials/data';

const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'financials', 'financials.sample.json'), 'utf8')) as Record<'nord' | 'bnkx' | 'loss' | 'thnq' | 'nosc', Answer> & { names: Names };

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

/** The longest figures v1 writes, in the table of twelve columns. */
const WIDE: Answer = structuredClone(sample.loss);
for (const section of WIDE.sections)
  for (const b of section.blocks) {
    if (b.kind === 'table') b.rows = b.rows.map(([year, ...cells]) => [year, ...cells.map(() => '-$999.99B')]);
    if (b.kind === 'grid') b.cells = b.cells.map((line) => line.map((c) => ({ ...c, text: '$-12,345.67' })));
  }

async function open(page: Page, theme: 'light' | 'dark', answer: Answer) {
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route(/\/api\/v1\/proxy\/api\/financials\/v2\?/, (r) => r.fulfill(json(answer)));
  await page.route(/\/api\/v1\/proxy\/api\/financials\/v2\/names$/, (r) => r.fulfill(json(sample.names)));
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
  await page.goto(`/?view=board&board=module_financials&now=2026-09-29T13:00:00Z&ticker=${answer.ticker}`);
  await expect(page.locator('[data-rc="financials-sub"]')).toBeVisible();
  await expect(page.locator('[data-rc="financials-pick"]')).toBeVisible();
}

/** The cells and lines whose text does not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-fin :is(td, th, dt, dd, li, h2, h3, p, [role="cell"], .rc-chip, .rc-tile-value, .rc-tile-comparison)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

const VIEWS = [['model', sample.nord], ['bank', sample.bnkx], ['wide', WIDE], ['thin', sample.thnq], ['no-statements', sample.nosc]] as const;
for (const theme of ['light', 'dark'] as const) {
  test(`every Financials view fits 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    for (const [name, answer] of VIEWS) {
      await open(page, theme, answer);
      expect(await cut(page), name).toEqual([]);
      expect(await sideways(page), name).toBeLessThanOrEqual(0);
      await page.screenshot({ path: join(SHOTS, `financials-${name}-${theme}.png`), fullPage: true });
      expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp), name).toEqual([]);
    }
  });
}
