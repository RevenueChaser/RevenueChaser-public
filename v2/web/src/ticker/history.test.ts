import { describe, expect, it } from 'vitest';

import type { Answer, Price } from './data';
import { monthsOf, targetChart, targetPoints, targetsOf, type Months, type Targets } from './history';
import text from './ticker.sample.json';

/** What the whole sample says is held in `data.test.ts`, together with the phone; here are the cases it does not have. */
const sample = (text as unknown as Record<'full', Answer>).full;
const NOW = Date.parse('2026-12-23T09:00:00Z');
const targets = sample.targets as Targets;
const months = sample.months as Months;
const price = sample.price as Price;

describe('the price targets', () => {
  it('without a price say the targets and no distance', () => {
    const { tiles } = targetsOf(targets, null, NOW);
    expect(tiles.map((t) => t[1])).toEqual(['$418.00', '$480.00', '$340.00', '5']);
    expect(tiles.slice(0, 3).map((t) => t[2])).toEqual(['', '', '']);
  });
  it('of firms that gave a grade only leave a dash, never a zero', () => {
    const rated = { ...targets, split: null, firms: 0, average: null, high: null, low: null, rows: targets.rows.filter((r) => r.target === null) };
    expect(targetsOf(rated, price.last, NOW).tiles.map((t) => t[1])).toEqual(['—', '—', '—', '0']);
    expect(targetsOf(rated, price.last, NOW).notes).toHaveLength(1);
  });
  it('stand on an axis that only goes forward, also when four firms spoke on one day', () => {
    const twice = { ...targets, rows: [{ ...targets.rows[1], firm: 'Echo' }, ...targets.rows] };
    const at = targetPoints(twice, price).map((p) => p.at);
    expect(at).toEqual([...new Set(at)].sort((a, b) => a - b));
    expect(targetPoints(twice, price).filter((p) => p.target !== null)).toHaveLength(11);
  });
  it('say the last close beside a target, also on a day without a session', () => {
    const sunday = { ...targets, rows: [{ ...targets.rows[0], day: '2026-12-20' }] };
    const friday = price.closes.values[price.closes.days.indexOf('2026-12-18')];
    expect(targetPoints(sunday, price).filter((p) => p.target !== null).map((p) => p.close)).toEqual([friday]);
  });
  it('are points beside one unbroken line, and one from before the split is not drawn', () => {
    const body = targetChart(targets, price);
    expect(body.series.map((s) => [s.name, s.mark])).toEqual([['Close', undefined], ['Price target', 'points']]);
    const drawn = targetPoints(targets, price).flatMap((p) => (p.target === null ? [] : [p.target]));
    expect(Math.max(...drawn)).toBe(480);
    expect(targetPoints(targets, price)).toHaveLength(253 + 10);
  });
});

describe('the returns by month', () => {
  it('mark nothing as running once the last month has ended', () => {
    const { years, notes } = monthsOf({ ...months, running: null });
    expect(years[0].cells[11].text).toBe('+4.2');
    expect(years[0].total).toBe('+175.2');
    expect(notes).toHaveLength(1);
  });
  it('tint by size: five, ten and twenty percent, and nothing for a flat month or none', () => {
    const year = { year: 2026, total: 0, months: [0, 0.1, 4.99, 5, 9.99, 10, 19.99, 20, -4, -20, null, null] };
    expect(monthsOf({ ...months, years: [year], running: null }).years[0].cells.map((c) => c.step)).toEqual([0, 1, 1, 2, 2, 3, 3, 4, -1, -4, 0, 0]);
  });
  it('say a dash for a month no year has', () => {
    const none = { ...months, by_month: months.by_month.map((m, i) => (i === 0 ? { n: 0, up: 0, average: null, median: null } : m)) };
    expect(monthsOf(none).summary.map((r) => r.cells[0])).toEqual(['—', '—', '—']);
  });
});
