/** The browser tier for the Fundamentals screener (plan step 6): F7, F8 and F9 of the plan's acceptance table, at
 * 412, 1187 and 1884 px, against a mocked door.
 *
 * The door is mocked at the HTTP boundary: the envelope is the unit tier's sample (`src/screener/fundamentals.sample.json`)
 * carrying real rows of a live run (`tests/fixtures/fundamentals-real.json`, no ETFs) with its main list repeated to 300 rows,
 * so the windowed list (over 200 rows, rule R4) is what is measured. The head part is the APK's invented
 * `fund-head` fixture (problems included), so F9 is measured under a full SCAN panel, not an empty one; the
 * countries part answers 404.
 *
 * The screenshots are CI evidence only, never the web review (plan G23, `rules.md` section 5). Light theme.
 */
import { mkdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

const SHOTS = process.env.RC_SHOTS_DIR ?? join(import.meta.dirname, '..', 'shots');
const SAMPLE = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'screener', 'fundamentals.sample.json'), 'utf8'));
const REAL = JSON.parse(readFileSync(join(import.meta.dirname, 'fixtures', 'fundamentals-real.json'), 'utf8'));
const DATA = { rows: REAL.rows, turnaround: REAL.turnaround, turnaround_pool: REAL.turnaround_pool, long_term: SAMPLE.data.long_term };
const MAIN_ROWS = 300;
const HEAD = readFileSync(
  join(import.meta.dirname, '..', '..', 'android', 'app', 'src', 'test', 'resources', 'fixtures', 'fund-head.json'),
  'utf8',
);

/** The real rows, repeated with a numbered ticker until the main list has `MAIN_ROWS`. */
function envelope() {
  const base = DATA.rows as Array<Record<string, unknown>>;
  const rows = Array.from({ length: MAIN_ROWS }, (_, i) => {
    const row = base[i % base.length];
    const round = Math.floor(i / base.length);
    return round === 0 ? row : { ...row, ticker: `${String(row.ticker)}${round}` };
  });
  // The widest name only at the very bottom: the columns must not move when the slice reaches it.
  rows[MAIN_ROWS - 1] = { ...rows[MAIN_ROWS - 1], name: 'Northwind Semiconductor Manufacturing Holdings Ltd' };
  return { ...SAMPLE, data: { ...DATA, rows } };
}

/** The viewport heights: avo's laptop as the frame spec opens it, and the phone viewport of contract §5.2. */
const VIEWPORTS = [
  { width: 412, height: 806 },
  { width: 1187, height: 900 },
  { width: 1884, height: 900 },
] as const;

async function openScreener(page: Page, width: number, height: number) {
  // `context.route` also reaches the hub's dedicated worker, which is where the envelope is fetched (R6).
  await page.context().route(/\/api\/v1\/boards\/module_fundamentals$/, (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(envelope()) }),
  );
  await page.context().route(/\/api\/v1\/boards\/module_fundamentals\/part\//, (route) => route.fulfill({ status: 404, body: '' }));
  // Registered later, so it is matched first (Playwright runs routes in reverse order of registration).
  await page.context().route(/\/api\/v1\/boards\/module_fundamentals\/part\/fund-head$/, (route) =>
    route.fulfill({ status: 200, contentType: 'application/json', body: HEAD }),
  );
  await page.context().route(/\/api\/v1\/proxy\/api\/watchlists$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ ok: true, lists: [{ id: 'core', name: 'Core', tickers: [String(DATA.rows[0].ticker)] }] }),
    }),
  );
  await page.addInitScript(() => {
    try {
      window.localStorage.setItem('rc-theme', 'light');
    } catch {
      // no site data: the page is dark, and the theme assertion below says so
    }
  });
  await page.setViewportSize({ width, height });
  await page.goto('/?view=board&board=module_fundamentals');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
  await expect(page.locator('[data-rc="table"]').first()).toBeVisible();
}

/** F7: the pane and the page carry no sideways scroll (`scrollWidth` equals `clientWidth`). */
async function sidewaysScroll(page: Page) {
  return page.evaluate(() => {
    const over = (el: Element | null) => (el === null ? null : el.scrollWidth - el.clientWidth);
    return { page: over(document.documentElement), pane: over(document.querySelector('[data-rc="work-area"]')) };
  });
}

