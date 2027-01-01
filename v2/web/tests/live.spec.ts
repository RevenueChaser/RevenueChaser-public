/** The browser tier for the live screen: 1187 x 800, light and dark, under the door's own CSP, against a mocked door.
 * The prices are invented. The stream answers once per connection, so the browser's own reconnect is exercised too.
 */
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

import { CSP } from './csp';

const SHOTS = process.env.RC_SHOTS_DIR ?? join(import.meta.dirname, '..', 'shots');
const NOW = Math.floor(Date.now() / 1000);

function bars(n: number, base: number) {
  const t = Array.from({ length: n }, (_, i) => Math.floor(NOW / 60) * 60 - (n - 1 - i) * 60);
  const c = t.map((_, i) => base + Math.sin(i / 9) * 2);
  const o = c.map((v, i) => (i === 0 ? v : c[i - 1]));
  return { t, o, c, h: c.map((v, i) => Math.max(v, o[i]) + 0.2), l: c.map((v, i) => Math.min(v, o[i]) - 0.2), v: t.map((_, i) => 1_000 + i), ts: NOW };
}

const REGISTRY = {
  sizes: [1, 5, 15, 60],
  day: 1440,
  limits: { price: 4, own: 2 },
  indicators: [
    { id: 'ema', label: 'EMA', rule: 'exponential mean of the closes', pane: 'price', presets: [[20], [50]], params: [{ name: 'length', min: 2, max: 400, step: 1 }] },
    { id: 'vwap', label: 'VWAP', rule: 'weighted by volume', pane: 'price', presets: [[]], params: [] },
    { id: 'rsi', label: 'RSI', rule: 'gain against loss', pane: 'own', presets: [[14]], params: [{ name: 'length', min: 2, max: 100, step: 1 }] },
    { id: 'macd', label: 'MACD', rule: 'fast minus slow', pane: 'own', presets: [[12, 26, 9]], params: ['fast', 'slow', 'signal'].map((name) => ({ name, min: 2, max: 200, step: 1 })) },
  ],
};

/** The door's shape with invented lines: what is asked for comes back, the numbers are not calculated. */
function answered(url: string) {
  const q = new URL(url).searchParams;
  const plain = bars(120, url.includes('BBB') ? 20 : 100);
  if (!q.has('tf') && !q.has('ind')) return plain;
  const line = (shift: number) => plain.c.map((v, i) => (i < 5 ? null : v + shift));
  const wave = plain.c.map((_, i) => 50 + 40 * Math.sin(i / 7));
  return {
    ...plain, tf: Number(q.get('tf') ?? 1), end: plain.t[119] + 60,
    ind: (q.get('ind') ?? '').split(',').filter(Boolean).map((key) => {
      const row = REGISTRY.indicators.find((x) => x.id === key.split(':')[0])!;
      const series = key.startsWith('macd')
        ? [{ name: 'MACD', kind: 'line', v: wave }, { name: 'signal', kind: 'dashed', v: wave.map((v) => v / 2) }, { name: 'histogram', kind: 'hist', v: wave.map((v) => v - 50) }]
        : [{ name: '', kind: 'line', v: row.pane === 'own' ? wave : line(key.length / 10) }];
      return { key, label: [row.label, key.split(':').slice(1).join(', ')].join(' ').trim(), pane: row.pane, from: 30, series, ...(row.id === 'rsi' ? { range: [0, 100], guides: [30, 70] } : {}) };
    }),
  };
}

/** Three years of invented sessions, weekdays only, up to the last one before today. */
function daily(url: string) {
  const today = Math.floor(NOW / 86_400) * 86_400;
  const t = Array.from({ length: 1_120 }, (_, i) => today - (1_120 - i) * 86_400).filter((d) => new Date(d * 1000).getUTCDay() % 6 !== 0);
  const c = t.map((_, i) => 100 + i / 20 + 12 * Math.sin(i / 23) + 3 * Math.sin(i / 3));
  const o = c.map((v, i) => (i === 0 ? v : c[i - 1] + Math.sin(i)));
  const mean = c.map((_, i) => (i < 19 ? null : c.slice(i - 19, i + 1).reduce((a, b) => a + b) / 20));
  const old = url.includes('ticker=BBB') ? 5 : 0; // this one stopped a week ago
  const cut = <T,>(column: T[]) => column.slice(0, column.length - old);
  return {
    t: cut(t), o: cut(o), c: cut(c), h: cut(c.map((v, i) => Math.max(v, o[i]) + 1.5)), l: cut(c.map((v, i) => Math.min(v, o[i]) - 1.5)),
    v: cut(t.map((_, i) => 1e6 * (2 + Math.sin(i / 5)))), ts: t.at(-1 - old)! + 75_600, tf: 1440, end: null, newest: t.at(-1),
    ind: (new URL(url).searchParams.get('ind') ?? '').split(',').filter(Boolean).map((key) => ({
      key, label: key === 'vwap' ? 'VWAP' : 'EMA 20', pane: 'price', from: 0, ...(key === 'vwap' ? { note: 'only within a day' } : {}),
      series: [{ name: '', kind: 'line', v: cut(key === 'vwap' ? t.map(() => null) : mean) }],
    })),
  };
}

