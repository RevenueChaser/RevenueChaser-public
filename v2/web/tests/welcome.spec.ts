/** The browser tier for Welcome: 1187 px, light and dark, under the door's own CSP, against a mocked door with the invented
 * day of `src/today/today.sample.json` over the stored parts of `src/hub/*.fixture.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import type { Answer } from '../src/today/data';

const read = (path: string) => JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', path), 'utf8'));
const sample = read('today/today.sample.json') as { day: Answer; none: Answer };
const macro = read('hub/macro.fixture.json') as Record<string, unknown>;
const boards = read('hub/widgets.fixture.json') as Record<string, unknown>;
const LISTS: Record<string, string> = {
  'module_asymmetric_growth/part/ag-top': 'module_asymmetric_growth', 'module_swing_potential/part/swing-top': 'module_swing_potential',
  'module_fundamentals/part/fund-top': 'module_fundamentals', 'module_relatedness/part/rel-themes': 'module_relatedness',
  'module_comovement/part/comove-top': 'module_comovement', 'module_sec_13f/part/13f-value': 'module_sec_13f',
};
/** Twenty years of invented closes, from 0.30 to 240. */
const closes = { ticker: 'AAPL', t: Array.from({ length: 1000 }, (_, i) => 1_163_000_000 + i * 631_000), c: Array.from({ length: 1000 }, (_, i) => 0.3 * 800 ** (i / 999)) };
function partOf(path: string): unknown {
  if (path.endsWith('/part/close-aapl')) return closes;
  return LISTS[path] === undefined ? macro[path.split('/').pop() as string] : boards[LISTS[path]];
}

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

async function open(page: Page, theme: 'light' | 'dark', answer: Answer) {
  const json = (body: unknown, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(body) });
  await page.clock.install({ time: new Date(answer.now * 1000) });
  await page.route(/\/api\/v1\/proxy\/api\/welcome\/v2$/, (r) => r.fulfill(json(answer)));
  await page.route(/\/api\/v1\/boards\//, (r) => {
    const path = decodeURIComponent(new URL(r.request().url()).pathname).split('/api/v1/boards/')[1];
    const data = partOf(path);
    return r.fulfill(data === undefined ? json({ detail: 'no such part' }, 404) : json({ part: path.split('/').pop(), data_asof: '2026-11-09', data }));
  });
  await page.route(/\/\?view=dashboard/, async (r) => {
    const res = await r.fetch();
    await r.fulfill({ response: res, headers: { ...res.headers(), 'content-security-policy': CSP } });
  });
  await page.addInitScript((t) => {
    window.localStorage.setItem('rc-theme', t);
    (window as unknown as { __csp: string[] }).__csp = [];
    document.addEventListener('securitypolicyviolation', (e) => (window as unknown as { __csp: string[] }).__csp.push(`${e.violatedDirective} ${e.blockedURI}`));
  }, theme);
  await page.setViewportSize({ width: 1187, height: 800 });
  await page.goto('/?view=dashboard');
  await expect(page.locator('.rc-day-header')).toBeVisible();
  await expect(page.locator('[data-widget="comove-top"] [data-rc="table"]')).toBeVisible();
}

/** The words of the day's panels that do not fit their box, and the panels whose body scrolls. */
const cut = (page: Page) =>
  page.evaluate(() => [
    ...[...document.querySelectorAll<HTMLElement>('.rc-day-header *, .rc-day-body :is(p, h3, li, span, b, button)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0 && getComputedStyle(el).display !== 'inline')
      .map((el) => el.textContent),
    ...[...document.querySelectorAll<HTMLElement>('[data-widget^="today-"] .rc-panel-body')]
      .filter((el) => el.scrollHeight > el.clientHeight + 1)
      .map((el) => `${el.closest<HTMLElement>('[data-widget]')?.dataset.widget} scrolls`),
  ]);
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

for (const theme of ['light', 'dark'] as const) {
  test(`Welcome fits 1187 px, ${theme}: nothing of the day cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    for (const name of ['day', 'none'] as const) {
      await open(page, theme, sample[name]);
      expect(await cut(page), name).toEqual([]);
      expect(await sideways(page), name).toBeLessThanOrEqual(0);
      expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp), name).toEqual([]);
      await page.setViewportSize({ width: 1187, height: 6800 });
      await page.screenshot({ path: join(SHOTS, `welcome-${name}-${theme}.png`) });
    }
  });
}

test('a name is cut only where its table has no width left (VD2), and the calendar prints each event once (VD4)', async ({ page }) => {
  await open(page, 'light', sample.day);
  const loose = await page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('[data-widget] [data-rc="table"]')].flatMap((table) => {
      const grid = table.querySelector<HTMLElement>('.rc-table-grid') as HTMLElement;
      const free = table.clientWidth - [...grid.querySelectorAll<HTMLElement>('.rc-tr')][0].getBoundingClientRect().width;
      return [...table.querySelectorAll<HTMLElement>('.rc-td-figure')]
        .filter((el) => free > 2 && (el.scrollWidth > el.clientWidth + 1 || (el.textContent ?? '').trim().endsWith('…')))
        .map((el) => `${el.closest<HTMLElement>('[data-widget]')?.dataset.widget}: ${el.textContent}`);
    }));
  expect(loose).toEqual([]);
  const heads = await page.locator('[data-widget] .rc-th-label').evaluateAll((all) => all.filter((el) => el.scrollWidth > el.clientWidth + 1).map((el) => el.textContent));
  expect(heads).toEqual([]);
  const event = page.locator('[data-widget="macro-calendar"] .rc-td').filter({ hasText: 'Governor Christopher J. Waller' }).first();
  await expect(event).toHaveText('Discussion - Governor Christopher J. WallerPayments');
});

test('the toolbar buttons of Welcome stand on one line (VD1)', async ({ page }) => {
  await open(page, 'light', sample.day);
  const middles = await page.locator('.rc-toolbar button:not(.rc-views-list button), .rc-toolbar summary').evaluateAll((all) =>
    all.map((el) => el.getBoundingClientRect()).filter((r) => r.height > 0).map((r) => r.top + r.height / 2));
  expect(middles.length).toBeGreaterThan(3);
  expect(Math.max(...middles) - Math.min(...middles)).toBeLessThanOrEqual(0.5);
});
