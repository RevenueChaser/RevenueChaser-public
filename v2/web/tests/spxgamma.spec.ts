/** The browser tier for the SPX Gamma screen: 1187 x 800, light and dark, under the door's own CSP, against a
 * mocked door with the invented days of `src/spxgamma/spxgamma.sample.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import type { Page as Answer } from '../src/spxgamma/data';

const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'spxgamma', 'spxgamma.sample.json'), 'utf8')) as Record<'uw' | 'later' | 'chain', Answer> & { days: unknown };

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
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route(/\/api\/v1\/proxy\/api\/spxgamma\/v2\?/, (r) => r.fulfill(json(answer)));
  await page.route(/\/api\/v1\/proxy\/api\/spxgamma\/v2\/days$/, (r) => r.fulfill(json(sample.days)));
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
  await page.goto(`/?view=board&board=module_spx_gamma&now=2026-08-15T13:00:00Z&day=${answer.day}`);
  await expect(page.locator('[data-rc="spxgamma-g1"]')).toBeVisible();
  await page.evaluate(() => document.querySelectorAll<HTMLDetailsElement>('.rc-spx details').forEach((d) => (d.open = true)));
  await expect(page.locator('[data-rc="spxgamma-g6b"] canvas').first()).toBeVisible();
}

/** The cells and lines whose text does not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-spx :is(td, th, dt, dd, li, h2, h3, p, [role="cell"], .rc-chip, .rc-badge, .rc-tile-value, .rc-tile-comparison)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

const VIEWS = Object.entries({ uw: sample.uw, later: sample.later, chain: sample.chain });
for (const theme of ['light', 'dark'] as const) {
  test(`every SPX Gamma day fits 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    for (const [name, answer] of VIEWS) {
      await open(page, theme, answer);
      expect(await cut(page), name).toEqual([]);
      expect(await sideways(page), name).toBeLessThanOrEqual(0);
      await page.screenshot({ path: join(SHOTS, `spxgamma-${name}-${theme}.png`), fullPage: true });
      expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp), name).toEqual([]);
    }
  });
}