const FRAME = {
  seq: 5,
  feed: { state: 'live', since: String(NOW - 600), lines_used: '3', last_error: '', not_live: { CCC: 'over the 90-line cap' } },
  quotes: {
    AAA: { last: 101.5, bid: 101.4, ask: 101.6, vol: 1_200_000, ts: NOW, seq: 4 },
    BBB: { last: 20.25, bid: 20.2, ask: 20.3, vol: 300_000, ts: NOW, seq: 5 },
  },
};

/** The stored closes of the session before; CCC has no line, so its close stands in. */
const BOARD = {
  payload: {
    list: { id: 'sample' },
    sections: [{ rows: [['AAA', 100], ['BBB', 21.1], ['CCC', 1_234.5]].map(([t, last]) => ({ t, last, chg: 1, day: '2026-12-22', prev_day: '2026-12-21', split: null })) }],
  },
};

/** Opens the screen; the answer collects the page's own errors, so a chart that throws while drawing is seen. */
async function open(page: Page, theme: 'light' | 'dark', streamStatus = 200): Promise<string[]> {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.context().route(/\/api\/v1\/quotes\/stream/, (r) =>
    streamStatus === 200
      ? r.fulfill({ status: 200, contentType: 'text/event-stream', body: `retry: 1000\ndata: ${JSON.stringify(FRAME)}\n\n` })
      : r.fulfill({ status: streamStatus, body: '' }),
  );
  await page.context().route(/\/api\/v1\/quotes\?/, (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(FRAME) }));
  await page.context().route(/\/api\/v1\/bars\//, (r) =>
    r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(answered(r.request().url())) }),
  );
  await page.context().route(/\/api\/v1\/bars\/.*macd:30:26/, (r) => r.fulfill({ status: 400, contentType: 'application/json', body: JSON.stringify({ detail: 'macd:30:26:9: fast must be under slow' }) }));
  await page.context().route(/\/api\/live\/v2\/daily\?/, (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(daily(r.request().url())) }));
  await page.context().route(/\/api\/v1\/indicators$/, (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(REGISTRY) }));
  await page.context().route(/\/api\/v1\/proxy\/api\/watchlists$/, (r) =>
    r.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ok: true, lists: [{ id: 'sample', name: 'Sample', group: 'Sample', job: false, count: 3, tickers: ['AAA', 'BBB', 'CCC'] }] }),
    }),
  );
  await page.context().route(/\/api\/watchlists\/sample\/board$/, (r) =>
    r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(BOARD) }),
  );
  await page.route(/\/\?view=live/, async (r) => {
    const res = await r.fetch();
    await r.fulfill({ response: res, headers: { ...res.headers(), 'content-security-policy': CSP } });
  });
  await page.addInitScript((t) => {
    window.localStorage.setItem('rc-theme', t);
    (window as unknown as { __csp: string[] }).__csp = [];
    document.addEventListener('securitypolicyviolation', (e) =>
      (window as unknown as { __csp: string[] }).__csp.push(`${e.violatedDirective} ${e.blockedURI}`),
    );
  }, theme);
  await page.setViewportSize({ width: 1187, height: 800 });
  await page.goto('/?view=live');
  await expect(page.locator('tr[data-sym="AAA"]')).toContainText('101.50');
  return errors;
}

/** Two expiries, ten strikes, calls and puts: a strike without a trade, one without an average price. */
const FLOW = {
  ts: NOW, spot: 101.5, since: NOW - 300, open: true,
  contracts: ['20270115', '20270219'].flatMap((exp, e) =>
    Array.from({ length: 20 }, (_, i) => {
      const quiet = i === 0;
      return {
        id: e * 100 + i, exp, strike: 97 + Math.floor(i / 2), right: i % 2 ? 'P' : 'C', bid: 1, ask: 1.2, last: 1.1,
        vol: quiet ? 0 : 1_200 + i, prem: quiet || i === 2 ? null : 480_000 + i, seen: quiet ? 0 : 90_000,
        vol5: quiet ? 0 : 120, prem5: quiet ? 0 : 60_000, above5: quiet ? 0 : 40_000, below5: quiet ? 0 : 20_000,
      };
    }),
  ),
};