/** F8: per column, every drawn row's cell has the head cell's left and right edge, and its figure sits where the
 * column's place says: the first columns (tile, ticker) left, the last right, the rest centred. Returns the worst
 * miss in px of each kind, so a failure prints how far off it is. */
async function gridMisses(page: Page) {
  return page.locator('[data-rc="table"] .rc-table-grid').first().evaluate((grid) => {
    const head = [...grid.querySelectorAll('.rc-tr-head > [role="columnheader"]')].map((c) => c.getBoundingClientRect());
    const rows = [...grid.querySelectorAll('.rc-tr:not(.rc-tr-head)')];
    const last = head.length - 1;
    let edge = 0;
    let align = 0;
    let cells = 0;
    // How far any cell sticks out of its fixed-height row (a clipped chip or second line), in px.
    let clip = 0;
    const offsets: number[][] = head.map(() => []);
    for (const row of rows) {
      const tds = [...row.querySelectorAll(':scope > [role="cell"]')];
      if (tds.length !== head.length) return { rows: rows.length, cells: -1, edge: Infinity, align: Infinity, clip: Infinity, widths: [] };
      const line = row.getBoundingClientRect();
      tds.forEach((td, i) => {
        const box = td.getBoundingClientRect();
        // What is drawn, not hit areas: the symbol tile's hit area is the row's height by design (contract §9.1).
        for (const part of td.querySelectorAll('[data-rc="chip"], .rc-td-figure, .rc-td-detail, [data-rc="price-cell"], .rc-symbol-tile')) {
          const r = part.getBoundingClientRect();
          if (r.height > 0) clip = Math.max(clip, line.top - r.top, r.bottom - line.bottom);
        }
        edge = Math.max(edge, Math.abs(box.left - head[i].left), Math.abs(box.right - head[i].right));
        const figure = td.firstElementChild?.getBoundingClientRect();
        if (figure === undefined || figure.width === 0) return;
        cells += 1;
        if (i <= 1) offsets[i].push(figure.left - box.left);
        else if (i === last) offsets[i].push(box.right - figure.right);
        else align = Math.max(align, Math.abs((figure.left + figure.right) / 2 - (box.left + box.right) / 2));
      });
    }
    // Left and right columns: the figure's distance from its edge is the same in every row.
    for (const list of offsets) if (list.length > 0) align = Math.max(align, Math.max(...list) - Math.min(...list));
    return { rows: rows.length, cells, edge, align, clip, widths: head.map((h) => h.width) };
  });
}

