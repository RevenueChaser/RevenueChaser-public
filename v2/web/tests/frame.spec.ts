/** The browser tier of the `web` CI job: the frame and the renderers at avo's two widths, light and dark.
 *
 * 1187 px is his laptop and 1884 px his extra screen (design contract §5.1, measured 12 Nov 2026). There is no
 * 412 px round: the phone view **is** the Android app (contract §5.1), and a page opened on a phone only has to
 * stay readable, which the last test checks as a floor rather than as a design.
 *
 * The clock and every age are pinned through `?now=`, so a screenshot of the same build is the same picture.
 */
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test, type Page } from '@playwright/test';

const WIDTHS = [1187, 1884] as const;
const THEMES = ['dark', 'light'] as const;
const SHOTS = process.env.RC_SHOTS_DIR ?? join(import.meta.dirname, '..', 'shots');
const NOW = '2026-11-21T23:20:00Z';

async function openAt(page: Page, theme: (typeof THEMES)[number], width: number, view = '') {
  await page.addInitScript((choice) => {
    try {
      if (choice === 'light') window.localStorage.setItem('rc-theme', 'light');
      else window.localStorage.removeItem('rc-theme');
    } catch {
      // a browser without site data: the page is dark, which is the default anyway
    }
  }, theme);
  await page.setViewportSize({ width, height: 900 });
  await page.goto(`/?now=${NOW}${view || '&view=frame'}`);
  await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
}

async function pageOverflow(page: Page): Promise<number> {
  return page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
}

for (const width of WIDTHS) {
  for (const theme of THEMES) {
    test(`the frame renders at ${width} px in ${theme}`, async ({ page }) => {
      await openAt(page, theme, width);

      // The frame rows design contract §6 keeps.
      for (const part of ['shell', 'app-bar', 'command-box', 'screen-toolbar', 'work-area', 'status-bar', 'ask-bubble']) {
        await expect(page.locator(`[data-rc="${part}"]`)).toBeVisible();
      }
      // No board tab row on top: the left rail lists the boards (avo 12 Dec 2026); the strip is for a board's own
      // sub-sections only.
      await expect(page.locator('[data-rc="board-tabs"]')).toHaveCount(0);
      // The ticker tape is off: our data is hourly and a moving tape would lie (contract §6).
      await expect(page.locator('[data-rc="ticker-tape"]')).toHaveCount(0);

      // The shell: a 64 px rail below 1440 px, an 84 px one from 1440 px (contract §5.1).
      const rail = await page.locator('[data-rc="sidebar"]').boundingBox();
      expect(Math.round(rail?.width ?? 0)).toBe(width < 1440 ? 64 : 84);

      expect(await pageOverflow(page)).toBeLessThanOrEqual(0);

      mkdirSync(SHOTS, { recursive: true });
      await page.screenshot({ path: join(SHOTS, `frame-${width}-${theme}.png`), fullPage: true });
    });

    test(`the states gallery renders at ${width} px in ${theme}`, async ({ page }) => {
      await openAt(page, theme, width, '&view=states');
      await expect(page.locator('[data-rc="state-gallery"]')).toBeVisible();
      // Contract §8: every row of the state table is on this page.
      await expect(page.locator('[data-state]')).toHaveCount(10);
      expect(await pageOverflow(page)).toBeLessThanOrEqual(0);
      mkdirSync(SHOTS, { recursive: true });
      await page.screenshot({ path: join(SHOTS, `states-${width}-${theme}.png`), fullPage: true });
    });
  }
}

test('the panels and the renderers are drawn, with the footer line and the real chart', async ({ page }) => {
  await openAt(page, 'dark', 1884);

  // The panel's four parts, and the footer in the contract's own order (§7).
  await expect(page.locator('[data-rc="panel"]').first()).toBeVisible();
  await expect(page.locator('[data-rc="panel-footer"]').first()).toContainText('as of');
  await expect(page.locator('[data-rc="table"]').first()).toBeVisible();
  await expect(page.locator('[data-rc="tile"]').first()).toBeVisible();
  await expect(page.locator('[data-rc="judgement-card"]').first()).toBeVisible();

  // uPlot really drew: a canvas inside the chart block, and the legend names both series (§10).
  const chart = page.locator('[data-rc="chart-block"]').first();
  await expect(chart.locator('canvas')).toHaveCount(1);
  await expect(chart.locator('.rc-legend-name')).toHaveCount(2);
  await expect(chart.locator('[data-rc="chart-method"]')).toContainText('sample ramp');

  // Every panel admits its sample data rather than looking live (§12).
  const panels = await page.locator('[data-rc="panel"]').count();
  expect(await page.locator('[data-rc="banner"]').count()).toBe(panels);
});

