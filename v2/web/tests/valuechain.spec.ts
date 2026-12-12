/** The browser tier for the Value Chain screen (#1796; plan v7 V6, V7, V11): 1187 x 800, light and dark, under the
 * door's own CSP, against a mocked door. Every company and link here is invented (plan step 9: no live data in
 * the repo); the shapes are the ones the plan names: a hub that the cap cuts to 35 + 5, a small company, and one
 * with a second hop whose graph is too wide to sit beside the evidence.
 */
import { expect, test, type Page } from '@playwright/test';

import { graphPartKey } from '../src/valuechain/pack';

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

type L = Record<string, unknown>;
const link = (p: L): L => ({ dst_ticker: p.dst, relation: 'customer', snippet: 'The filing says so.', share_pct: null, hop: 1, incoming: false, ...p });

function graphs(): Record<string, { links: L[]; positions: Record<string, { x: number; y: number }> }> {
  const hub: L[] = [];
  for (let i = 0; i < 200; i++)
    hub.push(link({ src: `SUP${i}`, dst: 'HUBX', relation: 'customer', focal_relation: 'supplier', incoming: true, share_pct: i < 12 ? 20 - i : null }));
  for (let i = 0; i < 5; i++) hub.push(link({ src: 'HUBX', dst: `CUS${i}` }));
  const wide: L[] = [
    link({ src: 'WIDEX', dst: 'Northwind Semiconductor Manufacturing', dst_ticker: 'NWSX' }),
    link({ src: 'WIDEX', dst: 'Contoso Precision Components', dst_ticker: 'CPCX', relation: 'supplier' }),
    link({ src: 'Northwind Semiconductor Manufacturing', dst: 'Fabrikam Industrial Holdings', hop: 2 }),
    link({ src: 'Contoso Precision Components', dst: 'Tailspin Advanced Materials', hop: 2, relation: 'supplier' }),
  ];
  return {
    HUBX: { links: hub, positions: {} },
    SMALLX: { links: [link({ src: 'SMALLX', dst: 'CUS0' }), link({ src: 'SUP1', dst: 'SMALLX', relation: 'customer', focal_relation: 'supplier', incoming: true })], positions: {} },
    WIDEX: { links: wide, positions: {} },
  };
}

function envelope(focal: string) {
  return {
    schema_version: 1,
    board: 'module_value_chain',
    run_id: 'testrun00000',
    data_asof: '2026-12-09T03:22:13Z',
    built_at: '2026-12-09T03:30:00Z',
    private: false,
    renderer: 'generic',
    layout: null,
    data: {
      as_of: '2026-12-09',
      companies: ['HUBX', 'SMALLX', 'WIDEX'].map((t) => ({
        ticker: t,
        name: `${t} Corp`,
        sector: 'Technology',
        industry: 'Semis',
        market_cap: 5e10,
        earnings_date: null,
        form: '10-K',
        filed: '2026-02-06',
        quality: 'ok',
        unnamed_customers: t === 'HUBX' ? 2 : 0,
        index_set: 0,
        gics_codes: [],
        theme_ids: [],
      })),
      index_sets: [['S&P 500']],
      theme_run: null,
      default_focal: focal,
      graph_part_prefix: 'graph-',
      graph_shards: 256,
    },
  };
}

async function open(page: Page, focal: string, theme: 'light' | 'dark') {
  const g = graphs();
  const parts = new Map<string, Record<string, unknown>>();
  for (const [t, graph] of Object.entries(g)) {
    const key = graphPartKey(t, 'graph-', 256);
    const part = parts.get(key) ?? { tickers: {} };
    (part.tickers as Record<string, unknown>)[t] = graph;
    parts.set(key, part);
  }
  await page.context().route(/\/api\/v1\/boards\/module_value_chain$/, (r) =>
    r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope(focal)) }),
  );
  await page.context().route(/\/api\/v1\/boards\/module_value_chain\/part\/(graph-[0-9a-f]{2})$/, (r) => {
    const key = /graph-[0-9a-f]{2}$/.exec(r.request().url())?.[0] ?? '';
    const part = parts.get(key);
    return part ? r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data: part }) }) : r.fulfill({ status: 404, body: '' });
  });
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
    document.addEventListener('securitypolicyviolation', (e) => (window as unknown as { __csp: string[] }).__csp.push(`${e.violatedDirective} ${e.blockedURI}`));
  }, theme);
  await page.setViewportSize({ width: 1187, height: 800 });
  await page.goto('/?view=board&board=module_value_chain');
  await expect(page.locator('[data-rc="vc-graph"]')).toBeVisible();
  await page.waitForFunction(() => performance.getEntriesByName('vc-drawn').length > 0);
}

type Box = { id: string; x1: number; y1: number; x2: number; y2: number };
const boxes = (page: Page) =>
  page.evaluate(() => (document.querySelector('[data-rc="vc-graph"]') as unknown as { rcGraph: { labelBoxes: () => Box[] } }).rcGraph.labelBoxes());

