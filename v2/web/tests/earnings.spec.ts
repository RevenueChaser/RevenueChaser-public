/** The browser tier for the Earnings Radar screen: 1187 x 800, light and dark, under the door's own CSP, against a mocked
 * door with the invented page of `src/earnings/earnings.sample.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'earnings', 'earnings.sample.json'), 'utf8')) as { page: unknown };
const around = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'earnings', 'around.sample.json'), 'utf8')) as { whole: object };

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
const VIEWS = ['tab=scan', 'tab=earnings', 'tab=gex', 'tab=full&page=decision', 'tab=full&page=earnings', 'tab=full&page=gex'];

async function open(page: Page, view: string) {
  await page.goto(`/?view=board&board=module_earnings_radar&now=2026-12-24T12:30:00Z&${view}`);
  await expect(page.locator('[data-rc="earnings"] [data-rc="table"]')).toBeVisible();
}

/** The drawn cells whose content does not fit their box; a company's name alone may end in dots. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-er .rc-td-figure, .rc-er-cell, .rc-er-beats > i, .rc-er-levels small, .rc-er-rail p, .rc-er-rail dd, .rc-er-rail td')]
      .filter((e) => e.clientWidth > 0 && e.scrollWidth > e.clientWidth + 1)
      .map((e) => `${e.className}: ${e.textContent}`),
  );
/** The words of the rail's level names and tables that break over two lines. */
const broken = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-er-levels small, .rc-er-table th, .rc-er-table td')].flatMap((e) => {
      const texts = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
      const words: string[] = [];
      while (texts.nextNode()) {
        const node = texts.currentNode as Text;
        for (const m of node.data.matchAll(/[\w$.,%+]+/g)) {
          const r = document.createRange();
          r.setStart(node, m.index);
          r.setEnd(node, m.index + m[0].length);
          if (new Set([...r.getClientRects()].map((b) => Math.round(b.top))).size > 1) words.push(m[0]);
        }
      }
      return words;
    }),
  );
/** The controls of the filter bar that lie over one another. */
const over = (page: Page) =>
  page.evaluate(() => {
    const boxes = [...document.querySelectorAll<HTMLElement>('[data-rc="filter-bar"] :is(button, input)')].map((e) => ({ name: e.textContent || e.getAttribute('aria-label'), r: e.getBoundingClientRect() }));
    return boxes.flatMap((a, i) =>
      boxes.slice(i + 1).filter((b) => a.r.left < b.r.right - 1 && b.r.left < a.r.right - 1 && a.r.top < b.r.bottom - 1 && b.r.top < a.r.bottom - 1).map((b) => `${a.name} x ${b.name}`),
    );
  });
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement as Element).scrollWidth - window.innerWidth);

for (const theme of ['light', 'dark'] as const) {
  test(`${theme}: each view fits 1187 px, and an open name beside it`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    await page.route(/\/api\/v1\/proxy\/api\/earnings\/v2/, (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(sample.page) }));
    await page.route(/\/api\/v1\/proxy\/api\/earnings\/v2\/around/, (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, ...around.whole }) }));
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
    for (const [i, view] of VIEWS.entries()) {
      await open(page, view);
      expect(await cut(page), view).toEqual([]);
      expect(await sideways(page), view).toBeLessThanOrEqual(0);
      expect(await over(page), view).toEqual([]);
      await page.screenshot({ path: join(SHOTS, `earnings-${i}-${theme}.png`), fullPage: true });
    }
    await page.keyboard.press('Enter');
    await expect(page.locator('[data-rc="earnings-rail"] canvas').first()).toBeVisible();
    await expect(page.locator('[data-rc="earnings-around"] svg')).toBeVisible();
    await page.evaluate(() => document.querySelectorAll<HTMLDetailsElement>('.rc-er details, .rc-er-rail details').forEach((d) => (d.open = true)));
    expect(await cut(page), 'open name').toEqual([]);
    expect(await broken(page), 'open name').toEqual([]);
    expect(await sideways(page), 'open name').toBeLessThanOrEqual(0);
    expect(await over(page), 'open name').toEqual([]);
    await page.screenshot({ path: join(SHOTS, `earnings-open-${theme}.png`), fullPage: true });
    expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
  });
}
