/** The browser tier for Sector Rotation: 1187 x 800, light and dark, under the door's own CSP, against a mocked door with
 * the invented funds of `src/rotation/rotation.sample.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'rotation', 'rotation.sample.json'), 'utf8')) as {
  board: unknown;
  extras: unknown;
  heatmap: unknown;
  trail: unknown;
  holdings: Record<string, unknown>;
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
  await page.route(/\/api\/v1\/proxy\/api\/rotation\/v2$/, (r) => r.fulfill(json(sample.board)));
  await page.route(/\/api\/v1\/proxy\/api\/rotation\/v2\/extras$/, (r) => r.fulfill(json(sample.extras)));
  await page.route(/\/api\/v1\/proxy\/api\/rotation\/v2\/heatmap$/, (r) => r.fulfill(json(sample.heatmap)));
  await page.route(/\/api\/v1\/proxy\/api\/rotation\/v2\/trail$/, (r) => r.fulfill(json(sample.trail)));
  await page.route(/\/api\/v1\/proxy\/api\/rotation\/v2\/holdings\?/, (r) =>
    r.fulfill(json(sample.holdings[new URL(r.request().url()).searchParams.get('ticker') ?? ''])),
  );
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
  await page.goto(`/?view=board&board=module_sector_rotation&now=2027-03-13T13:00:00Z${query}`);
  await expect(page.locator('.rc-ro').first()).toBeVisible();
  await expect(page.getByText('Reading the heatmap…')).toHaveCount(0);
  await expect(page.getByText('…', { exact: true })).toHaveCount(0);
}

/** The parts whose text does not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>(':is(.rc-ro, .rc-ro-rail) :is(td, th, dt, dd, h2, h3, p, .rc-ro-cell, .rc-segment, .rc-button)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

const VIEWS = [
  ['map', '', '[data-rc="rotation-map"] svg'], ['flows', '&tab=flows&weeks=13', '[data-rc="rotation-table"] svg, [data-rc="rotation-table"] .rc-ro-cell'],
  ['list', '&look=list', '[data-rc="heat-list"]'], ['trail', '&page=trail', '[data-rc="rotation-trail"] svg'],
] as const;
for (const theme of ['light', 'dark'] as const) {
  test(`every Sector Rotation view fits 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    const look = async (name: string) => {
      expect(await cut(page), name).toEqual([]);
      expect(await sideways(page), name).toBeLessThanOrEqual(0);
      await page.screenshot({ path: join(SHOTS, `rotation-${name}-${theme}.png`), fullPage: true });
      expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp), name).toEqual([]);
    };
    for (const [name, query, there] of VIEWS) {
      await open(page, theme, query);
      await expect(page.locator(there).first(), name).toBeVisible();
      await look(name);
    }
    await open(page, theme, '');
    await page.locator('[data-rc="rotation-table"] [role="row"]', { hasText: 'SEAA' }).last().click();
    await expect(page.locator('[data-rc="rotation-fund"]')).toBeVisible();
    await look('fund');
  });
}
