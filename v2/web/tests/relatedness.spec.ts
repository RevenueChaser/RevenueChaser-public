/** The browser tier for the Relatedness screen: 1187 x 800, light and dark, under the door's own CSP, against a mocked
 * door. The run is the invented one of `src/relatedness/relatedness.sample.json`, its peers repeated to the real 25.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

type Peer = { peer: string; name: string };
type Sample = { now: string; data: object; head: object; keys: Record<string, string>; parts: Record<string, { tickers: Record<string, { peers: Peer[] }> }> };
// Read, not imported: the package is ESM and Node 22 refuses a JSON import without its attribute (screener.spec.ts does the same).
const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'relatedness', 'relatedness.sample.json'), 'utf8')) as Sample;
const peers = sample.parts[sample.keys.ALDR].tickers.ALDR.peers;
for (let i = 0; peers.length < 25; i++) peers.push({ ...peers[i], peer: `X${i}`, name: `Very Long Holdings International Corporation of America ${i}` });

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
  const json = (body: unknown, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(body) });
  const run = { schema_version: 1, board: 'module_relatedness', run_id: 'testrun00000', data_asof: '2026-12-20T21:20:05Z' };
  await page.context().route(/\/api\/v1\/boards\/module_relatedness$/, (r) => r.fulfill(json({ ...run, data: sample.data })));
  await page.context().route(/\/api\/v1\/boards\/module_relatedness\/part\//, (r) => {
    const key = r.request().url().split('/').pop() ?? '';
    const data = key === 'rel-head' ? sample.head : sample.parts[key];
    return r.fulfill(data === undefined ? json({}, 404) : json({ ...run, data }));
  });
  await page.context().route(/\/api\/v1\/proxy\/api\/watchlists$/, (r) => r.fulfill(json({ ok: true, lists: [] })));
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
  await page.goto(`/?view=board&board=module_relatedness&now=${sample.now}`);
  await expect(page.locator('.rc-rel .rc-tr')).toHaveCount(11);
}

/** The cells and tiles whose text does not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-rel :is(.rc-td, .rc-td-figure, .rc-th-cell, .rc-th-label, .rc-rel-peer, .rc-rel-tags span, .rc-tile span, h2)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

for (const theme of ['light', 'dark'] as const) {
  test(`all 25 related companies fit 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    await open(page, theme);
    expect(await cut(page)).toEqual([]);
    await page.screenshot({ path: join(SHOTS, `relatedness-${theme}.png`) });
    await page.getByRole('button', { name: 'Show all 25 related companies (15 more)' }).click();
    await expect(page.locator('.rc-rel .rc-tr')).toHaveCount(26);
    expect(await cut(page)).toEqual([]);
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: join(SHOTS, `relatedness-all-${theme}.png`), fullPage: true });
    expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
  });
}

test('the keyboard picks a company and sorts its list', async ({ page }) => {
  await open(page, 'light');
  await page.getByRole('combobox', { name: 'Focal company: ticker or name' }).fill('brio');
  await page.keyboard.press('Enter');
  await expect(page.locator('.rc-rel .rc-tr')).toHaveCount(3);
  await expect(page.locator('[data-rc="rel-focal"]')).toContainText('BRIO');
  await page.getByRole('button', { name: 'Sort by 5d' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('.rc-rel-peer b').first()).toHaveText('JUNO');
});