test('the options flow opens under the chart, asks for its ticker, and closes', async ({ page }) => {
  await page.context().route(/\/api\/v1\/flow\/AAA/, (r) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(FLOW) }));
  await open(page, 'light');
  const asked = page.waitForRequest(/quotes(\/stream)?\?.*flow=AAA/);
  await page.getByRole('button', { name: 'Options flow' }).click();
  await asked;
  expect(page.url()).toContain('flow=AAA');
  const panel = page.locator('section[aria-label="Options flow"]');
  await expect(panel.locator('tbody tr')).toHaveCount(10);
  await expect(panel.locator('tbody tr').first().locator('td').first()).toHaveText('—');
  await expect(panel).toContainText('67% ask');
  await expect(panel).toContainText('is an estimate');
  await expect(panel).toContainText("fills at that contract's next trade");
  await expect(panel).toContainText('prices pause while this is on screen');
  await panel.getByRole('button', { name: '19 Feb' }).click();
  await expect(panel.getByRole('button', { name: '19 Feb' })).toHaveAttribute('aria-pressed', 'true');
  expect(await page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) <= window.innerWidth)).toBe(true);
  const released = page.waitForRequest((r) => /quotes(\/stream)?\?/.test(r.url()) && !r.url().includes('flow='));
  await page.getByRole('button', { name: 'Options flow' }).click();
  await released; // the ingest lets the contracts go
  await expect(panel).toHaveCount(0);
  expect(page.url()).not.toContain('flow=');
  expect(await refusals(page)).toEqual([]);
});

const refusals = (page: Page) => page.evaluate(() => (window as unknown as { __csp: string[] }).__csp);

for (const theme of ['light', 'dark'] as const) {
  test(`live screen, ${theme}: prices, candles, another ticker, no scroll, no CSP refusal`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    const errors = await open(page, theme);
    await expect(page.locator('tr[data-sym="CCC"]')).toContainText(/close 22 Dec( 2026)? · line cap/); // the page names a year that is over

    const chart = page.locator('.rc-live-chart');
    await expect(chart.locator('[data-rc="candle-last"]')).toBeVisible();
    const before = await chart.locator('canvas').first().boundingBox();
    expect(before!.width).toBeGreaterThan(200);
    expect(before!.height).toBeGreaterThan(100);

    await page.getByRole('button', { name: 'Expanded' }).click();
    await expect.poll(async () => (await chart.locator('canvas').first().boundingBox())!.height).toBeGreaterThan(before!.height);

    await page.locator('tr[data-sym="BBB"]').click();
    expect(page.url()).toContain('sym=BBB');
    await expect(page.locator('tr[data-sym="BBB"]')).toHaveAttribute('data-on', 'true');
    await expect(chart.locator('.rc-live-last')).toContainText('$20.25');
    await expect(chart.locator('[data-rc="candle-last"]')).toBeVisible();

    expect(await page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: join(SHOTS, `live-${theme}.png`), fullPage: true });
    expect(await refusals(page)).toEqual([]);
    expect(errors).toEqual([]);
  });
}

for (const theme of ['light', 'dark'] as const) {
  test(`indicators, ${theme}: a bar size, four kinds, panes that come and go, kept for the next ticker`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    const errors = await open(page, theme);
    const chart = page.locator('.rc-live-chart');
    const canvas = chart.locator('.rc-chart-canvas');
    await expect(canvas.locator('canvas').first()).toBeVisible();
    const plain = (await canvas.boundingBox())!.height;

    const hour = page.waitForRequest(/bars\/AAA\?since=0&tf=60$/);
    await chart.getByRole('button', { name: '1h', exact: true }).click();
    await hour;
    await expect(chart.locator('[data-rc="chart-method"]').first()).toContainText('ten days');
    const five = page.waitForRequest(/bars\/AAA\?since=0&tf=5$/);
    await chart.getByRole('button', { name: '5m', exact: true }).click();
    await five;
    await expect(chart.locator('[data-rc="candle-last"]')).toContainText('5-minute candle');

    await chart.getByRole('button', { name: 'Indicators' }).click();
    const add = chart.locator('[data-rc="indicator-menu"]');
    for (const name of ['EMA', 'VWAP', 'RSI', 'MACD']) await add.getByRole('button', { name, exact: true }).click();
    await expect(chart.locator('[data-rc="legend"]')).toContainText('EMA 20');
    await expect(chart.locator('[data-rc="legend"]')).toContainText('MACD 12, 26, 9');
    expect(page.url()).toContain('tf=5&ind=ema:20,vwap,rsi:14,macd:12:26:9');
    await expect.poll(async () => (await canvas.boundingBox())!.height).toBe(plain + 144);
    expect(await page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: join(SHOTS, `live-indicators-${theme}.png`), fullPage: true });

    // What only the door can judge: its reason stands over the last chart, and goes with the next good number.
    await add.getByLabel('fast').fill('30');
    await add.getByLabel('fast').press('Enter');
    await expect(chart).toContainText('macd:30:26:9: fast must be under slow');
    await expect(chart.locator('[data-rc="legend"]')).toContainText('MACD 12, 26, 9');
    await add.getByLabel('fast').fill('12');
    await add.getByLabel('fast').press('Enter');
    await expect(chart).not.toContainText('fast must be under slow');

    await add.getByRole('button', { name: 'Remove RSI 14' }).click();
    await expect.poll(async () => (await canvas.boundingBox())!.height).toBe(plain + 72);

    const next = page.waitForRequest(/bars\/BBB\?since=0&tf=5&ind=ema:20,vwap,macd:12:26:9$/);
    await page.locator('tr[data-sym="BBB"]').click();
    await next;
    expect(await refusals(page)).toEqual([]);
    expect(errors).toEqual([]);
  });
}

