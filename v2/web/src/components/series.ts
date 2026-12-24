/** Contract §10: series colour is a fixed order, never a cycle.
 *
 * One or two series use `--data-1` then `--data-2`; three to six use the categorical ramp `--c1 … --c6`, which
 * is in the token file since 19 Dec 2026 (contract §2.3). More than six series is refused in words rather than
 * cycling a hue: the seventh category is "Other", or the chart becomes small multiples (contract §10).
 */
import type { ChartBody } from '../board/envelope';

/** One or two series: `--data-1` then `--data-2` (contract §10). */
export const SERIES_TOKENS = ['--data-1', '--data-2'] as const;

/** The categorical ramp, in the order `DESIGN.md` §4 validated (in tokens.css since 19 Dec 2026, contract §2.3). */
export const CATEGORICAL_TOKENS: readonly string[] = ['--c1', '--c2', '--c3', '--c4', '--c5', '--c6'];

export class CategoricalChartBlocked extends Error {
  constructor(count: number) {
    super(
      `A chart of ${count} series has more series than the categorical ramp --c1 … --c6 can colour ` +
        '(design contract §10). Use up to six series, fold the rest into "Other", or use small multiples ' +
        'with one series each.',
    );
    this.name = 'CategoricalChartBlocked';
  }
}

/** The token per series, in order. Three to six use the categorical ramp; a seventh is refused, never cycled. */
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
export function alignedData(body: Pick<ChartBody, 't' | 'series' | 'bands'>): Array<Array<number | null>> {
  if (body.series.length === 0) return [];
  if (body.series.some((series) => 'c' in series)) {
    const t = body.t;
    if (t === undefined) throw new SeriesShapeError('it sends column series without the t array they share.');
    const short = body.bands?.find((band) => band.low.length !== t.length || band.high.length !== t.length);
    if (short !== undefined) throw new SeriesShapeError(`the range "${short.name}" does not line up with ${t.length} times.`);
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

/** The order the series are drawn in: a stack from its top part down (`stackedData`), any other chart as it came, its `levels`
 * under the rest. Each number is the series' own place, which its name and its colour go by. */
export const drawOrder = (count: number, stacked: boolean, levels: readonly number[] = []): number[] => {
  const places = Array.from({ length: count }, (_, i) => (stacked ? count - 1 - i : i));
  return [...places.filter((i) => levels.includes(i)), ...places.filter((i) => !levels.includes(i))];
};

/** The columns of a stacked chart as uPlot draws them, `[x, top … base]`: each is its own value on top of those before it, and
 * the highest comes first, so a lower one is painted over it. A gap counts as nothing. */
export function stackedData(data: ReadonlyArray<ReadonlyArray<number | null>>): Array<Array<number | null>> {
  if (data.length === 0) return [];
  const [xs, ...columns] = data;
  const sums: number[][] = [];
  for (const column of columns) {
    const under = sums.at(-1);
    sums.push(column.map((value, i) => (value ?? 0) + (under?.[i] ?? 0)));
  }
  return [[...xs], ...sums.reverse()];
}

/** A series' last drawn value, for the legend: the newest entry that is not a gap. */
export function lastValue(column: ArrayLike<number | null>): number | null {
  for (let index = column.length - 1; index >= 0; index -= 1) {
    const value = column[index];
    if (value !== null) return value;
  }
  return null;
}

/** A bar series' total for the legend. A mirrored chart sums magnitudes (its puts are sent negative only to draw them
 * below the line); a chart of signed values (a change) keeps the sign, so the legend reads as the net. */
export function seriesSum(column: ArrayLike<number | null>, absolute = true): number | null {
  let total = 0;
  let seen = false;
  for (let index = 0; index < column.length; index += 1) {
    const value = column[index];
    if (value !== null && value !== undefined) {
      total += absolute ? Math.abs(value) : value;
      seen = true;
    }
  }
  return seen ? total : null;
}

/** A y-axis tick in absolute value, in the compact style of a mirrored chart (`40k` on both sides). */
export function absoluteTick(value: number): string {
  return compactTick(Math.abs(value));
}

/** A y-axis tick in compact style with its sign (`-2k`, `2.5M`), so a count in the millions fits the axis gutter. */
export function compactTick(value: number): string {
  if (!Number.isFinite(value)) return '';
  const sign = value < 0 ? '-' : '';
  const abs = Math.abs(value);
  const trim = (n: number): string => {
    const rounded = Math.round(n * 10) / 10;
    return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(1);
  };
  // Rounded first, so 999,950 reads 1M and not 1000k.
  if (Math.round(abs / 100_000) * 100_000 >= 1_000_000_000) return `${sign}${trim(abs / 1_000_000_000)}B`;
  if (Math.round(abs / 100) * 100 >= 1_000_000) return `${sign}${trim(abs / 1_000_000)}M`;
  if (Math.round(abs) >= 1_000) return `${sign}${trim(abs / 1_000)}k`;
  return `${sign}${trim(abs)}`;
}