test('the price cell puts 1D and 1W under the price, divided at the column centre', async ({ page }) => {
  await openAt(page, 'dark', 1187);
  const cell = page.locator('[data-rc="price-cell"]').first();
  const box = await cell.boundingBox();
  const split = await cell.locator('.rc-price-split').boundingBox();
  // The divider stands at the cell's own midpoint (avo, 21 Nov 2026 16:42), within a pixel of rounding.
  const cellCentre = (box?.x ?? 0) + (box?.width ?? 0) / 2;
  const splitCentre = (split?.x ?? 0) + (split?.width ?? 0) / 2;
  expect(Math.abs(cellCentre - splitCentre)).toBeLessThanOrEqual(1.5);
  // 1D sits above the price's line, 1W below none: both changes are under the value, not beside it.
  const value = await cell.locator('.rc-price-value').boundingBox();
  expect((split?.y ?? 0)).toBeGreaterThan((value?.y ?? 0));
});

test('sorting a column reorders the rows and travels in the URL', async ({ page }) => {
  await openAt(page, 'dark', 1884);
  await page.getByRole('button', { name: 'Sort by Volume' }).click();
  await expect(page).toHaveURL(/sort=volume&dir=desc/);
  const first = page.locator('.rc-tr:not(.rc-tr-head)').first();
  await expect(first).toContainText('SPDR S&P 500');
  await page.getByRole('button', { name: 'Sort by Volume' }).click();
  await expect(page).toHaveURL(/sort=volume&dir=asc/);
  // The sample layout's smallest volume is Microsoft's 21,880,000; ISRG has none and stays at the bottom.
  await expect(page.locator('.rc-tr:not(.rc-tr-head)').first()).toContainText('Microsoft');
  await expect(page.locator('.rc-tr:not(.rc-tr-head)').last()).toContainText('Intuitive');
});

test('every control is 44 px, apart from the exceptions the contract names', async ({ page }) => {
  await openAt(page, 'dark', 1187);
  const small = await page.evaluate(() => {
    const out: string[] = [];
    for (const element of document.querySelectorAll('button, summary, input, [role="menuitem"], [role="menuitemcheckbox"]')) {
      // Contract §5.1's two exceptions: the symbol tile's drawing (its hit area carries the target) and the
      // secondary sort targets inside one header cell.
      if (element.closest('.rc-th-sub') !== null || element.classList.contains('rc-th-sub')) continue;
      const box = element.getBoundingClientRect();
      if (box.width === 0 && box.height === 0) continue;
      // The third (avo's card D8 = A): a toolbar's or filter strip's controls are 28 px.
      // The fourth: a group's name in the rail is 28 px.
      // The symbol tile's hit area is its row's height (§9.1), and the row follows the density step (contract 7).
      const row = element.classList.contains('rc-symbol-hit') ? element.closest('.rc-tr') : null;
      const floor = row !== null ? row.getBoundingClientRect().height : element.closest('.rc-toolbar, .rc-filter-bar, .rc-sidebar-header') !== null ? 28 : 44;
      if (box.height < floor) out.push(`${element.className || element.tagName}: ${box.height.toFixed(1)}px`);
    }
    return out;
  });
  expect(small).toEqual([]);
});

test('the symbol tile is 26 px drawn and at least a row high to hit', async ({ page }) => {
  await openAt(page, 'dark', 1187);
  const tile = await page.locator('.rc-symbol-tile').first().boundingBox();
  expect(Math.round(tile?.width ?? 0)).toBe(26);
  expect(Math.round(tile?.height ?? 0)).toBe(26);
  const hit = await page.locator('[data-rc="symbol-tile"]').first().boundingBox();
  // At least the row's height: 36 px at the default Normal step (contract_version 7, #2187).
  const row = await page.locator('[data-rc="symbol-tile"]').first().locator('xpath=ancestor::*[contains(@class,"rc-tr")][1]').boundingBox();
  expect(hit?.height ?? 0).toBeGreaterThanOrEqual(Math.floor(row?.height ?? 44));
  // The separate watch-list box of the old dashboard does not exist in v2 (contract §9.1).
  await expect(page.locator('[data-rc="bookmark"]')).toHaveCount(0);
});

