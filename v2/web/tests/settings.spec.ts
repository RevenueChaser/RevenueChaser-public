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
      expect(Math.round(box?.width ?? 0)).toBeGreaterThan(width - 340); // the settings rail (240 px) stands left of it
      // Nothing of ours is drawn beside it: no table, no copy of the rows.
      await expect(page.locator('[data-rc="settings-screen"] table, [role="table"]')).toHaveCount(0);
    });
  }
}

test('the rail: Database and Fetch/Health under Data, Appearance and formats under Shell', async ({ page }) => {
  await page.route(/:3000\//, (route) => route.fulfill({ status: 200, contentType: 'text/html', body: '<p>grafana</p>' }));
  await page.setViewportSize({ width: 1187, height: 900 });
  await page.goto('/?view=settings');

  const rows = page.locator('[data-rc="settings-rail"] button');
  await expect(rows).toHaveText(['Database', 'Fetch/Health', 'Appearance', 'Currency and number format']);
  // a first visit opens the Grafana frame
  await expect(rows.nth(1)).toHaveAttribute('aria-current', 'page');
  await expect(page.locator('[data-rc="grafana-rc"] iframe')).toBeVisible();

  await rows.nth(0).click();
  await expect(page.locator('[data-rc="grafana-rc"]')).toHaveCount(0);
  await expect(page.locator('[data-rc="notice"]')).toContainText('not built yet');

  await rows.nth(2).click();
  await expect(page.locator('[data-rc="theme-switch"]')).toBeVisible();

  await page.goto('/?view=settings&page=formats');
  await expect(page.locator('[data-rc="format-preview"]')).toBeVisible();
});
