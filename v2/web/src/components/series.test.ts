import { describe, expect, it } from 'vitest';

import {
  absoluteTick,
  compactTick,
  alignedData,
  CATEGORICAL_TOKENS,
  CategoricalChartBlocked,
  foldToOther,
  lastValue,
  OTHER_LABEL,
  SERIES_TOKENS,
  drawOrder,
  stackedData,
  SeriesShapeError,
  seriesSum,
  seriesTokens,
} from './series';

/** Contract §10: series colour is a fixed order, never a cycle. Three to six series use the categorical ramp
 * `--c1 … --c6`, in the token file since 19 Dec 2026 (§2.3); past six it refuses rather than cycling. */
describe('the chart series colours', () => {
  it('uses --data-1 then --data-2, in that order', () => {
    expect(SERIES_TOKENS).toEqual(['--data-1', '--data-2']);
    expect(seriesTokens(1)).toEqual(['--data-1']);
    expect(seriesTokens(2)).toEqual(['--data-1', '--data-2']);
    expect(seriesTokens(0)).toEqual([]);
  });

  it('uses the categorical ramp --c1 … --c6, in order, for three to six series', () => {
    expect(CATEGORICAL_TOKENS).toEqual(['--c1', '--c2', '--c3', '--c4', '--c5', '--c6']);
    expect(seriesTokens(3)).toEqual(['--c1', '--c2', '--c3']);
    expect(seriesTokens(4)).toEqual(['--c1', '--c2', '--c3', '--c4']);
    expect(seriesTokens(6)).toEqual(['--c1', '--c2', '--c3', '--c4', '--c5', '--c6']);
  });

  it('refuses a seventh series in words, because the ramp stops at --c6', () => {
    expect(() => seriesTokens(7)).toThrow(CategoricalChartBlocked);
    expect(() => seriesTokens(7)).toThrow(/--c1 … --c6/);
    expect(() => seriesTokens(7)).toThrow(/Other/);
  });

  it('never invents a hue past the ramp', () => {
    try {
      seriesTokens(7);
      expect.unreachable('a seven-series chart must not be drawable');
    } catch (error) {
      expect(error).toBeInstanceOf(CategoricalChartBlocked);
    }
  });

  it('folds a seventh category into "Other" rather than generating one', () => {
    expect(OTHER_LABEL).toBe('Other');
    const items = [1, 2, 3, 4, 5, 6, 7, 8];
    const folded = foldToOther(items, 6, (rest) => rest.reduce((total, value) => total + value, 0));
    expect(folded).toEqual([1, 2, 3, 4, 5, 6 + 7 + 8]);
    expect(foldToOther([1, 2], 6, () => 0)).toEqual([1, 2]);
  });
});

/** #1762: a long series comes as column arrays, `{t:[…], c:[…]}`, and uPlot reads them as they are. */
describe('the column form of a chart series', () => {
  it('hands the column arrays to uPlot as the same objects, no copy and no split', () => {
    const t = Array.from({ length: 12_000 }, (_, index) => 1_600_000_000 + index * 86_400);
    const c = t.map((_, index) => (index % 500 === 0 ? null : 100 + index / 100));
    const data = alignedData({ t, series: [{ name: 'Close', c }] });
    expect(data[0]).toBe(t);
    expect(data[1]).toBe(c);
  });

  it('splits the row form as before, every series on the first one\'s x', () => {
    const data = alignedData({
      series: [
        { name: 'A', points: [[0, 1], [1, 2]] },
        { name: 'B', points: [[0, 3], [1, null]] },
      ],
    });
    expect(data).toEqual([[0, 1], [1, 2], [3, null]]);
  });

  it('refuses a column one value short, which would put every later point on the wrong date', () => {
    expect(() => alignedData({ t: [1, 2, 3], series: [{ name: 'Close', c: [10, 11] }] })).toThrow(SeriesShapeError);
    expect(() => alignedData({ t: [1, 2, 3], series: [{ name: 'Close', c: [10, 11] }] })).toThrow('2 values for 3 times');
  });

  it('refuses column series without their t, and a row series mixed in', () => {
    expect(() => alignedData({ series: [{ name: 'Close', c: [1] }] })).toThrow(/without the t array/);
    expect(() =>
      alignedData({ t: [0], series: [{ name: 'Close', c: [1] }, { name: 'Rows', points: [[0, 1]] }] }),
    ).toThrow(/one chart takes one form/);
  });

  it('gives the legend the newest value that is not a gap', () => {
    expect(lastValue([1, 2, null])).toBe(2);
    expect(lastValue([null, null])).toBeNull();
    expect(lastValue([])).toBeNull();
  });
});

describe('the bar form of a chart series', () => {
  it('totals a bar series in absolute value, so mirrored bars sum both sides', () => {
    expect(seriesSum([120, -80, null, 30])).toBe(230);
    expect(seriesSum([-5, -5])).toBe(10);
    expect(seriesSum([null, null])).toBeNull();
    expect(seriesSum([])).toBeNull();
    // A change chart keeps the sign: the legend is the net, matching the sentence under the chart.
    expect(seriesSum([120, -80, null, 30], false)).toBe(70);
    expect(seriesSum([-5, -5], false)).toBe(-10);
  });

  it('labels mirrored ticks in absolute compact values (40k on both sides)', () => {
    expect(absoluteTick(-40_000)).toBe('40k');
    expect(absoluteTick(40_000)).toBe('40k');
    expect(absoluteTick(2_500)).toBe('2.5k');
    expect(absoluteTick(-1_500_000)).toBe('1.5M');
    expect(absoluteTick(0)).toBe('0');
  });
});

describe('compact axis ticks', () => {
  it('keeps the sign and shortens thousands and millions', () => {
    expect(compactTick(2_500_000)).toBe('2.5M');
    expect(compactTick(-2_000)).toBe('-2k');
    expect(compactTick(0)).toBe('0');
    expect(compactTick(17.39)).toBe('17.4');
    expect(compactTick(Number.NaN)).toBe('');
    expect(compactTick(999_950)).toBe('1M');
    expect(compactTick(5_000_000_000)).toBe('5B');
    expect(compactTick(-999_960_000)).toBe('-1B');
  });
});

describe('stacked bars', () => {
  it('put each part on those before it, highest first, and read a gap as nothing', () => {
    expect(stackedData([[0, 1], [1, 2], [3, null], [5, 5]])).toEqual([[0, 1], [9, 7], [4, 2], [1, 2]]);
    expect(stackedData([[0, 1], [null, 2]])).toEqual([[0, 1], [0, 2]]);
    expect(stackedData([])).toEqual([]);
  });

  it('are drawn from the top part down, each under its own name and colour', () => {
    const parts = [[1, 2], [3, 4], [5, 6]];
    const drawn = stackedData([[0, 1], ...parts]).slice(1);
    expect(drawOrder(3, true)).toEqual([2, 1, 0]);
    // The column drawn for a part ends where that part ends: the sum up to and with it.
    drawOrder(3, true).forEach((part, at) => expect(drawn[at][0]).toBe(parts.slice(0, part + 1).reduce((n, p) => n + p[0], 0)));
    expect(drawOrder(3, false)).toEqual([0, 1, 2]);
  });

  it('put level lines under the points, so a point on the same value does not hide its line', () => {
    expect(drawOrder(3, false, [1])).toEqual([1, 0, 2]);
  });
});
