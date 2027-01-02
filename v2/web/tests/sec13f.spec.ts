/** The browser tier for the SEC 13F screen: 1187 x 800, light and dark, under the door's own CSP, against a mocked door
 * with the invented run of `src/sec13f/sec13f.sample.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import { CSP } from './csp';

type Sample = { now: string; data: { head: { stamp: string } }; parts: Record<string, object>; extras: object };
// Read, not imported: the package is ESM and Node 22 refuses a JSON import without its attribute (screener.spec.ts does the same).
const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'sec13f', 'sec13f.sample.json'), 'utf8')) as Sample;
const tabs = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'sec13f', 'tabs.sample.json'), 'utf8')) as Record<string, object>;

const SHOTS = process.env.RC_SHOTS_DIR ?? join(import.meta.dirname, '..', 'shots');

async function open(page: Page, theme: 'light' | 'dark', query = '', rows = query === '' ? 12 : 14) {
  const json = (body: unknown, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(body) });
  const run = { schema_version: 1, board: 'module_sec_13f', run_id: 'testrun00000', data_asof: '2026-12-23T08:20:05Z' };
  await page.context().route(/\/api\/v1\/boards\/module_sec_13f$/, (r) => r.fulfill(json({ ...run, data: sample.data })));
  await page.context().route(/\/api\/v1\/boards\/module_sec_13f\/part\//, (r) => {
    const key = r.request().url().split('/').pop() ?? '';
    const data = key === 'type-value_investor' ? tabs.type : sample.parts[key];
    return r.fulfill(data === undefined ? json({}, 404) : json({ ...run, data }));
  });
  await page.context().route(/\/api\/v1\/proxy\/api\/sec_13f\/v2\/state$/, (r) => r.fulfill(json({ ok: true, stamp: sample.data.head.stamp, drawing: false })));
  await page.context().route(/\/api\/v1\/proxy\/api\/sec_13f\/CASK\/extras$/, (r) => r.fulfill(json(sample.extras)));
  for (const [path, body] of [
    [/\/sec_13f\/v2\/filers\//, tabs.filer], [/\/sec_13f\/etfs\//, tabs.etf], [/\/sec_13f\/congress$/, tabs.congress], [/\/sec_13f\/insiders/, tabs.insiders],
    [/\/sec_13f\/reported_by/, tabs.reported_by], [/\/sec_13f\/reveals$/, tabs.reveals],
  ] as Array<[RegExp, object]>) await page.context().route(path, (r) => r.fulfill(json(body)));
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
  await page.goto(`/?view=board&board=module_sec_13f&now=${sample.now}${query}`);
  await expect(page.locator('.rc-13f-open')).toHaveCount(rows);
}

/** The cells and lines whose text does not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-13f :is(.rc-td, .rc-td-figure, .rc-th-cell, .rc-th-label), .rc-13f-card :is(h2, p, dt, dd, span, small), .rc-13f-tiles dd, .rc-13f-rail :is(dt, dd, h3, p, span, small)')]
      // A line for the screen reader alone stands in a box of one pixel.
      .filter((el) => !el.matches('.rc-visually-hidden') && el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
/** What lies on top of the open window, seen on a grid of points over the whole page. */
const onWindow = (page: Page) =>
  page.evaluate(() => {
    const found = new Set<string>();
    for (let x = 4; x < window.innerWidth; x += 20) {
      for (let y = 4; y < window.innerHeight; y += 20) {
        const el = document.elementFromPoint(x, y);
        if (el && !el.closest('.rc-scrim')) found.add(el.className);
      }
    }
    return [...found];
  });
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

for (const theme of ['light', 'dark'] as const) {
  test(`the table, an opened row and its chart window fit 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    await open(page, theme);
    expect(await cut(page)).toEqual([]);
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: join(SHOTS, `sec13f-${theme}.png`) });
    await page.getByRole('button', { name: 'CASK', exact: true }).click();
    await expect(page.locator('section[aria-label="Convertible notes held"]')).toBeVisible();
    expect(await cut(page)).toEqual([]);
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    // The detail scrolls by itself: a row far down the list still opens in view.
    expect(await page.evaluate(() => (document.querySelector('.rc-13f-rail')?.closest('[data-rc="detail-rail"]') as HTMLElement).offsetHeight <= window.innerHeight)).toBe(true);
    await page.screenshot({ path: join(SHOTS, `sec13f-row-${theme}.png`) });
    await page.getByRole('button', { name: 'Expand the charts' }).click();
    await expect(page.locator('[data-rc="13f-charts"] canvas')).toHaveCount(4);
    // Nothing of the page lies on the open window: not the table's sticky header, not the top bar (#3413).
    expect(await onWindow(page)).toEqual([]);
    await page.screenshot({ path: join(SHOTS, `sec13f-charts-${theme}.png`) });
    expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
  });
}

test('the keyboard sorts by a change, opens a row and closes it; the rows with no shares fit too', async ({ page }) => {
  await open(page, 'light', '&empty=1');
  expect(await cut(page)).toEqual([]);
  await page.getByRole('button', { name: 'Sort by 2026 Q3 Δ%' }).focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('.rc-13f-open').first()).toHaveText('CASK');
  await page.locator('.rc-13f-open').first().focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('[data-rc="13f-detail"]')).toContainText('Cask Therapeutics');
  await page.keyboard.press('Enter');
  await expect(page.locator('[data-rc="13f-detail"]')).toHaveCount(0);
});

const TABS = [
  ['investors', 'Holdings, 2026 Q3', '&tab=investors', 1],
  ['group', 'Net ($)', '&tab=investors&mode=group', 11],
  ['etfs', 'Holdings, 2026q3', '&tab=etfs', 0],
  ['congress', 'Trades by members of Congress', '&tab=congress', 0],
  ['insiders', 'Trades by insiders', '&tab=insiders&insiderTrades=all', 0],
] as const;
for (const theme of ['light', 'dark'] as const) {
  test(`the Investors, ETFs, Congress and Insiders tabs fit 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    for (const [name, card, query, charts] of TABS) {
      await open(page, theme, query, 0);
      await expect(page.getByRole('region', { name: card, exact: true })).toBeVisible();
      await expect(page.locator('.rc-13f canvas')).toHaveCount(charts);
      expect(await cut(page), name).toEqual([]);
      expect(await sideways(page), name).toBeLessThanOrEqual(0);
      await page.screenshot({ path: join(SHOTS, `sec13f-${name}-${theme}.png`), fullPage: true });
      expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp), name).toEqual([]);
    }
  });
}
