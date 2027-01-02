import { expect, it } from 'vitest';

import { roundSteps } from './Charts';
import { monthsOf } from '../components/days';
import { between, byPrice, cumulativeBody, plain, spread, tagText, tornadoBody, type Answer, type Block, type Day, type Page } from './data';
import file from './spxgamma.sample.json';
import stocks from './stock.sample.json';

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

it('levels stand from the lowest price up, and the ones that print one price are one', () => {
  const at = (label: string, price: number | null) => ({ label, value: price === null ? 'N/A' : Math.round(price).toLocaleString('en-US'), note: '', at: price });
  expect(byPrice([at('HVL', 6786.4), at('Call wall', 6900), at('Put wall', 6700), at('Magnet', 6700)]).map((l) => `${l.name} ${l.value}`)).toEqual(['Put wall · Magnet 6,700', 'HVL 6,786', 'Call wall 6,900']);
  expect(byPrice([at('HVL', null), at('Call wall', 6900)]).map((l) => l.name)).toEqual(['Call wall']);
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
  const t = find(stocks.whole as unknown as Page, 'tornado');
  const body = tornadoBody(t);
  expect(body.categories!.slice(16, 18)).toEqual(['390', '392.5']);
  expect(body.markers!.map((m) => m.label)).toEqual(['Close 393.52', 'Call wall 400', 'Put wall 390', 'Gamma flip 370.44']);
  expect(tornadoBody({ ...t, levels: [{ label: 'Gamma flip', value: 2134.57 }] }).markers![0].label).toBe('Gamma flip 2,134.57');
});

it("a stock's chart says nothing about the dealers' side and names one unit", () => {
  const body = tornadoBody(find(stocks.whole as unknown as Page, 'tornado'));
  expect(body.series.map((s) => s.name)).toEqual(['Calls outweigh puts', 'Puts outweigh calls']);
  expect(body.method).toContain('Unit: $ per 1% move.');
  expect(body.method).not.toContain('notional');
  expect(tornadoBody(find(sample.uw, 'tornado')).series.map((s) => s.name)).toEqual(['Positive GEX (long gamma)', 'Negative GEX (short gamma)']);
});

it("v1's sentences in plain words: a day, the close, no section number; the day asked by and a chart's dates stay", () => {
  const page = { day: '2026-08-14', title: '7 · Greeks', line: 'Report 2026-08-14, 02–06 Nov rule, 14 Aug EOD', groups: [{ dates: ['2026-08-14'] }], names: [{ t: 'AAPL', day: '2026-08-14' }] };
  expect(plain(page)).toEqual({ ...page, title: 'Greeks', line: 'Report 14 Aug 2026, 2–6 Nov rule, 14 Aug close' });
  expect(['BEARISH_BREAKOUT', 'TREND', 'downside', 'UW', 'Flow — unknown'].map(tagText)).toEqual(['Bearish breakout', 'Trend', 'downside', 'UW', '']);
});