test('the self-hosted Inter is the family the page actually paints with', async ({ page }) => {
  await openAt(page, 'dark', 1187);
  await page.evaluate(async () => {
    await document.fonts.ready;
  });
  const loaded = await page.evaluate(() =>
    [...document.fonts].map((face) => `${face.family}:${face.status}`),
  );
  // Not every face: the one for extended Latin letters loads only when such a letter is drawn.
  expect(loaded).toContain('Inter:loaded');
  // No font host is contacted (contract §3): every request stays on this origin.
  const external = await page.evaluate(() =>
    performance.getEntriesByType('resource').map((entry) => entry.name).filter((name) => !name.startsWith(location.origin)),
  );
  expect(external).toEqual([]);
});

test('a phone-width page stays readable, which is the floor and not a design round', async ({ page }) => {
  await openAt(page, 'dark', 412);
  await expect(page.locator('[data-rc="shell"]')).toBeVisible();
  expect(await pageOverflow(page)).toBeLessThanOrEqual(0);
  // No screenshot: contract §5.1 — no v2 web screen is drawn, shot or approved at a phone width.
});

test('Welcome draws its twenty panels on a drag grid, and says so when the door is away', async ({ page }) => {
  // CI has no door: every widget must land in its own "upstream down" notice, never a spinner that never ends
  // (contract §8), and the frame must still fit 1187 px.
  await openAt(page, 'light', 1187, '&view=dashboard');
  await expect(page.locator('[data-rc="dashboard"]')).toBeVisible();
  // The five panels of the day, six board slices, the derivatives stress block (#64), the seven macro widgets (#1820, #1834 N7) and the price history (#1762).
  await expect(page.locator('[data-widget]')).toHaveCount(20);
  await expect(page.locator('[data-widget] [data-rc="notice"]')).toHaveCount(20);
  await expect(page.locator('[data-rc="status-cost"]')).toHaveCount(4);
  expect(await pageOverflow(page)).toBeLessThanOrEqual(0);
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: join(SHOTS, 'dashboard-1187-light-no-door.png'), fullPage: true });
});

test('the Dashboard grid fills the 1884 px work area and is one column at 411 px (#1812)', async ({ page }) => {
  await openAt(page, 'light', 1884, '&view=dashboard');
  await expect(page.locator('[data-widget]')).toHaveCount(20);
  const work = await page.locator('[data-rc="work-area"]').boundingBox();
  const grid = await page.locator('[data-rc="dashboard"]').boundingBox();
  // The work area's padding aside, the grid takes all of it, not one of the two columns of `.rc-work-panels`.
  expect((grid?.width ?? 0) / (work?.width ?? 1)).toBeGreaterThan(0.95);
  mkdirSync(SHOTS, { recursive: true });
  await page.screenshot({ path: join(SHOTS, 'dashboard-1884-light-no-door.png'), fullPage: true });

  await openAt(page, 'light', 411, '&view=dashboard');
  await expect(page.locator('[data-widget]')).toHaveCount(20);
  // The grid measures its width after mount and its items move there with a 200 ms transition: wait for one column.
  const lefts = () => page.locator('[data-widget]').evaluateAll((items) =>
    new Set(items.map((item) => Math.round(item.getBoundingClientRect().left))).size);
  await expect.poll(lefts, { timeout: 5_000 }).toBe(1);
  await page.waitForTimeout(400);
  const boxes = await page.locator('[data-widget]').evaluateAll((items) =>
    items.map((item) => item.getBoundingClientRect()).map((r) => ({ left: r.left, top: r.top, bottom: r.bottom })),
  );
  // One column: every widget starts at the same left edge and none overlaps the next one down.
  expect(new Set(boxes.map((box) => Math.round(box.left))).size).toBe(1);
  const byTop = [...boxes].sort((a, b) => a.top - b.top);
  for (let i = 1; i < byTop.length; i++) expect(byTop[i].top).toBeGreaterThanOrEqual(byTop[i - 1].bottom - 1);
  expect(await pageOverflow(page)).toBeLessThanOrEqual(0);
});

