/** The browser tier for the Watch lists screen: 1187 x 800, light and dark, against a mocked door. Every symbol here is
 * invented. What only a laid-out page shows is read here (VD6, WL13); the rest is in `src/watchlists/*.test.*`.
 */
import { expect, test, type Page } from '@playwright/test';

const PRICE = [
  ['t', 'Symbol', null, 'sym'],
  ['last', 'Last', '$', 'num'],
  ['chgp', 'Chg%', null, 'pct'],
  ['cap', 'Mkt cap', '$', 'big'],
];
const row = (t: string, last: number) => ({ sym: `NASDAQ:${t}`, t, cov: 'us_equity', nm: `${t} Holdings`, why: null, last, chgp: 1.5, cap: last * 1e9 });
const PAYLOAD = {
  lists: [{ id: 'core', name: 'Core', symbols: 4, job: false, fed: '' }],
  list: { id: 'core', name: 'Core', description: 'Invented names', job: '', served: null },
  sections: [
    { id: 's1', name: 'Chips', rows: [row('ALFA', 180.5), row('BETX', 42.1), row('GAMX', 1240.33)] },
    { id: 's2', name: 'Later', rows: [row('DELX', 9.75)] },
  ],
  counts: { symbols: 4, sections: 2, unsupported: 0 },
  session: '2026-12-21',
  tabs: [{ key: 'price', label: 'Price' }],
  tab: 'price',
  asked: null,
};

async function open(page: Page, theme: 'light' | 'dark', payload: unknown = PAYLOAD, groups = 2) {
  const presses: { url: string; body: unknown }[] = [];
  await page.context().route(/\/api\//, (r) => {
    const request = r.request();
    if (request.method() === 'POST') presses.push({ url: request.url(), body: request.postDataJSON() });
    const list = /\/api\/watchlists\/[^/]+\//.test(request.url());
    return r.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(list ? { ok: true, payload, columns: { price: PRICE } } : { ok: true, lists: [{ id: 'core', name: 'Core', tickers: ['ALFA'] }], views: {} }),
    });
  });
  await page.addInitScript((t) => window.localStorage.setItem('rc-theme', t), theme);
  await page.setViewportSize({ width: 1187, height: 800 });
  await page.goto('/?view=watchlists&now=2026-12-22T12:00:00Z');
  await expect(page.locator('[data-rc="table-group"]')).toHaveCount(groups);
  return presses;
}

/** WCAG contrast of an element's text on the first painted background behind it. */
const contrast = (page: Page, selector: string) =>
  page.locator(selector).first().evaluate((el) => {
    const lum = (css: string) => {
      const [r, g, b] = (css.match(/\d+(\.\d+)?/g) ?? []).slice(0, 3).map((v) => {
        const s = Number(v) / 255;
        return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
      });
      return 0.2126 * r + 0.7152 * g + 0.0722 * b;
    };
    let behind: Element | null = el;
    while (behind !== null && getComputedStyle(behind).backgroundColor === 'rgba(0, 0, 0, 0)') behind = behind.parentElement;
    const [hi, lo] = [lum(getComputedStyle(el).color), lum(getComputedStyle(behind ?? document.body).backgroundColor)].sort((a, b) => b - a);
    return (hi + 0.05) / (lo + 0.05);
  });

for (const theme of ['light', 'dark'] as const) {
  test(`the table fills its card and its actions are read and pressed easily (VD6), ${theme}`, async ({ page }) => {
    await open(page, theme);
    const table = (await page.locator('[data-rc="table"]').boundingBox())!;
    const remove = page.getByRole('button', { name: 'Remove NASDAQ:ALFA' });
    const box = (await remove.boundingBox())!;
    expect(table.x + table.width - (box.x + box.width)).toBeLessThanOrEqual(12); // the last column ends where the card does
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);

    for (const selector of ['.rc-wl-x', '.rc-wl-sec-edit', '.rc-group-cap']) expect(await contrast(page, selector), selector).toBeGreaterThanOrEqual(7);
    for (const button of [remove, page.getByRole('button', { name: 'Rename Chips' })]) {
      const size = (await button.boundingBox())!;
      expect([Math.round(size.width), Math.round(size.height)]).toEqual([28, 28]);
    }
    // The name stands beside its tile, not across the free width.
    const tile = (await page.locator('[data-rc="symbol-tile"]').first().boundingBox())!;
    const name = (await page.getByText('ALFA', { exact: true }).boundingBox())!;
    expect(name.x - (tile.x + tile.width)).toBeLessThanOrEqual(24);
  });
}

