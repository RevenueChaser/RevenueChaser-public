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

/** `vc-head` (#2094): v1's tiles, notes, help sentences and the filter meta with one theme. */
const HEAD = {
  tiles: [
    { value: '5117', label: 'Filings', detail: 'latest annual report', warn: false },
    { value: '18,688', label: 'Links drawn', detail: 'supplier / customer links served · 8,304 distinct pairs', warn: false },
    { value: '5326', label: 'Universe', detail: 'operating companies, no market-cap floor', warn: false },
    { value: '209', label: 'Pending', detail: 'not in the SEC layer yet', warn: false },
    { value: '62%', label: 'Precision', detail: 'hand-checked n=194 · lower bound 56% · gate 70%', warn: true },
  ],
  notes: ['A link is what the filing states, not a confirmed relationship: read its source line before relying on one.'],
  help: { profile: 'are shown too.', fetch: 'Fetch reads the filings the SEC service has stored (it downloads nothing itself) and rebuilds the links' },
  filters: { board: 'value_chain', earnings_mode: 'filter', themes: { t1: { label: 'Chips', level: 'coarse', parent: null } }, indexes: [], index_labels: {} },
};

async function open(page: Page, focal: string, theme: 'light' | 'dark', headStatus: 200 | 404 | 500 = 200) {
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
  await page.context().route(/\/api\/v1\/boards\/module_value_chain\/part\/vc-head$/, (r) =>
    headStatus === 200
      ? r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ data: HEAD }) })
      : r.fulfill({ status: headStatus, body: '' }),
  );
  await page.context().route(/\/api\/v1\/proxy\/api\/watchlists$/, (r) =>
    r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ok: true, lists: [{ id: 'core', name: 'Core', group: 'Your lists', count: 1, tickers: ['HUBX'] }] }) }),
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
    await expect(page.locator('[data-rc="vc-more"]')).toHaveText('Show the other 180 links · 5 customers among them');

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

test('the first evidence rows are the 25 strongest by rank, then all of them (VC6)', async ({ page }) => {
  await open(page, 'HUBX', 'light');
  const rows = page.locator('[data-rc="vc-evidence"] > li');
  const shares = await rows.locator('[data-tone="share"]').allTextContents();
  expect(shares).toEqual(Array.from({ length: 12 }, (_, i) => `${20 - i}% of SUP${i}'s sales`));
  expect(new Set(await rows.locator('.rc-vc-rel').allTextContents())).toEqual(new Set(['supplier']));
  await page.locator('[data-rc="vc-more"]').click();
  await expect(rows).toHaveCount(205);
  await expect(rows.last().locator('.rc-vc-rel')).toHaveText('customer');
});

test('no ribbon runs through the focal name (VD9)', async ({ page }) => {
  await open(page, 'HUBX', 'light');
  const through = await page.locator('[data-rc="vc-graph"]').evaluate((svg) => {
    const name = svg.querySelector<SVGTextElement>('g[data-kind="focal"] text')!.getBBox();
    return [...svg.querySelectorAll<SVGPathElement>('path')].filter((path) => {
      const half = Number(path.getAttribute('stroke-width')) / 2;
      for (let at = 0; at <= path.getTotalLength(); at += 1) {
        const p = path.getPointAtLength(at);
        if (p.x > name.x && p.x < name.x + name.width && p.y > name.y - half && p.y < name.y + name.height + half) return true;
      }
      return false;
    }).length;
  });
  expect(through).toBe(0);
});

test('typing in the ticker box replaces the open name, and Enter takes what was typed (#2677)', async ({ page }) => {
  await open(page, 'HUBX', 'light');
  const box = page.getByRole('combobox', { name: 'Focal company: ticker or name' });
  await expect(box).toHaveValue('HUBX — HUBX Corp');
  await box.click();
  await page.keyboard.type('smallx');
  await expect(box).toHaveValue('smallx');
  await page.keyboard.press('Enter');
  await expect(box).toHaveValue('SMALLX — SMALLX Corp');
});

test('the toolbar stands on one line, and the tile wears its number beside the letters on this board (VD1, VD5)', async ({ page }) => {
  await open(page, 'HUBX', 'light');
  const middles = await page.locator('.rc-toolbar button, .rc-toolbar summary').evaluateAll((all) =>
    all.filter((el) => el.checkVisibility()).map((el) => el.getBoundingClientRect()).map((r) => r.top + r.height / 2));
  expect(middles.length).toBeGreaterThan(3);
  expect(Math.max(...middles) - Math.min(...middles)).toBeLessThanOrEqual(0.5);
  await expect(page.locator('.rc-symbol-count')).toHaveText('1');
  const count = (await page.locator('.rc-symbol-count').boundingBox())!;
  const tile = (await page.locator('.rc-symbol-tile').first().boundingBox())!;
  expect(count.x).toBeGreaterThanOrEqual(tile.x + tile.width);
});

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

test("the head draws v1's five tiles, its note, the theme filter and the run's help sentences (#2094)", async ({ page }) => {
  await open(page, 'SMALLX', 'dark');
  await expect(page.locator('[data-rc="vc-tiles"] [data-rc="tile"]')).toHaveCount(5);
  await expect(page.locator('[data-rc="vc-tiles"] [data-rc="tile"]').nth(4)).toHaveAttribute('data-tone', 'warn');
  await expect(page.locator('[data-rc="notice"]').filter({ hasText: 'A link is what the filing states' })).toHaveCount(1);
  await expect(page.locator('[data-rc="filter-bar"]')).toContainText('All themes');
  await expect(page.locator('[data-rc="vc-help"]')).toContainText('Fetch reads the filings the SEC service has stored');
  await expect(page.locator('[data-rc="vc-help"]')).toContainText('are shown too.');
  expect(await page.evaluate(() => (window as unknown as { __csp: string[] }).__csp)).toEqual([]);
});

for (const status of [404, 500] as const) {
  test(`with no head (${status}) the screen is as before: no tiles, no theme filter, the fixed help`, async ({ page }) => {
    await open(page, 'SMALLX', 'light', status);
    await expect(page.locator('[data-rc="vc-tiles"]')).toHaveCount(0);
    await expect(page.locator('[data-rc="filter-bar"]')).not.toContainText('All themes');
    await expect(page.locator('[data-rc="vc-help"]')).toContainText('are marked as such.');
    await expect(page.locator('[data-rc="vc-evidence"] > li')).toHaveCount(2);
  });
}

