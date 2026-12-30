/** The browser tier for v2 Settings (#1318): the screen frames Grafana's RC group, it does not redraw it.
 *
 * avo, 5 Dec 2026 14:39: "Yeniden yaratma, direk grafana dan kullan ... Tek yerden maintain etmek icin". CI has no
 * Grafana, so the check is the frame's address and size, at avo's two widths, light and dark.
 */
import { expect, test } from '@playwright/test';

const WIDTHS = [1187, 1884] as const;
const THEMES = ['dark', 'light'] as const;

for (const width of WIDTHS) {
  for (const theme of THEMES) {
    test(`settings frames Grafana's RC group at ${width} px in ${theme}`, async ({ page }) => {
      await page.route(/:3000\//, (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<p>grafana</p>' }));
      await page.addInitScript((choice) => {
        try {
          if (choice === 'light') window.localStorage.setItem('rc-theme', 'light');
          else window.localStorage.removeItem('rc-theme');
        } catch {
          // no site data: dark, the default
        }
      }, theme);
      await page.setViewportSize({ width, height: 900 });
      await page.goto('/?view=settings');

      const frame = page.locator('[data-rc="grafana-rc"] iframe');
      await expect(frame).toBeVisible();
      const src = await frame.getAttribute('src');
      expect(src).toBe(`http://127.0.0.1:3000/d/jobs/jobs?theme=${theme}&part=rc&kiosk`);

      const box = await frame.boundingBox();
      const side = (await page.locator('[data-rc="sidebar"]').boundingBox())!.width; // the boards' rail, 64 or 84 px
      expect(Math.round(box?.width ?? 0)).toBeGreaterThan(width - 80 - side); // the pages are tabs above it, nothing beside it
      // Its own rows are not drawn again: what stands under it is what v1 keeps there, each in its own section.
      await expect(page.locator('[data-rc="grafana-rc"] table, [data-rc="grafana-rc"] [role="table"]')).toHaveCount(0);
    });
  }
}

test('the tabs: Database, Fetch/Health, Logs, Appearance and formats on the top strip', async ({ page }) => {
  await page.route(/:3000\//, (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<p>grafana</p>' }));
  await page.setViewportSize({ width: 1187, height: 900 });
  await page.goto('/?view=settings');

  const rows = page.locator('[data-rc="board-tabs"] button');
  await expect(rows).toHaveText(['Database', 'Data sources', 'Fetch/Health', 'Logs', 'Appearance', 'Currency and number format']);
  // Settings has no toolbar: its row of buttons is the tabs, on one line (VD1)
  const tops = await rows.evaluateAll((all) => all.map((el) => el.getBoundingClientRect().top));
  expect(Math.max(...tops) - Math.min(...tops)).toBeLessThanOrEqual(0.5);
  // a first visit opens the Grafana frame
  await expect(rows.nth(2)).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('[data-rc="grafana-rc"] iframe')).toBeVisible();

  await rows.nth(0).click();
  await expect(page.locator('[data-rc="grafana-rc"]')).toHaveCount(0);
  await expect(page.locator('[data-rc="settings-lookup"]')).toBeVisible();

  // Logs frames Grafana's Logs RC group, not the Jobs one (#2190)
  await rows.nth(3).click();
  await expect(page.locator('[data-rc="grafana-rc-logs"] iframe')).toHaveAttribute('src', /:3000\/d\/logs\/logs\?theme=\w+&part=rc&kiosk$/);
  await expect(page.locator('[data-rc="grafana-rc"]')).toHaveCount(0);

  await rows.nth(4).click();
  await expect(page.locator('[data-rc="theme-switch"]')).toBeVisible();

  await page.goto('/?view=settings&page=formats');
  await expect(page.locator('[data-rc="format-preview"]')).toBeVisible();
});

test('the app bar has a Settings link that opens the screen', async ({ page }) => {
  await page.route(/:3000\//, (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<p>grafana</p>' }));
  await page.goto('/?view=frame');
  await page.locator('[data-rc="settings-link"]').click();
  await expect(page.locator('[data-rc="settings-screen"]')).toBeVisible();
});

test('on a phone the tabs stand above the page, which keeps the full width', async ({ page }) => {
  for (const width of [412, 720]) {
  await page.route(/:3000\//, (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<p>grafana</p>' }));
  await page.setViewportSize({ width, height: 900 });
  await page.goto('/?view=settings&page=formats');
  const rail = (await page.locator('[data-rc="board-tabs"]').boundingBox())!;
  const content = (await page.locator('.rc-settings-content').boundingBox())!;
  expect(content.y).toBeGreaterThanOrEqual(rail.y + rail.height);
  const side = (await page.locator('[data-rc="sidebar"]').boundingBox())!;
  // the boards' rail: a row on top below 640 px, the 64 px icon column above
  expect(content.width).toBeGreaterThan(width - 52 - (side.width < width ? side.width : 0));
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
});

test('ticker lookup: the served files for a name, an unknown name, and a dashboard that is down', async ({ page }) => {
  const data = {
    ok: true, ticker: 'AAPL', name: 'Apple Inc.', cik: '320193', security_id: null, figi: null, cusip: null, isin: null, sector: 'Technology', industry: null,
    files: [
      { kind: 'prices', name: 'prices.duckdb', title: 'Prices and shares', looked_at: 3, error: null, tables: [{ table: 'shares_outstanding_history', rows: 2500, first: '2016-01-04', last: '2026-12-04' }] },
      { kind: 'options', name: 'options.duckdb', title: 'Options', looked_at: 2, error: null, tables: [] },
    ],
    errors: [],
  };
  await page.route('**/api/v1/proxy/api/settings/tickers', (route) =>
    route.fulfill({ json: { ok: true, tickers: [{ ticker: 'AAPL', name: 'Apple Inc.' }, { ticker: 'AMAT', name: 'Applied Materials, Inc.' }, { ticker: 'MSFT', name: 'Microsoft Corporation' }] } }));
  await page.route('**/api/v1/proxy/api/settings/lookup/AAPL', (route) => route.fulfill({ json: data }));
  await page.route('**/api/v1/proxy/api/settings/lookup/ZZZZ', (route) => route.fulfill({ status: 404, json: { ok: false } }));
  await page.route('**/api/v1/proxy/api/settings/lookup/MSFT', (route) => route.fulfill({ status: 504, json: { detail: 'the dashboard did not answer' } }));
  await page.setViewportSize({ width: 1187, height: 900 });
  await page.goto('/?view=settings&page=data');

  const box = page.locator('[data-rc="settings-lookup"]');
  const answer = box.locator('.rc-lookup-answer');
  // empty, the box is only as tall as its notice (avo 12 Dec 2026: no empty space)
  expect((await answer.boundingBox())?.height).toBeLessThan(120);
  const input = box.getByLabel('Ticker', { exact: true }).first();
  // avo's typo: APPL offers Apple as you type, no button
  await input.pressSequentially('APPL');
  await expect(box.getByRole('option').first()).toContainText('Apple Inc.');
  await expect(box.getByRole('button', { name: 'Look up' })).toHaveCount(0);
  await input.press('Enter');
  await expect(input).toHaveValue('AAPL — Apple Inc.');
  await expect(box.locator('.rc-lookup-group').first()).toContainText('Prices and shares');
  await expect(box).toContainText('shares_outstanding_history'); // a name is written whole, never cut
  await expect(box).toContainText('2500 rows · 2016-01-04 → 2026-12-04');
  await expect(box).toContainText('Apple Inc.');
  await expect(box).toContainText('nothing stored · 2 tables asked');
  expect(await answer.evaluate((el) => el.clientHeight <= el.scrollHeight)).toBe(true); // grows with its answer, no empty space below

  await input.fill('ZZZZ');
  await input.press('Enter');
  await expect(box.locator('[data-rc="notice"]')).toContainText('No served file holds a row for ZZZZ');

  await input.fill('micro');
  await box.getByRole('option', { name: /MSFT/ }).click();
  await expect(box.locator('[data-rc="notice"]')).toContainText('not available right now');
  await expect(box.locator('[data-rc="notice"]')).toContainText('dashboard behind the door did not answer');
});

test('the command box suggests tickers from the list as you type', async ({ page }) => {
  await page.route(/:3000\//, (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<p>grafana</p>' }));
  await page.route('**/api/v1/proxy/api/settings/tickers', (route) =>
    route.fulfill({ json: { ok: true, tickers: [{ ticker: 'AAPL', name: 'Apple Inc.' }, { ticker: 'NVDA', name: 'NVIDIA Corporation' }] } }));
  await page.setViewportSize({ width: 1187, height: 900 });
  await page.goto('/?view=frame');
  const box = page.locator('[data-rc="command-box"]');
  await box.getByLabel('Ticker or board').pressSequentially('nvid');
  await expect(box.getByRole('option').first()).toContainText('NVIDIA Corporation');
});

test('picking Light on Appearance turns the page and the Grafana frame light', async ({ page }) => {
  await page.route(/:3000\//, (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<p>grafana</p>' }));
  await page.goto('/?view=settings&page=appearance');
  await page.locator('[data-rc="theme-switch"]').getByText('Light', { exact: true }).click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await page.locator('[data-rc="board-tabs"] button', { hasText: 'Fetch/Health' }).click();
  await expect(page.locator('[data-rc="grafana-rc"] iframe')).toHaveAttribute('src', /theme=light/);
  await page.reload();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
});

const FLOW = {
  ok: true,
  flow: {
    sourceGroups: [{ group: 'Prices', items: [{ name: 'Tiingo', color: '#6f7b32' }, { name: 'SEC', color: '#6f7b32' }] }],
    files: [
      { name: 'prices.duckdb', tables: ['bars'], health: { fresh: 1, total: 1, state: 'ok' }, line: '#2f6fb0', tables_color: ['#2f6fb0'] },
      { name: 'fundamentals.duckdb', tables: ['filings'], health: { fresh: 0, total: 1, state: 'old' }, line: '#a0522d', tables_color: ['#a0522d'] },
    ],
    boardGroups: [{ group: 'Flow', boards: [{ name: 'Swing', color: '#6d7585' }, { name: '13F', color: '#6d7585' }] }],
    boardFiles: [{ name: 'swing.duckdb', tables: ['picks'], owner: 'Swing', color: '#7a5ea8' }],
    edges: { srcTab: [['Prices|Tiingo', 'bars'], ['Prices|SEC', 'filings']], tabBoard: [['bars', 'Swing'], ['filings', '13F']], boardOwn: [['Swing', 'swing.duckdb']], boardRead: [['13F', 'swing.duckdb']], boardProv: [['Swing', 'Unusual Whales']] },
    boardInfo: { Swing: { needs: ['prices.daily'], declared: true } },
  },
  board_cards: [{ name: 'swing.duckdb', owner: 'Swing', readers: ['13F'], tables: [{ name: 'picks' }], bytes: 1_200_000_000, written_at: null }],
  built_at: new Date(Date.now() - 5 * 60_000).toISOString(),
  stale: true,
  error: 'OSError: locked',
};

test('data flow: the v1 diagram, drawn lines, a press lights its lines and ▸ opens a file', async ({ page }) => {
  await page.route('**/api/v1/proxy/api/settings/flow', (route) => route.fulfill({ json: FLOW }));
  // the door serves the page with style-src 'self' (v2/door/app.py): a style attribute is dropped there
  await page.route(/\/\?view=settings/, async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, headers: { ...response.headers(), 'content-security-policy': "style-src 'self'" } });
  });
  await page.setViewportSize({ width: 1187, height: 900 });
  await page.goto('/?view=settings&page=data');

  const flow = page.locator('[data-rc="settings-flow"]');
  // the colours come from the data and survive the door's CSP: a source box, a file's border, a health badge
  const paint = (selector: string, property: 'fill' | 'stroke') => flow.locator(selector).first().evaluate((node, name) => getComputedStyle(node)[name as 'fill'], property);
  expect(await paint('[data-node="src:Prices|Tiingo"] rect.sbox', 'fill')).toBe('rgb(111, 123, 50)');
  expect(await paint('[data-node="file:prices.duckdb"] rect.box', 'stroke')).toBe('rgb(47, 111, 176)');
  expect(await paint('.flow-hb[data-file="prices.duckdb"] rect', 'fill')).toBe('rgb(26, 127, 55)');
  await expect(flow.locator('svg text.fh')).toHaveText(['Source', 'SSD file · ▸ opens its tables', 'Board that reads it', 'Board file · what it writes']);
  await expect(flow.locator('path.flow-edge')).toHaveCount(6); // 2 source, 2 board, 1 own, 1 read (dashed)
  await expect(flow.locator('path.flow-edge.read')).toHaveAttribute('stroke-dasharray', '3 4');
  await expect(flow.locator('.flow-hb[data-file="prices.duckdb"]')).toContainText('1/1');
  await expect(flow.locator('[data-rc="flow-age"]')).toContainText('5m ago');
  await expect(flow.locator('.rc-flowlegend')).toContainText('Source icons: Tabler Icons (MIT licence).'); // SE16
  await expect(flow.locator('[data-rc="flow-age"]')).toContainText('Stale: the last rebuild failed (OSError: locked)');
  // 1187: the four columns fit, no sideways scroll
  expect(await flow.locator('.rc-flow-body').evaluate((box) => box.scrollWidth <= box.clientWidth)).toBe(true);

  const node = (id: string) => flow.locator(`[data-node="${id}"]`);
  await node('bd:Swing').click();
  await expect(node('bd:Swing')).toHaveAttribute('aria-pressed', 'true');
  await expect(node('src:Prices|Tiingo')).not.toHaveClass(/dim/);
  await expect(node('bf:swing.duckdb')).not.toHaveClass(/dim/);
  await expect(node('src:Prices|SEC')).toHaveClass(/dim/);
  await expect(node('bd:13F')).toHaveClass(/dim/);
  await expect(flow.locator('path.flow-edge.flow-on')).toHaveCount(3);
  await expect(flow.locator('.rc-bdinfo')).toContainText('reads these files');
  await expect(flow.locator('.rc-bdinfo')).toContainText('prices.daily');
  await flow.getByRole('button', { name: 'Clear picks (1)' }).click();
  await expect(flow.locator('.flow-node.dim')).toHaveCount(0);

  await flow.getByRole('button', { name: 'Open the 1 tables of prices.duckdb' }).click();
  await expect(node('tab:bars')).toBeVisible();
  // the box grows with the opened tables, up to the screen, then scrolls (avo 12 Dec 2026: vertically flexible)
  expect(await flow.locator('.rc-flow-body').evaluate((box) => box.clientHeight >= Math.min(box.scrollHeight, window.innerHeight - 220))).toBe(true);
});

test('on a phone each file has its own picture in a swiped strip, as in v1', async ({ page }) => {
  await page.route('**/api/v1/proxy/api/settings/flow', (route) => route.fulfill({ json: FLOW }));
  await page.setViewportSize({ width: 412, height: 900 });
  await page.goto('/?view=settings&page=data');
  const panel = page.locator('[data-rc="settings-flow"]');
  await expect(panel.locator('[data-rc="phone-flow"]')).toBeVisible();
  await expect(panel.locator('.rc-flowwrap')).toBeHidden();
  const slides = panel.locator('[data-rc="phone-flow-slide"]');
  await expect(slides).toHaveCount(2);
  await expect(slides.nth(0)).toContainText('prices.duckdb');
  await expect(slides.nth(0)).toContainText('Tiingo');
  await expect(slides.nth(0)).toContainText('Swing');
  // one picture to a screen: a slide is as wide as the strip, and the page itself does not scroll sideways
  expect(await slides.nth(0).evaluate((x) => x.getBoundingClientRect().width <= x.parentElement!.clientWidth)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(412);
  await panel.getByRole('button', { name: 'fundamentals.duckdb' }).click();
  await expect(panel.getByRole('button', { name: 'fundamentals.duckdb' })).toHaveAttribute('aria-pressed', 'true');

  // a wide screen keeps the diagram and never shows the strip
  await page.setViewportSize({ width: 1187, height: 900 });
  await expect(panel.locator('[data-rc="phone-flow"]')).toBeHidden();
  await expect(panel.locator('.rc-flowwrap')).toBeVisible();
});

test('board DuckDB flow: the store DuckDB and the provider call a board file is made from, in the same drawing', async ({ page }) => {
  await page.route('**/api/v1/proxy/api/settings/flow', (route) => route.fulfill({ json: FLOW }));
  await page.setViewportSize({ width: 1187, height: 900 });
  await page.goto('/?view=settings&page=data');
  const flow = page.locator('[data-rc="settings-board-flow"]');
  await expect(flow.locator('svg text.fh')).toHaveText(['Made from', 'Board DuckDB · ▸ opens its tables', 'Board']);
  await expect(flow.locator('svg text.grph')).toContainText(['Store DuckDB', 'Provider call']);
  await expect(flow.locator('.flow-hb[data-file="swing.duckdb"]')).toContainText('1.2 GB');
  await expect(flow.locator('.rc-flow-about').first()).toContainText("from the board's code, not from a call log");
  await expect(flow.locator('path.flow-edge.read')).toHaveAttribute('stroke-dasharray', '3 4'); // 13F reads Swing's file
  // the box is as tall as the drawing, no empty half
  expect(await flow.locator('.rc-flow-body').evaluate((box) => box.scrollHeight <= box.clientHeight && box.clientHeight < 400)).toBe(true);
  await flow.locator('[data-node="file:swing.duckdb"] > rect.box').click();
  await expect(flow.locator('[data-node="src:Store DuckDB|prices.duckdb"]')).not.toHaveClass(/dim/);
  await expect(flow.locator('[data-node="src:Provider call|Unusual Whales"]')).not.toHaveClass(/dim/);
  await expect(flow.locator('[data-node="bd:Swing"]')).not.toHaveClass(/dim/);
});

test('data flow: a dashboard that is building and does not answer reads "Upstream down: dashboard"', async ({ page }) => {
  // the door cuts a wedged upstream at its own limit and answers 504; the delay stands for that wait
  await page.route('**/api/v1/proxy/api/settings/flow', async (route) => {
    await new Promise((done) => setTimeout(done, 1_500));
    await route.fulfill({ status: 504, json: { detail: 'the dashboard did not answer' } });
  });
  await page.goto('/?view=settings&page=data');
  const flow = page.locator('[data-rc="settings-flow"]');
  await expect(flow.locator('[data-rc="skeleton"]')).toBeVisible(); // waiting is shown, and the lookup above still works
  await expect(page.locator('[data-rc="settings-lookup"]').getByLabel('Ticker')).toBeEditable();
  await expect(flow.locator('[data-rc="notice"]')).toContainText('Upstream down: dashboard');
});

test('LLM writers: one row a job with its main and backup model, and a paid backup asks first', async ({ page }) => {
  const writers = [
    { provider: 'evren', label: 'EVREN (no fee)', models: ['evren-deepseek-v4.1-flash', 'evren-deepseek-v4.1-flash-nothink'], paid: false, available: true, missing: null, selectable: true },
    { provider: 'deepseek', label: 'DeepSeek API (paid, off-peak)', models: ['deepseek-v4-flash', 'deepseek-v4-flash-think'], paid: true, available: true, missing: null, selectable: true },
  ];
  const job = (id: string, label: string, more: object) => ({
    job: id, label, where: 'Value Chain', provider: 'evren', model: 'evren-deepseek-v4.1-flash', paid: false, writers, writer_key: `${id}_WRITER`, model_key: `${id}_MODEL`,
    backup_provider: 'none', backup_model: 'none', backup_paid: false, ...more,
  });
  const jobs = [
    job('PROFILES', 'Company profiles', { backup_writers: [], no_backup: 'written by the SEC job' }),
    job('NEWS', 'News · headline sentiment', { backup_writers: ['evren', 'deepseek'], backup_writer_key: 'NEWS_BACKUP_WRITER', backup_model_key: 'NEWS_BACKUP_MODEL', no_backup: '' }),
  ];
  const sent: unknown[] = [];
  await page.route('**/api/v1/proxy/api/settings/llm-writers', (route) => route.fulfill({ json: { ok: true, jobs } }));
  await page.route('**/api/v1/proxy/api/settings/llm-writers/save', (route) => {
    sent.push(route.request().postDataJSON());
    return sent.length === 1
      ? route.fulfill({ status: 400, json: { ok: false, errors: ['confirm the paid writer first: x'], paid: 'News may use DeepSeek API' } })
      : route.fulfill({ json: { ok: true, jobs: [jobs[0], { ...jobs[1], backup_provider: 'deepseek', backup_model: 'deepseek-v4-flash', backup_paid: true }] } });
  });
  await page.setViewportSize({ width: 1187, height: 900 });
  await page.goto('/?view=settings&page=data');
  const box = page.locator('[data-rc="settings-llm"]');
  await expect(box.getByRole('table')).toContainText('Company profiles');
  await expect(box.getByRole('table')).toContainText('evren-deepseek-v4.1-flash');
  await expect(box.getByRole('table')).toContainText('none · written by the SEC job');
  await expect(box.getByLabel('Company profiles: backup provider')).toHaveCount(0);

  const feeX = async () => (await box.getByRole('columnheader', { name: 'Fee' }).boundingBox())!.x;
  const before = await feeX();
  await box.getByLabel('News · headline sentiment: backup provider').selectOption('deepseek');
  await expect(box.getByLabel('News · headline sentiment: backup model')).toHaveValue('deepseek-v4-flash');
  await expect(box.getByRole('table')).toContainText('backup paid · off-peak');
  expect(Math.abs((await feeX()) - before)).toBeLessThan(1); // the backup's model menu moves no column
  await box.locator('[data-rc="llm-save-press"]').click();
  await expect(page.getByRole('dialog')).toContainText('News may use DeepSeek API');
  await page.locator('[data-rc="llm-confirm-paid"]').click();
  await expect(box.locator('[data-rc="llm-note"]')).toContainText('Saved');
  const changes = { NEWS_BACKUP_WRITER: 'deepseek', NEWS_BACKUP_MODEL: 'deepseek-v4-flash' };
  expect(sent).toEqual([{ changes, confirm_paid: false }, { changes, confirm_paid: true }]);
  const wide = box.getByRole('table');
  expect(await wide.evaluate((x) => x.scrollWidth <= x.clientWidth)).toBe(true);

  // on a phone the table stacks, one labelled line a value: it never scrolls sideways
  await page.setViewportSize({ width: 412, height: 900 });
  const table = box.getByRole('table');
  expect(await table.evaluate((x) => x.scrollWidth <= x.clientWidth)).toBe(true);
  await expect(table.getByRole('cell').first()).toHaveAttribute('data-label', /.+/);
});

test('the lower Database parts: folded, read-only, a failed part says so in its own place (#2190)', async ({ page }) => {
  const need = (n: string, kind: string, state: string) => ({
    need: n, kind, table: 'price_bar_daily', dataset: 'alpaca/bars', day_column: 'day', max_lag: 1, unit: 'sessions',
    ask_param: 'tickers', ask_required: true, declared: ['Fundamentals'], planned: ['Swing'], state, newest_day: '2026-12-12',
    lag: state === 'stale' ? 3 : 0, rows: 1200, keys: 40, error: null,
  });
  await page.route('**/api/v1/proxy/api/settings/needs', (route) =>
    route.fulfill({ json: { ok: true, read_at: '12:00', counts: { fresh: 1, stale: 1 }, readers_error: null,
      catalog: [need('prices.daily', 'prices', 'fresh'), need('market.series', 'market', 'stale')],
      routes: [{ method: 'GET', path: '/needs', what: 'The catalog as JSON.' }], built_at: '2026-12-13T11:00:00+00:00' } }));
  await page.route('**/api/v1/proxy/api/settings/board-inputs', (route) =>
    route.fulfill({ status: 503, json: { ok: false, error: 'OSError: locked' } }));
  await page.setViewportSize({ width: 1187, height: 900 });
  await page.goto('/?view=settings&page=data');

  const catalog = page.locator('[data-rc="settings-needs"]');
  await expect(catalog.locator('[data-rc="more-count"]')).toHaveText('2 needs · 1 fresh · 1 stale');
  await catalog.locator('summary').first().click();
  // the group with a stale need leads and is open; the fresh one is closed
  const groups = catalog.locator('[data-rc="need-group"]');
  await expect(groups).toHaveCount(2);
  await expect(groups.nth(0)).toHaveAttribute('data-file', 'market');
  await expect(groups.nth(0)).toHaveAttribute('open', '');
  await expect(groups.nth(1)).not.toHaveAttribute('open', '');
  await expect(groups.nth(0).locator('[data-need="market.series"]')).toContainText('3 sessions behind');

  await expect(page.locator('[data-rc="settings-routes"] [data-rc="more-count"]')).toHaveText('1 routes · read-only');
  await expect(page.locator('[data-rc="settings-board-inputs"] [data-rc="notice"]')).toContainText('Board inputs could not be read.');
  // nothing on these parts sends anything
  await expect(page.locator('[data-rc="settings-needs"] button, [data-rc="settings-board-inputs"] button')).toHaveCount(0);
});

for (const fillOn of [false, true]) {
test(`under the Fetch/Health frame: the universe, Apply, and the fills ${fillOn ? 'on' : 'off'} as the server says (#2190)`, async ({ page }) => {
  await page.route(/:3000\//, (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<p>grafana</p>' }));
  const sets = [
    { key: 'A', label: 'A · operating', tier: 'A', words: 'listed', offered: true, n: 5345, on: true },
    { key: 'E', label: 'B · ETF + CEF', tier: 'B', words: 'funds', offered: true, n: 728, on: true },
    { key: 'R', label: 'B · the rest', tier: 'B', words: 'other', offered: true, n: 1567, on: true },
    { key: 'C', label: 'C · over the counter', tier: 'C', words: 'otc', offered: false, n: 10, on: false },
  ];
  const posted: { url: string; body: unknown; panel: string | null; method: string }[] = [];
  await page.route('**/api/v1/proxy/api/build/request/**', (route) => {
    const r = route.request();
    posted.push({ url: r.url(), body: r.postDataJSON(), panel: r.headers()['x-rc-panel'] ?? null, method: r.method() });
    return route.fulfill({ status: 202, json: { id: 1 } });
  });
  await page.route('**/api/v1/proxy/api/settings/fetch-extras', (route) =>
    route.fulfill({ json: { ok: true, read_at: '2026-12-13T11:00:00+00:00', today: '2026-12-13', fill_enabled: fillOn,
      fill_off_why: 'off until your word: no fill starts before it (RC_FILL_ENABLED is not set on this server)',
      universe: { sets, include: [{ key: 'anchors', words: 'the benchmarks', on: true }], size: 7640, total: 7650, as_of: '2026-12-12', filled: 7000,
        funnel: null, tickers: { E: ['SPY'], R: ['ZZZ'] } },
      spine: { cadence: 'daily', checked_on: '2026-12-13' }, identity: null, my_universe: null,
      files: [{ name: 'prices', color: null, datasets: [
        { dataset: 'alpaca/bars', providers: ['Alpaca'], calendar: true,
          fill: { cells: sets.filter((s) => s.offered).map((s) => ({ key: s.key, label: s.label, n: s.n, picked: true })), why: null, calendar: true } },
        { dataset: 'fmp/profile', providers: ['FMP'], calendar: false,
          fill: { cells: sets.filter((s) => s.offered).map((s) => ({ key: s.key, label: s.label, n: s.n, picked: true })), why: null } }] }],
      calendars: { 'alpaca-bars': { dataset: 'alpaca/bars', provider: 'Alpaca', first: 'first bar 2016', from: '2026-11-02', groups: true, page: 10000,
        names_per_session: { '2026-12-01': { A: 5345, E: 728, R: 1567 } }, sets: [{ k: 'A', label: 'A · operating', n: 5345 }], cap: null, used: 0 } } } }));
  await page.setViewportSize({ width: 1187, height: 900 });
  await page.goto('/?view=settings&page=health');

  const box = page.locator('[data-rc="settings-fetch-extras"]');
  await expect(box.locator('[data-rc="fx-applied"]')).toHaveText('A · operating + B · ETF + CEF + B · the rest · 7,640 names');
  // every set is written whole on its chip (VD11), the one that is not offered too
  await expect(box.locator('.rc-fx-useg')).toHaveCount(4);
  expect(await box.locator('.rc-fx-useg, .rc-fx-uw').evaluateAll((all) => all.filter((x) => x.scrollWidth > x.clientWidth + 1).map((x) => x.textContent))).toEqual([]);
  // a draft, then Apply: kept in this browser under v1's key
  await box.locator('.rc-fx-useg[data-tier="R"]').click();
  await expect(box.locator('[data-rc="fx-draft"]')).toContainText('Draft:');
  await box.locator('[data-rc="fx-apply"]').click();
  await expect(box.locator('[data-rc="fx-applied"]')).toHaveText('A · operating + B · ETF + CEF · 6,073 names');
  expect(await page.evaluate(() => localStorage.getItem('rc-ctl-universe'))).toBe('{"sets":["A","E"],"include":["anchors"]}');

  // Fill follows the server's switch: off, its cells are drawn and cannot be pressed
  await box.locator('[data-rc="fx-file"] summary').click();
  const fill = box.locator('[data-dataset="fmp/profile"] [data-rc="fx-fill"]').first();
  if (fillOn) await expect(fill).toBeEnabled();
  else await expect(fill).toBeDisabled();
  // a calendar cell opens the calendar with that set; a range picked with sessions to fill (2026 twice: start, end)
  await box.locator('[data-dataset="alpaca/bars"] .rc-fx-fc').first().click();
  await expect(box.locator('[data-rc="fx-calendar"]')).toBeVisible();
  const year = box.locator('[data-rc="fx-calendar"] .rc-fx-day').first();
  await year.click();
  await year.click();
  await expect(box.locator('[data-rc="fx-calendar"]')).toContainText('What a fill would fetch · 2 Nov 2026 → 12 Dec 2026');
  const range = box.locator('[data-rc="fx-fill-range"]');
  if (!fillOn) {
    // the switch is the only thing in the way: the range is picked and has days to fill
    await expect(range).toBeDisabled();
    expect(posted).toEqual([]);
    return;
  }
  await range.click();
  await expect.poll(() => posted.length).toBe(1);
  expect(posted[0].url).toMatch(/\/api\/v1\/proxy\/api\/build\/request\/alpaca\/bars$/);
  expect(posted[0].method).toBe('POST');
  expect(posted[0].panel).toBe('v2');
  expect(posted[0].body).toEqual({ tiers: ['A'], names: [], include: ['anchors'], backfill_from: '2026-11-02', backfill_to: '2026-12-12' });
});
}
