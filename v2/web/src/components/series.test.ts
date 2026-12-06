import { describe, expect, it } from 'vitest';

import {
  alignedData,
  CATEGORICAL_TOKENS,
  CategoricalChartBlocked,
  foldToOther,
  lastValue,
  OTHER_LABEL,
  SERIES_TOKENS,
  SeriesShapeError,
  seriesTokens,
} from './series';

/** Contract §10: series colour is a fixed order, never a cycle — and §2.3/§14: the categorical ramp is not in
 * `ref/design-system/tokens.css` yet, so a categorical chart is **not built**, not worked around. */
describe('the chart series colours', () => {
  it('uses --data-1 then --data-2, in that order', () => {
    expect(SERIES_TOKENS).toEqual(['--data-1', '--data-2']);
    expect(seriesTokens(1)).toEqual(['--data-1']);
    expect(seriesTokens(2)).toEqual(['--data-1', '--data-2']);
    expect(seriesTokens(0)).toEqual([]);
  });

  it('refuses a third series in words, because the ramp does not exist yet', () => {
    expect(CATEGORICAL_TOKENS).toEqual([]);
    expect(() => seriesTokens(3)).toThrow(CategoricalChartBlocked);
    expect(() => seriesTokens(6)).toThrow(/--c1 … --c6/);
    expect(() => seriesTokens(3)).toThrow(/ref\/design-system\/tokens\.css/);
  });

  it('never invents a hue to fill the gap', () => {
    try {
      seriesTokens(4);
      expect.unreachable('a four-series chart must not be drawable');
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
