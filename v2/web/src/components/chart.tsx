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
import { alignedData, CategoricalChartBlocked, lastValue, SeriesShapeError, seriesTokens } from './series';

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

export function ChartBlock({ body, dataAsof, height = 220, label }: ChartBlockProps) {
  const host = useRef<HTMLDivElement | null>(null);
  const [axis, setAxis] = useState<'fixed' | 'fit'>(body.axis ?? 'fit');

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
    const data = shape.data as uPlot.AlignedData;
    const range: uPlot.Scale['range'] =
      axis === 'fixed' && body.fixedRange !== undefined ? [body.fixedRange[0], body.fixedRange[1]] : undefined;

    let chart: uPlot | null = null;
    try {
      chart = new uPlot(
        {
          width: element.clientWidth || 640,
          height,
          legend: { show: false },
          cursor: { drag: { x: false, y: false } },
          scales: { x: { time: body.xKind === 'time' }, y: range === undefined ? {} : { range } },
          axes: [
            { stroke: resolved('--muted', element), grid: { stroke: resolved('--grid', element), width: 1 } },
            {
              stroke: resolved('--muted', element),
              grid: { stroke: resolved('--grid', element), width: 1 },
              label: body.yLabel,
            },
          ],
          series: [
            {},
            ...body.series.map((series, index) => ({
              label: series.name,
              stroke: resolved(tokens.names[index], element),
              width: 1.6,
              // A partial series is drawn as partial, never as a finished line (contract §10).
              dash: series.partialFrom === undefined ? undefined : [6, 4],
            })),
          ],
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
  }, [axis, blocked, body, height, shape, tokens]);

  if (blocked !== null) {
    return (
      <div className="rc-chart" data-rc="chart-block" data-blocked="true">
        <p className="rc-chart-blocked">{blocked}</p>
      </div>
    );
  }

  const legend = body.series.map((series, index) => {
    const last = lastValue(shape.data[index + 1] ?? []);
    return { name: series.name, token: tokens.names[index], value: last === null ? undefined : num(last, 2) };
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
      <Legend entries={legend} />
      {body.xKind === 'time' && asofMs !== null && (
        <p className="rc-chart-asof" data-rc="chart-asof">
          As-of rule at {DAY_ONLY.test(dataAsof ?? '') ? asofText(dataAsof, Date.now()) : `${amsterdamTime(asofMs)} Amsterdam`}.
        </p>
      )}
      <p className="rc-chart-method" data-rc="chart-method">
        {body.method}
        {body.xKind !== 'time' && asofMs !== null && ` Data as of ${asofText(dataAsof, Date.now())}${DAY_ONLY.test(dataAsof ?? '') ? '' : ' Amsterdam'}.`}
      </p>
    </div>
  );
}
