/** The browser tier for the Implied Probability screen: 1187 x 800, light and dark, under the door's own CSP, against a
 * mocked door with the invented names of `src/oipd/oipd.sample.json`. */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import type { Answer } from '../src/oipd/data';

const sample = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'oipd', 'oipd.sample.json'), 'utf8')) as Record<'aldr' | 'thin' | 'noquote' | 'nochain', Answer>;

const odds = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'oipd', 'odds.sample.json'), 'utf8')) as unknown;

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

/** The widest map v1 draws: twelve expiries of another year, with the longest numbers. */
const WIDE: Answer = structuredClone(sample.aldr);
for (const m of WIDE.map!.measures) {
  m.expiries = Array.from({ length: 12 }, (_, i) => ({ day: `${15 + i} Dec '27`, dte: 100 + i * 20 }));
  m.totals = m.expiries.map(() => '-944K');
  m.rows = m.rows.map((_, j) => ({ strike: `1,${112 + j}.5`, cells: m.expiries.map((_e, i) => [i % 2 === 0 ? '+99.5M' : '-1.24B', (i % 5) * (i % 2 === 0 ? 1 : -1), i === j]) }));
}

async function open(page: Page, theme: 'light' | 'dark', query = '', answer: Answer = sample.aldr) {
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.route(/\/api\/v1\/proxy\/api\/oipd\/v2/, (r) => r.fulfill(json(answer)));
  await page.route(/\/api\/v1\/proxy\/api\/oipd\/odds$/, (r) => r.fulfill(json(odds)));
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
  await page.goto(`/?view=board&board=module_oipd&now=2026-12-23T22:00:00Z&ticker=${answer.ticker}${query}`);
  await expect(page.locator(query.includes('tab=odds') ? '[data-rc="oipd-odds"]' : '[data-rc="oipd-sub"]')).toBeVisible();
}

/** The cells and lines whose text does not fit their box. */
const cut = (page: Page) =>
  page.evaluate(() =>
    [...document.querySelectorAll<HTMLElement>('.rc-op :is(td, th, dt, dd, h2, h3, p, .rc-segment, .rc-button, .rc-tile-value, .rc-tile-comparison)')]
      .filter((el) => el.scrollWidth > el.clientWidth + 1 && el.clientWidth > 0)
      .map((el) => el.textContent));
const sideways = (page: Page) => page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) - window.innerWidth);

const VIEWS = [
  ['probability', '', sample.aldr], ['flagged', '&expiry=2027-05-21', sample.aldr], ['map', '&tab=map', WIDE], ['thin', '', sample.thin], ['odds', '&tab=odds', sample.aldr],
] as const;
for (const theme of ['light', 'dark'] as const) {
  test(`every Implied Probability view fits 1187 px, ${theme}: nothing cut, no sideways scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    for (const [name, query, answer] of VIEWS) {
      await open(page, theme, query, answer);
      expect(await cut(page), name).toEqual([]);
      expect(await sideways(page), name).toBeLessThanOrEqual(0);
      await page.screenshot({ path: join(SHOTS, `oipd-${name}-${theme}.png`), fullPage: true });
      expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp), name).toEqual([]);
    }
  });
}

test('the ranges and the measured points are painted (IP3, IP5)', async ({ page }) => {
  /** The ink of one chart in full pixels, the axes and the lines included; a faint fill counts for its strength. */
  const ink = (label: string) =>
    page.locator(`[aria-label="${label}"] canvas`).evaluate((c: HTMLCanvasElement) => {
      const px = c.getContext('2d')!.getImageData(0, 0, c.width, c.height).data;
      let n = 0;
      for (let i = 3; i < px.length; i += 4) n += px[i] / 255;
      return n;
    });
  const read = async (answer: Answer) => {
    await open(page, 'light', '', answer);
    await expect(page.locator('.rc-op canvas')).toHaveCount(4);
    return { fan: await ink('Market-implied price fan'), smile: await ink('Implied volatility by log strike over forward') };
  };
  const whole = await read(sample.aldr);
  // The same charts, the inner range closed on the median, then half of the outer one, and every quote but the two outer ones gone.
  const bare = structuredClone(sample.aldr);
  const q = bare.fan!.quantiles;
  for (const key of ['0.25', '0.75'] as const) q[key] = q['0.50'];
  const s = bare.expiries[0].smile;
  const ends = [s.k_mkt.indexOf(Math.min(...s.k_mkt)), s.k_mkt.indexOf(Math.max(...s.k_mkt))];
  s.iv_mkt = ends.map((i) => s.iv_mkt[i]);
  s.k_mkt = ends.map((i) => s.k_mkt[i]);
  const less = await read(bare);
  expect(whole.smile).toBeGreaterThan(less.smile + 50);
  expect(whole.fan).toBeGreaterThan(less.fan + 500);
  q['0.05'] = q['0.50'];
  expect(less.fan).toBeGreaterThan((await read(bare)).fan + 500);
});
