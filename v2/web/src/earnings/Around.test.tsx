/** @vitest-environment jsdom */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';

import { percent, points, type Around as Answer } from './around';
import { Around } from './Around';
import file from './around.sample.json';
import type { Window } from './data';

/** The panel's part "Moves around earnings" (C47), on the invented answers of `module_earnings_radar/tests/around_rows.py`. */
const sample = file as unknown as Record<'whole' | 'options' | 'fresh' | 'young' | 'none', Answer>;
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

const strip = () => part().querySelector('[data-rc="earnings-option-days"]') as HTMLElement;

it('option days: the newest report that has them, bullish up and bearish down, and nothing where none are stored (#2963)', async () => {
  const { unmount } = await open(sample.whole);
  expect(strip()).toBeNull();
  unmount();
  await open(sample.options);
  const pick = screen.getByLabelText('Big option trades before the report of') as HTMLSelectElement;
  expect([pick.value, ...[...pick.options].map((o) => o.textContent)]).toEqual(['2026-07-23', '23 Jul 2026', '23 Apr 2026']);
  const group = (name: string) => strip().querySelector(`[data-group="${name}"]`) as Element;
  const many = (name: string, mark: string) => group(name).querySelectorAll(mark).length;
  expect([many('short', '[data-side="up"]'), many('short', 'circle'), many('short', '[data-unread]')]).toEqual([9, 1, 1]);
  expect([many('leaps', '[data-side="up"]'), many('leaps', 'circle'), many('leaps', '[data-unread]')]).toEqual([2, 8, 1]);
  expect([group('short').textContent, group('leaps').textContent]).toEqual(['Short-datedfull height $400K', 'LEAPSfull height $1.3M']);
  const bar = (side: string) => [...group('short').querySelectorAll(`[data-side="${side}"]`)].at(-1) as Element;   // 22 July: $400K up, $150K down
  const edges = (r: Element) => [Number(r.getAttribute('y')), Number(r.getAttribute('y')) + Number(r.getAttribute('height'))];
  const zero = Number(group('short').querySelector('line')?.getAttribute('y1'));
  expect([edges(bar('up')), edges(bar('down'))]).toEqual([[zero - 19, zero], [zero, zero + 19 * 0.375]]);
  expect(strip().querySelector('figcaption')?.textContent).toBe('22 Jul 2026Short-dated: $400K bullish, $150K bearishLEAPS: nothing counted');
  expect(strip().textContent).toContain('6 of these 8 reports have no option days that could be read.');
});

it('option days: another report, and why a session was not read', async () => {
  vi.stubGlobal('PointerEvent', MouseEvent);
  await open(sample.options);
  const svg = () => strip().querySelector('svg') as SVGSVGElement;
  const at = (clientX: number) => {
    vi.spyOn(svg(), 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 110, height: 44 } as DOMRect);
    fireEvent.pointerMove(svg(), { clientX });
    return strip().querySelector('figcaption')?.textContent;
  };
  expect(at(105)).toBe('23 Jul 2026Not read: the stored sessions end before the report day');
  fireEvent.change(screen.getByLabelText('Big option trades before the report of'), { target: { value: '2026-04-23' } });
  expect(strip().querySelectorAll('[data-group="short"] [data-unread]')).toHaveLength(2);
  expect(at(1)).toBe('10 Apr 2026Not read: no data');
});

it('option days: when none of the reports on screen has them, the part says so', async () => {
  const only = { ...sample.options, flow: { failed: false, reports: [{ ...sample.options.flow!.reports[0], day: '2025-04-24' }] } };
  await open(only, '4');
  expect(strip().textContent).toBe('No option days could be read for these reports.');
});

it('option days: a company without listed options is told from days that could not be read', async () => {
  const days = sample.options.reports.map((r) => r.day);
  const { unmount } = await open({ ...sample.options, flow: { failed: false, unlisted: days, reports: [] } });
  expect(strip().textContent).toBe('No listed options were found before these reports.');
  unmount();
  await open({ ...sample.options, flow: { failed: false, unlisted: days.slice(1), reports: [] } });
  expect(strip().textContent).toBe('No listed options were found before 7 of these 8 reports. For the rest, no option days are stored.');
});

it('option days: a failed read says so and leaves the prices, and a report without one short-dated trade says why that can be', async () => {
  const { unmount } = await open({ ...sample.whole, flow: { reports: [], failed: true } });
  expect(part().textContent).toContain('The option days could not be read.');
  expect(drawn('past')).toBe(8);
  unmount();
  const [first] = sample.options.flow!.reports;
  await open({ ...sample.options, flow: { failed: false, reports: [{ ...first, places: first.places.map((p) => ({ ...p, short: null })) }] } });
  expect(strip().textContent).toContain('No short-dated trade was counted: nothing was large enough, or no expected move is stored for this report.');
});

it('without a report, and after a failed read, the part says why and draws nothing', async () => {
  const { unmount } = await open(sample.none);
  expect(part().textContent).toContain('No past report is stored for this company.');
  expect(part().querySelector('svg, table')).toBeNull();
  unmount();
  await open(null);
  expect(part().textContent).toContain('Moves around earnings could not be read: the stored prices or reports could not be read.');
});