for (const { width, height } of VIEWPORTS) {
  test(`the Fundamentals screener at ${width} px: no sideways scroll (F7), its grid (F8), rows on the first screen (F9)`, async ({ page }) => {
    await openScreener(page, width, height);

    // F7 at every width.
    expect(await sidewaysScroll(page)).toEqual({ page: 0, pane: 0 });

    if (width === 412) {
      // The phone rule (contract §5.2): the table becomes stacked row cards, never a clipped grid.
      await expect(page.locator('[data-rc="table"] [data-rc="row-card"]').first()).toBeVisible();
      await expect(page.locator('[data-rc="table"] [role="table"]')).toHaveCount(0);
    } else {
      // Over 200 rows only the rows on screen are drawn (R4), and the head is there to sort them.
      await expect(page.locator('[data-rc="table"]').first()).toHaveAttribute('data-windowed', 'true');
      const drawn = await page.locator('[data-rc="table"] .rc-tr:not(.rc-tr-head)').count();
      expect(drawn).toBeGreaterThan(0);
      expect(drawn).toBeLessThan(MAIN_ROWS);

      // F8 on the first screen, then again at the bottom of the list, where the windowed slice is another one.
      const widths: number[][] = [];
      for (const where of ['top', 'bottom'] as const) {
        if (where === 'bottom') {
          await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
          await page.waitForTimeout(100);
        }
        const miss = await gridMisses(page);
        expect(miss.rows, `${where}: rows drawn`).toBeGreaterThan(0);
        expect(miss.cells, `${where}: every row has one cell per column`).toBeGreaterThan(0);
        expect(miss.edge, `${where}: column edges`).toBeLessThanOrEqual(0.5);
        expect(miss.align, `${where}: alignment by position`).toBeLessThanOrEqual(0.5);
        expect(miss.clip, `${where}: nothing clipped by its row`).toBeLessThanOrEqual(0.5);
        widths.push(miss.widths);
      }
      // The tracks hold while the slice moves: the bottom's widest name was sized in from the start.
      widths[1].forEach((w, i) => expect(Math.abs(w - widths[0][i]), `column ${i} width, top vs bottom`).toBeLessThanOrEqual(0.5));
      expect(await sidewaysScroll(page)).toEqual({ page: 0, pane: 0 });
      await page.evaluate(() => window.scrollTo(0, 0));
    }

    // F9 (CT `:419`): rows start on the first screen, at 1187 and 412 (1884 has more room than 1187).
    const first = width === 412 ? '[data-rc="table"] [data-rc="row-card"]' : '[data-rc="table"] .rc-tr:not(.rc-tr-head)';
    // Asked until it holds: after the scroll back up the windowed table draws its first rows on a later frame, and
    // until then its first drawn row is still one of the bottom's.
    await expect
      .poll(() => page.locator(first).first().evaluate((el) => el.getBoundingClientRect().top), { message: 'the first row starts above the fold' })
      .toBeLessThan(height);

    mkdirSync(SHOTS, { recursive: true });
    await page.screenshot({ path: join(SHOTS, `screener-fundamentals-${width}-light.png`), fullPage: true });
  });
}

test('the status bar carries rows, build, as-of and the cost (R10)', async ({ page }) => {
  await openScreener(page, 1187, 900);
  const bar = page.locator('[data-rc="status-bar"]');
  await expect(bar).toContainText(`${MAIN_ROWS} rows`);
  await expect(bar).toContainText('build sample00');
  await expect(bar).toContainText('as of');
  await expect(page.locator('[data-rc="status-cost"]')).toHaveCount(5);
});

test('the symbol tile opens the watch lists and wears the mark for a listed name (W11)', async ({ page }) => {
  await openScreener(page, 1187, 900);
  const listed = String(DATA.rows[0].ticker);
  const tile = page.locator(`[aria-label="${listed} — watch lists"]`).first();
  await expect(tile).toHaveAttribute('aria-pressed', 'true');
  await tile.click();
  await expect(page.locator('[data-rc="watchlist-sheet"] [role="menuitemcheckbox"]')).toHaveAttribute('aria-checked', 'true');
  // The tap is the tile's own: the row's detail rail does not open behind it.
  await expect(page.locator('[data-rc="detail-rail"]')).toHaveCount(0);
});

test('the toolbar buttons stand on one line and no column header is cut (VD1, VD7)', async ({ page }) => {
  await openScreener(page, 1187, 900);
  // A closed menu's own rows (ADD, LAYOUTS) still have a box in Chromium; they are not toolbar buttons.
  const middles = await page.locator('.rc-toolbar button:not(.rc-views-list button), .rc-toolbar summary').evaluateAll((all) =>
    all.map((el) => el.getBoundingClientRect()).filter((r) => r.height > 0).map((r) => r.top + r.height / 2));
  expect(middles.length).toBeGreaterThan(3);
  expect(Math.max(...middles) - Math.min(...middles)).toBeLessThanOrEqual(0.5);
  const cut = await page.locator('.rc-tr-head .rc-th-label').evaluateAll((all) =>
    all.filter((el) => el.scrollWidth > el.clientWidth).map((el) => el.textContent));
  expect(cut).toEqual([]);
});

/** A company's name may end in "…" (its title has it whole); nothing else in a row may. */
const cutFigures = (page: Page) =>
  page.locator('.rc-tr[data-clickable="true"]').evaluateAll((rows) =>
    rows.slice(0, 12).flatMap((row) => [...row.querySelectorAll('.rc-td')].slice(2).flatMap((td) =>
      [...td.querySelectorAll('.rc-td-figure, .rc-td-detail, .rc-price-value, .rc-price-w1, .rc-chip-label')].filter((el) => el.scrollWidth > el.clientWidth).map((el) => el.textContent))));

