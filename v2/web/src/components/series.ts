/** Contract §10: series colour is a fixed order, never a cycle — and the categorical ramp does not exist yet.
 *
 * `--c1 … --c6` are decided in the design system's `DESIGN.md` §4 but absent from `ref/design-system/tokens.css`,
 * and `src/theme/tokens.test.ts` fails any `var()` the token file does not define. So a **categorical** chart is
 * not drawn in v2 yet (contract §2.3, §14): this module refuses it in words rather than cycling a hue, and the
 * day those six tokens land, `CATEGORICAL_TOKENS` is filled and `seriesTokens` needs no other change.
 */
import type { ChartBody } from '../board/envelope';

/** One or two series: `--data-1` then `--data-2` (contract §10). */
export const SERIES_TOKENS = ['--data-1', '--data-2'] as const;

/** The categorical ramp, in the order `DESIGN.md` §4 validated. Empty until the tokens exist (contract §14). */
export const CATEGORICAL_TOKENS: readonly string[] = [];

export class CategoricalChartBlocked extends Error {
  constructor(count: number) {
    super(
      `A chart of ${count} series needs the categorical ramp --c1 … --c6, which ` +
        'ref/design-system/tokens.css does not define yet (design contract §2.3 and §14). ' +
        'Use one or two series, or small multiples with one series each, until those tokens land.',
    );
    this.name = 'CategoricalChartBlocked';
  }
}

/** The token per series, in order. Three or more series throws, because the ramp is not there to draw them. */
export function seriesTokens(count: number): string[] {
  if (count <= 0) return [];
  if (count <= SERIES_TOKENS.length) return SERIES_TOKENS.slice(0, count);
  if (CATEGORICAL_TOKENS.length >= count) return CATEGORICAL_TOKENS.slice(0, count);
  throw new CategoricalChartBlocked(count);
}

/** Contract §10: a seventh category is "Other", never a generated hue. */
export const OTHER_LABEL = 'Other';

export function foldToOther<T>(
  items: readonly T[],
  limit: number,
  fold: (rest: readonly T[]) => T,
): T[] {
  if (items.length <= limit) return [...items];
  return [...items.slice(0, limit - 1), fold(items.slice(limit - 1))];
}

/** A column-form chart that does not line up is refused in words: a column one value short would shift every
 * point after the gap onto the wrong date, and the chart would look right. */
export class SeriesShapeError extends Error {
  constructor(detail: string) {
    super(`This chart cannot be drawn: ${detail}`);
    this.name = 'SeriesShapeError';
  }
}

/** uPlot's aligned data, `[x, y1, y2 …]`, from either form of `ChartBody`.
 *
 * The column form (`{t:[…], c:[…]}`, #1762) goes in as it arrived: no copy, no split, which is what keeps a
 * ten-thousand-point history cheap on the main thread. The row form (`points: [[x, y], …]`) is split here, as
 * before; it is for short series. Every series reads the chart's one x-axis.
 */
export function alignedData(body: Pick<ChartBody, 't' | 'series'>): Array<Array<number | null>> {
  if (body.series.length === 0) return [];
  if (body.series.some((series) => 'c' in series)) {
    const t = body.t;
    if (t === undefined) throw new SeriesShapeError('it sends column series without the t array they share.');
    return [
      t,
      ...body.series.map((series) => {
        if (!('c' in series)) throw new SeriesShapeError(`"${series.name}" is in row form beside column series; one chart takes one form.`);
        if (series.c.length !== t.length) {
          throw new SeriesShapeError(`"${series.name}" has ${series.c.length} values for ${t.length} times.`);
        }
        return series.c;
      }),
    ];
  }
  const first = body.series[0];
  const xs = 'points' in first ? first.points.map(([x]) => x) : [];
  return [xs, ...body.series.map((series) => ('points' in series ? series.points.map(([, y]) => y) : []))];
}

/** A series' last drawn value, for the legend: the newest entry that is not a gap. */
export function lastValue(column: ArrayLike<number | null>): number | null {
  for (let index = column.length - 1; index >= 0; index -= 1) {
    const value = column[index];
    if (value !== null) return value;
  }
  return null;
}