test('ADD takes panels off the Dashboard, a reload keeps them off, and ticks put them back in place in any order (#2198)', async ({ page }) => {
  await openAt(page, 'light', 1187, '&view=dashboard');
  await expect(page.locator('[data-widget]').first()).toBeVisible();
  const all = await page.locator('[data-widget]').count();
  const tops = () => page.locator('[data-widget]').evaluateAll((items) =>
    Object.fromEntries(items.map((item) => [item.getAttribute('data-widget'), Math.round(item.getBoundingClientRect().top + window.scrollY)])));
  await page.waitForTimeout(400); // the grid's 200 ms move after it measures its width
  const before = await tops();
  const add = page.locator('[data-rc="add-menu"]');
  const toggle = (name: string) => add.getByRole('menuitemcheckbox', { name }).click();
  await add.locator('summary').click();
  // First hidden, first back: the order that lost its place when the closed-up grid was stored.
  for (const name of ['Boards at a glance', 'Market breadth']) await toggle(name);
  await expect(page.locator('[data-widget]')).toHaveCount(all - 2);
  await expect.poll(async () => (await tops())['macro-vix']).toBe(before['macro-breadth']);
  expect(await pageOverflow(page)).toBeLessThanOrEqual(0);

  await page.reload();
  await expect(page.locator('[data-widget]')).toHaveCount(all - 2);
  await add.locator('summary').click();
  for (const name of ['Boards at a glance', 'Market breadth']) await toggle(name);
  await expect(page.locator('[data-widget]')).toHaveCount(all);
  await expect.poll(tops, { timeout: 5_000 }).toEqual(before);
  // Every panel off is a card with the way back, not an empty page; the status line counts what is on screen.
  for (const item of await add.getByRole('menuitemcheckbox').all()) await item.click();
  await expect(page.locator('[data-widget]')).toHaveCount(0);
  await expect(page.locator('[data-rc="status-bar"]')).toContainText('0 of 0 panels');
  await page.locator('[data-rc="next-step-card"] button').click();
  await expect.poll(tops, { timeout: 5_000 }).toEqual(before);
});

test('a panel that was off during a drag comes back in its own place, and the drag is kept (#2198)', async ({ page }) => {
  await openAt(page, 'light', 1187, '&view=dashboard');
  await expect(page.locator('[data-widget]').first()).toBeVisible();
  const box = (id: string) => page.locator(`[data-widget="${id}"]`).evaluate((item) => {
    const at = item.getBoundingClientRect();
    return [Math.round(at.x), Math.round(at.y + window.scrollY)];
  });
  await page.waitForTimeout(400);
  const [breadth, beside] = [await box('macro-breadth'), await box('macro-risk')];
  const add = page.locator('[data-rc="add-menu"]');
  const toggle = async () => {
    await add.locator('summary').click();
    await add.getByRole('menuitemcheckbox', { name: 'Market breadth' }).click();
    await page.keyboard.press('Escape');
    await page.waitForTimeout(400);
  };
  await toggle();
  // The mouse reaches only what is on the screen, and these panels stand under the day's.
  await page.locator('[data-widget="macro-vix"]').evaluate((item) => item.scrollIntoView({ block: 'center' }));
  const title = (await page.locator('[data-widget="macro-vix"] .rc-panel-title').boundingBox())!;
  await page.mouse.move(title.x + 5, title.y + 5);
  await page.mouse.down();
  await page.mouse.move(title.x + 300, title.y + 30, { steps: 8 });
  await page.mouse.move(title.x + 600, title.y + 30, { steps: 8 });
  await page.mouse.up();
  await page.waitForTimeout(400);
  await toggle();
  expect(await box('macro-breadth')).toEqual(breadth);
  expect(await box('macro-vix')).toEqual(beside);
  // The panel he dropped onto went under it, as the grid does without a hidden panel.
  expect((await box('macro-risk'))[1]).toBeGreaterThan(beside[1]);
});
