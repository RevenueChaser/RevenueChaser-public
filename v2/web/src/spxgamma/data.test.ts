import { expect, it } from 'vitest';

import { roundSteps } from './Charts';
import { monthsOf } from '../components/days';
import { between, cumulativeBody, spread, tornadoBody, type Answer, type Block, type Day, type Page } from './data';
import file from './spxgamma.sample.json';

const sample = file as unknown as { uw: Page; chain: Page; days: { days: Day[] } } & Record<string, Answer>;
const find = <K extends Block['kind']>(page: Page, kind: K) =>
  page.groups.flatMap((g) => g.blocks).find((b): b is Extract<Block, { kind: K }> => b.kind === kind)!;

it('a level stands between its two strikes by its distance, and at the end past the last one', () => {
  expect(between([100, 200, 250], 200)).toBe(1);
  expect(between([100, 200, 250], 210)).toBeCloseTo(1.2);
  expect([between([100, 200], 50), between([100, 200], 900)]).toEqual([0, 1]);
});

it('labels are moved apart in their order and stay inside', () => {
  expect(spread([10, 12, 60], 15, 0, 100)).toEqual([10, 25, 60]);
  expect(spread([99, 100, 98], 15, 0, 100)).toEqual([85, 100, 70]);
  expect(spread([], 15, 0, 100)).toEqual([]);
});

it('the axis of the map has round steps', () => {
  expect(roundSteps(7460, 8040)).toEqual([7500, 7600, 7700, 7800, 7900, 8000]);
  expect(roundSteps(6675, 6925)).toEqual([6700, 6750, 6800, 6850, 6900]);
});

it('the tornado: each strike in the series of its sign, the scale v1 fixes, every level a rule', () => {
  const t = find(sample.uw, 'tornado');
  const body = tornadoBody(t);
  expect(body.categories).toHaveLength(t.strikes.length);
  t.values.forEach((v, i) => expect(body.series.map((s) => ('c' in s ? s.c[i] : undefined))).toEqual(v >= 0 ? [v, null] : [null, v]));
  expect(body.fixedRange).toEqual([-t.range, t.range]);
  expect(body.markers!.map((m) => m.label)).toEqual(t.levels.map((l) => `${l.label} ${Math.round(l.value).toLocaleString('en-US')}`));
});

it('the running sum keeps its strikes as the axis and names both ends of each band', () => {
  const c = find(sample.uw, 'cumulative');
  const body = cumulativeBody(c);
  expect(body.t).toEqual(c.strikes);
  expect(body.markers!.map((m) => m.x)).toEqual(c.levels.map((l) => l.value));
  expect(body.markers![0].label).toMatch(/^Absorption band from /);
});

it('the calendar stands in months of five days', () => {
  const all = monthsOf(sample.days.days);
  expect(all.map((m) => m.name)).toEqual(['2026-06', '2026-07', '2026-08']);
  expect(all[0].weeks).toHaveLength(1);
  expect(all[1].weeks[0].map((d) => d?.day ?? null)).toEqual([null, null, '2026-07-01', '2026-07-02', '2026-07-03']);
  expect(all.flatMap((m) => m.weeks.flat()).filter((d) => d !== null)).toEqual(sample.days.days);
});

it("a stock's strikes keep their halves and its levels their cents", () => {
  const body = tornadoBody({ kind: 'tornado', title: 'T', range: 5, strikes: [390, 392.5, 400], values: [-1, 1, 4], texts: ['', '', ''], levels: [{ label: 'Close', value: 393.52 }] });
  expect(body.categories).toEqual(['390', '392.5', '400']);
  expect(body.markers!.map((m) => m.label)).toEqual(['Close 393.52']);
});
