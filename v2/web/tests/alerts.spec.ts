/** The browser tier for the Alerts screen: 1187 x 800, light and dark, under the door's own CSP, against a mocked door. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'alerts', 'alerts.sample.json'), 'utf8')) as Record<'kept' | 'watch', object>;

/** `v2/door/app.py` `_csp()` with no Grafana origin. */
const CSP = [
  "default-src 'self'", "script-src 'self'", "style-src 'self'", "img-src 'self' data:", "font-src 'self'", "connect-src 'self'",
  "frame-src 'none'", "frame-ancestors 'none'", "base-uri 'none'", "form-action 'none'",
].join('; ');
const SHOTS = process.env.RC_SHOTS_DIR ?? join(import.meta.dirname, '..', 'shots');

async function open(page: Page, theme: 'light' | 'dark') {
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route(/\/api\/v1\/proxy\/api\/settings\/alerts/, (r) => r.fulfill(json(sample.kept)));
  await page.route(/\/api\/v1\/alerts/, (r) => r.fulfill(json(sample.watch)));
  await page.route(/\/\?view=alerts/, async (r) => {
    const res = await r.fetch();
    await r.fulfill({ response: res, headers: { ...res.headers(), 'content-security-policy': CSP } });
  });
  await page.addInitScript((t) => {
    window.localStorage.setItem('rc-theme', t);
    (window as unknown as { __csp: string[] }).__csp = [];
    document.addEventListener('securitypolicyviolation', (e) => (window as unknown as { __csp: string[] }).__csp.push(`${e.violatedDirective} ${e.blockedURI}`));
  }, theme);
  await page.setViewportSize({ width: 1187, height: 800 });
  await page.goto('/?view=alerts&now=2030-01-02T15:40:00Z');
  await expect(page.getByText('1.2%')).toBeVisible();
}

for (const theme of ['light', 'dark'] as const) {
  test(`the Alerts screen fits 1187 px, ${theme}: nothing cut, one row for each form, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    await open(page, theme);
    const cut = await page.evaluate(() =>
      [...document.querySelectorAll<HTMLElement>('.rc-al :is(th, td, p, button, input)')]
        .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
        .map((el) => el.textContent));
    expect(cut).toEqual([]);
    expect(await page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth)).toBeLessThanOrEqual(0);
    for (const form of await page.locator('.rc-al-form').all()) {
      const tops = await form.locator('> *').evaluateAll((all) => all.map((el) => el.getBoundingClientRect()).map((b) => Math.round(b.top + b.height / 2)));
      expect(Math.max(...tops) - Math.min(...tops)).toBeLessThanOrEqual(2);
    }
    await page.screenshot({ path: join(SHOTS, `alerts-${theme}.png`) });
    expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
  });
}
