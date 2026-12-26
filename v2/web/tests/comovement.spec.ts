/** The browser tier for the Co-movement screen: 1187 x 800, light and dark, under the door's own CSP, against a mocked
 * door. The runs are the invented ones of `src/comovement/comovement.sample.json`; the wide one below repeats them to the
 * real board's 60 groups, with labels as long as v1 writes them.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

type Data = { head: { cuts: string[] }; groups: Record<string, Record<string, unknown>>; members: Array<[string, number, boolean | null]>; names: unknown[][] } & Record<string, unknown>;
// Read, not imported: the package is ESM and Node 22 refuses a JSON import without its attribute (screener.spec.ts does the same).
const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'comovement', 'comovement.sample.json'), 'utf8')) as { now: string; runs: Record<string, Data> };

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

function wide(): Data {
  const run = structuredClone(sample.runs.residual);
  const cut = run.head.cuts[0];
  const first = Object.values(run.groups)[0];
  const words = ['Specialty Industrial Machinery 47%, ×10.0', 'Oil & Gas Exploration & Production 100%, ×38.4', 'Cluster 12'];
  for (let g = 0; g < 57; g++) {
    const id = `${cut}.x${g}`;
    run.groups[id] = { ...first, cut, cluster_id: id, cluster_label: words[g % 3], mean_corr: 0.5 - g / 200, last_residual_pct: 12.3 - g, catchall: g === 4, catchall_pct: g === 4 ? 43 : null };
    for (let i = 0; i < 30; i++) run.members.push([id, (g + i) % run.names.length, true]);
  }
  return run;
}

async function open(page: Page, theme: 'light' | 'dark', data: Data = sample.runs.residual) {
  const json = (body: unknown, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(body) });
  const envelope = { schema_version: 1, board: 'module_comovement', run_id: 'testrun00000', data_asof: '2026-12-22T23:10:00Z', built_at: '2026-12-22T23:11:00Z', private: false, renderer: 'generic', layout: null, data };
  await page.context().route(/\/api\/v1\/boards\/module_comovement$/, (r) => r.fulfill(json(envelope)));
  await page.context().route(/\/api\/v1\/boards\/module_comovement\/part\//, (r) => r.fulfill(json({}, 404)));
  await page.context().route(/\/api\/v1\/proxy\/api\/watchlists$/, (r) => r.fulfill(json({ ok: true, lists: [] })));
  await page.context().route(/\/api\/v1\/proxy\/run\//, (r) => r.fulfill(json({ ok: false, error: 'a Co-movement run is already queued or running' }, 409)));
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
  await page.goto(`/?view=board&board=module_comovement&now=${sample.now}`);
  await expect(page.locator('.rc-co-table .rc-table')).toBeVisible();
}

/** The cells and chips whose text does not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-co .rc-td, .rc-co .rc-td-figure, .rc-co .rc-td-detail, .rc-co-open, .rc-co-chip, .rc-co-seg, .rc-co .rc-segment')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

for (const theme of ['light', 'dark'] as const) {
  test(`the groups and the open rail fit 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    await open(page, theme, wide());
    await expect(page.locator('.rc-co-table .rc-tr')).toHaveCount(61);
    expect(await cut(page)).toEqual([]);
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: join(SHOTS, `comovement-${theme}.png`) });

    await page.locator('.rc-co-table .rc-tr').nth(2).click();
    await expect(page.locator('[data-rc="co-rail"]')).toBeVisible();
    await expect(page.locator('.rc-th-cell')).toHaveCount(4); // three columns step aside for the rail, which says them
    expect(await cut(page)).toEqual([]);
    expect(await sideways(page)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: join(SHOTS, `comovement-rail-${theme}.png`) });
    expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
  });
}

test('the noise tick stands on its value and the bar ends on the tightness (CO6)', async ({ page }) => {
  await open(page, 'light');
  const at = await page.locator('.rc-co-table .rc-co-tight').first().evaluate((bar) => {
    const box = bar.getBoundingClientRect();
    return [bar.querySelector('i')!.getBoundingClientRect().width / box.width, (bar.querySelector('s')!.getBoundingClientRect().left - box.left) / box.width];
  });
  expect(at[0]).toBeCloseTo(0.55, 1);
  expect(at[1]).toBeCloseTo(0.21, 1);
});

test('the keyboard opens a group, a control and its reason', async ({ page }) => {
  await open(page, 'light');
  await page.locator('.rc-co-open').first().focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('[data-rc="co-rail"]')).toContainText('4 names');
  await page.locator('.rc-co-chip').first().focus();
  await expect(page.locator('[data-rc="co-name"]')).toContainText('NWND — Northwind Semiconductor');
  await page.getByRole('button', { name: 'ETFs', exact: true }).focus();
  await page.keyboard.press('Space');
  await expect(page.locator('[data-rc="notice"]').first()).toHaveText('Compute refused: a Co-movement run is already queued or running');
});