test('at 1187 px the list cuts no figure and no period line beside the Flags column', async ({ page }) => {
  await openScreener(page, 1187, 900);
  await expect(page.locator('.rc-tr-head')).toContainText('Flags');
  expect(await cutFigures(page)).toEqual([]);
});

test('beside the open detail rail some columns step aside and no figure of the others is cut (avo 23 Dec 2026)', async ({ page }) => {
  await openScreener(page, 1187, 900);
  const head = page.locator('.rc-tr-head');
  await page.locator('.rc-tr[data-clickable="true"]').first().click();
  await expect(head).not.toContainText('Period');
  await expect(head).toContainText('Rule of 40');
  await expect(page.locator('[data-rc="detail-rail"]')).toContainText('Period');
  expect(await cutFigures(page)).toEqual([]);
  await page.locator('[data-rc="detail-rail"]').getByRole('button', { name: 'Close' }).click();
  await expect(head).toContainText('Period');

  await page.getByText(/^Turnaround \d/).first().click();
  await expect(head).toContainText('FCF turns positive');
  await page.locator('.rc-tr[data-clickable="true"]').first().click();
  for (const gone of ['Sector', 'FCF turns positive', 'Margin +3 pts', 'Rule of 40 +10']) await expect(head).not.toContainText(gone);
  await expect(head).toContainText('Rule of 40 change');
  expect(await cutFigures(page)).toEqual([]);
});

test('a sort by a column that steps aside for the rail stays: the rows do not move under the click', async ({ page }) => {
  await openScreener(page, 1187, 900);
  const names = () => page.locator('.rc-tr[data-clickable="true"]').evaluateAll((rows) => rows.slice(0, 8).map((row) => row.querySelectorAll('.rc-td')[1].textContent));
  const before = await names();
  await page.getByRole('button', { name: 'Sort by FCF margin' }).click();
  await expect(page).toHaveURL(/sort=fcf_margin&dir=desc/);
  const sorted = await names();
  expect(sorted).not.toEqual(before);
  await page.locator('.rc-tr[data-clickable="true"]').first().click();
  await expect(page.locator('.rc-tr-head')).not.toContainText('FCF margin');
  expect(await names()).toEqual(sorted);
});

/** Swing Potential through the same screen (Swing plan step 4), over the unit tier's invented rows with the widest figures
 * the board can carry repeated to 300 rows. */
const SWING = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'screener', 'swing.sample.json'), 'utf8'));

async function openSwing(page: Page, width: number, height: number) {
  const base = SWING.envelope.data.rows as Array<Record<string, unknown>>;
  const rows = Array.from({ length: MAIN_ROWS }, (_, i) =>
    i < base.length ? base[i] : {
      ...base[0], ticker: `WDE${i}`, price: 1234.56, entry: 1234.56, stop: 1101.22, target: 1501.24, market_cap: 4.123e12,
      change_pct: 0.1012, change_1w: -0.1234, change_1m: -0.4567,
      ...(i % 7 === 0 ? { name: 'Northwind Semiconductor Manufacturing Holdings Ltd' } : {}),
    });
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.context().route(/\/api\/v1\/boards\/module_swing_potential$/, (route) => route.fulfill(json({ ...SWING.envelope, data: { rows } })));
  await page.context().route(/\/api\/v1\/boards\/module_swing_potential\/part\//, (route) => {
    const part = route.request().url().split('/part/')[1];
    const data = part === 'swing-head' ? SWING.head : SWING.parts[part];
    return route.fulfill(data === undefined ? { status: 404, body: '' } : json({ data }));
  });
  await page.context().route(/\/api\/v1\/proxy\/api\/watchlists$/, (route) => route.fulfill(json({ ok: true, lists: [] })));
  await page.setViewportSize({ width, height });
  await page.goto('/?view=board&board=module_swing_potential');
  await expect(page.locator('[data-rc="table"]').first()).toBeVisible();
}

