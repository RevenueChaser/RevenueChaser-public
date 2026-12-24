/** The browser tier for the VIX screen: 1187 x 800, light and dark, under the door's own CSP, against a mocked
 * door. The fixture is invented plausible data in the payload's shape (three positioning expiries, one of them new
 * with null changes, 8-12 strikes each).
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

// Read, not imported: the package is ESM and Node 22 refuses a JSON import without its attribute (screener.spec.ts does the same).
const sample = JSON.parse(readFileSync(join(import.meta.dirname, 'fixtures', 'vix-sample.json'), 'utf8'));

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

function emptyEnvelope() {
  return {
    ...sample,
    data_asof: null,
    data: {
      ...sample.data,
      session: null,
      prior_session: null,
      oi_date: null,
      prior_oi_date: null,
      spot: null,
      positioning: { expiries: [] },
      term: { expiries: [] },
      history: { sessions: [], front_call_oi: [], vix_close: [] },
    },
  };
}

async function open(page: Page, theme: 'light' | 'dark', options: { tab?: 'term'; empty?: boolean; envelope?: unknown } = {}) {
  const envelope = options.envelope ?? (options.empty === true ? emptyEnvelope() : sample);
  await page.context().route(/\/api\/v1\/boards\/module_vix$/, (r) =>
    r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope) }),
  );
  await page.context().route(/\/api\/v1\/proxy\/api\/watchlists$/, (r) =>
    r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, lists: [] }) }),
  );
  // The page under the door's CSP: the HTML answer carries the header the door sends.
  await page.route(/\/\?view=board/, async (r) => {
    const res = await r.fetch();
    await r.fulfill({ response: res, headers: { ...res.headers(), 'content-security-policy': CSP } });
  });
  await page.addInitScript((t) => {
    window.localStorage.setItem('rc-theme', t === 'light' ? 'light' : 'dark');
    (window as unknown as { __csp: string[] }).__csp = [];
    document.addEventListener('securitypolicyviolation', (e) =>
      (window as unknown as { __csp: string[] }).__csp.push(`${e.violatedDirective} ${e.blockedURI}`),
    );
  }, theme);
  await page.setViewportSize({ width: 1187, height: 800 });
  await page.goto(`/?view=board&board=module_vix${options.tab === 'term' ? '&tab=term' : ''}`);
  await expect(page.locator('[data-rc="vix"]')).toBeVisible();
}

async function noHorizontalScroll(page: Page): Promise<void> {
  expect(
    await page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) <= window.innerWidth),
  ).toBe(true);
}

for (const theme of ['light', 'dark'] as const) {
  test(`VIX positioning and term structure, ${theme}: charts drawn, marker visible, no scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    await open(page, theme);

    await expect(page.locator('[data-rc="vix-headline"]')).toHaveText(
      'VIX 17.39 · session 2026-12-18 · open interest at the close of 2026-12-17',
    );
    await expect(page.locator('[data-rc="vix-expiry"] .rc-segment')).toHaveCount(3);
    await expect(page.locator('[data-rc="status-bar"]')).toContainText('9 rows'); // 3 expiries here, 6 of the term structure (VD10)
    await expect(page.locator('[data-rc="vix-expiry"] .rc-segment').first()).toHaveText('Dec 23 · 5d');

    // The mirrored open-interest chart draws a real canvas with a non-zero box.
    const canvas = page.locator('[data-rc="vix-positioning"] [data-rc="chart-block"] canvas').first();
    const box = await canvas.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.width).toBeGreaterThan(200);
    expect(box!.height).toBeGreaterThan(100);
    // The spot reference marker and its label are visible.
    await expect(page.locator('[data-rc="chart-marker"]').first()).toBeVisible();
    await expect(page.locator('[data-rc="chart-marker"]').first()).toContainText('VIX 17.39');
    await expect(page.locator('[data-rc="vix-greeks-note"]')).toBeVisible();
    await expect(page.locator('[data-rc="vix-greeks-note"]')).toContainText('Greeks are indicative');
    await expect(page.locator('[data-rc="vix-oi-sentence"]')).toContainText('Calls 84,000 · Puts 100,100 contracts.');
    await noHorizontalScroll(page);
    await page.screenshot({ path: join(SHOTS, `vix-positioning-${theme}.png`), fullPage: true });

    // Both tabs switch and the tab is kept in the address.
    await page.getByRole('button', { name: 'Term structure' }).click();
    await expect(page.locator('[data-rc="vix-term"]')).toBeVisible();
    await expect(page.locator('[data-rc="vix-positioning"]')).toHaveCount(0);
    expect(page.url()).toContain('tab=term');
    await expect(page.locator('[data-rc="vix-term"] [data-rc="chart-block"] canvas')).toHaveCount(4);
    // Every chart panel ends in a sentence of its own numbers (contract §10, #2567).
    await expect(page.locator('[data-rc="vix-term-atm-sentence"]')).toHaveText(
      'Front expiry Dec 23: ATM IV 81.2% · farthest expiry Mar 17: 75.2%.',
    );
    await expect(page.locator('[data-rc="vix-term-oi-sentence"]')).toHaveText(
      'All expiries: Calls 242,700 · Puts 268,100 contracts.',
    );
    await expect(page.locator('[data-rc="vix-term-front-sentence"]')).toHaveText(
      'Session 2026-12-18: front-month Calls 114,011 contracts.',
    );
    await expect(page.locator('[data-rc="vix-term-close-sentence"]')).toHaveText(
      'Last close: VIX 15.53 on 2026-12-18.',
    );
    const termCanvas = page.locator('[data-rc="vix-term"] [data-rc="chart-block"] canvas').first();
    const termBox = await termCanvas.boundingBox();
    expect(termBox!.width).toBeGreaterThan(200);
    expect(termBox!.height).toBeGreaterThan(100);
    await expect(page.locator('[data-rc="vix-greeks-note"]')).toBeVisible();
    await noHorizontalScroll(page);
    await page.screenshot({ path: join(SHOTS, `vix-term-${theme}.png`), fullPage: true });

    await page.getByRole('button', { name: 'Positioning' }).click();
    await expect(page.locator('[data-rc="vix-positioning"]')).toBeVisible();
    expect(page.url()).toContain('tab=positioning');

    expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
  });
}

test('the toolbar buttons of VIX stand on one line (VD1)', async ({ page }) => {
  await open(page, 'light');
  const middles = await page.locator('.rc-toolbar button:not(.rc-views-list button), .rc-toolbar summary').evaluateAll((all) =>
    all.map((el) => el.getBoundingClientRect()).filter((r) => r.height > 0).map((r) => r.top + r.height / 2));
  expect(middles.length).toBeGreaterThan(1);
  expect(Math.max(...middles) - Math.min(...middles)).toBeLessThanOrEqual(0.5);
});

test('the new expiry says there is no prior session to compare against', async ({ page }) => {
  await open(page, 'light');
  await page.getByRole('button', { name: 'Jan 6 · 19d' }).click();
  await expect(page.locator('[data-rc="vix-positioning"] [data-rc="notice"]')).toContainText(
    'New expiry: no prior session to compare.',
  );
  await expect(page.locator('[data-rc="vix-positioning"] [data-rc="chart-block"] canvas')).toHaveCount(1);
});

test('an expiry with no open interest on either session is not called new', async ({ page }) => {
  const [first, ...rest] = sample.data.positioning.expiries;
  const none = {
    ...first,
    call_oi_total: 0,
    put_oi_total: 0,
    strikes: [],
    call_oi: [],
    put_oi: [],
    call_oi_change: [],
    put_oi_change: [],
  };
  const envelope = { ...sample, data: { ...sample.data, positioning: { expiries: [none, ...rest] } } };
  await open(page, 'light', { envelope });
  const board = page.locator('[data-rc="vix-positioning"]');
  await expect(board).toContainText('No open interest on either session: nothing to compare.');
  await expect(board).not.toContainText('New expiry');
  await expect(board.locator('canvas')).toHaveCount(0);
});

test('an empty payload shows the no-session notice instead of empty axes', async ({ page }) => {
  await open(page, 'light', { empty: true });
  await expect(page.locator('[data-rc="notice"]')).toContainText('No VIX chain session is served yet.');
  await expect(page.locator('[data-rc="vix"] canvas')).toHaveCount(0);
  expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
});
