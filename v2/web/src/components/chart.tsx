/** `chart-block`: uPlot on the web, and everything contract §10 says is shared with the phone's native chart.
 *
 * What this component refuses, on purpose:
 *   - **a second y-axis.** Contract §10: a price line behind value bars makes two unrelated scales look
 *     comparable. Two stacked panels on one x-axis is the shape instead, so this block draws one axis and the
 *     board asks for two blocks.
 *   - **a seventh series.** The categorical ramp `--c1 … --c6` is in the token file (19 Dec 2026; contract §2.3,
 *     §10) and fills three to six series in order; past six `seriesTokens` throws and this block says so in
 *     words rather than inventing a hue ("Other" or small multiples is the shape instead).
 *
 * uPlot's own stylesheet is imported for its positioning; the colours come from our tokens, in `components.css`.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import uPlot from 'uplot';
import 'uplot/dist/uPlot.min.css';

import type { ChartBody } from '../board/envelope';
import { amsterdamTime, asofText, DAY_ONLY, num, parseAsof } from '../format/format';
import { Legend } from './panel';
import { SegmentedControl } from './primitives';
import {
  absoluteTick,
  compactTick,
  drawOrder,
  alignedData,
  CategoricalChartBlocked,
  lastValue,
  SeriesShapeError,
  seriesSum,
  seriesTokens,
  stackedData,
} from './series';

/** How strong each band's fill is, the widest first. */
const BAND_FILL = [18, 35];
/** uPlot's own steps of a time axis with the day before the month (`23 Nov`, not `11/23`) and a 24-hour clock. */
const TIME_TICKS: uPlot.Axis.Values = [
  [365 * 86400, '{YYYY}', null, null, null, null, null, null, 1],
  [28 * 86400, '{MMM}', '\n{YYYY}', null, null, null, null, null, 1],
  [86400, '{D} {MMM}', '\n{YYYY}', null, null, null, null, null, 1],
  [60, '{HH}:{mm}', '\n{D} {MMM} {YYYY}', null, '\n{D} {MMM}', null, null, null, 1],
  [1, ':{ss}', '\n{D} {MMM} {HH}:{mm}', null, '\n{D} {MMM} {HH}:{mm}', null, '\n{HH}:{mm}', null, 1],
];

/** The token's resolved value, because a canvas takes a colour string and not a `var()`. */
function resolved(token: string, host: Element): string {
  return getComputedStyle(host).getPropertyValue(token).trim() || 'currentColor';
}

export type ChartBlockProps = {
  body: ChartBody;
  /** The envelope's `data_asof`: the as-of rule on a time chart, the method line otherwise (contract §10). */
  dataAsof: string | null;
  height?: number;
  label: string;
};

/** The y range of bars: from zero, with a gap past the longest bar (VD10); an all-zero series still gets a scale. */
export function barRange(min: number, max: number): [number, number] {
  const low = Math.min(0, min);
  const high = Math.max(0, max);
  const gap = (high - low) * 0.05;
  return low === high ? [-1, 1] : [low < 0 ? low - gap : 0, high > 0 ? high + gap : 0];
}

/** The y scale: linear, or for one price over decades logarithmic with a grid line at every doubling. */
export function yScale(body: ChartBody, range?: uPlot.Scale['range']): uPlot.Scale {
  return { ...(range === undefined ? {} : { range }), ...(body.doubling === true ? { distr: 3, log: 2 } : {}) };
}

/** A stacked bar's whole, over the bar. */
function drawTops(u: uPlot, tops: readonly string[], colour: string, font: string) {
  const ctx = u.ctx;
  ctx.save();
  ctx.fillStyle = colour;
  ctx.font = font;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'bottom';
  tops.forEach((text, i) => {
    const top = u.data[1]?.[i];
    if (text !== '' && typeof top === 'number') ctx.fillText(text, u.valToPos(i, 'x', true), u.valToPos(top, 'y', true) - 4);
  });
  ctx.restore();
}