test('a row dragged by its grip to the lower half of another goes after it (WL13)', async ({ page }) => {
  const presses = await open(page, 'light');
  const at = async (text: string) => (await page.locator('.rc-tr', { hasText: text }).first().boundingBox())!;
  const grip = (await page.locator('.rc-tr', { hasText: 'ALFA Holdings' }).locator('.rc-grip').boundingBox())!;
  const target = await at('GAMX Holdings');
  await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
  await page.mouse.down();
  await page.mouse.move(target.x + 300, target.y + target.height * 0.7, { steps: 5 });
  // A held hand keeps sending dragover; here the pointer has to move again once Chromium has taken up the drag.
  let nudge = 0;
  await expect(async () => {
    await page.mouse.move(target.x + 301 + (nudge++ % 2), target.y + target.height * 0.8);
    await expect(page.locator('.rc-tr[data-drop="below"]')).toContainText('GAMX', { timeout: 250 });
  }).toPass({ timeout: 5000 });
  await page.mouse.up();
  await expect.poll(() => presses.map((p) => p.body)).toEqual([{ symbol: 'NASDAQ:ALFA', section_id: 's1', order: ['NASDAQ:BETX', 'NASDAQ:GAMX', 'NASDAQ:ALFA'] }]);
});

test('a map list shows the whole holdings label under the short name', async ({ page }) => {
  const lab = 'industry group · Pharmaceuticals, Biotechnology & Life Sciences';
  const fund = { ...row('ALFA', 180.5), nm: 'Alfa Select Sector Fund With A Long Name', note: 'Biotech', lab };
  await open(page, 'light', { ...PAYLOAD, list: { ...PAYLOAD.list, map: true }, sections: [{ id: 's1', name: 'Funds', rows: [fund] }] }, 1);
  const cut = await page.getByText(`from holdings: ${lab}`).evaluate((el) => {
    const cell = el.closest('.rc-td')!;
    return [el.scrollWidth - el.clientWidth, cell.scrollHeight - cell.clientHeight, getComputedStyle(el).whiteSpace];
  });
  expect(cut).toEqual([0, 0, 'normal']);
});

test('the toolbar buttons stand on one line and no column header is cut on this board (VD1)', async ({ page }) => {
  await open(page, 'light');
  const middles = await page.locator('.rc-toolbar button, .rc-toolbar summary').evaluateAll((all) =>
    all.filter((el) => el.checkVisibility()).map((el) => el.getBoundingClientRect()).map((r) => r.top + r.height / 2)); // not a closed menu's rows
  expect(middles.length).toBeGreaterThan(3);
  expect(Math.max(...middles) - Math.min(...middles)).toBeLessThanOrEqual(0.5);
  const cut = await page.locator('.rc-tr-head .rc-th-label').evaluateAll((all) =>
    all.filter((el) => el.scrollWidth > el.clientWidth).map((el) => el.textContent));
  expect(cut).toEqual([]);
});

test('a tile wears its number of lists beside the letters, not on them (VD5)', async ({ page }) => {
  await open(page, 'light');
  await expect(page.locator('.rc-symbol-count')).toHaveText('1');
  const count = (await page.locator('.rc-symbol-count').boundingBox())!;
  const tile = (await page.locator('.rc-symbol-tile').first().boundingBox())!;
  expect(count.x).toBeGreaterThanOrEqual(tile.x + tile.width);
});

test('a long list the jobs read draws only the rows on screen, and its columns hold while it scrolls (#1791)', async ({ page }) => {
  const rows = Array.from({ length: 744 }, (_, i) => row(`T${i}`, 10 + i));
  // Far below the first screen: the longest name, and a shorter one in wider letters. The second sizes the column.
  rows[600] = { ...rows[600], nm: 'Lillil Illit Fillitilli Little Trillil Ltd' };
  rows[650] = { ...rows[650], nm: 'MGMW GROWTH MANAGEMENT COMMON WARRANT' };
  await open(page, 'light', { ...PAYLOAD, list: { ...PAYLOAD.list, job: 'view' }, sections: [{ id: 's1', name: '', rows }] }, 0);
  const body = page.locator('.rc-table-grid > .rc-tr:not(.rc-tr-head)');
  const read = () =>
    body.evaluateAll((all) => ({
      rows: all.length,
      heights: [...new Set(all.map((el) => Math.round(el.getBoundingClientRect().height)))],
      widths: [...all[0].children].map((el) => Math.round(el.getBoundingClientRect().width)),
    }));
  await expect(page.locator('[data-rc="table"]')).toHaveAttribute('data-windowed', 'true');
  await page.evaluate(() => document.fonts.ready);
  const top = await read();
  await page.evaluate(() => window.scrollTo(0, 650 * 36));
  await expect(body.filter({ hasText: 'MGMW GROWTH' })).toBeVisible();
  const wide = await read();
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await expect(body.last()).toContainText('T743 Holdings');
  const end = await read();
  for (const part of [top, wide, end]) {
    expect(part.rows).toBeLessThan(100);
    expect(part.heights).toEqual([36]);
    part.widths.forEach((width, i) => expect(Math.abs(width - top.widths[i]), `column ${i}`).toBeLessThanOrEqual(1));
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
});
