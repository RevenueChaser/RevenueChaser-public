/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { percent, points, type Around as Answer } from './around';
import { Around } from './Around';
import file from './around.sample.json';
import type { Window } from './data';

/** The panel's part "Moves around earnings" (C47), on the invented answers of `module_earnings_radar/tests/around_rows.py`. */
const sample = file as unknown as Record<'whole' | 'fresh' | 'young' | 'none', Answer>;
const part = () => document.querySelector('[data-rc="earnings-around"]') as HTMLElement;
const drawn = (kind: string) => part().querySelectorAll(`svg [data-line="${kind}"]`).length;
const press = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

async function open(answer: Answer | null, window: Window = '8') {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({
    ok: answer !== null, status: answer === null ? 503 : 200, json: () => Promise.resolve(answer === null ? { ok: false, error: 'the stored prices or reports could not be read' } : { ok: true, ...answer }),
  } as Response)));
  const view = render(<Around ticker="ZQAA" window={window} turn={1} />);
  await waitFor(() => expect(part().textContent).not.toContain('Reading the stored prices'));
  return view;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('eight thin lines, one average with its number, the coming report and the priced move', async () => {
  await open(sample.whole);
  expect([drawn('past'), drawn('all'), drawn('lead'), drawn('beat')]).toEqual([8, 1, 1, 0]);
  expect(part().querySelector('[data-priced]')).not.toBeNull();
  expect(part().textContent).toContain('Average7 reports');
  expect(part().textContent).toContain('Coming report, 24 Dec 2026');
  expect(part().textContent).toContain('Options priced ±6.4%');
  expect(part().querySelector('text[data-end]')?.textContent).toBe(percent(sample.whole.windows['8'].own.all.line?.[40]));
  expect(part().textContent).toContain('After the report: one day later 4 of 7 stood higher, +0.5% on average; four weeks later 5 of 7 stood higher, +4.3% on average.');
  expect(part().textContent).toContain('Prices to 23 Dec 2026.');
  expect(part().textContent).toContain('Past moves only. No weight in the score.');
  expect(part().querySelector('p[data-tone="amber"]')?.textContent).toBe('Hour not known for 1 of 7 reports: their +1d holds two sessions, the report day and the next.');
});

it('the table holds every figure: the average, how many rose, and each report with its EPS', async () => {
  await open(sample.whole);
  const rows = [...part().querySelectorAll('tbody')];
  expect(rows).toHaveLength(9);
  const figures = (body: Element, row: number) => [...body.querySelectorAll('tr')[row].querySelectorAll('td')].map((c) => c.textContent);
  const all = sample.whole.windows['8'].own;
  expect(figures(rows[0], 1)).toEqual(all.mean.map(points));
  expect(figures(rows[0], 2)).toEqual(all.rose.map(([up, n]) => `${up} of ${n}`));
  sample.whole.reports.forEach((r, i) => expect(figures(rows[i + 1], 1)).toEqual(r.own.moves.map(points)));
  expect(rows[1].textContent).toContain('22 Oct 2026 · beat by $0.09');
  expect(rows.map((r) => r.hasAttribute('data-cut'))).toEqual([false, false, true, false, false, false, false, false, false]);
});

it('beat and did not beat are two averages', async () => {
  await open(sample.whole);
  press('Beat or not');
  expect([drawn('all'), drawn('beat'), drawn('not')]).toEqual([0, 1, 1]);
  expect(part().textContent).toContain('Beat3 reports');
  expect(part().textContent).toContain('Did not beat3 reports, 1 met');
});

it('against the sector: the differences, the fund by its name, and no priced move, which is the company alone', async () => {
  await open(sample.whole);
  press('vs sector');
  expect(part().querySelector('[data-priced]')).toBeNull();
  expect(part().textContent).toContain("The company's move minus the move of ZQIND (Capital Goods) over the same days.");
  expect(part().querySelectorAll('tbody')[1].textContent).toContain(sample.whole.reports[0].rel?.moves.map(points).join(''));
});

it('the pointer reads one day of every strong line', async () => {
  vi.stubGlobal('PointerEvent', MouseEvent);   // jsdom has none, and without it the pointer has no place
  await open(sample.whole);
  const svg = part().querySelector('svg') as SVGSVGElement;
  vi.spyOn(svg, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 320, height: 200 } as DOMRect);
  const said = () => part().querySelector('figcaption')?.textContent;
  expect(said()).toContain('4 weeks after');
  fireEvent.pointerMove(svg, { clientX: 42 });
  expect(said()).toBe('Since the start · 4 weeks beforeAverage 0.0%Coming report 0.0%');
  fireEvent.pointerLeave(svg);
  expect(said()).toContain('4 weeks after');
});

it('from the day fewer reports stand behind it the average is dashed', async () => {
  await open(sample.fresh);
  expect(part().querySelectorAll('[data-partial]')).toHaveLength(1);
  expect(part().textContent).toContain('Newest report, 9 Dec 2026');
});

it('four quarters draw four', async () => {
  await open(sample.whole, '4');
  expect([drawn('past'), part().querySelectorAll('tbody').length]).toEqual([4, 5]);
});

it('too few reports, no fund and a report far away each say so', async () => {
  await open(sample.young);
  expect(part().textContent).toContain('Average: 3 reports, an average needs 4.');
  expect(part().textContent).toContain('The next report, 18 Feb 2027, is more than four weeks away.');
  expect(part().textContent).toContain('Hour not known for 3 of 3 reports');
  expect(part().querySelectorAll('tbody th small')).toHaveLength(3);
  const sector = screen.getByRole('button', { name: 'vs sector' });
  expect([sector.getAttribute('aria-disabled'), sector.title]).toEqual(['true', 'No sector fund can be read for this company.']);
  fireEvent.click(sector);
  expect(screen.getByRole('button', { name: 'Own' }).getAttribute('aria-pressed')).toBe('true');
});

it('without a report, and after a failed read, the part says why and draws nothing', async () => {
  const { unmount } = await open(sample.none);
  expect(part().textContent).toContain('No past report is stored for this company.');
  expect(part().querySelector('svg, table')).toBeNull();
  unmount();
  await open(null);
  expect(part().textContent).toContain('Moves around earnings could not be read: the stored prices or reports could not be read.');
});