/** WCAG relative luminance contrast of two CSS colours as getComputedStyle reports them (`rgb(r,g,b)`). */
function contrast(a: string, b: string): number {
  const lum = (c: string) => {
    const [r, g, bl] = (c.match(/\d+(\.\d+)?/g) ?? ['0', '0', '0']).slice(0, 3).map((v) => {
      const s = Number(v) / 255;
      return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

for (const theme of ['light', 'dark'] as const) {
  test(`hub company, ${theme}: v1's 40 links side by side with the evidence, no CSP refusal`, async ({ page }) => {
    await open(page, 'HUBX', theme);
    const panels = page.locator('[data-rc="vc-panels"]');
    await expect(panels).toHaveAttribute('data-side', 'true');
    await expect(page.locator('.rc-panel-subset')).toContainText('Showing the 40 strongest of 205 links');
    await expect(page.locator('[data-rc="vc-evidence"] > li')).toHaveCount(25);
    await expect(page.locator('[data-rc="vc-more"]')).toHaveText('Show the other 180 links');

    // V6: no sideways scroll, every label inside the canvas, no two labels on each other.
    const work = page.locator('[data-rc="work-area"]');
    expect(await work.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
    const canvas = await page.locator('[data-rc="vc-graph"]').boundingBox();
    const b = await boxes(page);
    expect(b).toHaveLength(41);
    for (const box of b) {
      expect(box.x1).toBeGreaterThanOrEqual(0);
      expect(box.y1).toBeGreaterThanOrEqual(0);
      expect(box.x2).toBeLessThanOrEqual(canvas!.width);
      expect(box.y2).toBeLessThanOrEqual(canvas!.height);
    }
    for (let i = 0; i < b.length; i++)
      for (let j = i + 1; j < b.length; j++) {
        const overlap = b[i].x1 < b[j].x2 && b[j].x1 < b[i].x2 && b[i].y1 < b[j].y2 && b[j].y1 < b[i].y2;
        expect(overlap, `${b[i].id} on ${b[j].id}`).toBe(false);
      }
    // The first evidence row is on the first screen.
    const first = await page.locator('[data-rc="vc-evidence"] > li').first().boundingBox();
    expect(first!.y).toBeLessThan(800);

    // V7: every label on its node's fill reaches AA.
    const colours = await page.evaluate(() =>
      (document.querySelector('[data-rc="vc-graph"]') as unknown as { rcGraph: { nodeColours: () => Array<{ fg: string; bg: string }> } }).rcGraph.nodeColours(),
    );
    for (const c of colours) expect(contrast(c.fg, c.bg)).toBeGreaterThanOrEqual(4.5);

    // V11: the door's CSP refused nothing.
    expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
  });
}

test('wheel over the canvas scrolls the page; the canvas never takes it', async ({ page }) => {
  await open(page, 'HUBX', 'light');
  // The page scrolls, or the work area where the shell makes it the scroller: either counts.
  const scrolled = () =>
    page.evaluate(() => (document.scrollingElement?.scrollTop ?? 0) + (document.querySelector('[data-rc="work-area"]')?.scrollTop ?? 0));
  const before = await scrolled();
  const canvas = await page.locator('[data-rc="vc-graph"]').boundingBox();
  await page.mouse.move(canvas!.x + canvas!.width / 2, canvas!.y + 40);
  await page.mouse.wheel(0, 400);
  await expect.poll(scrolled).toBeGreaterThan(before);
});

test('a second hop too wide to sit beside the evidence stacks it, with no sideways scroll', async ({ page }) => {
  await open(page, 'WIDEX', 'light');
  const width = await page.locator('[data-rc="vc-graph"]').evaluate((el) => el.getBoundingClientRect().width);
  const area = await page.locator('[data-rc="valuechain"]').evaluate((el) => el.clientWidth);
  // The predicate the screen uses (plan G2): the graph and 360 px of evidence do not fit.
  expect(width + 16 + 360).toBeGreaterThan(area);
  await expect(page.locator('[data-rc="vc-panels"]')).toHaveAttribute('data-side', 'false');
  expect(await page.locator('[data-rc="work-area"]').evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
  expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
});

test('a click on an evidence row marks it', async ({ page }) => {
  await open(page, 'SMALLX', 'light');
  await expect(page.locator('[data-rc="vc-evidence"] > li')).toHaveCount(2);
  await page.locator('[data-rc="vc-evidence"] > li').nth(1).click();
  await expect(page.locator('[data-rc="vc-evidence"] > li').nth(1)).toHaveAttribute('data-on', 'true');
});

test('a click on a ribbon picks its evidence row; a second click clears it', async ({ page }) => {
  await open(page, 'SMALLX', 'light');
  // A curved SVG stroke has no hit point at its box centre: the click is dispatched on the path itself.
  const ribbon = page.locator('[data-rc="vc-graph"] path').first();
  await ribbon.dispatchEvent('click');
  await expect(ribbon).toHaveAttribute('data-on', 'true');
  await expect(page.locator('[data-rc="vc-evidence"] > li[data-on="true"]')).toHaveCount(1);
  await ribbon.dispatchEvent('click');
  await expect(ribbon).toHaveAttribute('data-on', 'false');
  await expect(page.locator('[data-rc="vc-evidence"] > li[data-on="true"]')).toHaveCount(0);
});