for (const { width, height } of VIEWPORTS) {
  test(`the Swing Potential screener at ${width} px: no sideways scroll, its grid, nothing cut`, async ({ page }) => {
    await openSwing(page, width, height);
    expect(await sidewaysScroll(page)).toEqual({ page: 0, pane: 0 });
    if (width === 412) {
      await expect(page.locator('[data-rc="table"] [data-rc="row-card"]').first()).toBeVisible();
      return;
    }
    await expect(page.locator('.rc-tr-head')).toContainText('Stop · Entry · Target');
    const miss = await gridMisses(page);
    expect(miss.cells).toBeGreaterThan(0);
    expect(Math.max(miss.edge, miss.align, miss.clip)).toBeLessThanOrEqual(0.5);
    expect(await cutFigures(page)).toEqual([]);
    // Beside the open rail the levels, the cap, the RS and the R:R step aside; the rail shows them.
    await page.locator('.rc-tr[data-clickable="true"]').first().click();
    await expect(page.locator('[data-rc="detail-rail"]')).toContainText('Stop $37.16 · Entry $40.42 · Target $46.94');
    if (width === 1187) await expect(page.locator('.rc-tr-head')).not.toContainText('Stop · Entry · Target');
    expect(await cutFigures(page)).toEqual([]);
    expect(await sidewaysScroll(page)).toEqual({ page: 0, pane: 0 });
  });
}

test('the R:R slider of the rail moves the target by keyboard, one tenth a press (SW6)', async ({ page }) => {
  await openSwing(page, 1187, 900);
  await page.locator('.rc-tr[data-clickable="true"]').first().click();
  const rail = page.locator('[data-rc="detail-rail"]');
  await rail.locator('input[type="range"]').press('ArrowRight');
  await expect(rail.locator('[data-rc="levels-caption"]')).toContainText('R:R 2.1');
  await expect(rail.locator('[data-rc="levels"]')).toHaveText('Stop $37.16 · Entry $40.42 · Target $47.27');
});

/** Asymmetric Growth through the same screen (its plan, PR B), over the unit tier's invented cards with the widest figures
 * the board can carry repeated to 300 cards. */
const AG = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'screener', 'ag.sample.json'), 'utf8'));

async function openAsymmetricGrowth(page: Page, width: number, height: number) {
  const data = AG.envelope.data as { keys: string[]; columns: unknown[][] };
  const n = data.columns[0].length;
  const wide: Record<string, unknown> = { price: 1234.56, market_cap: 4.123e12, fcf: -123.45e9, gross_margin: -1.234, rev_growth: 12.345 };
  // The first six cards again and again: the seventh is the one the packing keeps whole.
  const columns = data.columns.map((column, j) => {
    const key = data.keys[j];
    return Array.from({ length: MAIN_ROWS }, (_, i) =>
      i < n ? column[i]
        : key === 'ticker' ? `WDE${i}`
          : key === 'name' && i % 7 === 0 ? 'Northwind Semiconductor Manufacturing Holdings Ltd'
            : wide[key] ?? column[i % 6]);
  });
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.context().route(/\/api\/v1\/boards\/module_asymmetric_growth$/, (route) => route.fulfill(json({ ...AG.envelope, data: { ...data, columns } })));
  await page.context().route(/\/api\/v1\/boards\/module_asymmetric_growth\/part\//, (route) => {
    const part = route.request().url().split('/part/')[1];
    const body = part === 'ag-head' ? AG.head : AG.parts[part];
    return route.fulfill(body === undefined ? { status: 404, body: '' } : json({ data: body }));
  });
  await page.context().route(/\/api\/v1\/proxy\/api\/watchlists$/, (route) => route.fulfill(json({ ok: true, lists: [] })));
  await page.setViewportSize({ width, height });
  await page.goto('/?view=board&board=module_asymmetric_growth');
  await expect(page.locator('[data-rc="table"]').first()).toBeVisible();
}

