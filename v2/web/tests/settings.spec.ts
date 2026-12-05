/** The browser tier for v2 Settings' Fetch and build per DuckDB (#1318): at avo's two widths, light and dark.
 *
 * avo, 5 Dec 2026 14:33: "hepsi ayni yerde olmali her bolge icin" — every column in the same place for every
 * DuckDB. So the check is geometric: every cell of a column starts at its header's left edge, in every row.
 */
import { mkdirSync } from 'node:fs';
import { join } from 'node:path';

import { expect, test } from '@playwright/test';

const WIDTHS = [1187, 1884] as const;
const THEMES = ['dark', 'light'] as const;
const SHOTS = process.env.RC_SHOTS_DIR ?? join(import.meta.dirname, '..', 'shots');
const NOW = '2026-12-05T13:05:00Z';

for (const width of WIDTHS) {
  for (const theme of THEMES) {
    test(`settings stores panel lines up at ${width} px in ${theme}`, async ({ page }) => {
      await page.addInitScript((choice) => {
        try {
          if (choice === 'light') window.localStorage.setItem('rc-theme', 'light');
          else window.localStorage.removeItem('rc-theme');
        } catch {
          // no site data: dark, the default
        }
      }, theme);
      await page.setViewportSize({ width, height: 900 });
      await page.goto(`/?now=${NOW}&view=settings&sample=1`);
      await expect(page.locator('[data-rc="stores-panel"]')).toBeVisible();

      const lefts = await page.locator('.rc-stores-row').evaluateAll((rows) =>
        rows.map((row) => Array.from(row.children).map((cell) => Math.round(cell.getBoundingClientRect().left))),
      );
      expect(lefts.length).toBe(10);
      for (const row of lefts) expect(row).toEqual(lefts[0]);

      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);

      mkdirSync(SHOTS, { recursive: true });
      await page.screenshot({ path: join(SHOTS, `settings-stores-${width}-${theme}.png`), fullPage: true });
    });
  }
}