/** Each value as a short level line, 20 px wide as v1 drew the consensus of a quarter. */
const levelPaths = (ratio: number): uPlot.Series.PathBuilder => (u, seriesIdx, from, to) => {
  const stroke = new Path2D();
  for (let i = from; i <= to; i += 1) {
    const value = u.data[seriesIdx][i];
    if (value == null) continue;
    const [x, y] = [u.valToPos(u.data[0][i], 'x', true), u.valToPos(value, 'y', true)];
    stroke.moveTo(x - 10 * ratio, y);
    stroke.lineTo(x + 10 * ratio, y);
  }
  return { stroke, fill: null, clip: null, flags: 1 };
};

/** Each value as a triangle that points up or down, its tip on the value, edged with the card's colour where two stand close.
 * Drawn as uPlot's points: a line is cut at the plot's edge, and the newest session stands on it. */
const trianglePaths = (ratio: number, up: boolean): uPlot.Series.Points.PathBuilder => (u, seriesIdx, from, to) => {
  const fill = new Path2D();
  const [wide, high] = [5 * ratio, (up ? 9 : -9) * ratio];
  for (let i = from; i <= to; i += 1) {
    const value = u.data[seriesIdx][i];
    if (value == null) continue;
    const [x, y] = [u.valToPos(u.data[0][i], 'x', true), u.valToPos(value, 'y', true)];
    fill.moveTo(x, y);
    fill.lineTo(x - wide, y + high);
    fill.lineTo(x + wide, y + high);
    fill.closePath();
  }
  return { stroke: fill, fill, clip: null, flags: 1 };
};