for (const { width, height } of VIEWPORTS) {
  test(`the Asymmetric Growth screener at ${width} px: no sideways scroll, its grid, nothing cut`, async ({ page }) => {
    await openAsymmetricGrowth(page, width, height);
    expect(await sidewaysScroll(page)).toEqual({ page: 0, pane: 0 });
    if (width === 412) {
      await expect(page.locator('[data-rc="table"] [data-rc="row-card"]').first()).toBeVisible();
      return;
    }
    await expect(page.locator('.rc-tr-head')).toContainText('Gross margin');
    const miss = await gridMisses(page);
    expect(miss.cells).toBeGreaterThan(0);
    expect(Math.max(miss.edge, miss.align, miss.clip)).toBeLessThanOrEqual(0.5);
    expect(await cutFigures(page)).toEqual([]);
    // Beside the open rail the cap, the margin, the cash flow and the runway step aside; the rail shows them.
    await page.locator('.rc-tr[data-clickable="true"]').first().click();
    await expect(page.locator('[data-rc="detail-rail"]')).toContainText('FY2026 vs FY2025');
    if (width === 1187) await expect(page.locator('.rc-tr-head')).not.toContainText('Gross margin');
    expect(await cutFigures(page)).toEqual([]);
    expect(await sidewaysScroll(page)).toEqual({ page: 0, pane: 0 });
  });
}

test('a threshold moved by keyboard counts the points again (AG3)', async ({ page }) => {
  await openAsymmetricGrowth(page, 1187, 900);
  const first = page.locator('.rc-tr[data-clickable="true"]').first();
  await expect(first).toContainText('3/3');
  await page.locator('[data-rc="thresholds"] > summary').click();
  const slider = page.locator('[data-rc="slider"]').filter({ hasText: 'Gross margin' });
  await slider.locator('summary').click();
  await slider.locator('input[type="range"]').press('End');
  await expect(slider.locator('[data-rc="slider-value"]')).toHaveText('100%');
  await expect(first).toContainText('2/3');
});

/** Lifecycle through the same screen (RC-public #65), over the unit tier's invented companies with the widest figures the board
 * can carry repeated to 300. */
const LIFECYCLE = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'screener', 'lifecycle.sample.json'), 'utf8'));

async function openLifecycle(page: Page, width: number, height: number) {
  const base = LIFECYCLE.envelope.data.rows as Array<Record<string, unknown>>;
  const rows = Array.from({ length: MAIN_ROWS }, (_, i) =>
    i < base.length ? base[i] : {
      ...base[i % base.length], ticker: `WDE${i}`, price: 1234.56, change_1d: 0.1012, change_1w: -0.1234, market_cap: 49.87e9,
      net_income: -12.34e9, share_change: 1.2345, fall_now: -0.9876, fall_trough: -0.9987, x_trough: 123.45, base_months: 180,
      ...(i % 7 === 0 ? { name: 'Northwind Semiconductor Manufacturing Holdings Ltd' } : {}),
    });
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.context().route(/\/api\/v1\/boards\/module_lifecycle$/, (route) => route.fulfill(json({ ...LIFECYCLE.envelope, data: { rows } })));
  await page.context().route(/\/api\/v1\/boards\/module_lifecycle\/part\/lifecycle-head$/, (route) => route.fulfill(json({ data: LIFECYCLE.head })));
  await page.context().route(/\/api\/v1\/proxy\/api\/watchlists$/, (route) => route.fulfill(json({ ok: true, lists: [] })));
  await page.setViewportSize({ width, height });
  await page.goto('/?view=board&board=module_lifecycle');
  await expect(page.locator('[data-rc="table"]').first()).toBeVisible();
}

for (const { width, height } of VIEWPORTS) {
  test(`the Lifecycle screener at ${width} px: no sideways scroll, its grid, nothing cut`, async ({ page }) => {
    await openLifecycle(page, width, height);
    await expect(page.locator('[data-rc="screener"]')).toContainText('A screen, not a tested buy signal.');
    expect(await sidewaysScroll(page)).toEqual({ page: 0, pane: 0 });
    if (width === 412) {
      await expect(page.locator('[data-rc="table"] [data-rc="row-card"]').first()).toBeVisible();
      return;
    }
    await expect(page.locator('.rc-tr-head')).toContainText('Shares 1Y');
    const miss = await gridMisses(page);
    expect(miss.cells).toBeGreaterThan(0);
    expect(Math.max(miss.edge, miss.align, miss.clip)).toBeLessThanOrEqual(0.5);
    expect(await cutFigures(page)).toEqual([]);
    // Beside the open rail the low, the profit, the shares and the cap step aside; the rail shows them.
    await page.locator('.rc-tr[data-clickable="true"]').first().click();
    await expect(page.locator('[data-rc="detail-rail"]')).toContainText('Peak $310.50 on 19 Nov 2021');
    if (width === 1187) await expect(page.locator('.rc-tr-head')).not.toContainText('Shares 1Y');
    expect(await cutFigures(page)).toEqual([]);
    expect(await sidewaysScroll(page)).toEqual({ page: 0, pane: 0 });
  });
}