for (const theme of ['light', 'dark'] as const) {
  test(`daily candles, ${theme}: from the stored prices, with dates, and a word where a ticker stands still`, async ({ page }) => {
    mkdirSync(SHOTS, { recursive: true });
    const errors = await open(page, theme);
    const chart = page.locator('.rc-live-chart');
    const asked = page.waitForRequest(/api\/live\/v2\/daily\?ticker=AAA&tf=1440$/);
    await chart.getByRole('button', { name: '1D', exact: true }).click();
    await asked;
    await expect(chart.locator('[data-rc="candle-last"]')).toContainText(/^Last day \d+ \w+ 20\d\d: open /);
    await expect(chart.locator('[data-rc="chart-method"]').first()).toContainText('adjusted for splits and not for dividends');
    await chart.getByRole('button', { name: 'Indicators' }).click();
    for (const name of ['EMA', 'VWAP']) await chart.locator('[data-rc="indicator-menu"]').getByRole('button', { name, exact: true }).click();
    await expect(chart.locator('[data-rc="legend"]')).toContainText('only within a day');
    await chart.getByRole('button', { name: /^Indicators/ }).click();
    expect(await page.evaluate(() => (document.scrollingElement?.scrollWidth ?? 0) <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: join(SHOTS, `live-daily-${theme}.png`), fullPage: true });

    await page.locator('tr[data-sym="BBB"]').click();
    await expect(chart).toContainText('The stored prices of BBB end on');
    await page.screenshot({ path: join(SHOTS, `live-daily-old-${theme}.png`), fullPage: true });
    await chart.getByRole('button', { name: '1m', exact: true }).click();
    await expect(chart.locator('[data-rc="candle-last"]')).toContainText('minute');
    await expect(chart).not.toContainText('The stored prices of BBB end on');
    expect(await refusals(page)).toEqual([]);
    expect(errors).toEqual([]);
  });
}

test('a resize keeps the minutes the reader dragged to', async ({ page }) => {
  await open(page, 'light');
  const canvas = page.locator('.rc-live-chart .rc-chart-canvas');
  await expect(canvas.locator('canvas').first()).toBeVisible();
  const look = async () => {
    await page.mouse.move(5, 5); // no crosshair in the picture
    return (await canvas.screenshot()).toString('base64');
  };
  const newest = await look();
  const box = (await canvas.boundingBox())!;
  await page.mouse.move(box.x + 60, box.y + 100);
  await page.mouse.down();
  await page.mouse.move(box.x + 260, box.y + 100, { steps: 5 });
  await page.mouse.up();
  const dragged = await look();
  expect(dragged).not.toBe(newest);
  await page.setViewportSize({ width: 1000, height: 800 });
  await expect.poll(async () => (await canvas.boundingBox())!.width).toBeLessThan(box.width);
  await page.setViewportSize({ width: 1187, height: 800 });
  await expect.poll(look).toBe(dragged);
});

test('a chart library that does not load says so', async ({ page }) => {
  await page.context().route(/\/assets\/lightweight-charts[^/]*\.js/, (r) => r.abort());
  await open(page, 'light');
  await expect(page.locator('.rc-live-chart')).toContainText('The chart could not be loaded.');
  await expect(page.locator('.rc-chart-canvas')).toHaveCount(0);
  await expect(page.locator('[data-rc="candle-last"]')).toBeVisible(); // the last minute's figures stay in words
});

test('a door that refuses the stream is polled instead', async ({ page }) => {
  await open(page, 'light', 503);
  await expect(page.locator('tr[data-sym="BBB"]')).toContainText('20.25');
  expect(await refusals(page)).toEqual([]);
});