export function ChartBlock({ body, dataAsof, height = 220, label }: ChartBlockProps) {
  const host = useRef<HTMLDivElement | null>(null);
  const [axis, setAxis] = useState<'fixed' | 'fit'>(body.axis ?? (body.fixedRange === undefined ? 'fit' : 'fixed'));

  const tokens = useMemo(() => {
    try {
      return { names: seriesTokens(body.series.length), blocked: null as string | null };
    } catch (error) {
      if (error instanceof CategoricalChartBlocked) return { names: [], blocked: error.message };
      throw error;
    }
  }, [body.series.length]);

  // Either series form, as one `[x, y1, y2 …]`; a column chart that does not line up is refused in words.
  const shape = useMemo(() => {
    try {
      return { data: alignedData(body), broken: null as string | null };
    } catch (error) {
      if (error instanceof SeriesShapeError) return { data: [], broken: error.message };
      throw error;
    }
  }, [body]);
  const blocked = tokens.blocked ?? shape.broken;

  const asofMs = parseAsof(dataAsof);
  const isBars = body.mark === 'bars';
  const markersKey = useMemo(
    () => (body.markers ?? []).map((marker) => `${marker.x}:${marker.label}`).join('|'),
    [body.markers],
  );

  useEffect(() => {
    const element = host.current;
    if (element === null || blocked !== null || body.series.length === 0) return;
    // A canvas-less environment (the unit tier's jsdom) still renders the legend, the method line and the
    // controls; only the drawing is skipped. The browser tier is what proves the drawing.
    let context: unknown = null;
    try {
      context = document.createElement('canvas').getContext('2d');
    } catch {
      context = null;
    }
    if (context === null) return;

    // The column form's arrays are handed over as they came (#1762); uPlot reads null as a gap.
    // The edges of the bands stand before the series, so the lines are drawn over the fills.
    // A stack has no bands: their edges are measured from zero, its parts are not.
    const stacked = isBars && body.stacked === true;
    const bands = stacked ? [] : (body.bands ?? []);
    const edges = bands.flatMap((band) => [band.low, band.high]);
    const order = drawOrder(body.series.length, stacked, body.series.flatMap((s, i) => (s.mark === 'levels' ? [i] : [])));
    const data = (stacked ? stackedData(shape.data) : [shape.data[0], ...edges, ...order.map((i) => shape.data[i + 1])]) as uPlot.AlignedData;
    const fixed: uPlot.Scale['range'] =
      axis === 'fixed' && body.fixedRange !== undefined ? [body.fixedRange[0], body.fixedRange[1]] : undefined;
    // Bars grow from zero, so the scale always includes it; a mirrored chart already spans both signs.
    const range: uPlot.Scale['range'] =
      fixed ??
      (isBars
        ? (_self: uPlot, min: number, max: number) => barRange(min, max)
        : undefined);
    const seriesCount = body.series.length;
    const categories = body.categories;
    const markerList = body.markers ?? [];
    const tops = stacked ? (body.tops ?? []) : [];
    const ratio = typeof window === 'undefined' ? 1 : window.devicePixelRatio || 1;

    let chart: uPlot | null = null;
    try {
      chart = new uPlot(
        {
          width: element.clientWidth || 640,
          height,
          legend: { show: false },
          cursor: { drag: { x: false, y: false } },
          scales: {
            x:
              categories === undefined
                ? { time: body.xKind === 'time' }
                : { time: false, range: (): [number, number] => [-0.5, categories.length - 0.5] },
            y: yScale(body, range),
          },
          axes: [
            {
              stroke: resolved('--muted', element),
              grid: { stroke: resolved('--grid', element), width: 1 },
              ...(categories === undefined
                ? body.xKind === 'time' ? { values: TIME_TICKS } : {}
                : {
                    // Whole indices only; uPlot thins them out when the labels would collide.
                    incrs: [1, 2, 3, 4, 5, 10, 20, 50],
                    values: (_self: uPlot, splits: number[]) =>
                      splits.map((value) => (Number.isInteger(value) ? (categories[value] ?? '') : '')),
                  }),
            },
            {
              stroke: resolved('--muted', element),
              grid: { stroke: resolved('--grid', element), width: 1 },
              label: body.yLabel,
              values:
                body.mirrored === true
                  ? (_self, splits) => splits.map((value) => absoluteTick(value))
                  : body.compactTicks === true
                    ? (_self, splits) => splits.map((value) => compactTick(value))
                    : undefined,
            },
          ],
          bands: bands.map((_band, i) => ({
            series: [2 * i + 2, 2 * i + 1] as [number, number],
            fill: `color-mix(in srgb, ${resolved(tokens.names[0], element)} ${BAND_FILL[i]}%, transparent)`,
          })),
          series: [
            {},
            ...edges.map(() => ({ stroke: 'transparent', width: 0, points: { show: false } })),
            ...order.map((index) => {
              const series = body.series[index];
              const colour = resolved(tokens.names[index], element);
              if (isBars) {
                // The first series (calls) stands left of the second in its slot, the order the legend reads.
                const align: -1 | 0 | 1 = seriesCount === 2 && !stacked ? (index === 0 ? -1 : 1) : 0;
                return {
                  label: series.name,
                  stroke: colour,
                  fill: colour,
                  width: 1,
                  paths: uPlot.paths.bars!({
                    size: [seriesCount === 2 && !stacked ? 0.46 : 0.6, 100],
                    align,
                    radius: 0,
                  }),
                  points: { show: false },
                };
              }
              return {
                label: series.name,
                stroke: colour,
                width: 1.6,
                spanGaps: series.joined === true,
                ...(series.mark === 'points' ? { paths: () => null, points: { show: true, size: 5, fill: colour } } : {}),
                ...(series.mark === 'levels' ? { width: 2.5, paths: levelPaths(ratio), points: { show: false } } : {}),
                ...(series.mark === 'up' || series.mark === 'down' ? { paths: () => null, points: { show: true, width: 1, stroke: resolved('--card', element), fill: colour, paths: trianglePaths(ratio, series.mark === 'up') } } : {}),
                // A partial series is drawn as partial, never as a finished line (contract §10).
                dash: series.partialFrom === undefined ? undefined : [6, 4],
              };
            }),
          ],
          hooks:
            markerList.length === 0 && !tops.some(Boolean)
              ? undefined
              : {
                  draw: [
                    (u: uPlot) => {
                      drawTops(u, tops, resolved('--fg', element), `${11 * ratio}px ${getComputedStyle(element).fontFamily}`);
                      const ctx = u.ctx;
                      const { top, height: plotHeight } = u.bbox;
                      ctx.save();
                      ctx.strokeStyle = resolved('--muted', element);
                      ctx.lineWidth = ratio;
                      ctx.setLineDash([4 * ratio, 4 * ratio]);
                      for (const marker of markerList) {
                        const x = u.valToPos(marker.x, 'x', true);
                        ctx.beginPath();
                        ctx.moveTo(x, top);
                        ctx.lineTo(x, top + plotHeight);
                        ctx.stroke();
                      }
                      ctx.restore();
                    },
                  ],
                },
        },
        data,
        element,
      );
    } catch {
      // uPlot could not draw here (no canvas backend). The text around the chart still carries the numbers.
      return;
    }

    const resize = () => chart?.setSize({ width: element.clientWidth || 640, height });
    // The panel settles after the first draw (the grid, the fonts): follow the host's own width, not only the
    // window's, or the canvas keeps the width it was born with and sticks out of its panel (#2097).
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(resize);
    observer?.observe(element);
    window.addEventListener('resize', resize);
    return () => {
      observer?.disconnect();
      window.removeEventListener('resize', resize);
      chart?.destroy();
    };
  }, [axis, blocked, body, height, isBars, markersKey, shape, tokens]);

  if (blocked !== null) {
    return (
      <div className="rc-chart" data-rc="chart-block" data-blocked="true">
        <p className="rc-chart-blocked">{blocked}</p>
      </div>
    );
  }

  const legend = body.series.map((series, index) => {
    const column = shape.data[index + 1] ?? [];
    if (isBars && body.legend !== 'last' && body.legend !== 'names') {
      const sum = seriesSum(column, body.mirrored === true);
      return { name: series.name, token: tokens.names[index], value: sum === null ? undefined : num(sum, 0) };
    }
    const last = body.legend === 'names' ? null : lastValue(column);
    return { name: series.name, token: tokens.names[index], value: last === null ? undefined : num(last, body.decimals ?? 2) };
  });

  const ranges = (body.bands ?? []).map((band, i) => {
    const [low, high] = [lastValue(band.low), lastValue(band.high)];
    const text = low === null || high === null ? undefined : `${num(low, body.decimals ?? 2)} – ${num(high, body.decimals ?? 2)}`;
    return { name: band.name, token: tokens.names[0], value: text, strength: BAND_FILL[i] / 100 };
  });

  return (
    <div className="rc-chart" data-rc="chart-block" aria-label={label}>
      {body.axis !== undefined && body.fixedRange !== undefined && (
        <div className="rc-chart-axis">
          <SegmentedControl
            label="Axis"
            options={['Fixed', 'Fit']}
            selected={axis === 'fixed' ? 'Fixed' : 'Fit'}
            onSelect={(choice) => setAxis(choice === 'Fixed' ? 'fixed' : 'fit')}
          />
        </div>
      )}
      <div className="rc-chart-canvas" ref={host} style={{ minHeight: height }} />
      {body.markers !== undefined && body.markers.length > 0 && (
        <ul className="rc-chart-markers" data-rc="chart-markers">
          {body.markers.map((marker) => (
            <li className="rc-chart-marker" data-rc="chart-marker" key={`${marker.x}:${marker.label}`}>
              <span className="rc-chart-marker-rule" aria-hidden="true" />
              {marker.label}
            </li>
          ))}
        </ul>
      )}
      <Legend entries={[...legend, ...ranges]} />
      {body.xKind === 'time' && asofMs !== null && (
        <p className="rc-chart-asof" data-rc="chart-asof">
          Data as of {DAY_ONLY.test(dataAsof ?? '') ? asofText(dataAsof, Date.now()) : `${amsterdamTime(asofMs)} Amsterdam`}.
        </p>
      )}
      <p className="rc-chart-method" data-rc="chart-method">
        {body.method}
        {body.xKind !== 'time' && asofMs !== null && ` Data as of ${asofText(dataAsof, Date.now())}${DAY_ONLY.test(dataAsof ?? '') ? '' : ' Amsterdam'}.`}
      </p>
    </div>
  );
}