/** Chart Setups through the same screen (RC-public #68), its invented companies with the widest figures repeated to 300 a list. */
const CHART_SETUPS = JSON.parse(readFileSync(join(import.meta.dirname, '..', 'src', 'screener', 'chartSetups.sample.json'), 'utf8'));

async function openChartSetups(page: Page, width: number, height: number) {
  const many = (base: Array<Record<string, unknown>>) => Array.from({ length: MAIN_ROWS }, (_, i) =>
    i < base.length ? base[i] : {
      ...base[i % base.length], ticker: `WDE${i}`, price: 1234.56, r1: 1.7712, r5: -0.1234, market_cap: 499.87e9, gap: 0.8437, volx: 1234.5,
      in_range: 1, r60_before: 12.3456, over21: 1.3123, le200: -0.1234, over200: 12.3456, atr14: 0.1234, high252: -0.9876,
      ...(i % 7 === 0 ? { name: 'Northwind Semiconductor Manufacturing Holdings Ltd' } : {}),
    });
  const { episodic_pivot, squeeze, ema200_touch } = CHART_SETUPS.envelope.data;
  const envelope = { ...CHART_SETUPS.envelope, data: { episodic_pivot: many(episodic_pivot), squeeze: many(squeeze), ema200_touch: many(ema200_touch) } };
  const json = (body: unknown) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  await page.context().route(/\/api\/v1\/boards\/module_chart_setups$/, (route) => route.fulfill(json(envelope)));
  await page.context().route(/\/api\/v1\/boards\/module_chart_setups\/part\/chart-setups-head$/, (route) => route.fulfill(json({ data: CHART_SETUPS.head })));
  await page.context().route(/\/api\/v1\/proxy\/api\/watchlists$/, (route) => route.fulfill(json({ ok: true, lists: [] })));
  await page.setViewportSize({ width, height });
  await page.goto('/?view=board&board=module_chart_setups');
  await expect(page.locator('[data-rc="table"]').first()).toBeVisible();
}

for (const { width, height } of VIEWPORTS) {
  test(`the Chart Setups screener at ${width} px: no sideways scroll, its grid, nothing cut`, async ({ page }) => {
    await openChartSetups(page, width, height);
    for (const [tab, last] of [['Episodic Pivot', '60 days before'], ['Squeeze', 'From 52-week high'], ['EMA 200 touch', 'From 52-week high']]) {
      await page.locator('.rc-segment', { hasText: tab }).click();
      await expect(page.locator('[data-rc="setup"]')).toContainText('Not measured');
      expect(await sidewaysScroll(page)).toEqual({ page: 0, pane: 0 });
      if (width === 412) {
        await expect(page.locator('[data-rc="table"] [data-rc="row-card"]').first()).toBeVisible();
        continue;
      }
      await expect(page.locator('.rc-tr-head')).toContainText(last);
      const miss = await gridMisses(page);
      expect(miss.cells).toBeGreaterThan(0);
      expect(Math.max(miss.edge, miss.align, miss.clip)).toBeLessThanOrEqual(0.5);
      expect(await cutFigures(page)).toEqual([]);
      await page.locator('.rc-tr[data-clickable="true"]').first().click();
      await expect(page.locator('[data-rc="detail-rail"]')).toContainText('52-week high');
      expect(await cutFigures(page)).toEqual([]);
      expect(await sidewaysScroll(page)).toEqual({ page: 0, pane: 0 });
    }
  });
}
